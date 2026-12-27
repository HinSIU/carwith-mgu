"""Minimal CarLife protocol client session with optional OEM display bridge."""

import json
import socket
import struct
import sys
import threading
import time
from pathlib import Path

PAYLOAD_ROOT = Path(__file__).resolve().parents[1]
if str(PAYLOAD_ROOT) not in sys.path:
    sys.path.insert(0, str(PAYLOAD_ROOT))

from common.carlife_protocol import (  # noqa: E402
    CARLIFE_PORTS,
    FrameDecoder,
    ProtobufError,
    ProtocolError,
    decode_protobuf,
    encode_frame,
)
from navd.nav_state import decode_module_states  # noqa: E402
from transport.media_state import MediaTracker  # noqa: E402
from transport.display_bridge import (  # noqa: E402
    MUSIC_INIT,
    MUSIC_PCM,
    MUSIC_STATE,
    NAVIGATION_INIT,
    NAVIGATION_PCM,
    NAVIGATION_STATE,
    SPEECH_INIT,
    SPEECH_PCM,
    SPEECH_STATE,
    audio_format,
    navigation_module_info,
    projection_info,
    word,
)

NOISY_BRIDGE_LOG_SERVICES = (0x10035, 0x10036)
CAPTURE_CONTROL_SERVICES = None  # None means all except NOISY_CONTROL_SERVICES


def varint(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def integer(field, value):
    return varint(field * 8) + varint(value)


def length_field(field, value):
    data = value if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8")
    return varint(field * 8 + 2) + varint(len(data)) + bytes(data)


def pcm_features():
    return b"".join([
        integer(1, 2),
        length_field(2, length_field(1, "AUDIO_TRANSMISSION_MODE") + integer(2, 0)),
        length_field(2, length_field(1, "AAC_SUPPORT") + integer(2, 0)),
        integer(3, 0),
    ])


def phone_identity(payload):
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > 4096:
        return {}
    try:
        fields = decode_protobuf(payload)
    except ProtobufError:
        return {}
    strings = {}
    for item in fields:
        if item.wire != 2:
            continue
        raw = bytes(item.value)
        if item.field in (13, 14, 23) and 0 < len(raw) <= 64:
            try:
                value = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if item.field == 23:
                address = value.strip().upper()
                if (
                    len(address) == 17 and address.count(":") == 5
                    and all(part and all(ch in "0123456789ABCDEF" for ch in part) for part in address.split(":"))
                    and address not in ("00:00:00:00:00:00", "02:00:00:00:00:00", "FF:FF:FF:FF:FF:FF")
                ):
                    strings[23] = address
            else:
                if value.strip() and all(ord(ch) < 128 for ch in value):
                    strings[item.field] = value.strip()
    result = {}
    name = " ".join(value for value in (strings.get(13), strings.get(14)) if value)
    if name:
        result["name"] = name
    if 23 in strings:
        result["bluetoothAddress"] = strings[23]
    return result


def video_dimensions(payload):
    width, height = 1920, 720
    if not payload or len(payload) > 64:
        return width, height
    try:
        fields = decode_protobuf(payload)
    except ProtobufError:
        return width, height
    for item in fields:
        if item.wire != 0:
            continue
        if item.field == 1 and 640 <= item.value <= 4096:
            width = item.value
        elif item.field == 2 and 360 <= item.value <= 2160:
            height = item.value
    return width, height


DEVICE_INFO = bytes.fromhex(
    "0a054c696e75782203424d572a067838365f363452034d47556a064861726d616e7203503138"
    "c2010a56332e33342e305f4d4c"
)
CLIENT_INFO = b"".join([
    length_field(1, "p18-wireless-development"),
    length_field(2, "0.1.0"),
    integer(3, 1),
    length_field(4, "20970002"),
    integer(5, 1),
    integer(6, 0),
    integer(7, 0),
])
VIDEO_CONFIG = b"".join([integer(1, 1920), integer(2, 720), integer(3, 30)])
PROJECTION_SUBSCRIBE = bytes([8, 2, 18, 2, 8, 0, 18, 2, 8, 2])


class CarLifeSession:
    def __init__(self, local_address, peer_address, ports=CARLIFE_PORTS, drop_uid=None,
                 emit=None, connect_timeout=5.0, heartbeat_interval=1.0, bridge=None,
                 video_timeout=12.0, first_video_timeout=12.0):
        self.local_address = local_address
        self.peer_address = peer_address
        self.ports = tuple(ports)
        self.drop_uid = drop_uid
        self.emit = emit or (lambda event: print(json.dumps(event, separators=(",", ":")), flush=True))
        self.connect_timeout = float(connect_timeout)
        self.heartbeat_interval = float(heartbeat_interval)
        self.video_timeout = float(video_timeout)
        self.first_video_timeout = float(first_video_timeout)
        self.bridge = bridge
        self._sockets = []
        self._threads = []
        self._send_locks = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._done = threading.Event()
        self._finished = False
        self._configured = False
        self._version_matched = False
        self._heartbeat_started = False
        self._video_frames = 0
        self._video_bytes = 0
        self._video_width = 1920
        self._video_height = 720
        self._video_clock = None
        self._last_video_ts = -1
        self._audio = {"music": [0, 0], "navigation": [0, 0], "speech": [0, 0]}
        self._control_frames = 0
        self._error = None
        self._start_timer = None
        self._prompt_format = None
        self._prompt_open = False
        self._prompt_until = 0.0
        self._prompt_timer = None
        self._navigation_module_active = None
        self._music_module_active = None
        self._started_at = None
        self._connected_at = None
        self._last_video_at = None
        self.media = MediaTracker()

    def _emit(self, event):
        try:
            self.emit(event)
        except Exception:
            pass

    def _drop_privileges(self):
        if not self.drop_uid:
            return
        import os
        uid = int(self.drop_uid)
        if os.getuid() != 0:
            raise RuntimeError("PRIVILEGE_DROP_REQUIRES_ROOT")
        os.setgroups([])
        os.setgid(uid)
        os.setuid(uid)

    def _send(self, index, service, payload=b""):
        if self._stop.is_set() or index >= len(self._sockets):
            return False
        try:
            wire = encode_frame(index, service, payload)
            with self._send_locks[index]:
                self._sockets[index].sendall(wire)
            return True
        except (OSError, ProtocolError):
            self._finish("SEND_FAILED")
            return False

    def _start_heartbeat(self):
        with self._lock:
            if self._heartbeat_started:
                return
            self._heartbeat_started = True

        def loop():
            while not self._stop.wait(self.heartbeat_interval):
                if not self._send(1, 0x20002):
                    return

        threading.Thread(target=loop, name="carwith-heartbeat", daemon=True).start()

    def _watchdog(self):
        timeout = min(self.video_timeout, self.first_video_timeout)
        interval = max(0.05, min(1.0, timeout / 4.0))
        while not self._done.wait(interval):
            now = time.monotonic()
            if self._last_video_at is not None:
                if now - self._last_video_at > self.video_timeout:
                    self._finish("VIDEO_TIMEOUT")
                    return
            elif self._connected_at is not None:
                if now - self._connected_at > self.first_video_timeout:
                    self._finish("FIRST_VIDEO_TIMEOUT")
                    return

    def _connect(self):
        self._drop_privileges()
        for index, port in enumerate(self.ports):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.connect_timeout)
            try:
                if self.local_address and self.local_address not in ("0.0.0.0", "", None):
                    sock.bind((self.local_address, 0))
                sock.connect((self.peer_address, int(port)))
                sock.settimeout(None)
            except OSError:
                try:
                    sock.close()
                except OSError:
                    pass
                for existing in self._sockets:
                    try:
                        existing.close()
                    except OSError:
                        pass
                self._sockets = []
                self._error = "TCP_CHANNEL_TIMEOUT_{}_OF_{}".format(index, len(self.ports))
                self._emit({"event": "done", "error": self._error})
                self._finished = True
                self._done.set()
                return False
            self._sockets.append(sock)
            self._send_locks.append(threading.Lock())
        return True

    def _reader(self, index):
        decoder = FrameDecoder(index)
        sock = self._sockets[index]
        try:
            while not self._stop.is_set():
                try:
                    chunk = sock.recv(65536)
                except OSError:
                    break
                if not chunk:
                    break
                try:
                    frames = decoder.feed(chunk)
                except ProtocolError:
                    self._finish("PROTOCOL_ERROR")
                    return
                for frame in frames:
                    self._handle(index, frame)
        finally:
            if not self._finished and not self._stop.is_set():
                self._finish("PEER_CLOSED")

    def _send_video_start(self):
        if self._stop.is_set() or self._finished:
            return
        self._send(0, 0x18009, b"")
        self._send(0, 0x18045, PROJECTION_SUBSCRIBE)
        self._emit({"event": "status", "stage": "video_start_requested"})

    def _handle_projection(self, service, payload):
        if not self.bridge:
            return
        if service == 0x10026:
            modules = decode_module_states(payload)
            if not modules:
                return
            if 2 in modules and modules[2] != self._navigation_module_active:
                self._navigation_module_active = modules[2]
                self.bridge.send_projection(0x10026, word(modules[2]))
            if 3 in modules and modules[3] != self._music_module_active:
                self._music_module_active = modules[3]
                self.bridge.send_audio(0x10026, word(modules[3]), 0, is_sample=False)
            return
        record = projection_info(service, payload)
        if record is not None:
            self.bridge.send_projection(service, record)

    def _handle_media(self, service, payload):
        for event in self.media.observe(service, payload, int(time.time() * 1000)):
            cover = event.pop("coverBytes", None)
            if cover is not None:
                event["coverHex"] = cover.hex()
            self._emit(event)

    def _handle_control(self, frame):
        service = frame.service
        payload = frame.payload
        if service in (0x10026, 0x10030, 0x10035, 0x10036):
            self._handle_projection(service, payload)
        if service in (0x10035, 0x10036):
            self._handle_media(service, payload)
        if service == 0x10002:
            if len(payload) >= 2 and payload[0] == 8 and payload[1] == 1:
                self._version_matched = True
                self._emit({"event": "status", "stage": "protocol_version_matched"})
                self._send(0, 0x18027, CLIENT_INFO)
                self._start_heartbeat()
            else:
                self._finish("PROTOCOL_VERSION_REJECTED")
        elif service == 0x10051:
            self._send(0, 0x18052, pcm_features())
        elif service == 0x10004:
            self._emit({"event": "status", "stage": "phone_information_received"})
            identity = phone_identity(payload)
            if identity:
                event = {"event": "phone"}
                event.update(identity)
                self._emit(event)
            self._send(0, 0x18003, DEVICE_INFO)
            self._send(0, 0x18007, VIDEO_CONFIG)
        elif service == 0x10008:
            if not self._configured:
                self._configured = True
                self._video_width, self._video_height = video_dimensions(payload)
                self._emit({"event": "status", "stage": "video_encoder_initialized"})
                if self.bridge:
                    try:
                        self.bridge.begin(self._video_width, self._video_height)
                    except Exception as exc:
                        self._finish("DISPLAY_BRIDGE_BEGIN_FAILED: " + str(exc))
                        return
                    timer = threading.Timer(1.5, self._send_video_start)
                    timer.daemon = True
                    self._start_timer = timer
                    timer.start()
                else:
                    self._send_video_start()
        elif service == 0x1004b:
            if len(payload) >= 2 and payload[0] == 8 and payload[1] == 1:
                self._send(0, 0x1804c, b"")
            else:
                self._finish("PHONE_AUTH_REJECTED")

    def _schedule_prompt_end(self):
        if self._prompt_timer is not None:
            self._prompt_timer.cancel()
        delay = max(0.0, self._prompt_until - time.monotonic()) + 1.8
        timer = threading.Timer(delay, self._close_prompt)
        timer.daemon = True
        self._prompt_timer = timer
        timer.start()

    def _close_prompt(self):
        if self._finished or not self._prompt_open:
            return
        self._prompt_open = False
        if self.bridge:
            self.bridge.send_audio(NAVIGATION_STATE, b"", 0, is_sample=False)

    def _handle_audio(self, index, frame):
        service = frame.service
        payload = frame.payload
        timestamp = frame.timestamp
        channel = {2: "music", 3: "navigation", 4: "speech"}.get(index)
        data_services = {2: (MUSIC_PCM, 0x30007), 3: (NAVIGATION_PCM,), 4: (SPEECH_PCM,)}
        if channel and service in data_services[index] and payload:
                stats = self._audio[channel]
                stats[0] += 1
                stats[1] += len(payload)
                if stats[0] % 100 == 0:
                    self._emit({"event": "audio", "channel": channel, "packets": stats[0], "bytes": stats[1]})
        if not self.bridge:
            return
        if index == 2:
            if service == MUSIC_INIT:
                fmt = audio_format(payload)
                if fmt:
                    self.bridge.send_audio(service, fmt, timestamp, is_sample=False)
            elif service == MUSIC_PCM and payload:
                self.bridge.send_audio(service, payload, timestamp, is_sample=True)
            elif service in MUSIC_STATE and not payload:
                self.bridge.send_audio(service, b"", timestamp, is_sample=False)
        elif index == 3:
            if service == NAVIGATION_INIT:
                fmt = audio_format(payload)
                if fmt:
                    self._prompt_format = fmt
            elif service == NAVIGATION_PCM and payload and self._prompt_format:
                if not self._prompt_open:
                    self.bridge.send_audio(NAVIGATION_INIT, self._prompt_format, timestamp, is_sample=False)
                    self._prompt_open = True
                rate, channels, bits = struct.unpack(">III", self._prompt_format)
                bytes_per_second = max(1, rate * channels * (bits // 8))
                self._prompt_until = max(time.monotonic(), self._prompt_until) + len(payload) / bytes_per_second
                self.bridge.send_audio(service, payload, timestamp, is_sample=True)
                self._schedule_prompt_end()
            elif service == NAVIGATION_STATE:
                if self._prompt_timer is not None:
                    self._prompt_timer.cancel()
                    self._prompt_timer = None
                self._prompt_format = None
                if self._prompt_open:
                    self._prompt_open = False
                    self.bridge.send_audio(service, b"", timestamp, is_sample=False)
        elif index == 4:
            if service == SPEECH_INIT:
                fmt = audio_format(payload)
                if fmt:
                    self.bridge.send_audio(service, fmt, timestamp, is_sample=False)
            elif service == SPEECH_PCM and payload:
                self.bridge.send_audio(service, payload, timestamp, is_sample=True)
            elif service in SPEECH_STATE and not payload:
                self.bridge.send_audio(service, b"", timestamp, is_sample=False)

    def _handle(self, index, frame):
        if index == 0:
            self._control_frames += 1
            if frame.service not in NOISY_BRIDGE_LOG_SERVICES:
                payload_hex = frame.payload.hex() if len(frame.payload) <= 65536 else ""
                self._emit({
                    "event": "frame",
                    "channel": 0,
                    "service": frame.service,
                    "length": len(frame.payload),
                    "timestamp": frame.timestamp,
                    "payloadHex": payload_hex,
                })
            self._handle_control(frame)
            return
        if index == 1 and frame.service == 0x20001 and frame.payload:
            self._video_frames += 1
            self._video_bytes += len(frame.payload)
            self._last_video_at = time.monotonic()
            if self.bridge:
                if self._video_clock is None:
                    self._video_clock = time.monotonic()
                elapsed = int((time.monotonic() - self._video_clock) * 1000)
                self._last_video_ts = max(self._last_video_ts + 1, elapsed) & 0xFFFFFFFF
                try:
                    self.bridge.send_video(frame.payload, self._last_video_ts)
                except Exception as exc:
                    self._finish("DISPLAY_BRIDGE_VIDEO_FAILED: " + str(exc))
                    return
            if self._video_frames == 1:
                self._emit({"event": "video", "stage": "first_frame", "frames": 1, "bytes": self._video_bytes})
            elif self._video_frames % 60 == 0:
                self._emit({"event": "video", "frames": self._video_frames, "bytes": self._video_bytes})
            return
        if index in (2, 3, 4):
            self._handle_audio(index, frame)

    def send_touch(self, action, x, y):
        if self._finished or not self._sockets:
            return
        if action not in (0, 1, 2) or not isinstance(x, int) or not isinstance(y, int) or x < 0 or y < 0:
            return
        x = min(self._video_width - 1, int(x * self._video_width / 1920))
        y = min(self._video_height - 1, int(y * self._video_height / 720))
        self._send(5, 0x68001, integer(1, action) + integer(2, x) + integer(3, y))

    def send_key(self, code):
        if self._finished or not self._sockets:
            return
        if not isinstance(code, int) or code < 1 or code > 255:
            return
        self._send(5, 0x68008, integer(1, code))

    def _finish(self, error=None):
        with self._lock:
            if self._finished:
                return
            self._finished = True
            self._error = error
            self._stop.set()
            sockets = list(self._sockets)
            timer = self._start_timer
            prompt_timer = self._prompt_timer
        if timer is not None:
            timer.cancel()
        if prompt_timer is not None:
            prompt_timer.cancel()
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if self.bridge is not None:
            try:
                self.bridge.close(send_stop=True)
            except Exception:
                pass
        self._emit({"event": "done", "error": error})
        self._done.set()

    def cancel(self):
        self._finish("cancelled")

    def disconnect(self):
        self._finish("disconnected")

    def run(self):
        try:
            self._started_at = time.monotonic()
            if not self._connect():
                return self._error
            self._connected_at = time.monotonic()
            self._emit({"event": "status", "stage": "tcp_channels_ready"})
            for index, sock in enumerate(self._sockets):
                thread = threading.Thread(target=self._reader, args=(index,), name="carwith-channel-%d" % index, daemon=True)
                self._threads.append(thread)
                thread.start()
            threading.Thread(target=self._watchdog, name="carwith-watchdog", daemon=True).start()
            self._send(0, 0x18001, bytes([8, 1, 16, 1]))
            self._done.wait()
        except Exception as exc:
            self._finish(str(exc) or "SESSION_ERROR")
        finally:
            self._stop.set()
        return self._error

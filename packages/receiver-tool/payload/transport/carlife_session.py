"""Minimal CarLife protocol client session used for connectivity and capture."""

import json
import socket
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

NAV_SERVICES = (0x10026, 0x10030, 0x10035, 0x10036)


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
TELEMETRY_HZ = 1.0


class CarLifeSession:
    def __init__(self, local_address, peer_address, ports=CARLIFE_PORTS, drop_uid=None,
                 emit=None, connect_timeout=5.0, heartbeat_interval=1.0):
        self.local_address = local_address
        self.peer_address = peer_address
        self.ports = tuple(ports)
        self.drop_uid = drop_uid
        self.emit = emit or (lambda event: print(json.dumps(event, separators=(",", ":")), flush=True))
        self.connect_timeout = float(connect_timeout)
        self.heartbeat_interval = float(heartbeat_interval)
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
        self._audio = {"music": [0, 0], "navigation": [0, 0], "speech": [0, 0]}
        self._control_frames = 0
        self._error = None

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

    def _handle_control(self, frame):
        service = frame.service
        payload = frame.payload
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
            self._send(0, 0x18003, DEVICE_INFO)
            self._send(0, 0x18007, VIDEO_CONFIG)
        elif service == 0x10008:
            if not self._configured:
                self._configured = True
                self._emit({"event": "status", "stage": "video_encoder_initialized"})
                self._send(0, 0x18009, b"")
                self._send(0, 0x18045, PROJECTION_SUBSCRIBE)
                self._emit({"event": "status", "stage": "video_start_requested"})
        elif service == 0x1004b:
            if len(payload) >= 2 and payload[0] == 8 and payload[1] == 1:
                self._send(0, 0x1804c, b"")
            else:
                self._finish("PHONE_AUTH_REJECTED")

    def _handle(self, index, frame):
        if index == 0:
            self._control_frames += 1
            payload_hex = ""
            if len(frame.payload) <= 65536:
                payload_hex = frame.payload.hex()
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
            if self._video_frames == 1:
                self._emit({"event": "video", "stage": "first_frame", "frames": 1, "bytes": self._video_bytes})
            elif self._video_frames % 60 == 0:
                self._emit({"event": "video", "frames": self._video_frames, "bytes": self._video_bytes})
            return
        channel = {2: "music", 3: "navigation", 4: "speech"}.get(index)
        if channel and frame.service in (0x30006, 0x30007, 0x40003, 0x50003) and frame.payload:
            stats = self._audio[channel]
            stats[0] += 1
            stats[1] += len(frame.payload)
            if stats[0] % 100 == 0:
                self._emit({"event": "audio", "channel": channel, "packets": stats[0], "bytes": stats[1]})

    def _finish(self, error=None):
        with self._lock:
            if self._finished:
                return
            self._finished = True
            self._error = error
            self._stop.set()
            sockets = list(self._sockets)
        for sock in sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        self._emit({"event": "done", "error": error})
        self._done.set()

    def cancel(self):
        self._finish("cancelled")

    def run(self):
        try:
            if not self._connect():
                return self._error
            self._emit({"event": "status", "stage": "tcp_channels_ready"})
            for index, sock in enumerate(self._sockets):
                thread = threading.Thread(target=self._reader, args=(index,), name="carwith-channel-%d" % index, daemon=True)
                self._threads.append(thread)
                thread.start()
            self._send(0, 0x18001, bytes([8, 1, 16, 1]))
            self._done.wait()
        except Exception as exc:
            self._finish(str(exc) or "SESSION_ERROR")
        finally:
            self._stop.set()
        return self._error

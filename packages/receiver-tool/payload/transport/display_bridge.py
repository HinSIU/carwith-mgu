"""Client for the native OEM CarLife display bridge socket.

Wire format (big-endian):
  header: u32 size, u32 command, u32 timestamp
  command 0: status JSON response
  command 1: begin wireless session (payload 8 bytes width,height)
  command 2: video frame (payload H.264 bytes)
  command 3: stop wireless session
  command 4: poll touch/key events (JSON response)
  command 5: audio payload (u32 service + body)
  command 6: projection info (u32 service + record)
"""

import json
import socket
import struct
import threading
import time

from common.carlife_protocol import ProtobufError, decode_protobuf
from navd.nav_state import decode_module_states

MUSIC_INIT = 0x30001
MUSIC_STATE = (0x30002, 0x30003, 0x30004)
MUSIC_PCM = 0x30006
NAVIGATION_INIT = 0x40001
NAVIGATION_STATE = 0x40002
NAVIGATION_PCM = 0x40003
SPEECH_INIT = 0x50002
SPEECH_STATE = (0x50004, 0x50006)
SPEECH_PCM = 0x50003
MUSIC_MODULE_STATUS = 0x10026


class BridgeError(RuntimeError):
    pass


def word(value):
    return struct.pack(">I", int(value) & 0xFFFFFFFF)


def _last_fields(payload, allow_wire=(0, 2)):
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > 65535:
        return None
    try:
        fields = decode_protobuf(payload)
    except ProtobufError:
        return None
    result = {}
    for item in fields:
        if item.wire not in allow_wire:
            return None
        result[item.field] = item.value
    return result


def _number(fields, number):
    value = fields.get(number)
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 0x7FFFFFFF else 0


def _text_item(fields, number, binary=False, service=None):
    value = fields.get(number)
    if not isinstance(value, bytes):
        value = b""
    if value and not binary:
        if len(value) > 4096 or b"\x00" in value:
            value = b""
        else:
            try:
                value.decode("utf-8")
            except UnicodeDecodeError:
                value = b""
    if service == 0x10035 and number == 8:
        try:
            text = value.decode("ascii")
        except UnicodeDecodeError:
            text = ""
        if not text or len(text) > 128 or any(not (ch.isalnum() or ch in "_-") for ch in text):
            value = b""
    if binary and value:
        png = value.startswith(b"\x89PNG\r\n\x1a\n")
        jpeg = value.startswith(b"\xff\xd8\xff")
        if not png and not jpeg:
            value = b""
    return word(len(value)) + value + b"\x00"


def projection_info(service, payload):
    """Build the native bridge projection-info record from a CarLife payload.

    Mirrors the OEM CarLife record layout:
      0x10035: source/song/artist/album/art/song_id strings + duration/playlist/mode
      0x10036: u32 media progress
      0x10030: action/next_turn/total/remain + road string + icon bytes
    """
    if service not in (0x10030, 0x10035, 0x10036):
        return None
    fields = _last_fields(payload)
    if fields is None:
        return None
    if service == 0x10036:
        value = fields.get(1)
        if not isinstance(value, int) or isinstance(value, bool) or value > 0x7FFFFFFF:
            return None
        return word(value)
    if service == 0x10035:
        if not any(isinstance(fields.get(index), bytes) for index in (2, 3, 4)):
            return None
        return b"".join([
            _text_item(fields, 1, service=service),
            _text_item(fields, 2, service=service),
            _text_item(fields, 3, service=service),
            _text_item(fields, 4, service=service),
            _text_item(fields, 5, binary=True, service=service),
            _text_item(fields, 8, service=service),
            word(_number(fields, 6)),
            word(_number(fields, 7)),
            word(_number(fields, 9)),
        ])
    value1 = fields.get(1)
    value2 = fields.get(2)
    if (
        not isinstance(value1, int) or isinstance(value1, bool) or value1 > 0x7FFFFFFF
        or not isinstance(value2, int) or isinstance(value2, bool) or value2 > 0x7FFFFFFF
    ):
        return None
    return b"".join([
        word(value1),
        word(value2),
        word(_number(fields, 4)),
        word(_number(fields, 5)),
        _text_item(fields, 3, service=service),
        _text_item(fields, 7, binary=True, service=service),
    ])


def navigation_module_info(payload):
    modules = decode_module_states(payload)
    if modules is None or 2 not in modules:
        return None
    return word(modules[2])


def audio_format(payload):
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > 64:
        return None
    fields = _last_fields(payload, allow_wire=(0,))
    if fields is None:
        return None
    rate = fields.get(1)
    channels = fields.get(2)
    bits = fields.get(3)
    if rate not in (8000, 16000, 24000, 32000, 44100, 48000):
        return None
    if channels not in (1, 2) or bits != 16:
        return None
    return struct.pack(">III", rate, channels, bits)


class DisplayBridge:
    def __init__(self, path, on_touch=None, on_key=None, on_error=None, on_status=None, logger=None):
        self.path = str(path)
        self.on_touch = on_touch
        self.on_key = on_key
        self.on_error = on_error
        self.on_status = on_status
        self.logger = logger or (lambda message: None)
        self.socket = None
        self._send_lock = threading.Lock()
        self._status_lock = threading.Lock()
        self._condition = threading.Condition(self._status_lock)
        self._buffer = bytearray()
        self._closed = False
        self._stop = threading.Event()
        self._reader_thread = None
        self._poll_thread = None
        self._touch_thread = None
        self.status = {}
        self.error = None
        self.owns_session = False
        self._audio_ready = False
        self._projection_ready = False
        self._pending_audio = []
        self._pending_audio_bytes = 0
        self._pending_audio_controls = 0
        self._pending_projection = {}
        self._video_started = False

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(3.0)
        try:
            sock.connect(self.path)
        except OSError as exc:
            sock.close()
            raise BridgeError("BRIDGE_UNAVAILABLE: " + str(exc)) from None
        sock.settimeout(None)
        self.socket = sock
        self._reader_thread = threading.Thread(target=self._reader, name="carwith-bridge-reader", daemon=True)
        self._reader_thread.start()
        self.query_status()
        with self._condition:
            self._condition.wait_for(lambda: "listenerCaptured" in self.status or self.error, timeout=3.0)
        if self.error:
            raise BridgeError(self.error)
        status = self.status
        if not status.get("listenerCaptured") or not status.get("handlerCaptured"):
            raise BridgeError("BRIDGE_NOT_READY")
        if status.get("active"):
            raise BridgeError("BRIDGE_BUSY")
        return self

    def _log(self, message):
        try:
            self.logger(message)
        except Exception:
            pass

    def _fail(self, message):
        if self._closed:
            return
        self.error = message
        with self._condition:
            self._condition.notify_all()
        if self.on_error:
            try:
                self.on_error(message)
            except Exception:
                pass

    def _reader(self):
        try:
            while not self._closed:
                try:
                    chunk = self.socket.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                self._buffer.extend(chunk)
                while b"\n" in self._buffer:
                    line, _, rest = bytes(self._buffer).partition(b"\n")
                    self._buffer = bytearray(rest)
                    if not line.strip():
                        continue
                    try:
                        value = json.loads(line.decode("utf-8"))
                    except Exception:
                        continue
                    self._handle_response(value)
        except Exception as exc:
            self._log("bridge reader error: " + str(exc))
        finally:
            if not self._closed:
                self._fail("BRIDGE_CLOSED")
            with self._condition:
                self._condition.notify_all()

    def _handle_response(self, value):
        if not isinstance(value, dict):
            return
        if "error" in value:
            self._fail("BRIDGE_REJECTED_" + str(value.get("error")))
            return
        if "touch" in value:
            touch = value.get("touch")
            keys = value.get("keys")
            if isinstance(touch, list) and self.on_touch:
                for event in touch[:64]:
                    if isinstance(event, list) and len(event) == 3:
                        try:
                            self.on_touch(int(event[0]), int(event[1]), int(event[2]))
                        except Exception:
                            pass
            if isinstance(keys, list) and self.on_key:
                for code in keys[:64]:
                    try:
                        self.on_key(int(code))
                    except Exception:
                        pass
            return
        if "listenerCaptured" in value:
            with self._condition:
                self.status.update(value)
                self._update_ready_locked()
                self._condition.notify_all()
            self._flush_ready()
            if self.on_status:
                try:
                    self.on_status(dict(value))
                except Exception:
                    pass

    def _update_ready_locked(self):
        active_ready = bool(self.status.get("nativeReady")) and bool(self.status.get("active"))
        self._audio_ready = active_ready and self.status.get("audioBridge") == 1
        self._projection_ready = active_ready and self.status.get("projectionInfoBridge") == 1

    def _flush_ready(self):
        with self._condition:
            audio_ready = self._audio_ready
            projection_ready = self._projection_ready
            pending_audio = self._pending_audio
            self._pending_audio = []
            self._pending_audio_bytes = 0
            self._pending_audio_controls = 0
            pending_projection = self._pending_projection
            self._pending_projection = {}
        if audio_ready:
            for item in pending_audio:
                try:
                    self._send_audio_now(item["service"], item["body"], item["timestamp"])
                except Exception:
                    break
        if projection_ready:
            for service, record in pending_projection.items():
                try:
                    self._send_projection_now(service, record)
                except Exception:
                    break

    def _send_locked(self, command, payload=b"", timestamp=0):
        if self._closed or self.socket is None:
            raise BridgeError("BRIDGE_CLOSED")
        header = struct.pack(">III", len(payload), command, int(timestamp) & 0xFFFFFFFF)
        try:
            self.socket.sendall(header + payload)
        except OSError as exc:
            self._fail("BRIDGE_ERROR_" + str(exc))
            raise BridgeError("BRIDGE_ERROR") from None

    def send_command(self, command, payload=b"", timestamp=0):
        with self._send_lock:
            self._send_locked(command, payload, timestamp)

    def query_status(self):
        self.send_command(0, b"", 0)

    def begin(self, width, height):
        if width < 640 or width > 4096 or height < 360 or height > 2160:
            raise BridgeError("BRIDGE_INVALID_DIMENSIONS")
        self.send_command(1, struct.pack(">II", width, height), 0)
        self.owns_session = True
        if self._poll_thread is None:
            self._poll_thread = threading.Thread(target=self._poll_status, name="carwith-bridge-status", daemon=True)
            self._poll_thread.start()

    def _poll_status(self):
        start = time.monotonic()
        while not self._closed and not self._stop.is_set():
            try:
                self.query_status()
            except BridgeError:
                return
            if time.monotonic() - start >= 4.5:
                break
            self._stop.wait(0.1)
        while not self._closed and not self._stop.is_set():
            if self._stop.wait(2.2):
                return
            try:
                self.query_status()
            except BridgeError:
                return

    def send_video(self, data, timestamp):
        if not data or not self.owns_session:
            return
        if not self._video_started:
            self._video_started = True
            self.start_touch_poll()
        self.send_command(2, data, timestamp)

    def start_touch_poll(self):
        if self._touch_thread is not None:
            return

        def loop():
            while not self._closed and not self._stop.is_set():
                try:
                    self.send_command(4, b"", 0)
                except BridgeError:
                    return
                if self._stop.wait(0.035):
                    return

        self._touch_thread = threading.Thread(target=loop, name="carwith-bridge-touch", daemon=True)
        self._touch_thread.start()

    def _send_audio_now(self, service, body, timestamp=0):
        self.send_command(5, word(service) + (body or b""), timestamp)

    def send_audio(self, service, body, timestamp=0, is_sample=False):
        if self._closed or self.error:
            return
        body = body or b""
        with self._condition:
            if not self._audio_ready:
                if is_sample:
                    if service == MUSIC_PCM:
                        return
                    if self._pending_audio_bytes + len(body) > 128 * 1024 or len(self._pending_audio) >= 128:
                        return
                    self._pending_audio_bytes += len(body)
                else:
                    if self._pending_audio_controls >= 24:
                        return
                    self._pending_audio_controls += 1
                self._pending_audio.append({
                    "service": service,
                    "body": bytes(body),
                    "timestamp": int(timestamp) & 0xFFFFFFFF,
                })
                return
        try:
            self._send_audio_now(service, body, timestamp)
        except BridgeError:
            pass

    def _send_projection_now(self, service, record):
        self.send_command(6, word(service) + record, 0)

    def send_projection(self, service, record):
        if self._closed or self.error or not record:
            return
        with self._condition:
            if not self._projection_ready:
                self._pending_projection[service] = bytes(record)
                if len(self._pending_projection) > 32:
                    first = next(iter(self._pending_projection))
                    del self._pending_projection[first]
                return
        try:
            self._send_projection_now(service, record)
        except BridgeError:
            pass

    def close(self, send_stop=True):
        if self._closed:
            return
        if send_stop and self.owns_session and self.socket is not None:
            try:
                with self._send_lock:
                    self._send_locked(3, b"", 0)
            except Exception:
                pass
            self.owns_session = False
        self._closed = True
        self._stop.set()
        with self._condition:
            self._condition.notify_all()
        if self.socket is not None:
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.socket.close()
            except OSError:
                pass
            self.socket = None
        current = threading.current_thread()
        for thread in (self._reader_thread, self._poll_thread, self._touch_thread):
            if thread is not None and thread is not current:
                thread.join(timeout=0.5)

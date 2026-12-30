"""CarWith navigation state daemon (minimal phase-1 service)."""

import argparse
import copy
import json
import os
from pathlib import Path
import stat
import sys
import threading
import time

PAYLOAD_ROOT = Path(__file__).resolve().parents[1]
if str(PAYLOAD_ROOT) not in sys.path:
    sys.path.insert(0, str(PAYLOAD_ROOT))

from navd.nav_state import NavTracker  # noqa: E402


def _now_ms():
    return int(time.time() * 1000)


def log(message):
    print("carwith-navd: " + str(message), file=sys.stderr, flush=True)


def _json_default(value):
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": len(value)}
    return str(value)


def _write_bytes_atomic(path, data, mode=0o644):
    temporary = path.with_name(path.name + ".new")
    try:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), mode)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(str(temporary), str(path))
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    except OSError:
        pass


class NavStateService:
    def __init__(self, runtime_dir, stale_ms=6000, clock=None):
        self.runtime_dir = Path(runtime_dir)
        self.state_path = self.runtime_dir / "nav.json"
        self.socket_path = self.runtime_dir / "nav.sock"
        self.clock = clock or _now_ms
        self.tracker = NavTracker(stale_ms=stale_ms)
        self._lock = threading.RLock()
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._write_locked()

    def _write_icon_locked(self):
        icon = self.tracker.junction_image
        mime = icon.get("mime") if isinstance(icon, dict) else None
        targets = {"image/png": "nav-icon.png", "image/jpeg": "nav-icon.jpg"}
        current = targets.get(mime)
        for name in targets.values():
            if name == current:
                continue
            try:
                (self.runtime_dir / name).unlink()
            except OSError:
                pass
        if current and isinstance(icon, dict) and isinstance(icon.get("bytes"), (bytes, bytearray)):
            _write_bytes_atomic(self.runtime_dir / current, bytes(icon["bytes"]))

    def _write_locked(self):
        state = self.tracker.snapshot()
        # State must be JSON-safe (bytes never belong in nav.json); the default
        # handler is a last-resort guard so a malformed provider value cannot
        # crash the daemon's observe path again.
        data = (json.dumps(state, ensure_ascii=False, separators=(",", ":"),
                           default=_json_default) + "\n").encode("utf-8")
        _write_bytes_atomic(self.state_path, data)
        self._write_icon_locked()

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self.tracker.snapshot())

    def observe(self, service, payload, now_ms):
        with self._lock:
            events = self.tracker.observe(service, payload, now_ms)
            events.extend(self.tracker.tick(now_ms))
            if events:
                self._write_locked()
            return events

    def tick(self, now_ms):
        with self._lock:
            events = self.tracker.tick(now_ms)
            if events:
                self._write_locked()
            return events

    def clear(self, reason, now_ms):
        with self._lock:
            events = self.tracker.session_ended(now_ms, reason)
            self._write_locked()
            return events

    def handle(self, request):
        if not isinstance(request, dict):
            return {"ok": False, "error": "INVALID_REQUEST"}
        command = request.get("cmd")
        now_ms = int(request.get("now") or self.clock())
        if command == "status":
            self.tick(now_ms)
            return {"ok": True, "state": self.snapshot()}
        if command == "observe":
            try:
                service = int(request.get("service"))
                raw = request.get("payloadHex", "")
                if not isinstance(raw, str) or len(raw) > 131072:
                    raise ValueError("payload too large")
                payload = bytes.fromhex(raw)
            except (TypeError, ValueError):
                return {"ok": False, "error": "INVALID_OBSERVE_REQUEST"}
            events = self.observe(service, payload, now_ms)
            return {"ok": True, "events": events, "state": self.snapshot()}
        if command == "clear":
            reason = request.get("reason") or "cleared"
            events = self.clear(str(reason), now_ms)
            return {"ok": True, "events": events, "state": self.snapshot()}
        if command == "tick":
            events = self.tick(now_ms)
            return {"ok": True, "events": events, "state": self.snapshot()}
        return {"ok": False, "error": "UNKNOWN_COMMAND"}


def serve_unix(service, socket_path):
    import socket
    import socketserver

    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    if socket_path.exists() or socket_path.is_symlink():
        info = socket_path.lstat()
        if not stat.S_ISSOCK(info.st_mode):
            raise SystemExit("navd socket path is not a socket: " + str(socket_path))
        socket_path.unlink()

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            for raw in self.rfile:
                if len(raw) > 4 * 1024 * 1024:
                    response = {"ok": False, "error": "REQUEST_TOO_LARGE"}
                else:
                    try:
                        request = json.loads(raw.decode("utf-8"))
                    except Exception:
                        response = {"ok": False, "error": "INVALID_JSON"}
                    else:
                        if isinstance(request, dict) and request.get("cmd") != "status":
                            log("command " + str(request.get("cmd")))
                        response = self.server.service.handle(request)
                self.wfile.write((json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
                self.wfile.flush()

    class Server(socketserver.ThreadingUnixStreamServer):
        allow_reuse_address = True
        daemon_threads = True

    server = Server(str(socket_path), Handler)
    server.service = service
    try:
        os.chmod(str(socket_path), 0o660)
    except OSError:
        pass
    try:
        server.serve_forever()
    finally:
        server.server_close()
        try:
            socket_path.unlink()
        except OSError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-dir", type=Path, default=Path("/run/carwith"))
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--stale-ms", type=int, default=6000)
    args = parser.parse_args(argv)
    service = NavStateService(args.runtime_dir, stale_ms=args.stale_ms)
    if not hasattr(os, "uname"):
        print("carwith-navd: POSIX required", file=sys.stderr)
        return 2
    socket_path = args.socket or service.socket_path
    log("starting navigation socket " + str(socket_path))
    serve_unix(service, socket_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

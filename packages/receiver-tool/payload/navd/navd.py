"""CarWith navigation state daemon (minimal phase-1 service)."""

import argparse
import copy
import hashlib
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

from navd.nav_state import (  # noqa: E402
    HOLD_MARGIN_MS_DEFAULT,
    HOLD_MODE_DEFAULT,
    HOLD_MOVING_MS,
    HOLD_SAFETY_DEFAULT,
    HOLD_STOPPED_MS,
    NavTracker,
    STALE_MS,
    STOP_SPEED_KMH,
)

VEHICLE_FRESH_MS = 3000
ICON_ARCHIVE_MAX_FILES = 64
ICON_ARCHIVE_MAX_BYTES = 4 * 1024 * 1024
ICON_ARCHIVE_VERSION = 1


def _now_ms():
    return int(time.time() * 1000)


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and value not in (float("inf"), float("-inf"))


def log(message):
    print("carwith-navd: " + str(message), file=sys.stderr, flush=True)


# Per-frame control commands are intentionally not logged to journal: the
# transport sends "observe" for every navigation frame (several per second) and
# the "tick"/"status" polls are equally chatty. Only state-changing commands
# (connect/disconnect/clear/...) are logged; error responses stay in-band.
_UNLOGGED_COMMANDS = ("status", "observe", "tick")


def should_log_command(command):
    return str(command) not in _UNLOGGED_COMMANDS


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
    def __init__(self, runtime_dir, stale_ms=STALE_MS, clock=None,
                 hold_moving_ms=HOLD_MOVING_MS, hold_stopped_ms=HOLD_STOPPED_MS,
                 stop_speed_kmh=STOP_SPEED_KMH, vehicle_path=None, no_vehicle=False,
                 tick_ms=500, speed_fresh_ms=VEHICLE_FRESH_MS,
                 icon_archive_dir=None, hold_mode=HOLD_MODE_DEFAULT,
                 hold_safety=HOLD_SAFETY_DEFAULT, hold_margin_ms=HOLD_MARGIN_MS_DEFAULT,
                 hold_dynamic_max_ms=None):
        self.runtime_dir = Path(runtime_dir)
        self.state_path = self.runtime_dir / "nav.json"
        self.socket_path = self.runtime_dir / "nav.sock"
        self.clock = clock or _now_ms
        self.tracker = NavTracker(
            stale_ms=stale_ms, hold_moving_ms=hold_moving_ms,
            hold_stopped_ms=hold_stopped_ms, stop_speed_kmh=stop_speed_kmh,
            hold_mode=hold_mode, hold_safety=hold_safety,
            hold_margin_ms=hold_margin_ms, hold_dynamic_max_ms=hold_dynamic_max_ms)
        self.vehicle_path = Path(vehicle_path) if vehicle_path else self.runtime_dir / "vehicle.json"
        self.no_vehicle = bool(no_vehicle)
        self.speed_fresh_ms = int(speed_fresh_ms)
        self.tick_ms = int(tick_ms)
        self.icon_archive_dir = Path(icon_archive_dir) if icon_archive_dir else None
        self._lock = threading.RLock()
        self._hold_sig = None
        self._last_icon_raw = None
        self._last_write_at = 0
        self._held_write_at = 0
        self.tick_wrote = False
        self._thread = None
        self._stop_event = threading.Event()
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._write_locked(0)

    # ---- vehicle speed input ----
    def _read_vehicle(self, now_ms):
        """Return (speed_kmh, speed_fresh).  Missing/bad input -> moving mode."""
        if self.no_vehicle:
            return None, False
        try:
            raw = json.loads(self.vehicle_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, False
        if not isinstance(raw, dict):
            return None, False
        speed = raw.get("speedKmh")
        if not _finite_number(speed) or speed < 0:
            return None, False
        updated = raw.get("updatedAt")
        if not _finite_number(updated):
            return None, False
        age = now_ms - updated
        fresh = 0 <= age <= self.speed_fresh_ms
        return float(speed), bool(fresh)

    def _write_icon_locked(self, now_ms=0):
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
            raw = bytes(icon["bytes"])
            target = self.runtime_dir / current
            # v0.11.5: identical icon bytes never rewrite nav-icon.* in ANY
            # state (held or fresh): the file mtime stays stable so the HUD's
            # icon signature does not change and uploads stay partial.
            unchanged = False
            if raw == getattr(self, "_last_icon_raw", None):
                try:
                    st = target.stat()
                    unchanged = st.st_size == len(raw) and st.st_size > 0
                except OSError:
                    unchanged = False
            if not unchanged:
                _write_bytes_atomic(target, raw)
            self._last_icon_raw = raw
            self._archive_icon_locked(mime, raw, now_ms)

    # ---- nav-icon archive (calibration data; <=64 files / 4 MB, LRU) ----
    def _archive_icon_locked(self, mime, raw, now_ms):
        if not self.icon_archive_dir or not raw:
            return
        try:
            self._archive_icon_impl(mime, raw, int(now_ms or 0))
        except Exception as exc:  # archive failure must never break navd
            if not getattr(self, "_archive_warned", False):
                self._archive_warned = True
                log("icon archive failed: " + str(exc))

    def _archive_icon_impl(self, mime, raw, now_ms):
        directory = self.icon_archive_dir
        directory.mkdir(parents=True, exist_ok=True)
        ext = "png" if mime == "image/png" else "jpg"
        sha1 = hashlib.sha1(raw).hexdigest()
        state = self.tracker.state or {}
        maneuver = state.get("maneuver") if isinstance(state.get("maneuver"), dict) else {}
        modifier = maneuver.get("modifierCode")
        action = maneuver.get("actionCode")
        mod_key = str(modifier) if modifier is not None else "x"
        name = "%s-%s.%s" % (mod_key, sha1[:8], ext)
        index_path = directory / "index.json"
        entries = []
        try:
            doc = json.loads(index_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("entries"), list):
                for item in doc["entries"]:
                    if isinstance(item, dict) and isinstance(item.get("file"), str) and isinstance(item.get("sha1"), str):
                        entries.append(item)
        except (OSError, ValueError):
            entries = []
        target = directory / name
        if not target.is_file() or target.stat().st_size != len(raw):
            _write_bytes_atomic(target, raw)
        found = None
        for item in entries:
            if item.get("sha1") == sha1 and item.get("file") == name:
                found = item
                break
        if found is None:
            found = {
                "modifier": modifier,
                "action": action,
                "bytes": len(raw),
                "sha1": sha1,
                "ext": ext,
                "file": name,
                "firstSeenAt": now_ms,
                "lastSeenAt": now_ms,
            }
            entries.append(found)
        else:
            found["modifier"] = modifier
            found["action"] = action
            found["bytes"] = len(raw)
            found["lastSeenAt"] = now_ms
        # Ensure only one entry per file name.
        dedup = {}
        for item in entries:
            dedup[item["file"]] = item
        entries = sorted(dedup.values(), key=lambda e: (-(int(e.get("lastSeenAt") or 0)), e.get("file", "")))
        kept = []
        total_bytes = 0
        for item in entries:
            size = int(item.get("bytes") or 0)
            if len(kept) >= ICON_ARCHIVE_MAX_FILES or total_bytes + size > ICON_ARCHIVE_MAX_BYTES:
                continue
            kept.append(item)
            total_bytes += size
        keep_names = set(item["file"] for item in kept)
        for item in entries:
            fname = item["file"]
            if fname not in keep_names:
                try:
                    (directory / fname).unlink()
                except OSError:
                    pass
        index_doc = {"version": ICON_ARCHIVE_VERSION, "entries": kept}
        data = (json.dumps(index_doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        _write_bytes_atomic(index_path, data)

    def _write_locked(self, now_ms=0):
        state = self.tracker.snapshot()
        # State must be JSON-safe (bytes never belong in nav.json); the default
        # handler is a last-resort guard so a malformed provider value cannot
        # crash the daemon's observe path again.
        data = (json.dumps(state, ensure_ascii=False, separators=(",", ":"),
                           default=_json_default) + "\n").encode("utf-8")
        _write_bytes_atomic(self.state_path, data)
        self._write_icon_locked(now_ms)
        self._last_write_at = int(now_ms or 0)
        self._hold_sig = self._hold_sig_of(state)
        if state.get("held"):
            self._held_write_at = int(now_ms or 0)
        else:
            self._held_write_at = 0

    @staticmethod
    def _hold_sig_of(state):
        return (
            bool(state.get("stale")),
            bool(state.get("held")),
            str(state.get("holdMode") or ""),
            int(state.get("holdUntil") or 0),
            bool(state.get("active")),
        )

    def snapshot(self):
        with self._lock:
            return copy.deepcopy(self.tracker.snapshot())

    def observe(self, service, payload, now_ms):
        with self._lock:
            events = self.tracker.observe(service, payload, now_ms)
            speed, fresh = self._read_vehicle(int(now_ms))
            events.extend(self.tracker.tick(now_ms, speed, fresh))
            if events or self._hold_sig != self._hold_sig_of(self.tracker.state):
                self._write_locked(now_ms)
            return events

    def tick(self, now_ms):
        now_ms = int(now_ms)
        with self._lock:
            state = self.tracker.state
            prev_sig = self._hold_sig_of(state)
            speed, fresh = self._read_vehicle(now_ms)
            events = self.tracker.tick(now_ms, speed, fresh)
            cur_sig = self._hold_sig_of(state)
            need = bool(events) or cur_sig != prev_sig
            if state.get("active") and state.get("held") and now_ms - self._held_write_at >= 1000:
                need = True
            if need:
                self._write_locked(now_ms)
            self.tick_wrote = need
            return events

    def clear(self, reason, now_ms):
        with self._lock:
            events = self.tracker.session_ended(now_ms, reason)
            self._write_locked(now_ms)
            return events

    # ---- background tick thread (daemon) ----
    def start_background(self, tick_ms=None):
        interval = int(tick_ms if tick_ms is not None else self.tick_ms) / 1000.0
        if self._thread is not None and self._thread.is_alive():
            return self._thread
        self._stop_event.clear()

        def loop():
            while not self._stop_event.wait(max(0.05, interval)):
                try:
                    self.tick(self.clock())
                except Exception as exc:  # keep daemon alive
                    log("tick failed: " + str(exc))

        thread = threading.Thread(target=loop, name="carwith-navd-tick", daemon=True)
        self._thread = thread
        thread.start()
        return thread

    def stop_background(self):
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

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
                        if isinstance(request, dict) and should_log_command(request.get("cmd")):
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
    parser.add_argument("--stale-ms", type=int, default=STALE_MS)
    parser.add_argument("--tick-ms", type=int, default=500)
    parser.add_argument("--vehicle", type=Path, default=Path("/run/carwith/vehicle.json"))
    parser.add_argument("--hold-moving-ms", type=int, default=HOLD_MOVING_MS)
    parser.add_argument("--hold-stopped-ms", type=int, default=HOLD_STOPPED_MS)
    parser.add_argument("--stop-speed-kmh", type=float, default=STOP_SPEED_KMH)
    parser.add_argument("--hold-mode", choices=("static", "dynamic"), default=HOLD_MODE_DEFAULT)
    parser.add_argument("--hold-safety", type=float, default=HOLD_SAFETY_DEFAULT)
    parser.add_argument("--hold-margin-ms", type=int, default=HOLD_MARGIN_MS_DEFAULT)
    parser.add_argument("--hold-dynamic-max-ms", type=int, default=None)
    parser.add_argument("--no-vehicle", action="store_true")
    parser.add_argument("--icon-archive", type=Path, default=Path("/var/opt/carwith/nav-icons"))
    parser.add_argument("--no-icon-archive", action="store_true")
    args = parser.parse_args(argv)
    service = NavStateService(
        args.runtime_dir, stale_ms=args.stale_ms, hold_moving_ms=args.hold_moving_ms,
        hold_stopped_ms=args.hold_stopped_ms, stop_speed_kmh=args.stop_speed_kmh,
        hold_mode=args.hold_mode, hold_safety=args.hold_safety,
        hold_margin_ms=args.hold_margin_ms, hold_dynamic_max_ms=args.hold_dynamic_max_ms,
        vehicle_path=args.vehicle, no_vehicle=args.no_vehicle, tick_ms=args.tick_ms,
        icon_archive_dir=None if args.no_icon_archive else args.icon_archive)
    if not hasattr(os, "uname"):
        print("carwith-navd: POSIX required", file=sys.stderr)
        return 2
    socket_path = args.socket or service.socket_path
    service.start_background(args.tick_ms)
    log("starting navigation socket " + str(socket_path))
    try:
        serve_unix(service, socket_path)
    finally:
        service.stop_background()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

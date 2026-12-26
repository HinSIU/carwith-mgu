"""In-process netd control core.

Transport/network drivers are injected so the control protocol can be tested
without wpa_supplicant, Bluetooth or nftables present.
"""

import copy
import json
import os
from pathlib import Path
import tempfile
import time

from .config import MODES, validate_config
from .discovery import DiscoveryTable
from .state_machine import Session, StateError


def write_json_atomic(path, data, mode=0o644):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + "-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.chmod(temporary, mode)
        except OSError:
            pass
        os.replace(temporary, str(path))
    finally:
        try:
            if os.path.exists(temporary):
                os.unlink(temporary)
        except OSError:
            pass


class DriverError(RuntimeError):
    def __init__(self, code, message=None):
        super().__init__(message or code)
        self.code = code


class NullDriver:
    """Placeholder until the real direct/hotspot drivers are implemented."""

    def start(self, session, request, emit):
        raise DriverError("NETWORK_DRIVER_NOT_IMPLEMENTED", "no network driver is installed")

    def cancel(self, session):
        return None


class DaemonCore:
    def __init__(self, config, driver=None, discovery=None, clock=None, status_path=None, logger=None):
        self.config = validate_config(config)
        self.driver = driver or NullDriver()
        self.discovery = discovery or DiscoveryTable()
        self.clock = clock or (lambda: int(time.time() * 1000))
        self.session = None
        self.last_error = None
        self.status_path = Path(status_path) if status_path else None
        self.logger = logger or (lambda message: None)

    def _now(self):
        return int(self.clock())

    def _status_dict(self):
        now = self._now()
        return {
            "version": 1,
            "mode": self.config["mode"],
            "state": self.session.state if self.session else "IDLE",
            "session": self.session.session_id if self.session else None,
            "sessionDetail": self.session.to_dict() if self.session else None,
            "updatedAt": now,
        }

    def write_status(self):
        data = self._status_dict()
        if self.status_path:
            try:
                write_json_atomic(self.status_path, data)
            except OSError as exc:
                self.logger("cannot write status.json: " + str(exc))
        return data

    def status(self):
        return self._status_dict()

    def discover(self, interfaces=None):
        now = self._now()
        if interfaces is None:
            interfaces = ["wlan0", "wlan1", "wlan_bridge"]
        return self.discovery.all_snapshots(now, interfaces)

    def connect(self, request):
        if self.session is not None and self.session.state not in ("IDLE", "CLEANUP"):
            return {"ok": False, "error": "SESSION_ACTIVE", "status": self.status()}
        mode = request.get("mode") or self.config["mode"]
        if mode == "auto":
            mode = "direct" if self.config["direct"]["enabled"] else "car_hotspot"
        if mode not in ("direct", "phone_hotspot", "car_hotspot"):
            return {"ok": False, "error": "INVALID_MODE", "status": self.status()}
        session = Session(mode, now_ms=self._now())
        self.session = session
        session.transition("PRECHECK", message="checking network prerequisites", now_ms=self._now())
        try:
            self.driver.start(session, request, self.emit)
        except DriverError as exc:
            session.fail(exc.code, str(exc), now_ms=self._now())
            self.last_error = exc.code
            result = session.to_dict()
            self.session = None
            return {"ok": False, "error": exc.code, "session": result, "status": self.status()}
        except Exception as exc:
            session.fail("INTERNAL_ERROR", str(exc), now_ms=self._now())
            self.last_error = "INTERNAL_ERROR"
            result = session.to_dict()
            self.session = None
            return {"ok": False, "error": "INTERNAL_ERROR", "session": result, "status": self.status()}
        return {"ok": True, "session": session.to_dict(), "status": self.status()}

    def emit(self, session, state, message=None, **details):
        if self.session is not session:
            return False
        try:
            session.transition(state, message=message, now_ms=self._now(), **details)
        except StateError:
            return False
        return True

    def cancel(self, request=None):
        if self.session is None:
            return {"ok": True, "status": self.status()}
        session = self.session
        requested = (request or {}).get("session")
        if requested and requested != session.session_id:
            return {"ok": False, "error": "SESSION_NOT_FOUND", "status": self.status()}
        try:
            self.driver.cancel(session)
        except Exception:
            pass
        if session.state not in ("CLEANUP", "IDLE"):
            session.cancel("cancelled", now_ms=self._now())
        result = {"ok": True, "session": session.to_dict(), "status": self.status()}
        self.session = None
        return result

    def disconnect(self, request=None):
        return self.cancel(request)

    def handle(self, request):
        if not isinstance(request, dict):
            return {"ok": False, "error": "INVALID_REQUEST"}
        request_id = request.get("id")
        command = request.get("cmd")
        if command == "status":
            response = {"ok": True, "status": self.status()}
        elif command == "discover":
            try:
                snapshots = self.discover(request.get("interfaces"))
            except Exception as exc:
                response = {"ok": False, "error": "DISCOVERY_ERROR", "message": str(exc)}
            else:
                response = {"ok": True, "snapshots": snapshots}
        elif command == "connect":
            response = self.connect(request)
        elif command in ("cancel", "disconnect"):
            response = self.cancel(request)
        else:
            response = {"ok": False, "error": "UNKNOWN_COMMAND"}
        if request_id is not None:
            response["id"] = request_id
        try:
            self.write_status()
        except Exception:
            pass
        return response

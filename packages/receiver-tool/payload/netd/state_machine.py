"""Connection session state machine for carwith-netd."""

import time
import uuid

from .config import MODES

STATES = (
    "IDLE",
    "PRECHECK",
    "BT_WAIT_PHONE",
    "BT_HANDSHAKE",
    "P2P_GROUP_CREATE",
    "DHCP_READY",
    "PHONE_JOINED",
    "EGRESS_READY",
    "TCP_PROBE",
    "RUNNING",
    "CLEANUP",
)

TRANSITIONS = {
    "IDLE": {"PRECHECK"},
    "PRECHECK": {"BT_WAIT_PHONE", "P2P_GROUP_CREATE", "DHCP_READY", "PHONE_JOINED", "TCP_PROBE", "CLEANUP"},
    "BT_WAIT_PHONE": {"BT_HANDSHAKE", "CLEANUP"},
    "BT_HANDSHAKE": {"P2P_GROUP_CREATE", "CLEANUP"},
    "P2P_GROUP_CREATE": {"DHCP_READY", "CLEANUP"},
    "DHCP_READY": {"PHONE_JOINED", "CLEANUP"},
    "PHONE_JOINED": {"EGRESS_READY", "TCP_PROBE", "CLEANUP"},
    "EGRESS_READY": {"TCP_PROBE", "CLEANUP"},
    "TCP_PROBE": {"RUNNING", "CLEANUP"},
    "RUNNING": {"CLEANUP"},
    "CLEANUP": {"IDLE"},
}


class StateError(ValueError):
    """Invalid state transition."""


class Session:
    def __init__(self, mode, session_id=None, now_ms=None):
        if mode not in MODES:
            raise StateError("invalid session mode: " + str(mode))
        self.mode = mode
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.state = "IDLE"
        self.error = None
        self.message = None
        self.data = {}
        self.created_at = now_ms if now_ms is not None else int(time.time() * 1000)
        self.updated_at = self.created_at
        self.history = [{"state": "IDLE", "at": self.created_at}]

    def transition(self, next_state, message=None, now_ms=None, **details):
        if next_state not in STATES:
            raise StateError("unknown state: " + str(next_state))
        if next_state not in TRANSITIONS.get(self.state, set()):
            raise StateError("transition %s -> %s is not allowed" % (self.state, next_state))
        self.state = next_state
        if message is not None:
            self.message = message
        if details:
            self.data.update(details)
        self.updated_at = now_ms if now_ms is not None else int(time.time() * 1000)
        self.history.append({"state": next_state, "at": self.updated_at})
        self.history = self.history[-200:]
        return self

    def fail(self, code, message=None, now_ms=None):
        self.error = code
        if message is not None:
            self.message = message
        if self.state != "IDLE" and self.state != "CLEANUP":
            self.transition("CLEANUP", message=message, now_ms=now_ms)
        elif self.state == "IDLE":
            self.state = "CLEANUP"
            self.updated_at = now_ms if now_ms is not None else int(time.time() * 1000)
            self.history.append({"state": "CLEANUP", "at": self.updated_at})
            self.history = self.history[-200:]
        return self

    def cancel(self, reason="cancelled", now_ms=None):
        self.fail(reason, now_ms=now_ms)
        return self

    def reset(self, now_ms=None):
        if self.state != "CLEANUP":
            raise StateError("session must be in CLEANUP before reset")
        self.transition("IDLE", now_ms=now_ms)
        self.error = None
        self.message = None
        self.data = {}
        return self

    def to_dict(self):
        return {
            "session": self.session_id,
            "mode": self.mode,
            "state": self.state,
            "error": self.error,
            "message": self.message,
            "data": dict(self.data),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }

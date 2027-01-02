"""Candidate CarWith navigation field extraction and NavState lifecycle.

The protocol mappings in this module are deliberately versioned as
"candidate-v0": they are based on observed wire structure and must be confirmed
with real CarWith/Amap captures before being treated as final semantics.
"""

import copy
import hashlib

from common.carlife_protocol import (
    ProtobufError,
    decode_protobuf,
    printable_text,
)

NAV_CANDIDATE_SERVICES = (0x10026, 0x10030)
MAPPING_VERSION = "candidate-v0"
STALE_MS = 6000
HOLD_MOVING_MS = 20000
HOLD_STOPPED_MS = 300000
STOP_SPEED_KMH = 5
HOLD_MODE_DEFAULT = "dynamic"
HOLD_SAFETY_DEFAULT = 1.5
HOLD_MARGIN_MS_DEFAULT = 3000
HOLD_SAFETY_RANGE = (1.0, 3.0)
HOLD_MARGIN_RANGE_MS = (0, 30000)
MAX_STRING = 256
MAX_DISTANCE = 10000000


def decode_module_states(payload):
    """Decode 0x10026-style module status records.

    Wire shape:
      field 1: expected item count
      field 2 (repeated): nested { field 1: module_id, field 2: 0|1 }

    Returns {module_id: state} or None if malformed.
    """
    if not isinstance(payload, (bytes, bytearray)) or len(payload) > 1024 or not payload:
        return None
    try:
        fields = decode_protobuf(payload)
    except ProtobufError:
        return None
    expected = None
    count = 0
    modules = {}
    for item in fields:
        if item.field == 1:
            if item.wire != 0:
                return None
            expected = item.value
        elif item.field == 2:
            if item.wire != 2:
                return None
            count += 1
            try:
                inner = decode_protobuf(item.value)
            except ProtobufError:
                return None
            values = {}
            for child in inner:
                if child.wire != 0:
                    return None
                values[child.field] = child.value
            module_id = values.get(1)
            state = values.get(2)
            if module_id is None or state not in (0, 1):
                return None
            if module_id in modules:
                return None
            modules[module_id] = state
        else:
            return None
    if expected is None or expected != count:
        return None
    return modules


def _last_varint(fields, number):
    value = None
    for item in fields:
        if item.field == number and item.wire == 0:
            value = item.value
    return value


def _last_bytes(fields, number):
    value = None
    for item in fields:
        if item.field == number and item.wire == 2:
            value = bytes(item.value)
    return value


def image_mime(raw):
    """Return image MIME type for supported turn-icon bytes, else None."""
    if not raw:
        return None
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return None


def _image_bytes(fields, number):
    raw = _last_bytes(fields, number)
    if not raw:
        return None
    return raw if image_mime(raw) else None


def extract_turn_candidate(payload):
    """Extract candidate 0x10030 navigation fields.

    Confirmed CarWith/Amap CarlifeNaviNextTurnInfo layout:
      1: action code (1 start, 2 update, 3 stop/hide)
      2: nextTurn/modifier code
      3: road name (UTF-8 string)
      4: totalDistance of the current segment in metres
      5: remainDistance to the next turn in metres
      6: turnIconData image bytes (newer CarWith) or legacy int32 time
      7: optional PNG/JPEG junction image (older candidate capture)
    """
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > 65535:
        return None
    try:
        fields = decode_protobuf(payload)
    except ProtobufError:
        return None
    action = _last_varint(fields, 1)
    modifier = _last_varint(fields, 2)
    if action is None or action > 0x7FFFFFFF or modifier is None or modifier > 0x7FFFFFFF:
        return None
    distance = _last_varint(fields, 5)
    if distance is not None and distance > MAX_DISTANCE:
        distance = None
    total = _last_varint(fields, 4)
    if total is not None and total > MAX_DISTANCE:
        total = None
    # Field 6 is the turn icon in current CarWith builds, but the older
    # CarlifeNaviNextTurnInfo proto declares it as an int32 time.  Only treat
    # it as time when it is a varint (not image/message bytes) and plausible.
    legacy_time = _last_varint(fields, 6)
    if legacy_time is not None and (legacy_time < 0 or legacy_time > 7 * 24 * 3600):
        legacy_time = None
    icon = _image_bytes(fields, 6) or _image_bytes(fields, 7)
    road = _last_string(fields, 3)
    return {
        "actionCode": action,
        "modifierCode": modifier,
        "field4": total,
        "totalDistanceMeters": total,
        "distanceToManeuverMeters": distance,
        "remainingTimeSeconds": legacy_time,
        "roadName": road,
        "junctionImage": icon,
    }


def _last_string(fields, number):
    raw = _last_bytes(fields, number)
    if not raw:
        return ""
    if len(raw) > MAX_STRING or b"\x00" in raw:
        return ""
    text = printable_text(raw, limit=MAX_STRING)
    if text is None:
        return ""
    return text.strip()


def _empty_state(source):
    return {
        "version": 1,
        "active": False,
        "stale": False,
        "held": False,
        "holdMode": "",
        "holdUntil": 0,
        "holdBudgetMs": 0,
        "holdBaseMode": "",
        "sourceAgeMs": None,
        "source": source,
        "mappingVersion": MAPPING_VERSION,
        "timestamp": 0,
        "maneuver": {
            "type": None,
            "actionCode": None,
            "modifier": None,
            "modifierCode": None,
            "roundaboutExit": 0,
            "exitNumber": "",
        },
        "distanceToManeuverMeters": None,
        "segmentTotalMeters": None,
        "remainingDistanceMeters": None,
        "remainingTimeSeconds": None,
        "etaEpochSeconds": None,
        "roadName": "",
        "nextRoadName": "",
        "exitName": "",
        "lanes": [],
        "then": None,
        "speedLimit": None,
        "junctionImage": None,
        "raw": {},
    }


class NavTracker:
    """Turn CarWith control messages into a bounded NavState."""

    def __init__(self, stale_ms=STALE_MS, source="carwith-amap",
                 hold_moving_ms=HOLD_MOVING_MS, hold_stopped_ms=HOLD_STOPPED_MS,
                 stop_speed_kmh=STOP_SPEED_KMH, hold_mode=HOLD_MODE_DEFAULT,
                 hold_safety=HOLD_SAFETY_DEFAULT, hold_margin_ms=HOLD_MARGIN_MS_DEFAULT,
                 hold_dynamic_max_ms=None):
        self.stale_ms = int(stale_ms)
        self.hold_moving_ms = int(hold_moving_ms)
        self.hold_stopped_ms = int(hold_stopped_ms)
        self.stop_speed_kmh = float(stop_speed_kmh)
        self.hold_mode = "static" if str(hold_mode).lower() == "static" else "dynamic"
        self.hold_safety = max(HOLD_SAFETY_RANGE[0], min(HOLD_SAFETY_RANGE[1], float(hold_safety)))
        self.hold_margin_ms = int(max(HOLD_MARGIN_RANGE_MS[0], min(HOLD_MARGIN_RANGE_MS[1], int(hold_margin_ms))))
        if hold_dynamic_max_ms is None:
            self.hold_dynamic_max_ms = self.hold_stopped_ms
        else:
            self.hold_dynamic_max_ms = int(max(self.hold_moving_ms, min(self.hold_stopped_ms, int(hold_dynamic_max_ms))))
        self.source = source
        self.state = _empty_state(source)
        self.last_update_ms = None
        # Raw icon bytes are kept out of the JSON state; navd persists them to
        # a separate nav-icon.png/jpg runtime file.
        self.junction_image = None

    def snapshot(self):
        return copy.deepcopy(self.state)

    def _clear_fields(self, now_ms, stale):
        state = self.state
        state["active"] = False
        state["stale"] = bool(stale)
        state["held"] = False
        state["holdMode"] = ""
        state["holdUntil"] = 0
        state["holdBudgetMs"] = 0
        state["holdBaseMode"] = ""
        state["sourceAgeMs"] = None
        state["timestamp"] = int(now_ms)
        state["maneuver"] = _empty_state(self.source)["maneuver"]
        state["distanceToManeuverMeters"] = None
        state["segmentTotalMeters"] = None
        state["remainingDistanceMeters"] = None
        state["remainingTimeSeconds"] = None
        state["etaEpochSeconds"] = None
        state["roadName"] = ""
        state["nextRoadName"] = ""
        state["exitName"] = ""
        state["lanes"] = []
        state["then"] = None
        state["speedLimit"] = None
        state["junctionImage"] = None
        state["raw"] = {}
        self.last_update_ms = None
        self.junction_image = None

    def observe(self, service, payload, now_ms):
        now_ms = int(now_ms)
        events = []
        if service == 0x10026:
            modules = decode_module_states(payload)
            if modules is None or 2 not in modules:
                return events
            active = modules[2] == 1
            if active:
                self.state["active"] = True
                self.state["stale"] = False
                self.state["held"] = False
                self.state["holdMode"] = ""
                self.state["holdUntil"] = 0
                self.state["holdBudgetMs"] = 0
                self.state["holdBaseMode"] = ""
                self.state["sourceAgeMs"] = 0
                self.state["timestamp"] = now_ms
                self.state["raw"]["modules"] = modules
                self.last_update_ms = now_ms
                events.append({"event": "nav", "state": self.snapshot()})
            else:
                was_active = self.state["active"]
                self._clear_fields(now_ms, stale=False)
                if was_active:
                    events.append({"event": "clear", "reason": "nav_stopped", "state": self.snapshot()})
            return events

        if service == 0x10030:
            candidate = extract_turn_candidate(payload)
            if candidate is None:
                return events
            # action 3 explicitly stops/hides navigation (e.g. route ended or
            # the phone dismissed the HUD).  Do not keep showing stale guidance.
            if candidate["actionCode"] == 3:
                was_active = self.state["active"]
                self._clear_fields(now_ms, stale=False)
                if was_active:
                    events.append({"event": "clear", "reason": "nav_stopped", "state": self.snapshot()})
                return events
            self.state["active"] = True
            self.state["stale"] = False
            self.state["held"] = False
            self.state["holdMode"] = ""
            self.state["holdUntil"] = 0
            self.state["holdBudgetMs"] = 0
            self.state["holdBaseMode"] = ""
            self.state["sourceAgeMs"] = 0
            self.state["timestamp"] = now_ms
            self.state["maneuver"]["actionCode"] = candidate["actionCode"]
            self.state["maneuver"]["modifierCode"] = candidate["modifierCode"]
            self.state["distanceToManeuverMeters"] = candidate["distanceToManeuverMeters"]
            self.state["segmentTotalMeters"] = candidate["totalDistanceMeters"]
            if candidate["remainingTimeSeconds"] is not None:
                self.state["remainingTimeSeconds"] = candidate["remainingTimeSeconds"]
            self.state["roadName"] = candidate["roadName"]
            icon = candidate["junctionImage"]
            mime = image_mime(icon)
            if icon and mime:
                self.junction_image = {"mime": mime, "bytes": bytes(icon)}
                self.state["junctionImage"] = {
                    "mime": mime,
                    "bytes": len(icon),
                    "sha1": hashlib.sha1(bytes(icon)).hexdigest(),
                }
            else:
                self.junction_image = None
                self.state["junctionImage"] = None
            self.state["raw"] = {
                "service": 0x10030,
                "field4": candidate["field4"],
                "totalDistanceMeters": candidate["totalDistanceMeters"],
                "imagePresent": icon is not None,
                "imageMime": mime,
                "imageBytes": len(icon) if icon else 0,
            }
            self.last_update_ms = now_ms
            events.append({"event": "nav", "state": self.snapshot()})
            return events

        if service == 0x10036:
            # Media playback progress in milliseconds (confirmed by capture:
            # values advance roughly by 1000 per second). Not navigation.
            return events

        return events

    def tick(self, now_ms, speed_kmh=None, speed_fresh=False):
        """Advance the source-freshness state machine.

        States:
          fresh : age <= stale_ms (stale=false, held=false)
          held  : stale_ms < age <= holdUntil (stale=true, held=true, fields kept)
          clear : now > holdUntil (all nav fields cleared, stale=true)

        v0.11.5 dynamic hold (default): fresh speed <= stop_speed_kmh holds for
        hold_stopped_ms (300 s); otherwise limit = clamp(100/(v_eff/3.6)*1000 *
        hold_safety + hold_margin_ms, hold_moving_ms, hold_stopped_ms) where
        v_eff = max(v, stop_speed_kmh); missing/stale speed uses hold_moving_ms.
        hold_mode='static' keeps the old stopped/moving two-window behaviour.
        holdUntil is monotonic while held (never shrinks). Events are emitted
        only on state transitions (entering held, expiring to clear) so
        consumers do not see per-tick event spam.
        """
        now_ms = int(now_ms)
        state = self.state
        if not state.get("active") or self.last_update_ms is None:
            return []
        age = now_ms - self.last_update_ms
        if age <= self.stale_ms:
            was_held = bool(state.get("held"))
            was_stale = bool(state.get("stale"))
            state["stale"] = False
            state["held"] = False
            state["holdMode"] = ""
            state["holdUntil"] = 0
            state["holdBudgetMs"] = 0
            state["holdBaseMode"] = ""
            state["sourceAgeMs"] = max(0, int(age))
            if was_held or was_stale:
                return [{"event": "nav", "reason": "fresh", "state": self.snapshot()}]
            return []

        speed_ok = (speed_fresh and isinstance(speed_kmh, (int, float))
                    and not isinstance(speed_kmh, bool))
        stopped = bool(speed_ok and float(speed_kmh) <= self.stop_speed_kmh)
        if self.hold_mode == "static":
            limit = self.hold_stopped_ms if stopped else self.hold_moving_ms
        else:
            if stopped:
                limit = self.hold_stopped_ms
            elif speed_ok:
                v_eff = max(float(speed_kmh), self.stop_speed_kmh)
                if v_eff <= 0.0:
                    v_eff = self.stop_speed_kmh
                dyn = 100.0 / (v_eff / 3.6) * 1000.0 * self.hold_safety + self.hold_margin_ms
                limit = int(max(self.hold_moving_ms, min(self.hold_dynamic_max_ms, dyn)))
            else:
                limit = self.hold_moving_ms
        limit = int(max(0, limit))
        # holdUntil is monotonic while held: a speed change may extend the
        # budget but never shrinks an already granted deadline.
        prev_until = 0
        if state.get("held"):
            prev_until = int(state.get("holdUntil") or 0)
        new_until = int(self.last_update_ms + limit)
        hold_until = max(prev_until, new_until) if prev_until > 0 else new_until
        if now_ms <= hold_until:
            mode = "stopped" if stopped else "moving"
            entering = not bool(state.get("held"))
            state["stale"] = True
            state["held"] = True
            state["holdMode"] = mode
            state["holdUntil"] = int(hold_until)
            state["holdBudgetMs"] = int(limit)
            state["holdBaseMode"] = self.hold_mode
            state["sourceAgeMs"] = int(age)
            if entering:
                return [{"event": "hold", "reason": "source_silent",
                         "holdMode": mode, "holdUntil": state["holdUntil"],
                         "holdBudgetMs": int(limit), "holdBaseMode": self.hold_mode,
                         "state": self.snapshot()}]
            return []

        was_held = bool(state.get("held"))
        prev_mode = state.get("holdMode") or ""
        self._clear_fields(now_ms, stale=True)
        reason = "hold_expired" if (was_held or prev_mode) else "stale_expired"
        return [{"event": "clear", "reason": reason, "state": self.snapshot()}]

    def session_ended(self, now_ms, reason="session_ended"):
        was_active = self.state["active"]
        was_held = bool(self.state.get("held"))
        self._clear_fields(now_ms, stale=False)
        if was_active:
            return [{"event": "clear", "reason": reason, "state": self.snapshot()}]
        if was_held:
            return [{"event": "clear", "reason": reason, "state": self.snapshot()}]
        return []

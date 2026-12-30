"""Candidate CarWith navigation field extraction and NavState lifecycle.

The protocol mappings in this module are deliberately versioned as
"candidate-v0": they are based on observed wire structure and must be confirmed
with real CarWith/Amap captures before being treated as final semantics.
"""

import copy

from common.carlife_protocol import (
    ProtobufError,
    decode_protobuf,
    printable_text,
)

NAV_CANDIDATE_SERVICES = (0x10026, 0x10030)
MAPPING_VERSION = "candidate-v0"
STALE_MS = 6000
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

    def __init__(self, stale_ms=STALE_MS, source="carwith-amap"):
        self.stale_ms = int(stale_ms)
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
                self.state["junctionImage"] = {"mime": mime, "bytes": len(icon)}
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

    def tick(self, now_ms):
        now_ms = int(now_ms)
        if self.state["active"] and self.last_update_ms is not None and now_ms - self.last_update_ms > self.stale_ms:
            self._clear_fields(now_ms, stale=True)
            return [{"event": "clear", "reason": "stale", "state": self.snapshot()}]
        return []

    def session_ended(self, now_ms, reason="session_ended"):
        was_active = self.state["active"]
        self._clear_fields(now_ms, stale=False)
        if was_active:
            return [{"event": "clear", "reason": reason, "state": self.snapshot()}]
        return []

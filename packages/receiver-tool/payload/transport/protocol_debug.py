"""Bounded protocol diagnostics for the CarWith debug bundle.

Tracks every control service observed in the current session and keeps a
JSON-safe protobuf field summary plus a short raw hex preview. Binary blobs
(media records, navigation turn icons) are summarized instead of copied so
the snapshot stays small and always serializable.
"""

from collections import deque
import copy

from common.carlife_protocol import (
    SERVICE_NAMES,
    ProtobufError,
    protobuf_summary,
)
from navd.nav_state import (
    decode_module_states,
    extract_turn_candidate,
    image_mime,
)

NOISY_SERVICES = (0x10035, 0x10036)
PREVIEW_BYTES = 192
MAX_SAMPLES = 32
MAX_SERVICES = 64


def service_name(service):
    return SERVICE_NAMES.get(service, "unknown")


def _service_key(service):
    return "0x%x" % int(service)


def _decode_known(service, payload):
    """JSON-safe semantic summary for the known navigation services."""
    if service == 0x10026:
        modules = decode_module_states(payload)
        if modules is not None:
            return {"modules": {str(k): int(v) for k, v in sorted(modules.items())}}
    elif service == 0x10030:
        candidate = extract_turn_candidate(payload)
        if candidate is not None:
            icon = candidate.get("junctionImage")
            mime = image_mime(icon)
            return {
                "actionCode": candidate["actionCode"],
                "modifierCode": candidate["modifierCode"],
                "field4": candidate["field4"],
                "totalDistanceMeters": candidate["totalDistanceMeters"],
                "distanceToManeuverMeters": candidate["distanceToManeuverMeters"],
                "remainingTimeSeconds": candidate["remainingTimeSeconds"],
                "roadName": candidate["roadName"],
                "junctionImage": (
                    {"mime": mime, "bytes": len(icon)} if icon and mime else None
                ),
            }
    return None


class ProtocolTracker:
    def __init__(self):
        self._data = None
        self._samples = deque(maxlen=MAX_SAMPLES)
        self.reset("", "", 0, "idle")

    def reset(self, session="", phone_name="", started_at=0, state="idle"):
        self._samples = deque(maxlen=MAX_SAMPLES)
        self._data = {
            "version": 1,
            "session": str(session or ""),
            "phoneName": str(phone_name or ""),
            "state": str(state or "idle"),
            "startedAt": int(started_at or 0),
            "updatedAt": int(started_at or 0),
            "totalFrames": 0,
            "services": {},
            "samples": [],
        }

    def set_phone_name(self, name, at_ms=None):
        self._data["phoneName"] = str(name or "")
        if at_ms is not None:
            self._data["updatedAt"] = int(at_ms)

    def set_state(self, state, at_ms=None):
        self._data["state"] = str(state or "")
        if at_ms is not None:
            self._data["updatedAt"] = int(at_ms)

    def observe(self, service, payload, at_ms, frame_timestamp=0):
        service = int(service)
        if not isinstance(payload, (bytes, bytearray)):
            payload = b""
        payload = bytes(payload)
        now = int(at_ms or 0)
        key = _service_key(service)
        services = self._data["services"]
        rec = services.get(key)
        if rec is None:
            if len(services) >= MAX_SERVICES:
                return
            rec = {
                "service": key,
                "serviceId": service,
                "name": service_name(service),
                "count": 0,
                "firstAt": now,
                "lastAt": now,
                "minLength": len(payload),
                "maxLength": len(payload),
                "lastLength": len(payload),
                "last": None,
            }
            services[key] = rec
        rec["count"] += 1
        rec["lastAt"] = now
        rec["minLength"] = min(rec["minLength"], len(payload))
        rec["maxLength"] = max(rec["maxLength"], len(payload))
        rec["lastLength"] = len(payload)
        self._data["totalFrames"] += 1
        self._data["updatedAt"] = now

        noisy = service in NOISY_SERVICES
        last = {
            "at": now,
            "frameTimestamp": int(frame_timestamp or 0),
            "length": len(payload),
        }
        if noisy:
            last["payloadOmitted"] = True
            rec["last"] = last
            return

        preview = payload[:PREVIEW_BYTES]
        last["payloadHexPreview"] = preview.hex()
        if len(payload) > PREVIEW_BYTES:
            last["payloadHexTruncated"] = True
        try:
            last["fields"] = protobuf_summary(payload)
        except ProtobufError as exc:
            last["protobufError"] = str(exc)
        decoded = _decode_known(service, payload)
        if decoded is not None:
            last["decoded"] = decoded
        rec["last"] = last
        self._samples.append({
            "at": now,
            "service": key,
            "serviceId": service,
            "name": service_name(service),
            "length": len(payload),
            "decoded": copy.deepcopy(decoded) if decoded is not None else None,
            "fields": copy.deepcopy(last.get("fields")),
            "payloadHexPreview": last.get("payloadHexPreview", ""),
            "payloadHexTruncated": bool(last.get("payloadHexTruncated", False)),
        })

    def snapshot(self):
        data = copy.deepcopy(self._data)
        data["samples"] = copy.deepcopy(list(self._samples))
        return data

"""CarLife wire framing and protobuf helpers.

This module intentionally contains only protocol mechanics (framing, channel
definitions and generic protobuf decoding). Semantics of individual service
IDs remain in protocol adapters until verified against real CarWith captures.
"""

from collections import namedtuple
import struct

MAX_PAYLOAD = 8 * 1024 * 1024

CARLIFE_PORTS = (7240, 8240, 9240, 9241, 9242, 9340, 9440)

CHANNELS = (
    {"index": 0, "port": 7240, "name": "control", "short": True},
    {"index": 1, "port": 8240, "name": "video", "short": False},
    {"index": 2, "port": 9240, "name": "music", "short": False},
    {"index": 3, "port": 9241, "name": "navigation_audio", "short": False},
    {"index": 4, "port": 9242, "name": "speech_audio", "short": False},
    {"index": 5, "port": 9340, "name": "command", "short": True},
    {"index": 6, "port": 9440, "name": "aux", "short": False},
)

CHANNEL_BY_INDEX = {item["index"]: item for item in CHANNELS}
CHANNEL_BY_PORT = {item["port"]: item for item in CHANNELS}
CHANNEL_BY_NAME = {item["name"]: item for item in CHANNELS}

# Readability only: a service ID does not imply that its payload semantics are
# fully verified for CarWith/Amap. The candidate navigation IDs are documented
# in docs/carlife-protocol-notes.md.
SERVICE_NAMES = {
    0x10002: "protocol_version",
    0x10004: "phone_info",
    0x10008: "video_encoder_init",
    0x1001C: "desktop_state",
    0x10021: "desktop_state_alt",
    0x10026: "projection_modules",
    0x10030: "navigation_candidate",
    0x10035: "media_record",
    0x10036: "media_progress",
    0x1004B: "phone_auth",
    0x10051: "pcm_features",
    0x18001: "protocol_hello",
    0x18003: "head_unit_info",
    0x18007: "video_config",
    0x18009: "video_start",
    0x18027: "client_info",
    0x18045: "projection_subscribe",
    0x1804C: "phone_auth_ack",
    0x18052: "pcm_features_ack",
    0x20001: "video_frame",
    0x20002: "video_heartbeat",
    0x30001: "music_format",
    0x30002: "music_stop",
    0x30003: "music_end",
    0x30004: "music_state",
    0x30006: "music_pcm",
    0x30007: "music_encoded",
    0x40001: "navigation_audio_format",
    0x40002: "navigation_audio_state",
    0x40003: "navigation_audio_pcm",
    0x50002: "speech_audio_format",
    0x50003: "speech_audio_pcm",
    0x50004: "speech_audio_state",
    0x50006: "speech_audio_state_alt",
    0x68001: "touch",
    0x68008: "key",
}

NAVIGATION_CANDIDATE_SERVICES = (0x10026, 0x10030)


class ProtocolError(ValueError):
    """Malformed or unsupported CarLife wire data."""


class ProtobufError(ValueError):
    """Malformed protobuf wire data."""


Frame = namedtuple("Frame", ["channel", "service", "payload", "timestamp"])
ProtoField = namedtuple("ProtoField", ["field", "wire", "value"])


def channel_info(index):
    try:
        return CHANNEL_BY_INDEX[int(index)]
    except (KeyError, TypeError, ValueError):
        raise ProtocolError("invalid channel index: %r" % (index,))


def encode_frame(index, service, payload, timestamp=0):
    channel = channel_info(index)
    if not isinstance(payload, (bytes, bytearray)):
        raise ProtocolError("payload must be bytes")
    if len(payload) > MAX_PAYLOAD:
        raise ProtocolError("payload too large")
    if not isinstance(service, int) or service < 0 or service > 0xFFFFFFFF:
        raise ProtocolError("invalid service ID")
    if not isinstance(timestamp, int) or timestamp < 0 or timestamp > 0xFFFFFFFF:
        raise ProtocolError("invalid timestamp")
    body = bytes(payload)
    if channel["short"]:
        return struct.pack(">HxxI", len(body), service) + body
    return struct.pack(">III", len(body), timestamp, service) + body


class FrameDecoder:
    """Incremental frame decoder for one CarLife channel."""

    def __init__(self, index):
        self.channel = channel_info(index)
        self.header_size = 8 if self.channel["short"] else 12
        self._buffer = bytearray()

    def feed(self, data):
        if not isinstance(data, (bytes, bytearray)):
            raise ProtocolError("data must be bytes")
        self._buffer.extend(data)
        frames = []
        while len(self._buffer) >= self.header_size:
            if self.channel["short"]:
                length, service = struct.unpack_from(">HxxI", self._buffer, 0)
                timestamp = 0
            else:
                length, timestamp, service = struct.unpack_from(">III", self._buffer, 0)
            if length > MAX_PAYLOAD:
                raise ProtocolError("packet limit exceeded")
            end = self.header_size + length
            if len(self._buffer) < end:
                break
            payload = bytes(self._buffer[self.header_size:end])
            del self._buffer[:end]
            frames.append(Frame(self.channel["index"], service, payload, timestamp))
        if len(self._buffer) > MAX_PAYLOAD + self.header_size:
            raise ProtocolError("channel buffer limit exceeded")
        return frames

    @property
    def buffered(self):
        return len(self._buffer)


def read_varint(data, offset):
    value = 0
    shift = 0
    while offset < len(data):
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return value, offset
        shift += 7
        if shift >= 70:
            raise ProtobufError("varint too long")
    raise ProtobufError("truncated varint")


def decode_protobuf(data, max_fields=10000):
    """Decode protobuf wire fields without needing a schema.

    Returns a list of ProtoField. Wire types 0, 1, 2 and 5 are supported.
    Groups (wire types 3 and 4) are rejected as unsupported.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise ProtobufError("protobuf input must be bytes")
    data = bytes(data)
    fields = []
    offset = 0
    while offset < len(data):
        tag, offset = read_varint(data, offset)
        field = tag >> 3
        wire = tag & 7
        if field == 0:
            raise ProtobufError("invalid field number 0")
        if wire == 0:
            value, offset = read_varint(data, offset)
        elif wire == 1:
            if len(data) - offset < 8:
                raise ProtobufError("truncated fixed64")
            value = int.from_bytes(data[offset:offset + 8], "little", signed=False)
            offset += 8
        elif wire == 2:
            length, offset = read_varint(data, offset)
            if length > len(data) - offset:
                raise ProtobufError("truncated length-delimited field")
            value = data[offset:offset + length]
            offset += length
        elif wire == 5:
            if len(data) - offset < 4:
                raise ProtobufError("truncated fixed32")
            value = int.from_bytes(data[offset:offset + 4], "little", signed=False)
            offset += 4
        else:
            raise ProtobufError("unsupported wire type %d" % wire)
        fields.append(ProtoField(field, wire, value))
        if len(fields) > max_fields:
            raise ProtobufError("too many fields")
    return fields


def try_decode_protobuf(data, max_fields=10000):
    try:
        return decode_protobuf(data, max_fields=max_fields)
    except ProtobufError:
        return None


def first_field_map(fields):
    """Return field -> last value for scalar-friendly diagnostics."""
    result = {}
    for item in fields:
        result[item.field] = item.value
    return result


def printable_text(value, limit=1024):
    if not isinstance(value, (bytes, bytearray)) or not value:
        return None
    data = bytes(value)
    if len(data) > limit:
        data = data[:limit]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    for ch in text:
        code = ord(ch)
        if code < 0x20 and ch not in "\t\r\n":
            return None
        if code == 0x7F:
            return None
    return text


def protobuf_tree(data, depth=0, max_depth=2):
    """JSON-friendly tree for lab inspection (not a schema decoder)."""
    fields = decode_protobuf(data)
    out = []
    for item in fields:
        entry = {"field": item.field, "wire": item.wire}
        if item.wire == 2:
            raw = bytes(item.value)
            entry["length"] = len(raw)
            entry["hex"] = raw.hex()
            text = printable_text(raw)
            if text is not None:
                entry["text"] = text
            if depth < max_depth and raw:
                nested = try_decode_protobuf(raw)
                if nested:
                    entry["nested"] = protobuf_tree(raw, depth + 1, max_depth)
        else:
            entry["value"] = item.value
        out.append(entry)
    return out


def _binary_mime(raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:2] == b"\x1f\x8b":
        return "application/gzip"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def protobuf_summary(data, depth=0, max_depth=2, max_fields=64, max_hex_bytes=128, max_text=128):
    """Bounded, JSON-safe protobuf tree for debug capture (no raw bytes objects).

    Binary values are described by length/mime/prefix hex instead of the full
    payload, so turn-icon or media blobs cannot bloat debug bundles or break
    JSON serialization.
    """
    fields = decode_protobuf(data, max_fields=max_fields)
    out = []
    for item in fields:
        entry = {"field": item.field, "wire": item.wire}
        if item.wire == 2:
            raw = bytes(item.value)
            entry["length"] = len(raw)
            mime = _binary_mime(raw)
            if mime:
                entry["mime"] = mime
            text = printable_text(raw, limit=max_text)
            if text is not None and len(raw) <= max_text:
                entry["text"] = text
            preview = raw[:max_hex_bytes]
            if preview:
                entry["hexPreview"] = preview.hex()
            if len(raw) > max_hex_bytes:
                entry["hexTruncated"] = True
            if depth < max_depth and raw and not mime and len(raw) <= 4096:
                try:
                    nested = decode_protobuf(raw, max_fields=max_fields)
                except ProtobufError:
                    nested = None
                if nested:
                    entry["nested"] = protobuf_summary(
                        raw, depth + 1, max_depth, max_fields, max_hex_bytes, max_text)
        else:
            entry["value"] = item.value
        out.append(entry)
    return out

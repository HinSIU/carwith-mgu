"""CarWith media metadata and lyric state extraction.

Observed CarLife+ media protocol (candidate mapping carwith-media-v0):

0x10035 CarlifeMediaInfo:
  field 1 source, 2 song/title, 3 artist, 4 album, 5 cover (JPEG/PNG),
  6 duration, 7 playlist, 8 song id, 9 mode.

CarLife+ 8.8.5 sends lyric lines as additional 0x10035 records: field 2 is
the lyric line and field 3 is a joined "<album>-<artist>" or
"<song>-<artist>" value with the current album. CarLife+ 8.9.1+ can also send
the line in 0x10036 field 2.

0x10036: field 1 playback progress in milliseconds, optional field 2 lyric.
"""

import copy
import hashlib
import re

from common.carlife_protocol import ProtobufError, decode_protobuf

MAPPING_VERSION = "carwith-media-v0"
MAX_TEXT = 256
MAX_COVER_BYTES = 512 * 1024
MAX_PAYLOAD = 65535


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


def _text(raw, limit=MAX_TEXT):
    if not raw or len(raw) > limit * 4 or b"\x00" in raw:
        return ""
    try:
        value = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    value = value.replace("\r", " ").replace("\n", " ").strip()
    return value[:limit]


def _image(raw):
    if not raw or len(raw) > MAX_COVER_BYTES:
        return None
    if raw.startswith(b"\xff\xd8\xff"):
        return raw, "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return raw, "image/png"
    return None


def _number(value):
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 0x7FFFFFFF:
        return value
    return 0


def parse_media_info(payload):
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > MAX_PAYLOAD:
        return None
    try:
        fields = decode_protobuf(payload)
    except ProtobufError:
        return None
    cover = _image(_last_bytes(fields, 5))
    return {
        "source": _text(_last_bytes(fields, 1), 128),
        "title": _text(_last_bytes(fields, 2)),
        "artist": _text(_last_bytes(fields, 3), 128),
        "album": _text(_last_bytes(fields, 4), 128),
        "cover": cover[0] if cover else None,
        "coverMime": cover[1] if cover else "",
        "durationRaw": _number(_last_varint(fields, 6)),
        "playlist": _number(_last_varint(fields, 7)),
        "songId": _text(_last_bytes(fields, 8), 128),
        "mode": _number(_last_varint(fields, 9)),
    }


def parse_media_progress(payload):
    if not isinstance(payload, (bytes, bytearray)) or not payload or len(payload) > MAX_PAYLOAD:
        return None
    progress = None
    lyric = ""
    try:
        fields = decode_protobuf(payload)
    except ProtobufError:
        fields = None
    if fields is not None:
        value = _last_varint(fields, 1)
        if value is not None and 0 <= value <= 0x7FFFFFFF:
            progress = value
        lyric = _text(_last_bytes(fields, 2), 512)
    elif len(payload) == 4:
        progress = int.from_bytes(payload, "big")
    if progress is None and not lyric:
        return None
    return {"progressMs": progress, "lyric": lyric}


def _normalize_join(value):
    return re.sub(r"\s*-\s*", "-", value.strip())


def _duration_ms(raw):
    if not raw:
        return 0
    # The protocol has been observed with seconds and with milliseconds.
    return raw * 1000 if raw < 10000 else raw


class MediaTracker:
    """Turn CarWith 0x10035 / 0x10036 messages into bounded media state."""

    def __init__(self):
        self.state = self._empty_state()
        self._track_key = None
        self._cover_sha = None

    def _empty_state(self):
        return {
            "version": 1,
            "active": False,
            "source": "",
            "title": "",
            "artist": "",
            "album": "",
            "songId": "",
            "durationMs": 0,
            "positionMs": 0,
            "lyrics": [],
            "cover": {"present": False, "sha256": "", "mime": ""},
            "mappingVersion": MAPPING_VERSION,
            "timestamp": 0,
            "raw": {},
        }

    def snapshot(self):
        return copy.deepcopy(self.state)

    def clear(self):
        self.state = self._empty_state()
        self._track_key = None
        self._cover_sha = None

    def _is_lyric_line(self, info):
        base = self.state
        line = info["title"]
        artist = info["artist"]
        album = info["album"]
        if not line or not artist or (not base["title"] and not base["artist"]):
            return False
        joined = _normalize_join(artist)
        candidates = set()
        if base["album"] and base["artist"]:
            candidates.add(_normalize_join(base["album"] + "-" + base["artist"]))
        if base["title"] and base["artist"]:
            candidates.add(_normalize_join(base["title"] + "-" + base["artist"]))
        if joined not in candidates:
            return False
        if base["album"] and album and album != base["album"]:
            return False
        return True

    def _push_lyric(self, line):
        line = (line or "").strip()
        if not line:
            return False
        lyrics = list(self.state["lyrics"])
        if lyrics and lyrics[-1] == line:
            return False
        lyrics.append(line[:MAX_TEXT])
        self.state["lyrics"] = lyrics[-2:]
        return True

    def _apply_cover(self, info):
        cover = info.get("cover")
        if not cover:
            return None
        digest = hashlib.sha256(cover).hexdigest()
        self.state["cover"] = {"present": True, "sha256": digest, "mime": info.get("coverMime", "")}
        if digest == self._cover_sha:
            return None
        self._cover_sha = digest
        return cover

    def observe(self, service, payload, now_ms):
        now_ms = int(now_ms)
        events = []
        if service == 0x10035:
            info = parse_media_info(payload)
            if info is None:
                return events
            if self._is_lyric_line(info):
                # CarLife sends lyric lines as extra 0x10035 records carrying
                # the full media info; the current song's cover art can arrive
                # updated on these records after the initial track record
                # (which may still contain the previous song's cover). Apply
                # the cover here too so artwork switches with the song instead
                # of lagging one track behind.
                changed = self._push_lyric(info["title"])
                cover = self._apply_cover(info)
                if cover is not None:
                    changed = True
                if changed:
                    self.state["timestamp"] = now_ms
                    self.state["active"] = True
                    self.state["raw"] = {"service": 0x10035, "kind": "lyric"}
                    event = {"event": "media", "state": self.snapshot()}
                    if cover is not None:
                        event["coverBytes"] = cover
                    events.append(event)
                return events
            key = (info["title"], info["artist"], info["album"], info["songId"])
            track_changed = key != self._track_key
            if track_changed:
                self.state["lyrics"] = []
                self.state["cover"] = {"present": False, "sha256": "", "mime": ""}
                self._cover_sha = None
                self._track_key = key
            self.state["title"] = info["title"]
            self.state["artist"] = info["artist"]
            self.state["album"] = info["album"]
            self.state["source"] = info["source"]
            self.state["songId"] = info["songId"]
            self.state["durationMs"] = _duration_ms(info["durationRaw"])
            if track_changed:
                self.state["positionMs"] = 0
            cover = self._apply_cover(info)
            self.state["active"] = bool(info["title"] or info["artist"])
            self.state["timestamp"] = now_ms
            self.state["raw"] = {"service": 0x10035, "kind": "track", "mode": info["mode"], "playlist": info["playlist"]}
            event = {"event": "media", "state": self.snapshot()}
            if cover is not None:
                event["coverBytes"] = cover
            events.append(event)
            return events

        if service == 0x10036:
            detail = parse_media_progress(payload)
            if detail is None:
                return events
            changed = False
            if detail["progressMs"] is not None:
                self.state["positionMs"] = detail["progressMs"]
                self.state["timestamp"] = now_ms
                changed = True
            if detail["lyric"]:
                if self._push_lyric(detail["lyric"]):
                    self.state["timestamp"] = now_ms
                    self.state["active"] = True
                    changed = True
            if changed:
                self.state["raw"] = {"service": 0x10036, "kind": "progress"}
                events.append({"event": "media", "state": self.snapshot()})
            return events
        return events

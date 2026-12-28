import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from netd.config import validate_config  # noqa: E402
from transport.media_state import MediaTracker, parse_media_info, parse_media_progress  # noqa: E402
from transport.transportd import TransportDaemon  # noqa: E402


def varint(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def field_varint(number, value):
    return varint(number * 8) + varint(value)


def field_bytes(number, value):
    if isinstance(value, str):
        value = value.encode("utf-8")
    return varint(number * 8 + 2) + varint(len(value)) + value


def media_payload(song, artist, album="", source="QQ音乐", cover=None, duration=240,
                  playlist=1, song_id="track1", mode=1):
    data = field_bytes(1, source) + field_bytes(2, song) + field_bytes(3, artist)
    if album:
        data += field_bytes(4, album)
    if cover:
        data += field_bytes(5, cover)
    data += field_varint(6, duration) + field_varint(7, playlist)
    if song_id:
        data += field_bytes(8, song_id)
    data += field_varint(9, mode)
    return data


class MediaTrackerTests(unittest.TestCase):
    def test_parse_media_and_progress(self):
        cover = b"\xff\xd8\xff\xe0" + b"cover"
        payload = media_payload("晴天", "周杰伦", "叶惠美", cover=cover)
        info = parse_media_info(payload)
        self.assertEqual(info["title"], "晴天")
        self.assertEqual(info["artist"], "周杰伦")
        self.assertEqual(info["album"], "叶惠美")
        self.assertEqual(info["cover"], cover)
        self.assertEqual(info["coverMime"], "image/jpeg")
        self.assertEqual(info["durationRaw"], 240)
        self.assertEqual(info["songId"], "track1")
        progress = parse_media_progress(field_varint(1, 43180) + field_bytes(2, "歌词行"))
        self.assertEqual(progress["progressMs"], 43180)
        self.assertEqual(progress["lyric"], "歌词行")

    def test_track_and_two_lyric_lines_old_shape(self):
        tracker = MediaTracker()
        cover = b"\x89PNG\r\n\x1a\n" + b"art"
        events = tracker.observe(0x10035, media_payload("晴天", "周杰伦", "叶惠美", cover=cover), 1000)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["state"]["title"], "晴天")
        self.assertEqual(events[0]["state"]["lyrics"], [])
        self.assertEqual(events[0]["coverBytes"], cover)
        self.assertEqual(tracker.snapshot()["cover"]["mime"], "image/png")

        events = tracker.observe(0x10035, media_payload("乘着风一直往前", "叶惠美-周杰伦", "叶惠美",
                                                        song_id="", duration=0), 2000)
        self.assertEqual(events[0]["state"]["title"], "晴天")
        self.assertEqual(events[0]["state"]["lyrics"], ["乘着风一直往前"])
        self.assertEqual(tracker.snapshot()["cover"]["present"], True)

        events = tracker.observe(0x10035, media_payload("看到了太阳的方向", "叶惠美-周杰伦", "叶惠美",
                                                        song_id="", duration=0), 3000)
        self.assertEqual(events[0]["state"]["lyrics"], ["乘着风一直往前", "看到了太阳的方向"])
        self.assertEqual(events[0]["state"]["title"], "晴天")

        events = tracker.observe(0x10035, media_payload("第三行歌词", "叶惠美-周杰伦", "叶惠美",
                                                        song_id="", duration=0), 4000)
        self.assertEqual(events[0]["state"]["lyrics"], ["看到了太阳的方向", "第三行歌词"])

    def test_new_shape_lyric_and_progress_lyric(self):
        tracker = MediaTracker()
        tracker.observe(0x10035, media_payload("你快乐所以我快乐", "王菲", "情·菲·得意"), 1000)
        events = tracker.observe(0x10035, media_payload("词：林夕", "你快乐所以我快乐-王菲", "情·菲·得意",
                                                        song_id="", duration=0), 2000)
        self.assertEqual(events[0]["state"]["title"], "你快乐所以我快乐")
        self.assertEqual(events[0]["state"]["lyrics"], ["词：林夕"])
        events = tracker.observe(0x10036, field_varint(1, 1500) + field_bytes(2, "曲：张亚东"), 3000)
        self.assertEqual(events[0]["state"]["positionMs"], 1500)
        self.assertEqual(events[0]["state"]["lyrics"], ["词：林夕", "曲：张亚东"])

    def test_track_change_resets_lyrics_and_cover(self):
        tracker = MediaTracker()
        tracker.observe(0x10035, media_payload("晴天", "周杰伦", "叶惠美", cover=b"\xff\xd8\xff\xe0art"), 1000)
        tracker.observe(0x10035, media_payload("第一行", "叶惠美-周杰伦", "叶惠美", song_id="", duration=0), 2000)
        self.assertEqual(tracker.snapshot()["lyrics"], ["第一行"])
        events = tracker.observe(0x10035, media_payload("七里香", "周杰伦", "七里香",
                                                        song_id="track2", duration=300), 3000)
        self.assertEqual(events[0]["state"]["title"], "七里香")
        self.assertEqual(events[0]["state"]["lyrics"], [])
        self.assertEqual(events[0]["state"]["durationMs"], 300000)
        self.assertNotIn("coverBytes", events[0])

    def test_cover_is_tied_to_current_track(self):
        tracker = MediaTracker()
        old_cover = b"\xff\xd8\xff\xe0old-cover"
        new_cover = b"\xff\xd8\xff\xe0new-cover"
        tracker.observe(0x10035, media_payload("晴天", "周杰伦", "叶惠美", cover=old_cover), 1000)
        # New track without cover must drop the previous song's artwork.
        events = tracker.observe(0x10035, media_payload("七里香", "周杰伦", "七里香",
                                                        song_id="track2", duration=300), 2000)
        self.assertFalse(events[0]["state"]["cover"]["present"])
        self.assertNotIn("coverBytes", events[0])
        # A follow-up metadata message for the same track carries the new art.
        events = tracker.observe(0x10035, media_payload("七里香", "周杰伦", "七里香", cover=new_cover,
                                                        song_id="track2", duration=300), 2500)
        self.assertTrue(events[0]["state"]["cover"]["present"])
        self.assertEqual(events[0]["coverBytes"], new_cover)
        self.assertEqual(events[0]["state"]["title"], "七里香")

    def test_lyric_record_updates_new_cover_from_previous_song_lag(self):
        tracker = MediaTracker()
        song1_cover = b"\xff\xd8\xff\xe0song1"
        song2_cover = b"\xff\xd8\xff\xe0song2"
        tracker.observe(0x10035, media_payload("晴天", "周杰伦", "叶惠美", cover=song1_cover), 1000)
        # CarLife's new-track metadata record can still carry the previous
        # song's cover; the new cover arrives on a lyric-line 0x10035 record.
        events = tracker.observe(0x10035, media_payload("七里香", "周杰伦", "七里香",
                                                        cover=song1_cover, song_id="track2",
                                                        duration=300), 2000)
        self.assertEqual(events[0]["state"]["title"], "七里香")
        self.assertEqual(events[0]["coverBytes"], song1_cover)
        events = tracker.observe(0x10035, media_payload("窗外的麻雀", "七里香-周杰伦", "七里香",
                                                        cover=song2_cover, song_id="", duration=0), 2200)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["state"]["title"], "七里香")
        self.assertEqual(events[0]["state"]["lyrics"], ["窗外的麻雀"])
        self.assertEqual(events[0]["coverBytes"], song2_cover)
        self.assertEqual(events[0]["state"]["cover"]["present"], True)
        # A duplicate lyric record with no new cover does not drop or re-emit it.
        events = tracker.observe(0x10035, media_payload("窗外的麻雀", "七里香-周杰伦", "七里香",
                                                        song_id="", duration=0), 2400)
        self.assertEqual(events, [])
        self.assertEqual(tracker.snapshot()["cover"]["present"], True)

    def test_transportd_writes_media_state_and_cover(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon = TransportDaemon(
                validate_config({"mode": "phone_hotspot"}),
                runtime_dir=Path(tmp) / "run",
                config_dir=Path(tmp) / "config",
                clock=lambda: 123456,
                nav_client=type("Nav", (), {"observe": lambda self, *args: None})(),
                interfaces_reader=lambda: [],
                arp_reader=lambda: {},
            )
            tracker = MediaTracker()
            event = tracker.observe(0x10035, media_payload("晴天", "周杰伦", "叶惠美",
                                                           cover=b"\xff\xd8\xff\xe0art"), 1000)[0]
            cover = event.pop("coverBytes")
            event["coverHex"] = cover.hex()
            active = {
                "session": "s1", "message": "running", "capture": None, "captureBytes": 0,
                "controlFrames": 0, "source": "discovery", "transport": "", "handoff": None,
                "interface": "wlan0", "local": "10.0.0.1", "peer": "10.0.0.2",
                "startedAt": 1, "process": None, "guard": None, "videoFrames": 0,
                "videoBytes": 0, "bridge": {}, "bridgeUpdates": 0, "phoneName": "",
                "bluetoothAddress": "", "ended": False,
            }
            daemon._handle_event(active, event)
            media = json.loads((daemon.runtime_dir / "media.json").read_text(encoding="utf-8"))
            self.assertEqual(media["title"], "晴天")
            self.assertEqual(media["lyrics"], [])
            self.assertEqual((daemon.runtime_dir / "media-cover.bin").read_bytes(), cover)
            daemon._write_media_inactive()
            media = json.loads((daemon.runtime_dir / "media.json").read_text(encoding="utf-8"))
            self.assertIs(media["active"], False)


if __name__ == "__main__":
    unittest.main()

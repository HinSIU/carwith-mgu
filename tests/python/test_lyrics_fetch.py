import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload" / "cluster"))

import lyrics_fetch  # noqa: E402


class LyricsFetchTests(unittest.TestCase):
    def test_parse_lrc_timestamps_and_metadata(self):
        lrc = (
            "[ti:Test Song]\n[ar:Artist]\n[00:01.20]first line\n"
            "[00:02.345][00:05.00]repeated line\n[00:03.5]third line\n\n[00:04.00]\n"
        )
        lines = lyrics_fetch.parse_lrc(lrc)
        self.assertEqual([(x["t"], x["text"]) for x in lines], [
            (1200, "first line"),
            (2345, "repeated line"),
            (3500, "third line"),
            (5000, "repeated line"),
        ])

    def test_song_scoring_prefers_exact_title_artist_and_duration(self):
        songs = [
            {"id": 1, "name": "Other", "artists": [{"name": "X"}], "duration": 240000},
            {"id": 2, "name": "Live Version", "artists": [{"name": "X"}], "duration": 240000},
            {"id": 3, "name": "Test Song", "artists": [{"name": "Singer"}], "duration": 239000},
            {"id": 4, "name": "Test Song", "artists": [{"name": "Singer"}], "duration": 300000},
            {"id": 5, "name": "Test Song", "artists": [{"name": "Someone Else"}], "duration": 240000},
        ]
        ranked = lyrics_fetch.choose_song(songs, "Test Song", "Singer", 240000)
        self.assertEqual(ranked[0]["id"], 3)
        self.assertEqual(ranked[1]["id"], 4)
        self.assertIn(5, [s["id"] for s in ranked])
        self.assertNotIn(1, [s["id"] for s in ranked])

    def test_normalize_ignores_spaces_case_and_brackets(self):
        self.assertEqual(lyrics_fetch.normalize("  原来 是那么 深爱你 (Live) "), "原来是那么深爱你")
        self.assertEqual(lyrics_fetch.normalize("Hello World"), "helloworld")


if __name__ == "__main__":
    unittest.main()

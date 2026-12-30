import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))
sys.path.insert(0, str(ROOT / "packages" / "lab-tools"))

from decode_nav import decode_record  # noqa: E402
from navd.nav_state import NavTracker, decode_module_states, extract_turn_candidate  # noqa: E402


def nav_status(active):
    return bytes([8, 1, 18, 4, 8, 2, 16, active])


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


def turn(action, distance, road="Road"):
    encoded = road.encode("utf-8")
    return (
        bytes([8, action, 16, 4, 26, len(encoded)])
        + encoded
        + bytes([32, 110, 40])
        + varint(distance)
    )


class NavStateTests(unittest.TestCase):
    def test_module_states(self):
        self.assertEqual(decode_module_states(nav_status(1)), {2: 1})
        self.assertEqual(decode_module_states(bytes([8, 2, 18, 4, 8, 2, 16, 1, 18, 4, 8, 3, 16, 0])), {2: 1, 3: 0})
        self.assertIsNone(decode_module_states(b"\x08\x01"))
        self.assertIsNone(decode_module_states(b"\x12\x04\x08\x02\x10\x01"))

    def test_turn_candidate(self):
        candidate = extract_turn_candidate(turn(1, 100, "中环路"))
        self.assertEqual(candidate["actionCode"], 1)
        self.assertEqual(candidate["modifierCode"], 4)
        self.assertEqual(candidate["totalDistanceMeters"], 110)
        self.assertEqual(candidate["distanceToManeuverMeters"], 100)
        self.assertEqual(candidate["roadName"], "中环路")
        self.assertIsNone(candidate["remainingTimeSeconds"])
        self.assertIsNone(candidate["junctionImage"])
        self.assertIsNone(extract_turn_candidate(b"\x08\x01"))
        self.assertIsNone(extract_turn_candidate(b"\x0a\x01x\x10\x01"))
        # Legacy CarlifeNaviNextTurnInfo field 6 is an int32 time.
        legacy = turn(2, 42) + bytes([48, 7])
        self.assertEqual(extract_turn_candidate(legacy)["remainingTimeSeconds"], 7)
        # Current CarWith field 6 is a PNG/JPEG turn icon.
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        icon = turn(2, 42) + bytes([50, len(png)]) + png
        self.assertEqual(extract_turn_candidate(icon)["junctionImage"], png)

    def test_tracker_lifecycle_and_stale(self):
        tracker = NavTracker()
        events = tracker.observe(0x10026, nav_status(1), 1000)
        self.assertEqual(events[-1]["event"], "nav")
        events = tracker.observe(0x10030, turn(2, 250), 1100)
        state = events[-1]["state"]
        self.assertTrue(state["active"])
        self.assertEqual(state["distanceToManeuverMeters"], 250)
        self.assertEqual(state["maneuver"]["actionCode"], 2)
        self.assertEqual(state["roadName"], "Road")
        events = tracker.tick(1100 + 6001)
        self.assertEqual(events[0]["event"], "clear")
        self.assertEqual(events[0]["reason"], "stale")
        self.assertFalse(tracker.snapshot()["active"])
        self.assertTrue(tracker.snapshot()["stale"])
        self.assertEqual(tracker.snapshot()["roadName"], "")

        tracker.observe(0x10026, nav_status(1), 20000)
        tracker.observe(0x10030, turn(2, 10), 20010)
        self.assertEqual(tracker.snapshot()["segmentTotalMeters"], 110)
        events = tracker.observe(0x10026, nav_status(0), 20020)
        self.assertEqual([item["event"] for item in events], ["clear"])
        self.assertEqual(events[0]["reason"], "nav_stopped")
        self.assertFalse(tracker.snapshot()["active"])

        # 0x10030 action=3 explicitly stops/hides navigation.
        tracker.observe(0x10030, turn(1, 20), 30000)
        self.assertTrue(tracker.snapshot()["active"])
        events = tracker.observe(0x10030, bytes([8, 3, 16, 2, 40, 0]), 30100)
        self.assertEqual(events[0]["event"], "clear")
        self.assertEqual(events[0]["reason"], "nav_stopped")
        self.assertFalse(tracker.snapshot()["active"])
        self.assertIsNone(tracker.snapshot()["distanceToManeuverMeters"])
        self.assertIsNone(tracker.snapshot()["segmentTotalMeters"])

    def test_icon_bytes_stay_out_of_json_state(self):
        import json
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        icon_payload = turn(2, 42) + bytes([50, len(png)]) + png
        tracker = NavTracker()
        events = tracker.observe(0x10030, icon_payload, 1000)
        state = events[-1]["state"]
        self.assertTrue(state["active"])
        self.assertEqual(state["junctionImage"], {"mime": "image/png", "bytes": len(png)})
        self.assertEqual(state["raw"]["imagePresent"], True)
        self.assertEqual(state["raw"]["imageMime"], "image/png")
        self.assertEqual(state["raw"]["imageBytes"], len(png))
        self.assertEqual(tracker.junction_image["mime"], "image/png")
        self.assertEqual(tracker.junction_image["bytes"], png)
        # state must always be JSON serializable (navd writes it to nav.json).
        json.dumps(state)
        events = tracker.observe(0x10030, bytes([8, 3, 16, 2, 40, 0]), 1100)
        self.assertEqual(events[0]["event"], "clear")
        self.assertIsNone(tracker.snapshot()["junctionImage"])
        self.assertIsNone(tracker.junction_image)

    def test_session_end_and_decode_record(self):
        tracker = NavTracker()
        tracker.observe(0x10026, nav_status(1), 1000)
        # 0x10036 is media playback progress (milliseconds), not navigation.
        self.assertEqual(tracker.observe(0x10036, bytes([8, 44]), 1500), [])
        events = tracker.session_ended(1500)
        self.assertEqual(events[0]["event"], "clear")
        self.assertEqual(events[0]["reason"], "session_ended")
        record = {
            "sequence": 1,
            "channel": {"index": 0, "name": "control"},
            "direction": "phone->car",
            "service": 0x10030,
            "_payload": turn(1, 80),
        }
        decoded = decode_record(record)
        self.assertEqual(decoded["serviceName"], "navigation_candidate")
        self.assertEqual(decoded["candidate"]["distanceToManeuverMeters"], 80)
        self.assertEqual(decoded["mappingVersion"], "candidate-v0")


if __name__ == "__main__":
    unittest.main()

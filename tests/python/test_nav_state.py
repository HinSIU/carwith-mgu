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
        initial = tracker.snapshot()
        for key in ("held", "holdMode", "holdUntil", "sourceAgeMs"):
            self.assertIn(key, initial)
        self.assertFalse(initial["held"])
        self.assertEqual(initial["holdMode"], "")
        self.assertEqual(initial["holdUntil"], 0)
        events = tracker.observe(0x10030, turn(2, 250), 1100)
        state = events[-1]["state"]
        self.assertTrue(state["active"])
        self.assertEqual(state["distanceToManeuverMeters"], 250)
        self.assertEqual(state["maneuver"]["actionCode"], 2)
        self.assertEqual(state["roadName"], "Road")
        self.assertEqual(state["sourceAgeMs"], 0)
        # age 6001 ms > stale 6000: not cleared yet -> held (moving, 20 s) with fields kept
        events = tracker.tick(1100 + 6001)
        self.assertEqual(events[0]["event"], "hold")
        self.assertEqual(events[0]["holdMode"], "moving")
        state = tracker.snapshot()
        self.assertTrue(state["active"])
        self.assertTrue(state["stale"])
        self.assertTrue(state["held"])
        self.assertEqual(state["holdMode"], "moving")
        self.assertEqual(state["holdUntil"], 1100 + 20000)
        self.assertEqual(state["sourceAgeMs"], 6001)
        self.assertEqual(state["distanceToManeuverMeters"], 250)
        self.assertEqual(state["maneuver"]["actionCode"], 2)
        self.assertEqual(state["roadName"], "Road")
        # repeated ticks while held do not spam events, keep holdUntil stable
        self.assertEqual(tracker.tick(1100 + 12000), [])
        state = tracker.snapshot()
        self.assertTrue(state["held"])
        self.assertEqual(state["holdUntil"], 1100 + 20000)
        self.assertEqual(state["sourceAgeMs"], 12000)
        # hold expiry (age > hold_moving_ms): clear with hold_expired
        events = tracker.tick(1100 + 20001)
        self.assertEqual(events[0]["event"], "clear")
        self.assertEqual(events[0]["reason"], "hold_expired")
        state = tracker.snapshot()
        self.assertFalse(state["active"])
        self.assertTrue(state["stale"])
        self.assertFalse(state["held"])
        self.assertEqual(state["holdMode"], "")
        self.assertEqual(state["holdUntil"], 0)
        self.assertEqual(state["roadName"], "")
        self.assertIsNone(state["distanceToManeuverMeters"])

        # direct jump beyond the hold limit without an intermediate held tick -> stale_expired
        tracker.observe(0x10026, nav_status(1), 19000)
        tracker.observe(0x10030, turn(2, 10), 19010)
        events = tracker.tick(19010 + 20001)
        self.assertEqual(events[0]["event"], "clear")
        self.assertEqual(events[0]["reason"], "stale_expired")

        tracker.observe(0x10026, nav_status(1), 50000)
        tracker.observe(0x10030, turn(2, 10), 50010)
        self.assertEqual(tracker.snapshot()["segmentTotalMeters"], 110)
        events = tracker.observe(0x10026, nav_status(0), 50020)
        self.assertEqual([item["event"] for item in events], ["clear"])
        self.assertEqual(events[0]["reason"], "nav_stopped")
        self.assertFalse(tracker.snapshot()["active"])

        # 0x10030 action=3 explicitly stops/hides navigation.
        tracker.observe(0x10030, turn(1, 20), 60000)
        self.assertTrue(tracker.snapshot()["active"])
        events = tracker.observe(0x10030, bytes([8, 3, 16, 2, 40, 0]), 60100)
        self.assertEqual(events[0]["event"], "clear")
        self.assertEqual(events[0]["reason"], "nav_stopped")
        self.assertFalse(tracker.snapshot()["active"])
        self.assertIsNone(tracker.snapshot()["distanceToManeuverMeters"])
        self.assertIsNone(tracker.snapshot()["segmentTotalMeters"])

    def test_hold_three_states_stopped_vs_moving(self):
        # v0.11.5 dynamic hold: stopped (fresh vehicle speed <= 5 km/h) holds for
        # hold_stopped_ms default 300 s (5 minutes).
        tracker = NavTracker()
        tracker.observe(0x10030, turn(2, 250), 1000)
        events = tracker.tick(1000 + 6001, speed_kmh=0, speed_fresh=True)
        self.assertEqual(events[0]["event"], "hold")
        state = tracker.snapshot()
        self.assertTrue(state["held"])
        self.assertEqual(state["holdMode"], "stopped")
        self.assertEqual(state["holdUntil"], 1000 + 300000)
        self.assertEqual(state["holdBudgetMs"], 300000)
        self.assertEqual(state["holdBaseMode"], "dynamic")
        self.assertEqual(state["distanceToManeuverMeters"], 250)
        # still held at age 299999 / 300000
        self.assertEqual(tracker.tick(1000 + 299999, speed_kmh=3, speed_fresh=True), [])
        self.assertTrue(tracker.snapshot()["held"])
        self.assertEqual(tracker.tick(1000 + 300000, speed_kmh=3, speed_fresh=True), [])
        self.assertTrue(tracker.snapshot()["held"])
        # at 300001 hz -> hold_expired
        events = tracker.tick(1000 + 300001, speed_kmh=3, speed_fresh=True)
        self.assertEqual(events[0]["reason"], "hold_expired")
        self.assertFalse(tracker.snapshot()["active"])
        # moving speed -> dynamic formula 100/(v/3.6)*1000*1.5+3000 clamped to [20s, 300s]
        tracker.observe(0x10030, turn(2, 250), 100000)
        events = tracker.tick(100000 + 6001, speed_kmh=30, speed_fresh=True)
        self.assertEqual(events[0]["holdMode"], "moving")
        self.assertEqual(tracker.snapshot()["holdUntil"], 100000 + 21000)
        self.assertEqual(tracker.snapshot()["holdBudgetMs"], 21000)
        # stale speed -> moving lower bound 20 s
        tracker.observe(0x10030, turn(2, 250), 200000)
        events = tracker.tick(200000 + 6001, speed_kmh=0, speed_fresh=False)
        self.assertEqual(events[0]["holdMode"], "moving",
                         "stale vehicle speed (speed_fresh=False) cannot extend to stopped hold")
        self.assertEqual(tracker.snapshot()["holdUntil"], 200000 + 20000)
        # custom limits and stop_speed_kmh
        custom = NavTracker(stale_ms=1000, hold_moving_ms=3000, hold_stopped_ms=9000,
                            stop_speed_kmh=8, hold_safety=1.0, hold_margin_ms=0)
        custom.observe(0x10030, turn(2, 250), 1000)
        events = custom.tick(1000 + 1001, speed_kmh=7, speed_fresh=True)
        self.assertEqual(events[0]["holdMode"], "stopped")
        self.assertEqual(custom.snapshot()["holdUntil"], 1000 + 9000)
        self.assertEqual(custom.tick(1000 + 9001, speed_kmh=7, speed_fresh=True)[0]["reason"], "hold_expired")
        # 12 km/h -> 100/(12/3.6)*1000 = 30000 -> clamp to hold_stopped 9000
        custom.observe(0x10030, turn(2, 250), 20000)
        events = custom.tick(20000 + 1001, speed_kmh=12, speed_fresh=True)
        self.assertEqual(events[0]["holdMode"], "moving")
        self.assertEqual(custom.snapshot()["holdUntil"], 20000 + 9000)
        # 120 km/h -> 100/(120/3.6)*1000 = 3000 -> hold_moving_ms
        custom.observe(0x10030, turn(2, 250), 40000)
        events = custom.tick(40000 + 1001, speed_kmh=120, speed_fresh=True)
        self.assertEqual(custom.snapshot()["holdUntil"], 40000 + 3000)
        self.assertEqual(custom.tick(40000 + 3001, speed_kmh=120, speed_fresh=True)[0]["reason"], "hold_expired")

    def test_dynamic_hold_budget_table_and_monotonic_hold_until(self):
        # formula table: holdMs = clamp(100/(max(v,5)/3.6)*1000*1.5 + 3000, 20s, 300s)
        for speed, expected in [(6, 93000), (8, 70500), (10, 57000), (20, 30000),
                                (60, 20000), (120, 20000)]:
            tracker = NavTracker()
            t0 = 5000
            tracker.observe(0x10030, turn(2, 250), t0)
            events = tracker.tick(t0 + 6001, speed_kmh=speed, speed_fresh=True)
            self.assertEqual(events[0]["event"], "hold", speed)
            self.assertEqual(tracker.snapshot()["holdUntil"], t0 + expected, "speed %s" % speed)
            self.assertEqual(tracker.snapshot()["holdBudgetMs"], expected, "budget %s" % speed)
            self.assertEqual(tracker.snapshot()["holdMode"], "moving")
            # expiry exactly after the budget
            self.assertEqual(tracker.tick(t0 + expected) , [])
            self.assertTrue(tracker.snapshot()["held"])
            ev = tracker.tick(t0 + expected + 1, speed_kmh=speed, speed_fresh=True)
            self.assertEqual(ev[0]["reason"], "hold_expired")
        # stop speed (<=5) always uses hold_stopped_ms
        for speed in (0, 3, 5):
            tracker = NavTracker()
            tracker.observe(0x10030, turn(2, 250), 1000)
            tracker.tick(1000 + 6001, speed_kmh=speed, speed_fresh=True)
            self.assertEqual(tracker.snapshot()["holdUntil"], 1000 + 300000)
        # 0 -> 6 km/h after 50 s: hold must NOT shrink and no clear / no extra events
        tracker = NavTracker()
        tracker.observe(0x10030, turn(2, 250), 1000)
        first = tracker.tick(1000 + 6001, speed_kmh=0, speed_fresh=True)
        self.assertEqual(first[0]["event"], "hold")
        held_until = tracker.snapshot()["holdUntil"]
        self.assertEqual(held_until, 1000 + 300000)
        # speed starts moving at age 50 s
        self.assertEqual(tracker.tick(1000 + 50000, speed_kmh=6, speed_fresh=True), [],
                         "no clear and no repeated hold event")
        state = tracker.snapshot()
        self.assertTrue(state["held"])
        self.assertTrue(state["active"])
        self.assertEqual(state["holdUntil"], held_until, "holdUntil never shrinks")
        self.assertEqual(state["holdMode"], "moving")
        self.assertEqual(state["holdBudgetMs"], 93000)
        # speed jitter (0 -> 8 -> 10 -> 0) inside the window keeps monotonic holdUntil
        self.assertEqual(tracker.tick(1000 + 51000, speed_kmh=8, speed_fresh=True), [])
        self.assertEqual(tracker.tick(1000 + 52000, speed_kmh=110, speed_fresh=True), [])
        self.assertEqual(tracker.snapshot()["holdUntil"], held_until)
        self.assertEqual(tracker.tick(1000 + 53000, speed_kmh=0, speed_fresh=True), [])
        self.assertEqual(tracker.snapshot()["holdUntil"], held_until)
        self.assertTrue(tracker.snapshot()["held"])
        # still expires at the original stopped deadline (300 s)
        self.assertEqual(tracker.tick(1000 + 300001, speed_kmh=0, speed_fresh=True)[0]["reason"],
                         "hold_expired")

    def test_static_hold_mode_keeps_old_behaviour(self):
        tracker = NavTracker(hold_mode="static", hold_moving_ms=20000, hold_stopped_ms=60000)
        tracker.observe(0x10030, turn(2, 250), 1000)
        events = tracker.tick(1000 + 6001, speed_kmh=0, speed_fresh=True)
        self.assertEqual(events[0]["holdMode"], "stopped")
        self.assertEqual(tracker.snapshot()["holdUntil"], 1000 + 60000)
        self.assertEqual(tracker.snapshot()["holdBaseMode"], "static")
        self.assertEqual(tracker.snapshot()["holdBudgetMs"], 60000)
        self.assertEqual(tracker.tick(1000 + 60001, speed_kmh=0, speed_fresh=True)[0]["reason"],
                         "hold_expired")
        tracker.observe(0x10030, turn(2, 250), 100000)
        events = tracker.tick(100000 + 6001, speed_kmh=30, speed_fresh=True)
        self.assertEqual(events[0]["holdMode"], "moving")
        self.assertEqual(tracker.snapshot()["holdUntil"], 100000 + 20000)
        # stale speed -> moving too
        tracker.observe(0x10030, turn(2, 250), 200000)
        tracker.tick(200000 + 6001, speed_kmh=0, speed_fresh=False)
        self.assertEqual(tracker.snapshot()["holdUntil"], 200000 + 20000)

    def test_dynamic_hold_dynamic_max_override(self):
        tracker = NavTracker(hold_dynamic_max_ms=60000)
        tracker.observe(0x10030, turn(2, 250), 1000)
        tracker.tick(1000 + 6001, speed_kmh=0, speed_fresh=True)
        # stopped still uses hold_stopped_ms (not the dynamic max override)
        self.assertEqual(tracker.snapshot()["holdUntil"], 1000 + 300000)
        tracker.observe(0x10030, turn(2, 250), 400000)
        tracker.tick(400000 + 6001, speed_kmh=6, speed_fresh=True)
        self.assertEqual(tracker.snapshot()["holdUntil"], 400000 + 60000,
                         "dynamic budget clamped by hold_dynamic_max_ms")

    def test_hold_fresh_recovery_and_immediate_clears(self):
        tracker = NavTracker()
        tracker.observe(0x10030, turn(2, 250), 1000)
        tracker.tick(1000 + 6001, speed_kmh=0, speed_fresh=True)
        self.assertTrue(tracker.snapshot()["held"])
        # a new 0x10030 frame immediately resets held/stale and is fresh
        events = tracker.observe(0x10030, turn(2, 200), 9000)
        self.assertEqual(events[-1]["event"], "nav")
        state = tracker.snapshot()
        self.assertFalse(state["held"])
        self.assertFalse(state["stale"])
        self.assertEqual(state["holdUntil"], 0)
        self.assertEqual(state["sourceAgeMs"], 0)
        self.assertEqual(state["distanceToManeuverMeters"], 200)
        # tick within stale window stays fresh
        self.assertEqual(tracker.tick(9000 + 1000), [])
        self.assertFalse(tracker.snapshot()["held"])
        self.assertEqual(tracker.snapshot()["sourceAgeMs"], 1000)
        # action=3 while held clears immediately and resets held fields
        tracker.tick(9000 + 6001, speed_kmh=0, speed_fresh=True)
        self.assertTrue(tracker.snapshot()["held"])
        events = tracker.observe(0x10030, bytes([8, 3, 16, 2, 40, 0]), 16000)
        self.assertEqual(events[0]["reason"], "nav_stopped")
        state = tracker.snapshot()
        self.assertFalse(state["active"])
        self.assertFalse(state["held"])
        self.assertEqual(state["holdMode"], "")
        self.assertEqual(state["holdUntil"], 0)
        # module2=0 while held also clears immediately
        tracker.observe(0x10026, nav_status(1), 30000)
        tracker.observe(0x10030, turn(2, 250), 30100)
        tracker.tick(30100 + 6001, speed_kmh=0, speed_fresh=True)
        self.assertTrue(tracker.snapshot()["held"])
        events = tracker.observe(0x10026, nav_status(0), 37000)
        self.assertEqual(events[0]["reason"], "nav_stopped")
        self.assertFalse(tracker.snapshot()["held"])
        self.assertEqual(tracker.snapshot()["holdUntil"], 0)
        # transport session end while held clears immediately
        tracker.observe(0x10026, nav_status(1), 40000)
        tracker.observe(0x10030, turn(2, 250), 40010)
        tracker.tick(40010 + 6001, speed_kmh=0, speed_fresh=True)
        self.assertTrue(tracker.snapshot()["held"])
        events = tracker.session_ended(47000, "session_ended")
        self.assertEqual(events[0]["event"], "clear")
        self.assertEqual(events[0]["reason"], "session_ended")
        state = tracker.snapshot()
        self.assertFalse(state["active"])
        self.assertFalse(state["held"])
        self.assertEqual(state["holdUntil"], 0)

    def test_icon_bytes_stay_out_of_json_state(self):
        import json
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        icon_payload = turn(2, 42) + bytes([50, len(png)]) + png
        tracker = NavTracker()
        events = tracker.observe(0x10030, icon_payload, 1000)
        state = events[-1]["state"]
        self.assertTrue(state["active"])
        import hashlib
        self.assertEqual(state["junctionImage"], {"mime": "image/png", "bytes": len(png),
                                                  "sha1": hashlib.sha1(png).hexdigest()})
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

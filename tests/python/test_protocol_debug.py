import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from common.carlife_protocol import protobuf_summary  # noqa: E402
from transport.protocol_debug import ProtocolTracker  # noqa: E402


def nav_status(active):
    return bytes([8, 1, 18, 4, 8, 2, 16, active])


def turn(action, distance, road="惠州大道"):
    encoded = road.encode("utf-8")
    return (
        bytes([8, action, 16, 4, 26, len(encoded)])
        + encoded
        + bytes([32, 106, 40, distance])
    )


class ProtocolDebugTests(unittest.TestCase):
    def test_summary_is_json_safe_and_bounds_binary(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x01" * 400
        # field 6 = PNG icon bytes
        payload = turn(2, 85) + bytes([50]) + bytes([0x80 | (len(png) & 0x7F), (len(png) >> 7) & 0x7F]) + png
        summary = protobuf_summary(payload)
        text = json.dumps(summary, ensure_ascii=False)
        self.assertIn("image/png", text)
        icon = [entry for entry in summary if entry.get("field") == 6][0]
        self.assertEqual(icon["mime"], "image/png")
        self.assertEqual(icon["length"], len(png))
        self.assertEqual(icon["hexPreview"], png[:128].hex())
        self.assertTrue(icon.get("hexTruncated"))
        self.assertLess(len(text), 3000)

    def test_tracker_counts_services_and_keeps_candidate_metadata(self):
        tracker = ProtocolTracker()
        tracker.reset("sess1", "", 1000, state="running")
        tracker.set_phone_name("Xiaomi 23116PN5BC", 1050)
        tracker.observe(0x10026, nav_status(1), 1100, 999)
        tracker.observe(0x10030, turn(2, 15, "无名道路"), 1200, 1000)
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        icon_payload = turn(2, 85, "惠州大道") + bytes([50, len(png)]) + png
        tracker.observe(0x10030, icon_payload, 1300, 1001)
        tracker.observe(0x10035, b"\x08\x01" * 200, 1400, 1002)
        tracker.observe(0x22222, b"\x08\x07", 1500, 1003)

        snap = tracker.snapshot()
        json.dumps(snap, ensure_ascii=False)
        self.assertEqual(snap["session"], "sess1")
        self.assertEqual(snap["phoneName"], "Xiaomi 23116PN5BC")
        self.assertEqual(snap["state"], "running")
        self.assertEqual(snap["totalFrames"], 5)
        self.assertEqual(snap["services"]["0x10030"]["count"], 2)
        last_nav = snap["services"]["0x10030"]["last"]["decoded"]
        self.assertEqual(last_nav["actionCode"], 2)
        self.assertEqual(last_nav["modifierCode"], 4)
        self.assertEqual(last_nav["totalDistanceMeters"], 106)
        self.assertEqual(last_nav["distanceToManeuverMeters"], 85)
        self.assertEqual(last_nav["roadName"], "惠州大道")
        self.assertEqual(last_nav["junctionImage"], {"mime": "image/png", "bytes": len(png)})
        self.assertEqual(snap["services"]["0x10026"]["last"]["decoded"], {"modules": {"2": 1}})
        # Media records stay counted but their payload is omitted from samples.
        self.assertTrue(snap["services"]["0x10035"]["last"]["payloadOmitted"])
        self.assertNotIn("payloadHexPreview", snap["services"]["0x10035"]["last"])
        self.assertEqual(snap["services"]["0x22222"]["name"], "unknown")
        self.assertIsNone(snap["services"]["0x22222"]["last"].get("decoded"))
        self.assertEqual(snap["services"]["0x22222"]["last"]["fields"], [{"field": 1, "wire": 0, "value": 7}])
        # Recent samples contain non-noisy frames only and have no bytes objects.
        sample_services = [item["service"] for item in snap["samples"]]
        self.assertNotIn("0x10035", sample_services)
        self.assertIn("0x10030", sample_services)
        self.assertIn("0x22222", sample_services)


if __name__ == "__main__":
    unittest.main()

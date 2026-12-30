import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from navd.navd import NavStateService  # noqa: E402


def nav_status(active):
    return bytes([8, 1, 18, 4, 8, 2, 16, active])


def turn(distance):
    return bytes([8, 2, 16, 4, 26, 4]) + b"Road" + bytes([32, 110, 40, distance])


class NavdServiceTests(unittest.TestCase):
    def test_state_file_and_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: 1000)
            state_path = Path(tmp) / "nav.json"
            initial = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertFalse(initial["active"])
            self.assertEqual(initial["version"], 1)

            observed = service.handle({
                "cmd": "observe",
                "service": 0x10026,
                "payloadHex": nav_status(1).hex(),
                "now": 1000,
            })
            self.assertTrue(observed["ok"])
            self.assertTrue(observed["state"]["active"])
            observed = service.handle({
                "cmd": "observe",
                "service": 0x10030,
                "payloadHex": turn(120).hex(),
                "now": 1100,
            })
            self.assertTrue(observed["state"]["active"])
            self.assertEqual(observed["state"]["distanceToManeuverMeters"], 120)
            self.assertTrue(json.loads(state_path.read_text(encoding="utf-8"))["active"])

            status = service.handle({"cmd": "status", "now": 1200})
            self.assertTrue(status["ok"])
            self.assertEqual(status["state"]["roadName"], "Road")

            stale = service.handle({"cmd": "tick", "now": 8000})
            self.assertEqual(stale["events"][0]["reason"], "stale")
            self.assertFalse(stale["state"]["active"])
            self.assertTrue(stale["state"]["stale"])

            service.handle({"cmd": "observe", "service": 0x10026, "payloadHex": nav_status(1).hex(), "now": 9000})
            cleared = service.handle({"cmd": "clear", "reason": "test_clear", "now": 9100})
            self.assertEqual(cleared["events"][0]["reason"], "test_clear")
            self.assertFalse(json.loads(state_path.read_text(encoding="utf-8"))["active"])
            self.assertEqual(service.handle({"cmd": "bogus"})["error"], "UNKNOWN_COMMAND")
            self.assertEqual(service.handle({"cmd": "observe", "service": 1, "payloadHex": "zz"})["error"],
                             "INVALID_OBSERVE_REQUEST")

    def test_turn_icon_bytes_do_not_break_nav_json(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
        payload = turn(120) + bytes([50, len(png)]) + png
        with tempfile.TemporaryDirectory() as tmp:
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: 1000)
            state_path = Path(tmp) / "nav.json"
            icon_path = Path(tmp) / "nav-icon.png"
            observed = service.handle({
                "cmd": "observe",
                "service": 0x10030,
                "payloadHex": payload.hex(),
                "now": 1100,
            })
            self.assertTrue(observed["ok"])
            self.assertEqual(observed["state"]["junctionImage"],
                             {"mime": "image/png", "bytes": len(png)})
            state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertTrue(state["active"])
            self.assertEqual(state["distanceToManeuverMeters"], 120)
            self.assertEqual(state["junctionImage"], {"mime": "image/png", "bytes": len(png)})
            self.assertTrue(icon_path.is_file())
            self.assertEqual(icon_path.read_bytes(), png)

            stopped = service.handle({
                "cmd": "observe",
                "service": 0x10030,
                "payloadHex": bytes([8, 3, 16, 2, 40, 0]).hex(),
                "now": 1200,
            })
            self.assertEqual(stopped["events"][0]["reason"], "nav_stopped")
            self.assertIsNone(stopped["state"]["junctionImage"])
            self.assertFalse(icon_path.exists(), "stale turn icon is removed on nav stop")


if __name__ == "__main__":
    unittest.main()

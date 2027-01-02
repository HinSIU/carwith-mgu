import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from navd import navd as navd_mod  # noqa: E402
from navd.navd import NavStateService  # noqa: E402


def nav_status(active):
    return bytes([8, 1, 18, 4, 8, 2, 16, active])


def turn(distance):
    return bytes([8, 2, 16, 4, 26, 4]) + b"Road" + bytes([32, 110, 40, distance])


def turn_mod(action, modifier, distance, road="Road"):
    encoded = road.encode("utf-8")
    return (bytes([8, action, 16, modifier, 26, len(encoded)]) + encoded +
            bytes([32, 110, 40, distance]))


def icon_payload(action=2, modifier=4, distance=120, seed=0):
    png = b"\x89PNG\r\n\x1a\n" + bytes([seed % 256]) * 8
    return turn_mod(action, modifier, distance) + bytes([50, len(png)]) + png


def read_state(tmp):
    return json.loads((Path(tmp) / "nav.json").read_text(encoding="utf-8"))


class NavdServiceTests(unittest.TestCase):
    def test_state_file_and_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: 1000)
            state_path = Path(tmp) / "nav.json"
            initial = read_state(tmp)
            self.assertFalse(initial["active"])
            self.assertEqual(initial["version"], 1)
            for key in ("held", "holdMode", "holdUntil", "sourceAgeMs"):
                self.assertIn(key, initial)
            self.assertFalse(initial["held"])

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
            self.assertTrue(read_state(tmp)["active"])

            status = service.handle({"cmd": "status", "now": 1200})
            self.assertTrue(status["ok"])
            self.assertEqual(status["state"]["roadName"], "Road")

            # age 6900 > stale 6000 -> held (moving 20 s) not cleared
            held = service.handle({"cmd": "tick", "now": 8000})
            self.assertEqual(held["events"][0]["event"], "hold")
            self.assertEqual(held["events"][0]["holdMode"], "moving")
            self.assertTrue(held["state"]["active"])
            self.assertTrue(held["state"]["stale"])
            self.assertTrue(held["state"]["held"])
            self.assertEqual(held["state"]["holdUntil"], 1100 + 20000)
            self.assertEqual(held["state"]["distanceToManeuverMeters"], 120)
            self.assertTrue(read_state(tmp)["held"])
            # held period ticks rewrite nav.json at most every ~1 s
            mtime0 = Path(tmp, "nav.json").stat().st_mtime_ns
            service.handle({"cmd": "tick", "now": 8200})
            self.assertEqual(Path(tmp, "nav.json").stat().st_mtime_ns, mtime0)
            service.handle({"cmd": "tick", "now": 9100})
            self.assertTrue(read_state(tmp)["held"])
            # expiry -> clear hold_expired
            stale = service.handle({"cmd": "tick", "now": 1100 + 20001})
            self.assertEqual(stale["events"][0]["reason"], "hold_expired")
            self.assertFalse(stale["state"]["active"])
            self.assertTrue(stale["state"]["stale"])
            self.assertFalse(stale["state"]["held"])

            service.handle({"cmd": "observe", "service": 0x10026, "payloadHex": nav_status(1).hex(), "now": 30000})
            cleared = service.handle({"cmd": "clear", "reason": "test_clear", "now": 30100})
            self.assertEqual(cleared["events"][0]["reason"], "test_clear")
            self.assertFalse(read_state(tmp)["active"])
            self.assertFalse(read_state(tmp)["held"])
            self.assertEqual(read_state(tmp)["holdUntil"], 0)
            self.assertEqual(service.handle({"cmd": "bogus"})["error"], "UNKNOWN_COMMAND")
            self.assertEqual(service.handle({"cmd": "observe", "service": 1, "payloadHex": "zz"})["error"],
                             "INVALID_OBSERVE_REQUEST")

    def test_hold_expiry_without_prior_held_tick(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: 1000)
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 1000})
            stale = service.handle({"cmd": "tick", "now": 1000 + 20001})
            self.assertEqual(stale["events"][0]["reason"], "stale_expired")
            self.assertFalse(stale["state"]["active"])

    def test_vehicle_speed_stopped_vs_moving_and_freshness(self):
        with tempfile.TemporaryDirectory() as tmp:
            vehicle = Path(tmp) / "vehicle.json"
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: 1000)
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 1000})
            # fresh vehicle speed 0 -> stopped hold 300 s (5 minutes, dynamic hold)
            vehicle.write_text(json.dumps({"speedKmh": 0, "updatedAt": 7900}), encoding="utf-8")
            held = service.handle({"cmd": "tick", "now": 8000})
            self.assertEqual(held["events"][0]["holdMode"], "stopped")
            self.assertEqual(held["state"]["holdUntil"], 1000 + 300000)
            self.assertEqual(held["state"]["holdBudgetMs"], 300000)
            self.assertTrue(read_state(tmp)["held"])
            # still held near 60 s (speed fresh at t=60000): 5 minute window
            vehicle.write_text(json.dumps({"speedKmh": 2, "updatedAt": 59900}), encoding="utf-8")
            still = service.handle({"cmd": "tick", "now": 60000})
            self.assertEqual(still["events"], [])
            self.assertTrue(still["state"]["held"])
            self.assertEqual(still["state"]["holdMode"], "stopped")
            # still held at age 300 s
            vehicle.write_text(json.dumps({"speedKmh": 2, "updatedAt": 300900}), encoding="utf-8")
            still2 = service.handle({"cmd": "tick", "now": 301000})
            self.assertEqual(still2["events"], [])
            self.assertTrue(still2["state"]["held"])
            # expiry beyond 300 s
            vehicle.write_text(json.dumps({"speedKmh": 2, "updatedAt": 301900}), encoding="utf-8")
            expired = service.handle({"cmd": "tick", "now": 301001})
            self.assertEqual(expired["events"][0]["reason"], "hold_expired")
            self.assertFalse(expired["state"]["active"])

            # moving speed (30 km/h) -> dynamic budget 100/(30/3.6)*1000*1.5+3000 = 21 s
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 100000})
            vehicle.write_text(json.dumps({"speedKmh": 30, "updatedAt": 106900}), encoding="utf-8")
            held = service.handle({"cmd": "tick", "now": 107000})
            self.assertEqual(held["events"][0]["holdMode"], "moving")
            self.assertEqual(held["state"]["holdUntil"], 100000 + 21000)
            self.assertEqual(held["state"]["holdBudgetMs"], 21000)
            self.assertEqual(service.handle({"cmd": "tick", "now": 121001})["events"][0]["reason"], "hold_expired")

            # stale vehicle updatedAt (>3000 ms) -> moving even if speed 0
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 200000})
            vehicle.write_text(json.dumps({"speedKmh": 0, "updatedAt": 207000 - 3001}), encoding="utf-8")
            held = service.handle({"cmd": "tick", "now": 207000})
            self.assertEqual(held["events"][0]["holdMode"], "moving")
            # corrupt JSON / non-numeric speed -> moving
            for bad in ("{bad json", json.dumps({"speedKmh": "fast", "updatedAt": 307000}),
                        json.dumps({"speedKmh": None, "updatedAt": 307000}),
                        json.dumps({"speedKmh": True, "updatedAt": 307000})):
                vehicle.write_text(bad, encoding="utf-8")
                service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 300000})
                held = service.handle({"cmd": "tick", "now": 307000})
                self.assertEqual(held["events"][0]["holdMode"], "moving", bad)
            # missing vehicle file -> moving
            vehicle.unlink()
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 400000})
            self.assertEqual(service.handle({"cmd": "tick", "now": 407000})["events"][0]["holdMode"], "moving")

    def test_no_vehicle_flag_always_moving(self):
        with tempfile.TemporaryDirectory() as tmp:
            vehicle = Path(tmp) / "vehicle.json"
            vehicle.write_text(json.dumps({"speedKmh": 0, "updatedAt": 7900}), encoding="utf-8")
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: 1000, no_vehicle=True)
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 1000})
            held = service.handle({"cmd": "tick", "now": 8000})
            self.assertEqual(held["events"][0]["holdMode"], "moving")
            self.assertEqual(held["state"]["holdUntil"], 1000 + 20000)

    def test_background_tick_thread_writes_hold_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = {"now": 1000}
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: clock["now"],
                                      hold_moving_ms=20000, tick_ms=20)
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 1000})
            clock["now"] = 8000
            service.start_background(20)
            try:
                deadline = time.time() + 2.0
                saw_held = False
                while time.time() < deadline:
                    try:
                        if read_state(tmp).get("held") is True:
                            saw_held = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.02)
                self.assertTrue(saw_held, "background tick thread enters held and writes nav.json")
                state = read_state(tmp)
                self.assertEqual(state["holdMode"], "moving")
                self.assertEqual(state["holdUntil"], 1000 + 20000)
                self.assertTrue(state["active"])
                # advance past hold limit: thread clears
                clock["now"] = 1000 + 20001
                deadline = time.time() + 2.0
                cleared = False
                while time.time() < deadline:
                    if read_state(tmp).get("active") is False and read_state(tmp).get("held") is False:
                        cleared = True
                        break
                    time.sleep(0.02)
                self.assertTrue(cleared, "background tick thread expires hold")
            finally:
                service.stop_background()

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
            import hashlib
            sha = hashlib.sha1(png).hexdigest()
            self.assertEqual(observed["state"]["junctionImage"],
                             {"mime": "image/png", "bytes": len(png), "sha1": sha})
            state = read_state(tmp)
            self.assertTrue(state["active"])
            self.assertEqual(state["distanceToManeuverMeters"], 120)
            self.assertEqual(state["junctionImage"], {"mime": "image/png", "bytes": len(png), "sha1": sha})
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

    def test_icon_archive_dedup_index_limits_and_disable(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "nav-icons"
            runtime = Path(tmp) / "run"
            service = NavStateService(runtime, stale_ms=6000, clock=lambda: 1000,
                                      icon_archive_dir=archive)
            service.handle({"cmd": "observe", "service": 0x10030,
                            "payloadHex": icon_payload(modifier=7, seed=1).hex(), "now": 1100})
            index = json.loads((archive / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index["version"], 1)
            self.assertEqual(len(index["entries"]), 1)
            entry = index["entries"][0]
            for key in ("modifier", "action", "bytes", "sha1", "ext", "file", "firstSeenAt", "lastSeenAt"):
                self.assertIn(key, entry)
            self.assertNotIn("roadName", entry)
            self.assertEqual(entry["modifier"], 7)
            self.assertEqual(entry["action"], 2)
            self.assertEqual(entry["ext"], "png")
            self.assertTrue(entry["file"].startswith("7-"))
            self.assertEqual(entry["firstSeenAt"], 1100)
            self.assertEqual(entry["lastSeenAt"], 1100)
            icon_file = archive / entry["file"]
            self.assertTrue(icon_file.is_file())
            self.assertEqual(len(icon_file.read_bytes()), entry["bytes"])
            self.assertEqual(len(entry["sha1"]), 40)
            # same icon bytes + modifier again: no duplicate, lastSeenAt updated
            service.handle({"cmd": "observe", "service": 0x10030,
                            "payloadHex": icon_payload(modifier=7, seed=1).hex(), "now": 1500})
            index2 = json.loads((archive / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(len(index2["entries"]), 1)
            self.assertEqual(index2["entries"][0]["firstSeenAt"], 1100)
            self.assertEqual(index2["entries"][0]["lastSeenAt"], 1500)
            # new bytes -> new entry; other modifier -> separate entry
            service.handle({"cmd": "observe", "service": 0x10030,
                            "payloadHex": icon_payload(modifier=7, seed=2).hex(), "now": 1600})
            service.handle({"cmd": "observe", "service": 0x10030,
                            "payloadHex": icon_payload(modifier=4, seed=2).hex(), "now": 1700})
            index3 = json.loads((archive / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(len(index3["entries"]), 3)
            self.assertTrue(any(e["modifier"] == 4 for e in index3["entries"]))
            # LRU rotation by max files (newest kept)
            old_max_files = navd_mod.ICON_ARCHIVE_MAX_FILES
            old_max_bytes = navd_mod.ICON_ARCHIVE_MAX_BYTES
            try:
                navd_mod.ICON_ARCHIVE_MAX_FILES = 2
                # touch seed=2 modifier 4 last so it is newest
                service.handle({"cmd": "observe", "service": 0x10030,
                                "payloadHex": icon_payload(modifier=4, seed=2).hex(), "now": 5000})
            finally:
                pass
            index4 = json.loads((archive / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(len(index4["entries"]), 2)
            kept_files = set(e["file"] for e in index4["entries"])
            on_disk = set(p.name for p in archive.iterdir() if p.name != "index.json")
            self.assertEqual(on_disk, kept_files)
            navd_mod.ICON_ARCHIVE_MAX_FILES = old_max_files
            # LRU by max total bytes: force a tiny budget -> only newest fits
            try:
                navd_mod.ICON_ARCHIVE_MAX_BYTES = 20
                service.handle({"cmd": "observe", "service": 0x10030,
                                "payloadHex": icon_payload(modifier=1, seed=3).hex(), "now": 6000})
            finally:
                navd_mod.ICON_ARCHIVE_MAX_BYTES = old_max_bytes
            index5 = json.loads((archive / "index.json").read_text(encoding="utf-8"))
            self.assertLessEqual(len(index5["entries"]), 1)
            if index5["entries"]:
                self.assertLessEqual(index5["entries"][0]["bytes"], 20)
            # disabled archive: no directory created
            archive2 = Path(tmp) / "nav-icons-off"
            runtime2 = Path(tmp) / "run2"
            service_off = NavStateService(runtime2, stale_ms=6000, clock=lambda: 1000,
                                          icon_archive_dir=None)
            service_off.handle({"cmd": "observe", "service": 0x10030,
                                "payloadHex": icon_payload(modifier=7, seed=1).hex(), "now": 1100})
            self.assertFalse(archive2.exists())
            self.assertTrue((runtime2 / "nav-icon.png").is_file())
            # archive failure must not break nav.json/nav-icon
            bad_archive = Path(tmp) / "not-a-dir"
            bad_archive.write_text("x", encoding="utf-8")
            runtime3 = Path(tmp) / "run3"
            service_bad = NavStateService(runtime3, stale_ms=6000, clock=lambda: 1000,
                                          icon_archive_dir=bad_archive)
            result = service_bad.handle({"cmd": "observe", "service": 0x10030,
                                         "payloadHex": icon_payload(modifier=7, seed=1).hex(), "now": 1100})
            self.assertTrue(result["ok"])
            self.assertTrue(read_state(runtime3)["active"])
            self.assertTrue((runtime3 / "nav-icon.png").is_file())

    def test_icon_file_content_dedupe_and_nav_json_sha1(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "run"
            service = NavStateService(runtime, stale_ms=6000, clock=lambda: 1000,
                                      icon_archive_dir=None)
            icon_path = runtime / "nav-icon.png"
            first = service.handle({"cmd": "observe", "service": 0x10030,
                                    "payloadHex": icon_payload(distance=120, seed=5).hex(), "now": 1100})
            self.assertTrue(first["ok"])
            sha_a = first["state"]["junctionImage"]["sha1"]
            st1 = read_state(runtime)
            self.assertEqual(st1["junctionImage"]["sha1"], sha_a)
            self.assertEqual(len(sha_a), 40)
            mtime1 = os.stat(icon_path).st_mtime_ns
            inode1 = os.stat(icon_path).st_ino
            # same icon bytes, different distance and later timestamp (fresh
            # state, not held): icon file is NOT rewritten (mtime unchanged)
            second = service.handle({"cmd": "observe", "service": 0x10030,
                                     "payloadHex": icon_payload(distance=80, seed=5).hex(), "now": 1500})
            self.assertEqual(second["state"]["distanceToManeuverMeters"], 80)
            self.assertEqual(second["state"]["junctionImage"]["sha1"], sha_a)
            self.assertEqual(read_state(runtime)["junctionImage"]["sha1"], sha_a)
            self.assertEqual(os.stat(icon_path).st_mtime_ns, mtime1,
                             "identical icon bytes must not rewrite nav-icon.png")
            self.assertEqual(icon_path.stat().st_ino, inode1)
            # same icon while held: still not rewritten
            service.handle({"cmd": "tick", "now": 1500 + 6001})
            self.assertTrue(read_state(runtime)["held"])
            self.assertEqual(os.stat(icon_path).st_mtime_ns, mtime1)
            # icon bytes change -> written, sha1 changes in nav.json
            third = service.handle({"cmd": "observe", "service": 0x10030,
                                    "payloadHex": icon_payload(distance=70, seed=6).hex(), "now": 12000})
            sha_b = third["state"]["junctionImage"]["sha1"]
            self.assertNotEqual(sha_b, sha_a)
            self.assertEqual(read_state(runtime)["junctionImage"]["sha1"], sha_b)
            self.assertEqual(icon_path.read_bytes(), b"\x89PNG\r\n\x1a\n" + bytes([6]) * 8)
            self.assertNotEqual(os.stat(icon_path).st_mtime_ns, mtime1)
            # icon file missing -> rewritten even if bytes match last icon
            icon_path.unlink()
            service.handle({"cmd": "observe", "service": 0x10030,
                            "payloadHex": icon_payload(distance=60, seed=6).hex(), "now": 12500})
            self.assertTrue(icon_path.is_file())
            self.assertEqual(icon_path.read_bytes(), b"\x89PNG\r\n\x1a\n" + bytes([6]) * 8)
            # no icon -> junctionImage null
            no_icon = service.handle({"cmd": "observe", "service": 0x10030,
                                      "payloadHex": turn(50).hex(), "now": 13000})
            self.assertIsNone(no_icon["state"]["junctionImage"])
            self.assertIsNone(read_state(runtime)["junctionImage"])

    def test_static_hold_mode_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            vehicle = Path(tmp) / "vehicle.json"
            service = NavStateService(Path(tmp), stale_ms=6000, clock=lambda: 1000,
                                      hold_mode="static", hold_stopped_ms=60000)
            service.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 1000})
            vehicle.write_text(json.dumps({"speedKmh": 0, "updatedAt": 7900}), encoding="utf-8")
            held = service.handle({"cmd": "tick", "now": 8000})
            self.assertEqual(held["state"]["holdUntil"], 1000 + 60000)
            self.assertEqual(held["state"]["holdBaseMode"], "static")
            expired = service.handle({"cmd": "tick", "now": 61001})
            self.assertEqual(expired["events"][0]["reason"], "hold_expired")
            # default dynamic: holdUntil persists in nav.json while held
            dyn_dir = Path(tmp) / "dyn"
            service2 = NavStateService(dyn_dir, stale_ms=6000, clock=lambda: 1000)
            service2.handle({"cmd": "observe", "service": 0x10030, "payloadHex": turn(120).hex(), "now": 1000})
            (dyn_dir / "vehicle.json").write_text(json.dumps({"speedKmh": 8, "updatedAt": 7900}), encoding="utf-8")
            held2 = service2.handle({"cmd": "tick", "now": 8000})
            self.assertEqual(held2["state"]["holdUntil"], 1000 + 70500)
            persisted = json.loads((Path(tmp) / "dyn" / "nav.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted["holdUntil"], 1000 + 70500)
            self.assertEqual(persisted["holdBudgetMs"], 70500)
            self.assertEqual(persisted["holdBaseMode"], "dynamic")

    def test_per_frame_commands_are_not_logged(self):
        # observe/tick/status are chatty per-frame commands: no journal log line
        self.assertFalse(navd_mod.should_log_command("observe"))
        self.assertFalse(navd_mod.should_log_command("tick"))
        self.assertFalse(navd_mod.should_log_command("status"))
        self.assertTrue(navd_mod.should_log_command("clear"))
        self.assertTrue(navd_mod.should_log_command("connect"))
        self.assertTrue(navd_mod.should_log_command(None))


if __name__ == "__main__":
    unittest.main()

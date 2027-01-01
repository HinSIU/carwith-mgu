import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(VISION_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import carwith_vision  # noqa: E402
import frame_source  # noqa: E402
import vision_fixtures as F  # noqa: E402

LANE_ROIS = str(VISION_DIR / "lane_rois.json")


class DummyEta:
    def __init__(self):
        self.process_calls = []
        self.inactive_calls = 0
        self.disabled_calls = 0
        self.failure_calls = []

    def process(self, frame, now_ms, nav_active=True, layout="full", state_confidence=0.9, display=None, nav=None):
        self.process_calls.append({"now": now_ms, "layout": layout, "seq": frame.seq})
        return {
            "version": 1, "source": "vision-ocr", "timestamp": now_ms, "updatedAt": now_ms,
            "active": True, "stale": False, "ageMs": 0, "layout": layout, "state": None,
            "roi": {"name": "F-full", "x": 6.8, "y": 78.5, "w": 35.9, "h": 18.8},
            "remainingMinutes": 13, "remainingKm": 8.6,
            "etaEpochSecond": int(now_ms // 1000) + 780, "etaText": "13分钟 · 8.6公里 · 00:00到达",
            "estimate": False, "confidence": 0.9,
            "checks": {"present": True, "format": True, "range": True, "continuity": True, "cross": True},
            "rejectReason": "", "frame": {"w": frame.w, "h": frame.h, "seq": frame.seq, "captureMs": frame.capture_ms},
        }

    def inactive_doc(self, now_ms, layout="unknown"):
        self.inactive_calls += 1
        return {"version": 1, "source": "vision-ocr", "timestamp": now_ms, "updatedAt": now_ms,
                "active": False, "stale": False, "ageMs": 0, "layout": layout, "state": None,
                "remainingMinutes": None, "remainingKm": None, "etaEpochSecond": None, "etaText": None,
                "estimate": False, "confidence": 0.0, "rejectReason": "nav_inactive"}

    def disabled_doc(self, now_ms, layout="unknown"):
        self.disabled_calls += 1
        return {"version": 1, "source": "vision-ocr", "timestamp": now_ms, "updatedAt": now_ms,
                "active": False, "stale": False, "ageMs": 0, "layout": layout, "state": None,
                "remainingMinutes": None, "remainingKm": None, "etaEpochSecond": None, "etaText": None,
                "estimate": False, "confidence": 0.0, "rejectReason": "disabled"}

    def failure_doc(self, now_ms, code, layout="unknown", frame_info=None):
        self.failure_calls.append(code)
        return {"version": 1, "source": "vision-ocr", "timestamp": now_ms, "updatedAt": now_ms,
                "active": False, "stale": False, "ageMs": 0, "layout": layout, "state": None,
                "remainingMinutes": None, "remainingKm": None, "etaEpochSecond": None, "etaText": None,
                "estimate": False, "confidence": 0.0, "rejectReason": code}


def nav_doc(now, active=True, stale=False, action=2, ts=None):
    return {
        "version": 1, "active": active, "stale": stale,
        "timestamp": now if ts is None else ts,
        "maneuver": {"actionCode": action, "modifierCode": 5, "roundaboutExit": 0},
        "distanceToManeuverMeters": 300, "segmentTotalMeters": 1000,
        "roadName": "东平大道",
    }


class VisionServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runtime = self.root / "run"
        self.runtime.mkdir()
        self.nav = self.root / "nav.json"
        self.display = self.root / "display.json"
        self.shm = self.root / "shm"
        self.clock = {"now": 1_700_000_000_000}
        self.capture_calls = []
        self.next_frames = []

    def tearDown(self):
        self.tmp.cleanup()

    def write_nav(self, **kw):
        self.nav.write_text(json.dumps(nav_doc(self.clock["now"], **kw)), encoding="utf-8")

    def write_display(self, hud=True, hudShowLanes=True, etaOnCluster=False, etaShowEstimate=False):
        self.display.write_text(json.dumps({
            "version": 1, "media": True, "panel": True, "xviewY": 22,
            "hud": hud, "hudProfile": "auto", "hudShowLanes": hudShowLanes, "hudGoalHint": True,
            "etaOnCluster": etaOnCluster, "etaShowEstimate": etaShowEstimate, "etaClusterY": 668,
        }), encoding="utf-8")

    def make_service(self, capture_fn=None, eta_processor=None, no_grab=False, calib_dir=None,
                     eta_rois_path=None, templates_path=None, config_path=None, eta_processor_override=None):
        if capture_fn is None:
            def capture_fn():
                self.capture_calls.append(self.clock["now"])
                if self.next_frames:
                    nxt = self.next_frames.pop(0)
                    if isinstance(nxt, Exception):
                        raise nxt
                    return nxt
                return F.build_lane_frame(seq=len(self.capture_calls))
        service = carwith_vision.VisionService(
            nav_path=str(self.nav), display_path=str(self.display),
            runtime_dir=str(self.runtime), shm_dir=str(self.shm),
            lane_rois_path=LANE_ROIS, eta_rois_path=eta_rois_path, templates_path=templates_path,
            templates_override=None, config_path=config_path,
            capture_fn=capture_fn, clock=lambda: self.clock["now"],
            eta_processor=eta_processor, no_grab=no_grab, calib_dir=calib_dir,
        )
        return service

    def read_json(self, name):
        return json.loads((self.runtime / name).read_text(encoding="utf-8"))

    def test_one_frame_per_2s_shared_between_lanes_and_eta(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 1)
        self.clock["now"] += 1000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 1, "throttled inside 2s")
        self.clock["now"] += 1000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2, "second capture at +2s")
        self.clock["now"] += 1500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2)
        self.clock["now"] += 500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 3)
        # lanes and ETA both consumed each shared frame
        self.assertEqual(len(eta.process_calls), 3, "ETA uses the same frame, no extra capture")
        v = self.read_json("vision.json")
        self.assertEqual(v["frames"], 3)
        self.assertEqual(v["captures"], 3)
        self.assertEqual(v["laneRuns"], 3)
        self.assertEqual(v["etaRuns"], 3)
        self.assertEqual(v["captures"], len(self.capture_calls))

    def test_only_eta_enabled_still_one_frame_per_2s(self):
        self.write_display(hud=False, hudShowLanes=False, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        svc.tick(self.clock["now"])
        self.clock["now"] += 2000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2, "ETA-only still captures 1/2s")
        self.assertEqual(len(eta.process_calls), 2)
        self.assertFalse((self.runtime / "lanes.json").exists(), "lanes not written when disabled")

    def test_both_disabled_no_capture(self):
        self.write_display(hud=False, hudShowLanes=True, etaOnCluster=False)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        for _ in range(4):
            svc.tick(self.clock["now"])
            self.clock["now"] += 2000
            self.write_nav(active=True)
        self.assertEqual(len(self.capture_calls), 0)
        self.assertEqual(len(eta.process_calls), 0)
        v = self.read_json("vision.json")
        self.assertTrue(v["navActive"])
        self.assertFalse(v["shouldCapture"])
        self.assertEqual(v["frames"], 0)
        # hud on but hudShowLanes=false and eta off -> also no capture
        self.write_display(hud=True, hudShowLanes=False, etaOnCluster=False)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 0)

    def test_no_grab_flag_never_captures(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta, no_grab=True)
        svc.tick(self.clock["now"])
        self.clock["now"] += 3000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 0)
        self.assertEqual(self.read_json("vision.json")["frames"], 0)

    def test_nav_inactive_no_capture_and_single_inactive_write(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=False)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 0, "no frame when nav inactive")
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["rejectReason"], "nav_inactive")
        self.assertFalse(lanes["active"])
        self.assertIsNone(lanes["state"])
        self.assertEqual(lanes["lanes"], [])
        self.assertEqual(lanes["profile"], "nav-only")
        self.assertEqual(lanes["mapContext"], None)
        self.assertTrue(lanes["navActive"] is False)
        eta_doc = self.read_json("eta.json")
        self.assertEqual(eta_doc["rejectReason"], "nav_inactive")
        self.assertFalse(eta_doc["active"])
        self.assertEqual(eta.inactive_calls, 1)
        stat = (self.runtime / "lanes.json").stat().st_mtime_ns
        self.clock["now"] += 500
        svc.tick(self.clock["now"])
        self.clock["now"] += 500
        svc.tick(self.clock["now"])
        self.assertEqual(eta.inactive_calls, 1, "inactive written once on state change")
        self.assertEqual((self.runtime / "lanes.json").stat().st_mtime_ns, stat, "no rewrite while inactive")
        self.assertEqual(len(self.capture_calls), 0)

    def test_nav_end_writes_inactive_on_next_poll(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        # two captures -> layout full
        for _ in range(2):
            self.write_nav(active=True)
            svc.tick(self.clock["now"])
            self.clock["now"] += 2000
        self.assertGreaterEqual(len(self.capture_calls), 2)
        lanes = self.read_json("lanes.json")
        self.assertTrue(lanes["navActive"])
        self.assertGreaterEqual(lanes["stableFrames"], 1)
        # nav ends: next 250ms poll writes inactive once, no new capture
        self.write_nav(active=False)
        svc.tick(self.clock["now"])
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["rejectReason"], "nav_inactive")
        self.assertFalse(lanes["active"])
        self.assertFalse(lanes["displayable"])
        self.assertEqual(lanes["lanes"], [])
        self.assertIsNone(lanes["state"])
        self.assertEqual(self.read_json("eta.json")["rejectReason"], "nav_inactive")
        before = len(self.capture_calls)
        self.clock["now"] += 250
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), before)

    def test_action3_and_stale_and_old_ts_are_non_nav(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=False)
        svc = self.make_service()
        for kwargs in ({"action": 3}, {"stale": True}, {"ts": self.clock["now"] - 8000}, {"active": False}):
            self.clock["now"] += 100
            self.write_nav(**kwargs)
            svc.tick(self.clock["now"])
            self.assertEqual(len(self.capture_calls), 0, str(kwargs))
            doc = self.read_json("lanes.json")
            self.assertEqual(doc["rejectReason"], "nav_inactive")
        # missing / corrupt nav.json
        self.nav.write_text("{bad", encoding="utf-8")
        self.clock["now"] += 100
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 0)

    def test_capture_failure_backoff_and_recovery(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        eta = DummyEta()
        self.next_frames = [frame_source.CaptureError("capture_failed", "rc=1"),
                            frame_source.CaptureError("capture_failed", "timeout"),
                            F.build_lane_frame(), F.build_lane_frame()]
        svc = self.make_service(eta_processor=eta)
        t0 = self.clock["now"]
        self.write_nav(active=True)
        svc.tick(t0)
        self.assertEqual(len(self.capture_calls), 1)
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["rejectReason"], "capture_failed")
        self.assertFalse(lanes["active"])
        self.assertFalse(lanes["displayable"])
        self.assertEqual(lanes["lanes"], [])
        self.assertEqual(eta.failure_calls, ["capture_failed"])
        v = self.read_json("vision.json")
        self.assertEqual(v["failStreak"], 1)
        self.assertEqual(v["backoffMs"], 3000)
        self.assertIn("capture_failed", v["lastError"])
        self.assertLessEqual(len(v["lastError"]), 200)
        # inside 3 s backoff: no new capture attempt
        self.clock["now"] = t0 + 2000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.clock["now"] = t0 + 2900
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 1)
        # after 3 s backoff -> second failure, backoff 10 s
        self.clock["now"] = t0 + 3000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2)
        v = self.read_json("vision.json")
        self.assertEqual(v["failStreak"], 2)
        self.assertEqual(v["backoffMs"], 10000)
        self.clock["now"] = t0 + 9000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2, "still inside 10 s backoff")
        # after 10 s: success resets streak/backoff
        self.clock["now"] = t0 + 13000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 3)
        v = self.read_json("vision.json")
        self.assertEqual(v["failStreak"], 0)
        self.assertEqual(v["backoffMs"], 0)
        self.assertEqual(v["lastError"], "")
        self.assertEqual(v["grabberAlive"], True)

    def test_grabber_missing_code(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=False)
        self.next_frames = [frame_source.CaptureError("grabber_missing", "/usr/bin/winston-grabber")]
        svc = self.make_service()
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["rejectReason"], "grabber_missing")
        v = self.read_json("vision.json")
        self.assertIn("grabber_missing", v["lastError"])
        self.assertFalse(v["grabberAlive"])

    def test_bad_capture_size_is_capture_failed(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=False)
        self.next_frames = [b"\x00" * 1234]
        svc = self.make_service()
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["rejectReason"], "capture_failed")

    def test_atomic_writes_schema_and_no_frame_file(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        for i in range(4):
            self.write_nav(active=True)
            svc.tick(self.clock["now"])
            self.clock["now"] += 2000
        svc.run_once(self.clock["now"])
        leftovers = [p.name for p in self.runtime.iterdir() if ".tmp" in p.name]
        self.assertEqual(leftovers, [], "atomic writes leave no temp files")
        # frame is only shared in memory; no frame file in shm dir
        if self.shm.exists():
            self.assertFalse((self.shm / "center.rgb").exists())
        lanes = self.read_json("lanes.json")
        for key in ("version", "profile", "source", "timestamp", "updatedAt", "ageMs", "stale",
                    "active", "state", "layout", "navActive", "displayable", "displayReason",
                    "rejectReason", "stateConfidence", "confidence", "confidenceThreshold",
                    "stableFrames", "highlightAdopted", "recommendedLaneIndex", "app", "side",
                    "roi", "lanes", "quality", "mapContext", "frame", "laneHeld", "reason"):
            self.assertIn(key, lanes)
        self.assertEqual(lanes["version"], 2)
        self.assertEqual(lanes["profile"], "nav-only")
        self.assertEqual(lanes["mapContext"], None)
        self.assertIn(lanes["state"], ("S1", None))
        vision = self.read_json("vision.json")
        self.assertEqual(vision["version"], 1)
        for key in ("version", "updatedAt", "lastError", "navActive", "captureMs", "frames",
                    "captures", "failStreak", "backoffMs", "layout", "stateConfidence",
                    "eta", "lane", "configErrors", "layoutSeam", "calib"):
            self.assertIn(key, vision)
        self.assertLessEqual(len(vision["lastError"]), 200)
        eta_doc = self.read_json("eta.json")
        self.assertEqual(eta_doc["version"], 1)

    def test_full_pipeline_lanes_confirm_after_three_captures(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=False)
        svc = self.make_service()
        docs = []
        for _ in range(3):
            self.write_nav(active=True)
            svc.tick(self.clock["now"])
            docs.append(self.read_json("lanes.json"))
            self.clock["now"] += 2000
        # frame 1: layout unknown -> reject; frame 2: layout full, lanes pending unstable
        self.assertFalse(docs[0]["active"])
        self.assertEqual(docs[0]["rejectReason"], "layout_unknown")
        self.assertFalse(docs[1]["active"])
        self.assertEqual(docs[1]["layout"], "full")
        self.assertEqual(docs[1]["rejectReason"], "unstable")
        self.assertTrue(docs[2]["active"], docs[2].get("rejectReason"))
        self.assertEqual(docs[2]["state"], "S1")
        self.assertEqual(docs[2]["layout"], "full")
        self.assertEqual(docs[2]["stableFrames"], 2)
        self.assertEqual(len(docs[2]["lanes"]), 6)
        self.assertEqual(docs[2]["roi"]["name"], "laneFullCard")
        self.assertEqual(docs[2]["displayReason"], "nav_lane")
        self.assertTrue(docs[2]["displayable"])
        self.assertEqual(docs[2]["navActive"], True)

    def test_display_consumer_disabled_writes_disabled_once(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.clock["now"] += 2000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(eta.process_calls), 2)
        # turn both consumers off while nav is still active
        self.write_display(hud=True, hudShowLanes=False, etaOnCluster=False)
        self.clock["now"] += 500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(self.read_json("lanes.json")["rejectReason"], "disabled")
        self.assertEqual(self.read_json("eta.json")["rejectReason"], "disabled")
        self.assertEqual(eta.disabled_calls, 1)
        n = len(self.capture_calls)
        self.clock["now"] += 3000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), n, "no capture when both consumers off")
        self.assertEqual(eta.disabled_calls, 1, "disabled written once")

    def test_vision_json_diagnostics_eta_lane_config(self):
        VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        # blank lane card, no ETA text -> failures with real detail/roiPx
        blank = F.build_lane_frame(blank_card=True)
        svc = self.make_service(
            capture_fn=lambda: blank,
            eta_rois_path=str(VISION_DIR / "eta_rois.json"),
            templates_path=str(VISION_DIR / "eta_templates.json"),
            config_path=None)
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.clock["now"] += 2000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        v = self.read_json("vision.json")
        self.assertEqual(v["configErrors"], [])
        self.assertIsNone(v["layoutSeam"])
        eta = v["eta"]
        self.assertTrue(eta["templatesLoaded"])
        self.assertEqual(eta["templatesError"], "")
        self.assertTrue(eta["templatesSource"].endswith("eta_templates.json"))
        self.assertIn("full lines=0", eta["lastDetail"])
        self.assertIsInstance(eta["lastDiag"], dict)
        self.assertEqual(eta["lastDiag"]["stage"], "line_spans")
        self.assertIn("lines", eta["lastDiag"])
        lane = v["lane"]
        self.assertIn("no foreground", lane["lastDetail"])
        self.assertEqual(lane["roiPx"], {"x": 115, "y": 112, "w": 691, "h": 108})
        eta_doc = self.read_json("eta.json")
        self.assertEqual(eta_doc["rejectReason"], "ocr_missing")
        self.assertIn("detail", eta_doc)
        self.assertIn("diagnostics", eta_doc)
        self.assertEqual(eta_doc["diagnostics"]["stage"], "line_spans")

    def test_calib_dir_writes_once_after_first_capture(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        calib = self.root / "calib-out"
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta, calib_dir=str(calib))
        self.write_nav(active=True)
        t0 = self.clock["now"]
        svc.tick(t0)
        self.assertEqual(len(self.capture_calls), 1)
        self.assertTrue((calib / "calib.json").is_file())
        self.assertTrue((calib / "lane-laneFullCard.png").is_file())
        v = self.read_json("vision.json")
        self.assertEqual(v["calib"]["lastRunAt"], t0)
        self.assertIn("calib.json", v["calib"]["files"])
        self.assertTrue(any(f.startswith("lane-") for f in v["calib"]["files"]))
        calib_doc = json.loads((calib / "calib.json").read_text(encoding="utf-8"))
        self.assertEqual(calib_doc["frame"]["w"], 1920)
        self.assertIn("lane", calib_doc)
        self.assertIn("eta", calib_doc)
        # auto-off after the first successful capture
        self.clock["now"] += 2000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2)
        v2 = self.read_json("vision.json")
        self.assertEqual(v2["calib"]["lastRunAt"], t0, "calib dump runs only once")

    def test_parse_display_and_nav_helper(self):
        self.assertEqual(carwith_vision.parse_display({"display": {"hud": True, "etaOnCluster": True}}),
                         {"hud": True, "hudShowLanes": True, "etaOnCluster": True, "etaShowEstimate": False})
        now = 100000
        self.assertTrue(carwith_vision.nav_active_now(nav_doc(now, ts=now - 100), now))
        self.assertFalse(carwith_vision.nav_active_now(nav_doc(now, ts=now - 7001), now))
        self.assertFalse(carwith_vision.nav_active_now(nav_doc(now, ts=now - 100, action=3), now))
        self.assertFalse(carwith_vision.nav_active_now(nav_doc(now, ts=now - 100, stale=True), now))
        self.assertFalse(carwith_vision.nav_active_now({"active": True, "stale": False, "maneuver": {"actionCode": 2}, "timestamp": "x"}, now))
        self.assertFalse(carwith_vision.nav_active_now(None, now))


if __name__ == "__main__":
    unittest.main()

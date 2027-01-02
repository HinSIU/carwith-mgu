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
import vision_rois  # noqa: E402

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


def blank_variant(i):
    """Blank lane card frame with one varying pixel outside every ROI.

    The pixel sits on a 64x36 gate sampling centre (row 0, column 2..29) so the
    downsampled frame fingerprint changes while lane/ETA analysis is unaffected.
    """
    b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
    roi = F.roi_px("laneFullCard")
    b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
    gx = 2 + (i % 28)
    b.set_pixel(int((gx + 0.5) * 1920 / 64), int(0.5 * 720 / 36), (240, 240, 240))
    return b.frame(seq=i)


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

    def default_config(self):
        cfg = self.root / "default-vision-config.json"
        if not cfg.exists():
            cfg.write_text(json.dumps({"calib": {"autoDump": False}}), encoding="utf-8")
        return str(cfg)

    def make_service(self, capture_fn=None, eta_processor=None, no_grab=False, calib_dir=None,
                     eta_rois_path=None, templates_path=None, config_path=None, eta_processor_override=None,
                     capture_interval_ms=None):
        if config_path is None:
            config_path = self.default_config()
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
            **({"capture_interval_ms": capture_interval_ms} if capture_interval_ms is not None else {})
        )
        return service

    def read_json(self, name):
        return json.loads((self.runtime / name).read_text(encoding="utf-8"))

    def write_config(self, path, doc):
        path.write_text(json.dumps(doc), encoding="utf-8")
        st = path.stat()
        os.utime(str(path), ns=(st.st_atime_ns + 1_000_000, st.st_mtime_ns + 1_000_000))

    def test_one_frame_per_2s_shared_between_lanes_and_eta(self):
        # default capture interval is now 2500 ms; identical frames hit the
        # repeat fast path after the lane result is settled and ETA runs every
        # 2 analyzed frames (frame 1 only here).
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        t0 = self.clock["now"]
        svc.tick(t0)
        self.assertEqual(len(self.capture_calls), 1)
        self.clock["now"] += 1000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 1, "throttled inside 2.5s")
        self.clock["now"] += 1500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2, "second capture at +2.5s")
        self.clock["now"] += 1500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2)
        self.clock["now"] += 1000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 3, "third capture at +5.0s")
        # lanes and ETA both consume the same captured frame (no extra capture)
        # frame1: layout unknown + lane unstable; eta runs (count 0 % 2 == 0)
        # frame2: layout full + lane confirmed; eta skipped (1 % 2 != 0)
        # frame3: full process (ETA ran under layout unknown before, not settled):
        #         lane stays confirmed, eta runs again (count 2 % 2 == 0)
        self.assertEqual(len(eta.process_calls), 2)
        v = self.read_json("vision.json")
        self.assertEqual(v["frames"], 3)
        self.assertEqual(v["captures"], 3)
        self.assertEqual(v["laneRuns"], 3)
        self.assertEqual(v["etaRuns"], 2)
        self.assertEqual(v["etaSkips"], 1)
        self.assertEqual(v["framesRepeated"], 0)
        self.assertEqual(v["captures"], len(self.capture_calls))
        self.assertEqual(v["captureIntervalMs"], 2500)
        lanes = self.read_json("lanes.json")
        self.assertTrue(lanes["displayable"])
        self.assertEqual(lanes["timestamp"], self.clock["now"])
        self.assertEqual(lanes["frame"]["capturedAt"], self.clock["now"])
        eta_doc = self.read_json("eta.json")
        self.assertTrue(eta_doc["active"])
        self.assertEqual(eta_doc["timestamp"], self.clock["now"])

    def test_only_eta_enabled_still_one_frame_per_2s(self):
        self.write_display(hud=False, hudShowLanes=False, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        svc.tick(self.clock["now"])
        self.clock["now"] += 2500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2, "ETA-only still captures 1/2.5s")
        # eta every 2 frames: frame1 OCR, frame2 skipped
        self.assertEqual(len(eta.process_calls), 1)
        v = self.read_json("vision.json")
        self.assertEqual(v["etaRuns"], 1)
        self.assertEqual(v["etaSkips"], 1)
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
            self.clock["now"] += 2500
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
            self.clock["now"] += 2500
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
        self.clock["now"] += 2500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(eta.process_calls), 1, "eta every 2 frames: frame 1 OCR, frame 2 skipped")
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
        t0 = self.clock["now"]
        # tick0: layout unknown (ETA fails layout); tick1: ETA skipped (every 2);
        # tick2: layout full, ETA runs -> full lines=0
        for i in range(3):
            self.clock["now"] = t0 + i * 2500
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
        self.clock["now"] += 2500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2)
        v2 = self.read_json("vision.json")
        self.assertEqual(v2["calib"]["lastRunAt"], t0, "calib dump runs only once")

    def test_default_config_auto_calib_off_and_no_full_thumb(self):
        self.assertFalse(carwith_vision.DEFAULT_CALIB_CONFIG["autoDump"])
        self.assertFalse(carwith_vision.DEFAULT_CALIB_CONFIG["includeFullThumb"])
        self.assertFalse(vision_rois.DEFAULT_CALIB_CONFIG["autoDump"])
        self.assertFalse(vision_rois.DEFAULT_CALIB_CONFIG["includeFullThumb"])
        self.assertEqual(vision_rois.DEFAULT_ETA_CONFIG["everyFrames"], 2)
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta, config_path=None)
        self.assertFalse(svc.calib_cfg["autoDump"])
        self.assertEqual(svc.eta_every_frames, 2)
        self.assertEqual(carwith_vision.CAPTURE_INTERVAL_MS, 2500)
        svc.tick(self.clock["now"])
        v = self.read_json("vision.json")
        self.assertFalse(v["autoCalib"]["enabled"])
        self.assertEqual(v["etaEveryFrames"], 2)

    def test_gate_blocks_wrong_screens_and_clears_after_two_failures(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        wrong = F.build_wrong_applist_frame(seq=4)
        seq = [F.build_lane_frame(seq=1), F.build_lane_frame(seq=2), F.build_lane_frame(seq=3),
               wrong, wrong,
               F.build_lane_frame(seq=6), F.build_lane_frame(seq=7), F.build_lane_frame(seq=8)]
        state = {"i": 0}

        def cap():
            self.capture_calls.append(self.clock["now"])
            fr = seq[min(state["i"], len(seq) - 1)]
            state["i"] += 1
            return fr

        svc = self.make_service(capture_fn=cap, eta_processor=eta)
        t0 = self.clock["now"]

        def tick_at(offset):
            self.clock["now"] = t0 + offset
            self.write_nav(active=True)
            svc.tick(self.clock["now"])

        tick_at(0)      # frame1: layout unknown, lane unstable, ETA OCR (frame 0 % 2)
        tick_at(2500)   # frame2: layout full, lane confirmed, ETA skipped (frame 1 % 2)
        tick_at(5000)   # frame3: ETA under layout full (count 2), results now settled
        lanes_before = self.read_json("lanes.json")
        self.assertTrue(lanes_before["displayable"])
        self.assertEqual(lanes_before["timestamp"], t0 + 5000)
        eta_before = self.read_json("eta.json")
        self.assertTrue(eta_before["active"])
        v2 = self.read_json("vision.json")
        self.assertEqual(v2["laneRuns"], 3)
        self.assertEqual(v2["etaRuns"], 2)
        self.assertEqual(v2["framesRepeated"], 0)
        self.assertTrue(v2["screenGate"]["ok"])
        bad_before = v2["badStreak"]
        # 1st wrong-screen frame: gate fails, valid outputs are kept (anti-flicker)
        tick_at(7500)
        v3 = self.read_json("vision.json")
        self.assertFalse(v3["screenGate"]["ok"])
        self.assertEqual(v3["screenGate"]["reason"], "not_nav_screen")
        self.assertTrue(v3["screenGate"]["changed"])
        self.assertEqual(v3["gateFails"], 1)
        self.assertEqual(v3["layout"], "unknown")
        self.assertIsNone(v3["layoutSeam"])
        self.assertEqual(v3["badStreak"], bad_before, "gate fail never counts in badStreak")
        self.assertEqual(v3["autoCalib"]["dumps"], 0)
        lanes_keep = self.read_json("lanes.json")
        self.assertTrue(lanes_keep["displayable"], "single gate failure keeps valid lanes")
        self.assertEqual(lanes_keep["timestamp"], lanes_before["timestamp"])
        self.assertEqual(self.read_json("eta.json")["timestamp"], eta_before["timestamp"])
        eta_calls_before = len(eta.process_calls)
        # 2nd consecutive wrong frame: valid outputs cleared with gate reject
        tick_at(10000)
        v4 = self.read_json("vision.json")
        self.assertEqual(v4["gateFails"], 2)
        self.assertFalse(v4["screenGate"]["changed"], "same wrong frame -> changed false")
        lanes_clear = self.read_json("lanes.json")
        self.assertFalse(lanes_clear["active"])
        self.assertFalse(lanes_clear["displayable"])
        self.assertEqual(lanes_clear["rejectReason"], "not_nav_screen")
        self.assertEqual(lanes_clear["rejectStage"], "gate")
        self.assertIsNone(lanes_clear["state"])
        self.assertEqual(lanes_clear["layout"], "unknown")
        self.assertIn("screen gate", lanes_clear["detail"])
        self.assertEqual(lanes_clear["lanes"], [])
        eta_clear = self.read_json("eta.json")
        self.assertFalse(eta_clear["active"])
        self.assertEqual(eta_clear["rejectReason"], "not_nav_screen")
        self.assertEqual(eta_clear["diagnostics"]["stage"], "gate")
        self.assertEqual(eta_clear["layout"], "unknown")
        self.assertIsNone(eta_clear["state"])
        self.assertEqual(len(eta.process_calls), eta_calls_before, "gate never runs ETA OCR")
        self.assertEqual(v4["badStreak"], bad_before)
        self.assertEqual(v4["laneRuns"], 3)
        # wrong screen never voted the layout/seam; recovery needs fresh votes/confirms
        tick_at(12500)  # frame6: valid screen again -> layout vote 1 (unknown)
        v5 = self.read_json("vision.json")
        self.assertTrue(v5["screenGate"]["ok"])
        self.assertTrue(v5["screenGate"]["changed"])
        self.assertEqual(v5["layout"], "unknown")
        lanes5 = self.read_json("lanes.json")
        self.assertFalse(lanes5["displayable"])
        self.assertEqual(lanes5["rejectReason"], "layout_unknown")
        tick_at(15000)  # frame7: layout vote 2 -> full, lane pending 1 -> unstable
        lanes6 = self.read_json("lanes.json")
        self.assertEqual(lanes6["layout"], "full")
        self.assertFalse(lanes6["displayable"])
        tick_at(17500)  # frame8: identical but not settled -> full process -> confirmed
        lanes7 = self.read_json("lanes.json")
        self.assertTrue(lanes7["displayable"], lanes7.get("rejectReason"))
        self.assertEqual(lanes7["state"], "S1")

    def test_gate_reject_first_frame_and_no_auto_dump(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        out = self.root / "gate-auto-calib"
        cfg = self.root / "gate-auto.json"
        cfg.write_text(json.dumps({"calib": {"autoDump": True, "outDir": str(out),
                                             "minIntervalMs": 1000, "includeFullThumb": False}}),
                       encoding="utf-8")
        eta = DummyEta()
        svc = self.make_service(
            capture_fn=lambda: F.build_wrong_parking_frame(),
            eta_processor=eta, config_path=str(cfg))
        t0 = self.clock["now"]
        for i in range(6):
            self.clock["now"] = t0 + i * 2500
            self.write_nav(active=True)
            svc.tick(self.clock["now"])
        v = self.read_json("vision.json")
        self.assertTrue(v["autoCalib"]["enabled"])
        self.assertEqual(v["autoCalib"]["dumps"], 0, "gate failures never trigger auto calib")
        self.assertFalse(out.exists())
        self.assertEqual(v["badStreak"], 0)
        self.assertEqual(v["gateFails"], 6)
        self.assertEqual(v["framesSkipped"], 6)
        self.assertEqual(v["laneRuns"], 0)
        self.assertEqual(v["etaRuns"], 0)
        self.assertEqual(len(eta.process_calls), 0)
        self.assertFalse(v["screenGate"]["ok"])
        self.assertEqual(v["screenGate"]["reason"], "not_nav_screen")
        self.assertFalse(v["screenGate"]["changed"], "identical wrong frame: changed false")
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["rejectReason"], "not_nav_screen")
        self.assertEqual(lanes["rejectStage"], "gate")
        self.assertEqual(lanes["rejectReason"], "not_nav_screen")
        self.assertFalse(lanes["displayable"])
        eta_doc = self.read_json("eta.json")
        self.assertEqual(eta_doc["rejectReason"], "not_nav_screen")
        self.assertEqual(eta_doc["diagnostics"]["stage"], "gate")
        self.assertEqual(v["eta"]["lastStage"], "gate")

    def test_repeated_frame_fast_path_refreshes_only_timestamps(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        state = {"i": 0}

        def cap():
            self.capture_calls.append(self.clock["now"])
            state["i"] += 1
            # identical frames 1..4, then changed frame 5 (spray far outside the lane ROI)
            return F.build_lane_frame(seq=state["i"], draw_spray=(state["i"] >= 5))

        svc = self.make_service(capture_fn=cap, eta_processor=eta)
        t0 = self.clock["now"]
        for i in range(5):
            self.clock["now"] = t0 + i * 2500
            self.write_nav(active=True)
            svc.tick(self.clock["now"])
            if i == 2:
                self.assertTrue(self.read_json("lanes.json")["displayable"])
                lanes_ref = self.read_json("lanes.json")
        v = self.read_json("vision.json")
        # captures: 1 unstable, 2 confirmed, 3 settled (ETA run under full layout),
        # 4 identical -> repeat fast path, 5 changed -> full process
        self.assertEqual(len(self.capture_calls), 5)
        self.assertEqual(v["laneRuns"], 4)
        self.assertEqual(v["framesRepeated"], 1)
        self.assertEqual(v["etaRuns"], 2)
        self.assertEqual(v["etaSkips"], 2)
        self.assertEqual(len(eta.process_calls), 2)
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["timestamp"], t0 + 4 * 2500, "repeat frame refreshes timestamp")
        self.assertEqual(lanes["frame"]["capturedAt"], t0 + 4 * 2500)
        self.assertEqual(lanes["lanes"], lanes_ref["lanes"], "values preserved on repeat")
        self.assertEqual(lanes["roi"], lanes_ref["roi"])
        self.assertTrue(lanes["displayable"])
        self.assertFalse(lanes["stale"])
        self.assertEqual(lanes["ageMs"], 0)
        eta_doc = self.read_json("eta.json")
        self.assertTrue(eta_doc["active"])
        # capture4 (repeat) refreshed the stored ETA doc; capture5 skipped ETA OCR
        self.assertEqual(eta_doc["timestamp"], t0 + 3 * 2500)
        # values identical to the last ETA OCR result
        self.assertEqual(eta_doc["remainingMinutes"], 13)
        self.assertEqual(v["screenGate"]["changed"], True)  # last capture was changed
        self.assertEqual(v["screenGate"]["reason"], "unknown")

    def test_eta_every_frames_config_cadence(self):
        def run(every_cfg, n=4):
            self.write_display(hud=False, hudShowLanes=False, etaOnCluster=True)
            self.write_nav(active=True)
            eta = DummyEta()
            cfg = self.root / ("eta-every-%d.json" % every_cfg)
            cfg.write_text(json.dumps({"calib": {"autoDump": False},
                                       "eta": {"everyFrames": every_cfg}}), encoding="utf-8")
            state = {"i": 0}

            def cap():
                self.capture_calls.append(self.clock["now"])
                state["i"] += 1
                return F.build_lane_frame(seq=state["i"], draw_spray=(state["i"] % 2 == 1))

            svc = self.make_service(capture_fn=cap, eta_processor=eta, config_path=str(cfg))
            t0 = self.clock["now"]
            stamps = []
            for i in range(n):
                self.clock["now"] = t0 + i * 2500
                self.write_nav(active=True)
                svc.tick(self.clock["now"])
                stamps.append(self.read_json("eta.json").get("timestamp") if (self.runtime / "eta.json").exists() else None)
            v = self.read_json("vision.json")
            return svc, eta, v, stamps

        # default every 2 frames: ETA OCR on analyzed frames 0 and 2
        svc, eta, v, stamps = run(2)
        self.assertEqual(v["etaEveryFrames"], 2)
        self.assertEqual(len(eta.process_calls), 2)
        self.assertEqual(v["etaRuns"], 2)
        self.assertEqual(v["etaSkips"], 2)
        t0 = self.clock["now"] - 3 * 2500
        self.assertEqual(stamps[0], t0)
        self.assertEqual(stamps[1], t0, "non-ETA frame keeps previous eta.json untouched")
        self.assertEqual(stamps[2], t0 + 2 * 2500)
        self.assertEqual(stamps[3], t0 + 2 * 2500)
        # every frame (no repeat frames since the frame changes)
        svc, eta, v, stamps = run(1)
        self.assertEqual(v["etaEveryFrames"], 1)
        self.assertEqual(len(eta.process_calls), 4)
        self.assertEqual(v["etaRuns"], 4)
        self.assertEqual(v["etaSkips"], 0)
        # every 4 frames
        svc, eta, v, stamps = run(4, n=5)
        self.assertEqual(v["etaEveryFrames"], 4)
        self.assertEqual(len(eta.process_calls), 2)
        self.assertEqual(v["etaRuns"], 2)
        self.assertEqual(v["etaSkips"], 3)
        # invalid value ignored and reported
        self.write_config(self.root / "eta-every-bad.json", {"eta": {"everyFrames": 9}, "calib": {"autoDump": False}})
        self.write_display(hud=False, hudShowLanes=False, etaOnCluster=True)
        self.write_nav(active=True)
        eta_bad = DummyEta()
        svc_bad = self.make_service(eta_processor=eta_bad, config_path=str(self.root / "eta-every-bad.json"))
        self.assertEqual(svc_bad.eta_every_frames, 2)
        v_bad = json.loads((self.runtime / "vision.json").read_text(encoding="utf-8")) if (self.runtime / "vision.json").exists() else None
        svc_bad.tick(self.clock["now"])
        v_bad = self.read_json("vision.json")
        self.assertTrue(any("eta.everyFrames" in e for e in v_bad["configErrors"]))

    def test_adaptive_interval_aimd(self):
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=False)
        self.write_nav(active=True)
        slow = {"on": True}

        def cap():
            self.capture_calls.append(self.clock["now"])
            if slow["on"]:
                self.clock["now"] += 2000  # simulate a 2 s slow capture/processing tick
            return F.build_lane_frame(seq=len(self.capture_calls))

        svc = self.make_service(capture_fn=cap)
        t0 = self.clock["now"]
        svc.tick(t0)
        v = self.read_json("vision.json")
        self.assertGreaterEqual(v["lastProcMs"], 1500)
        self.assertEqual(v["baseCaptureIntervalMs"], 2500)
        self.assertEqual(v["captureIntervalMs"], 5000, "slow tick doubles the interval")
        slow["on"] = False
        captured_at = self.clock["now"]  # t0 + 2000
        # throttled inside the 5 s adaptive interval
        self.clock["now"] = captured_at + 2500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 1)
        self.assertEqual(self.read_json("vision.json")["framesSkipped"], 1)
        # 5 s after the last capture: fast tick halves the interval back to 2500
        self.clock["now"] = captured_at + 5000
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2)
        v2 = self.read_json("vision.json")
        self.assertEqual(v2["captureIntervalMs"], 2500)
        # now throttled at 2.5 s again
        self.clock["now"] = captured_at + 7499
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 2)
        self.clock["now"] = captured_at + 7500
        self.write_nav(active=True)
        svc.tick(self.clock["now"])
        self.assertEqual(len(self.capture_calls), 3)
        self.assertEqual(self.read_json("vision.json")["captureIntervalMs"], 2500)

    def test_eta_roi_not_text_guard_in_service(self):
        VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
        self.write_display(hud=False, hudShowLanes=False, etaOnCluster=True)
        self.write_nav(active=True)
        svc = self.make_service(
            capture_fn=lambda: F.build_speckle_eta_frame(),
            eta_processor=None,
            eta_rois_path=str(VISION_DIR / "eta_rois.json"),
            templates_path=str(VISION_DIR / "eta_templates.json"),
        )
        self.assertIsNotNone(svc.eta)
        t0 = self.clock["now"]
        # frame1: layout unknown (ETA fails layout); frame2: ETA skipped (every 2);
        # frame3: ETA runs under layout full -> guard rejects roi_not_text
        for i in range(3):
            self.clock["now"] = t0 + i * 2500
            self.write_nav(active=True)
            svc.tick(self.clock["now"])
        eta_doc = self.read_json("eta.json")
        self.assertFalse(eta_doc["active"])
        self.assertEqual(eta_doc["rejectReason"], "roi_not_text")
        diag = eta_doc["diagnostics"]
        self.assertEqual(diag["stage"], "guard")
        self.assertTrue(diag["guard"])
        self.assertGreater(diag["maskRatio"], 0.25)
        self.assertIn("maskRatio", diag)
        self.assertIn("maxCompRatio", diag)
        self.assertIn("guard", diag)
        self.assertIn("max comp", eta_doc["detail"])
        v = self.read_json("vision.json")
        self.assertEqual(v["eta"]["lastStage"], "guard")
        self.assertEqual(v["badStreak"], 0, "roi_not_text is not counted in badStreak")
        self.assertEqual(v["etaRuns"], 2)
        self.assertFalse((self.runtime / "lanes.json").exists(), "lanes disabled")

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


class VisionTimestampHoldConfigCalibTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runtime = self.root / "run"
        self.runtime.mkdir()
        self.nav = self.root / "nav.json"
        self.display = self.root / "display.json"
        self.shm = self.root / "shm"
        self.clock = {"now": 1_700_000_000_000}

    def tearDown(self):
        self.tmp.cleanup()

    def write_nav_doc(self, doc):
        self.nav.write_text(json.dumps(doc), encoding="utf-8")

    def write_nav(self, **kw):
        doc = {
            "version": 1, "active": True, "stale": False, "timestamp": self.clock["now"],
            "maneuver": {"actionCode": 2, "modifierCode": 5, "roundaboutExit": 0},
            "distanceToManeuverMeters": 300, "segmentTotalMeters": 1000, "roadName": "东平大道",
        }
        doc.update(kw)
        self.write_nav_doc(doc)

    def write_display(self, hud=True, hudShowLanes=True, etaOnCluster=True):
        self.display.write_text(json.dumps({
            "version": 1, "media": True, "panel": True, "xviewY": 22,
            "hud": hud, "hudProfile": "auto", "hudShowLanes": hudShowLanes, "hudGoalHint": True,
            "etaOnCluster": etaOnCluster, "etaShowEstimate": False, "etaClusterY": 668,
        }), encoding="utf-8")

    def default_config(self):
        cfg = self.root / "default-vision-config.json"
        if not cfg.exists():
            cfg.write_text(json.dumps({"calib": {"autoDump": False}}), encoding="utf-8")
        return str(cfg)

    def make_service(self, capture_fn=None, eta_processor=None, config_path=None, extra=None,
                     eta_rois_path=None, templates_path=None):
        if config_path is None:
            config_path = self.default_config()
        if capture_fn is None:
            def capture_fn():
                return F.build_lane_frame(seq=1)
        kwargs = dict(
            nav_path=str(self.nav), display_path=str(self.display),
            runtime_dir=str(self.runtime), shm_dir=str(self.shm),
            lane_rois_path=LANE_ROIS, eta_rois_path=eta_rois_path, templates_path=templates_path,
            templates_override=None, config_path=config_path,
            capture_fn=capture_fn, clock=lambda: self.clock["now"],
            eta_processor=eta_processor, no_grab=False, calib_dir=None,
        )
        if extra:
            kwargs.update(extra)
        return carwith_vision.VisionService(**kwargs)

    def read_json(self, name):
        return json.loads((self.runtime / name).read_text(encoding="utf-8"))

    def write_config(self, path, doc):
        path.write_text(json.dumps(doc), encoding="utf-8")
        # bump mtime explicitly so nanosecond-resolution checks see the change
        st = path.stat()
        os.utime(str(path), ns=(st.st_atime_ns + 1_000_000, st.st_mtime_ns + 1_000_000))

    def test_captured_at_processed_at_proc_ms_and_vision_timing(self):
        self.write_display()
        self.write_nav()
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        t0 = self.clock["now"]
        svc.tick(t0)
        lanes = self.read_json("lanes.json")
        self.assertEqual(lanes["timestamp"], t0)
        self.assertEqual(lanes["capturedAt"], t0)
        self.assertEqual(lanes["processedAt"], t0)
        self.assertEqual(lanes["updatedAt"], t0)
        self.assertIn("procMs", lanes)
        self.assertEqual(lanes["frame"]["capturedAt"], t0)
        self.assertEqual(lanes["frame"]["processedAt"], t0)
        self.assertIn("procMs", lanes["frame"])
        eta_doc = self.read_json("eta.json")
        self.assertEqual(eta_doc["timestamp"], t0)
        self.assertEqual(eta_doc["capturedAt"], t0)
        self.assertEqual(eta_doc["processedAt"], t0)
        self.assertEqual(eta_doc["updatedAt"], t0)
        self.assertIn("procMs", eta_doc)
        self.assertEqual(eta_doc["frame"]["capturedAt"], t0)
        v = self.read_json("vision.json")
        for key in ("lastProcMs", "avgProcMs", "captureIntervalMs", "navHeld",
                    "screenGate", "procHistogram", "framesRepeated", "gateFails",
                    "etaEveryFrames", "baseCaptureIntervalMs"):
            self.assertIn(key, v)
        self.assertEqual(v["captureIntervalMs"], 2500)
        self.assertEqual(v["baseCaptureIntervalMs"], 2500)
        self.assertEqual(v["etaEveryFrames"], 2)
        self.assertEqual(v["lastCaptureAt"], t0)
        self.assertGreaterEqual(v["lastProcMs"], 0)
        self.assertGreaterEqual(v["avgProcMs"], 0)
        self.assertIn("p50", v["procHistogram"])
        self.assertIn("p95", v["procHistogram"])
        self.assertIn("recent", v["procHistogram"])
        self.assertTrue(v["screenGate"]["ok"])
        self.assertEqual(v["screenGate"]["reason"], "unknown")
        self.assertTrue(v["screenGate"]["changed"])
        self.assertIn("hash", v["screenGate"])
        self.assertIn("features", v["screenGate"])
        self.assertIn("lastStage", v["eta"])
        # lane processing time exposed in vision.json.lane.lastProcMs
        self.assertIn("lastProcMs", v["lane"])
        # progress: processedAt > capturedAt is reflected in procMs/updatedAt
        self.clock["now"] = t0 + 2500
        self.write_nav()
        svc.tick(t0 + 2500)
        v2 = self.read_json("vision.json")
        self.assertGreaterEqual(v2["avgProcMs"], 0)
        self.assertEqual(v2["frames"], 2)

    def test_held_nav_does_not_capture_and_outputs_age_out(self):
        self.write_display()
        # nav source silent 30 s but held (stopped hold 60 s)
        t0 = self.clock["now"]
        held_doc = {
            "version": 1, "active": True, "stale": True, "held": True, "holdMode": "stopped",
            "holdUntil": t0 + 30000, "sourceAgeMs": 30000, "timestamp": t0 - 30000,
            "maneuver": {"actionCode": 2, "modifierCode": 5, "roundaboutExit": 0},
            "distanceToManeuverMeters": 300, "segmentTotalMeters": 1000, "roadName": "东平大道",
        }
        self.write_nav_doc(held_doc)
        eta = DummyEta()
        calls = []

        def cap():
            calls.append(self.clock["now"])
            return F.build_lane_frame(seq=len(calls))

        svc = self.make_service(capture_fn=cap, eta_processor=eta)
        svc.tick(t0)
        self.assertEqual(len(calls), 0, "held nav does not capture")
        self.assertEqual(len(eta.process_calls), 0, "held nav does not run ETA OCR")
        v = self.read_json("vision.json")
        self.assertTrue(v["navActive"])
        self.assertTrue(v["navHeld"])
        self.assertEqual(v["holdMode"], "stopped")
        self.assertGreater(v["holdRemainingMs"], 0)
        self.assertFalse(v["shouldCapture"])
        # no lanes.json / eta.json overwrite while held: previous results age out
        self.assertFalse((self.runtime / "lanes.json").exists())
        self.assertFalse((self.runtime / "eta.json").exists())
        self.clock["now"] = t0 + 2500
        svc.tick(self.clock["now"])
        self.assertEqual(len(calls), 0)
        self.assertEqual(len(eta.process_calls), 0)
        self.assertFalse((self.runtime / "lanes.json").exists())
        # hold expires (holdUntil <= now) -> inactive, no capture, one inactive doc
        self.clock["now"] = t0 + 30001
        self.write_nav_doc(dict(held_doc, holdUntil=t0 + 30000, sourceAgeMs=60001))
        svc.tick(t0 + 30001)
        self.assertEqual(len(eta.process_calls), 0, "expired hold is nav_inactive: no capture")
        v = self.read_json("vision.json")
        self.assertFalse(v["navActive"])
        self.assertFalse(v["navHeld"])
        self.assertEqual(self.read_json("lanes.json")["rejectReason"], "nav_inactive")
        self.assertEqual(eta.inactive_calls, 1)
        # v0.11.5: held age 250 s is inside the 300 s hard max -> still active (held)
        self.clock["now"] = t0 + 40000
        self.write_nav_doc(dict(held_doc, holdUntil=t0 + 900000, sourceAgeMs=250000,
                                timestamp=t0 + 40000 - 250000))
        svc.tick(t0 + 40000)
        v = self.read_json("vision.json")
        self.assertTrue(v["navActive"])
        self.assertTrue(v["navHeld"])
        self.assertEqual(len(calls), 0, "held inside 300 s hard max still does not capture")
        # held beyond hard max age 300 s is inactive even with future holdUntil
        self.clock["now"] = t0 + 40000
        self.write_nav_doc(dict(held_doc, holdUntil=t0 + 900000, sourceAgeMs=400000,
                                timestamp=t0 + 40000 - 400000))
        svc.tick(t0 + 40000)
        self.assertFalse(self.read_json("vision.json")["navActive"])
        self.assertEqual(len(calls), 0)

    def test_held_after_fresh_keeps_last_docs_until_age_out(self):
        # fresh nav first: lanes + eta produced; then source goes silent (held):
        # no capture, docs are not rewritten (age grows naturally); HUD/ETA hide
        # by their own max-age gates.
        self.write_display()
        t0 = self.clock["now"]
        self.write_nav()
        eta = DummyEta()
        calls = []

        def cap():
            calls.append(self.clock["now"])
            return F.build_lane_frame(seq=len(calls))

        svc = self.make_service(capture_fn=cap, eta_processor=eta)
        for i in range(4):
            self.clock["now"] = t0 + i * 2500
            self.write_nav()
            svc.tick(self.clock["now"])
        # capture3 confirmed lanes + ETA under layout full; capture4 repeat
        self.assertEqual(len(calls), 4)
        lanes0 = self.read_json("lanes.json")
        self.assertTrue(lanes0["displayable"])
        eta0 = self.read_json("eta.json")
        self.assertTrue(eta0["active"])
        self.assertEqual(len(eta.process_calls), 2)
        captures_before = len(calls)
        # source silent 30 s, held 60 s
        held_doc = {
            "version": 1, "active": True, "stale": True, "held": True, "holdMode": "stopped",
            "holdUntil": t0 + 60000, "sourceAgeMs": 30000, "timestamp": t0 + 5000 - 30000,
            "maneuver": {"actionCode": 2, "modifierCode": 5, "roundaboutExit": 0},
            "distanceToManeuverMeters": 300, "segmentTotalMeters": 1000, "roadName": "东平大道",
        }
        self.write_nav_doc(held_doc)
        for i in range(3):
            self.clock["now"] = t0 + 7500 + i * 2500
            svc.tick(self.clock["now"])
        self.assertEqual(len(calls), captures_before, "held: no capture")
        self.assertEqual(len(eta.process_calls), 2, "held: no ETA OCR")
        lanes1 = self.read_json("lanes.json")
        self.assertEqual(lanes1["timestamp"], lanes0["timestamp"], "held: lanes.json untouched (ages out)")
        self.assertEqual(self.read_json("eta.json")["timestamp"], eta0["timestamp"])
        v = self.read_json("vision.json")
        self.assertTrue(v["navHeld"])
        self.assertFalse(v["shouldCapture"])

    def test_eta_every_frames_dynamic_for_slow_capture_interval(self):
        # default 2.5 s capture interval: configured eta.everyFrames applies (2)
        self.write_display(hud=True, hudShowLanes=True, etaOnCluster=True)
        self.write_nav(active=True)
        eta = DummyEta()
        svc = self.make_service(eta_processor=eta)
        t0 = self.clock["now"]
        for i in range(2):
            self.clock["now"] = t0 + i * 2500
            self.write_nav(active=True)
            svc.tick(self.clock["now"])
        v = self.read_json("vision.json")
        self.assertEqual(v["etaEveryFrames"], 2)
        self.assertEqual(v["etaEveryFramesEffective"], 2)
        self.assertEqual(len(eta.process_calls), 1)
        self.assertEqual(v["etaSkips"], 1)
        # captureIntervalMs >= 4500 -> ETA runs every analyzed frame (effective 1)
        cfg = self.root / "slow-vision-config.json"
        cfg.write_text(json.dumps({"calib": {"autoDump": False}, "eta": {"everyFrames": 3}}),
                       encoding="utf-8")
        eta2 = DummyEta()
        svc2 = self.make_service(eta_processor=eta2, config_path=str(cfg),
                                 extra={"capture_interval_ms": 5000})
        for i in range(3):
            self.clock["now"] = t0 + i * 5000
            self.write_nav(active=True)
            svc2.tick(self.clock["now"])
        v2 = self.read_json("vision.json")
        self.assertEqual(v2["etaEveryFrames"], 3, "configured value kept")
        self.assertEqual(v2["etaEveryFramesEffective"], 1, "dynamic 1 for slow capture interval")
        self.assertEqual(len(eta2.process_calls), 3, "ETA processed on every captured frame")
        self.assertEqual(v2["etaSkips"], 0)
        # service-level helper thresholds
        self.assertEqual(svc2._eta_every_effective(), 1)
        svc2.capture_interval_ms = 3000
        svc2.current_interval_ms = 3000
        self.assertEqual(svc2._eta_every_effective(), 3)
        svc2.current_interval_ms = 6000  # adaptive AIMD ceiling reached -> every frame
        self.assertEqual(svc2._eta_every_effective(), 1)

    def test_config_hot_reload_and_invalid_keeps_old_values(self):
        cfg = self.root / "vision-config.json"
        self.write_config(cfg, {
            "eta": {"nccMin": 0.90, "filterNoise": True},
            "lane": {"rimMode": "strip", "dualBg": True},
            "calib": {"autoDump": False},
        })
        self.write_display()
        self.write_nav()
        svc = self.make_service(
            config_path=str(cfg),
            eta_rois_path=str(VISION_DIR / "eta_rois.json"),
            templates_path=str(VISION_DIR / "eta_templates.json"),
        )
        self.assertAlmostEqual(svc.eta.ncc_min, 0.90)
        self.assertEqual(svc.recognizer.analyze_opts["rimMode"], "strip")
        svc.tick(self.clock["now"])
        self.assertEqual(self.read_json("vision.json")["configErrors"], [])
        # change config (mtime/size) -> applied on next tick
        self.write_config(cfg, {
            "eta": {"nccMin": 0.85, "filterNoise": False, "segmentMode": "projection",
                    "charGapMergePx": 1.5, "valleyRatio": 0.2, "multiThreshold": True},
            "lane": {"rimMode": "reject", "dualBg": False, "clipToSeam": False, "rimWidthFrac": 0.4},
            "rois": {"laneFullCard": {"x": 7.0, "y": 16.0, "w": 30.0, "h": 14.0}},
            "calib": {"autoDump": False},
        })
        self.clock["now"] += 1000
        svc.tick(self.clock["now"])
        self.assertAlmostEqual(svc.eta.ncc_min, 0.85)
        self.assertFalse(svc.eta.filter_noise)
        self.assertEqual(svc.eta.segment_mode, "projection")
        self.assertEqual(svc.eta.char_gap_merge_px, 1.5)
        self.assertEqual(svc.eta.valley_ratio, 0.2)
        self.assertTrue(svc.eta.multi_threshold)
        self.assertEqual(svc.recognizer.analyze_opts["rimMode"], "reject")
        self.assertEqual(svc.recognizer.analyze_opts["dualBg"], False)
        self.assertEqual(svc.recognizer.analyze_opts["clipToSeam"], False)
        self.assertEqual(svc.recognizer.analyze_opts["rimWidthFrac"], 0.4)
        lane_roi = [r for r in svc.recognizer.rois if r["name"] == "laneFullCard"][0]
        self.assertEqual(lane_roi["x"], 7.0)
        self.assertEqual(self.read_json("vision.json")["configErrors"], [])
        # invalid config: old effective values retained, errors reported in vision.json
        self.write_config(cfg, {
            "eta": {"nccMin": 5, "segmentMode": "bogus"},
            "lane": {"rimMode": "nope", "dualBg": "x"},
            "calib": {"maxEntries": "many"},
        })
        self.clock["now"] += 1000
        svc.tick(self.clock["now"])
        self.assertAlmostEqual(svc.eta.ncc_min, 0.85, "invalid nccMin keeps previous value")
        self.assertEqual(svc.eta.segment_mode, "projection", "invalid segmentMode keeps previous value")
        self.assertEqual(svc.recognizer.analyze_opts["rimMode"], "reject")
        self.assertEqual(svc.recognizer.analyze_opts["dualBg"], False)
        errs = self.read_json("vision.json")["configErrors"]
        self.assertTrue(any("eta.nccMin" in e for e in errs))
        self.assertTrue(any("eta.segmentMode" in e for e in errs))
        self.assertTrue(any("lane.rimMode" in e for e in errs))
        self.assertTrue(any("lane.dualBg" in e for e in errs))
        self.assertTrue(any("calib.maxEntries" in e for e in errs))
        # config file appearing later is picked up (initial missing -> created)
        cfg2 = self.root / "late-config.json"
        svc2 = self.make_service(config_path=str(cfg2))
        self.assertEqual(svc2.recognizer.analyze_opts["rimMode"], "strip")
        self.write_config(cfg2, {"lane": {"rimMode": "reject"}, "calib": {"autoDump": False}})
        svc2.tick(self.clock["now"])
        self.assertEqual(svc2.recognizer.analyze_opts["rimMode"], "reject")

    def make_auto_config(self, out_dir, **calib_over):
        cfg = self.root / ("auto-%d.json" % len(list(self.root.glob("auto-*.json"))))
        calib = {
            "autoDump": True, "outDir": str(out_dir), "minIntervalMs": 1000,
            "maxEntries": 6, "maxTotalBytes": 12582912,
            "includeFullThumb": True, "includeFullHd": False, "includeMasks": True,
        }
        calib.update(calib_over)
        # eta.everyFrames=1 keeps ETA failing on every capture so the lane+eta
        # auto-calib trigger is exercised deterministically
        self.write_config(cfg, {"calib": calib, "eta": {"everyFrames": 1}})
        return str(cfg)

    def test_auto_calib_dump_trigger_content_and_interval(self):
        self.write_display()
        self.write_nav()
        out = self.root / "calib-auto"
        cfg = self.make_auto_config(out, minIntervalMs=60000)
        state = {"i": 0}

        def cap():
            # variant blank frames (one pixel changes far outside every ROI) so
            # each capture is a changed frame and reaches the full analysis path
            state["i"] += 1
            return blank_variant(state["i"])

        svc = self.make_service(
            capture_fn=cap, config_path=cfg,
            eta_rois_path=str(VISION_DIR / "eta_rois.json"),
            templates_path=str(VISION_DIR / "eta_templates.json"),
        )
        t0 = self.clock["now"]
        svc.tick(t0)
        self.assertFalse(out.exists(), "no dump after a single failed capture")
        self.clock["now"] = t0 + 2500
        self.write_nav()
        svc.tick(t0 + 2500)
        self.assertTrue(out.is_dir())
        dirs = [p for p in out.iterdir() if p.is_dir()]
        self.assertEqual(len(dirs), 1)
        dump = dirs[0]
        self.assertTrue(dump.name.endswith("-full-lane_eta"), dump.name)
        files = sorted(p.name for p in dump.iterdir())
        self.assertIn("calib.json", files)
        self.assertIn("lane-laneFullCard.png", files)
        self.assertIn("eta-F-full.png", files)
        self.assertIn("eta-F-split.png", files)
        self.assertIn("eta-mask-F-full.png", files)
        self.assertTrue(any(n.startswith("full-") and n.endswith(".png") and "hd" not in n for n in files))
        self.assertFalse(any("full-hd" in n for n in files), "full-hd default off")
        calib_doc = json.loads((dump / "calib.json").read_text(encoding="utf-8"))
        self.assertEqual(calib_doc["version"], 2)
        self.assertEqual(calib_doc["trigger"], "lane_eta")
        self.assertEqual(calib_doc["layout"], "full")
        self.assertIn("processedAt", calib_doc)
        self.assertIn("procMs", calib_doc)
        self.assertIn("nav", calib_doc)
        self.assertNotIn("roadName", calib_doc["nav"])
        self.assertEqual(calib_doc["layout"], "full")
        v = self.read_json("vision.json")
        self.assertEqual(v["badStreak"], 0, "bad streak resets after a dump")
        self.assertEqual(v["calib"]["trigger"], "lane_eta")
        self.assertEqual(v["calib"]["lastRunAt"], t0 + 2500)
        self.assertEqual(Path(v["calib"]["lastDir"]), dump)
        self.assertIn("calib.json", v["calib"]["files"])
        self.assertEqual(v["autoCalib"]["dumps"], 1)
        self.assertEqual(v["autoCalib"]["lastRunAt"], t0 + 2500)
        # more failed captures inside minInterval 60 s: no further dump
        for i in (2, 3, 4, 5):
            self.clock["now"] = t0 + i * 2500
            self.write_nav()
            svc.tick(self.clock["now"])
        self.assertEqual(len([p for p in out.iterdir() if p.is_dir()]), 1,
                         "minIntervalMs suppresses repeated dumps")
        self.assertEqual(self.read_json("vision.json")["autoCalib"]["dumps"], 1)
        # hot-reload minIntervalMs down -> next bad capture triggers a new dump
        cfg2 = self.make_auto_config(out, minIntervalMs=1000)
        svc.config_path = cfg2
        for i in (6, 7):
            self.clock["now"] = t0 + i * 2500
            self.write_nav()
            svc.tick(self.clock["now"])
        dirs = [p for p in out.iterdir() if p.is_dir()]
        self.assertEqual(len(dirs), 2)
        self.assertEqual(self.read_json("vision.json")["autoCalib"]["dumps"], 2)

    def test_auto_calib_rotation_limits_and_options(self):
        self.write_display()
        self.write_nav()
        out = self.root / "calib-rotate"
        cfg = self.make_auto_config(out, minIntervalMs=1000, maxEntries=2)
        state = {"i": 0}

        def cap():
            state["i"] += 1
            return blank_variant(state["i"])

        svc = self.make_service(
            capture_fn=cap, config_path=cfg,
            eta_rois_path=str(VISION_DIR / "eta_rois.json"),
            templates_path=str(VISION_DIR / "eta_templates.json"),
        )
        t0 = self.clock["now"]
        for i in range(6):
            self.clock["now"] = t0 + i * 2500
            self.write_nav()
            svc.tick(self.clock["now"])
        dirs = sorted(p.name for p in out.iterdir() if p.is_dir())
        self.assertEqual(len(dirs), 2, "maxEntries=2 keeps only the newest 2 dumps")
        self.assertGreaterEqual(self.read_json("vision.json")["autoCalib"]["dumps"], 3)
        # dumps triggered on captures 2, 4, 6 -> timestamps t0+2500, +7500, +12500; newest 2 kept
        self.assertEqual(dirs, sorted([time_utc(t0 + 7500) + "-full-lane_eta",
                                       time_utc(t0 + 12500) + "-full-lane_eta"]))
        # option overrides: no thumb/masks, full-hd on
        out2 = self.root / "calib-opts"
        cfg2 = self.make_auto_config(out2, minIntervalMs=1000, includeFullThumb=False,
                                     includeFullHd=True, includeMasks=False)
        state2 = {"i": 0}

        def cap2():
            state2["i"] += 1
            return blank_variant(state2["i"])

        svc2 = self.make_service(
            capture_fn=cap2, config_path=str(cfg2),
            eta_rois_path=str(VISION_DIR / "eta_rois.json"),
            templates_path=str(VISION_DIR / "eta_templates.json"),
        )
        for i in range(2):
            self.clock["now"] = t0 + 100000 + i * 2500
            self.write_nav()
            svc2.tick(self.clock["now"])
        dump = [p for p in out2.iterdir() if p.is_dir()][0]
        files = sorted(p.name for p in dump.iterdir())
        self.assertFalse(any(n.startswith("full-") and "hd" not in n for n in files), "includeFullThumb=false skips thumb")
        self.assertTrue(any(n.startswith("full-hd-") for n in files), "includeFullHd=true writes full-res PNG")
        self.assertFalse(any(n.startswith("eta-mask-") for n in files), "includeMasks=false skips masks")

    def test_auto_calib_disabled_by_config(self):
        self.write_display()
        self.write_nav()
        out = self.root / "calib-off"
        cfg = self.make_auto_config(out, autoDump=False)
        svc = self.make_service(
            capture_fn=lambda: F.build_lane_frame(blank_card=True), config_path=cfg,
            eta_rois_path=str(VISION_DIR / "eta_rois.json"),
            templates_path=str(VISION_DIR / "eta_templates.json"),
        )
        t0 = self.clock["now"]
        for i in range(4):
            self.clock["now"] = t0 + i * 2500
            self.write_nav()
            svc.tick(self.clock["now"])
        self.assertFalse(out.exists(), "autoDump=false never writes calib dumps")
        v = self.read_json("vision.json")
        self.assertFalse(v["autoCalib"]["enabled"])
        self.assertEqual(v["autoCalib"]["dumps"], 0)


def time_utc(ms):
    import time
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime(ms / 1000.0))


if __name__ == "__main__":
    unittest.main()

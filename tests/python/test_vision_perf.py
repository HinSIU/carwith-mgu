import json
import statistics
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(VISION_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import carwith_vision  # noqa: E402
import eta_ocr  # noqa: E402
import vision_gate  # noqa: E402
import vision_lanes  # noqa: E402
import vision_fixtures as F  # noqa: E402

# Single-tick (lane + ETA on one shared 1920x720 frame) synthetic benchmark.
# Target: <= 1.2 s per tick on the head unit; this test reports median of 5.
BUDGET_MS = 1200.0


def build_perf_frame():
    b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
    roi = F.roi_px("laneFullCard")
    b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
    F._draw_lane_cells_inside(
        b, roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"],
        ["uturn_left", "left", "straight", "straight", "straight", "right"],
        ["optional", "optional", "highlight", "optional", "optional", "optional"],
        cell_w=64, cell_h=56)
    eta_roi = F.eta_roi_px("F-full")
    b.fill_rect(eta_roi["x"], eta_roi["y"], eta_roi["x"] + eta_roi["w"],
                eta_roi["y"] + eta_roi["h"], (26, 28, 34))
    x0 = eta_roi["x"] + 16
    F.draw_eta_text(b, x0, eta_roi["y"] + 14, "13分钟 8.6公里", fg=(240, 244, 248), bg=(20, 22, 26))
    F.draw_eta_text(b, x0, eta_roi["y"] + 66, "下午1:02到达", fg=(240, 244, 248), bg=(20, 22, 26))
    return b.frame(seq=1, capture_ms=80)


class VisionPerfTests(unittest.TestCase):
    def test_single_tick_lane_plus_eta_under_budget(self):
        frame = build_perf_frame()
        rec = vision_lanes.LaneRecognizer(str(VISION_DIR / "lane_rois.json"))
        eta = eta_ocr.EtaProcessor(str(VISION_DIR / "eta_rois.json"),
                                   str(VISION_DIR / "eta_templates.json"))
        now = 1798790000000
        # warmup (template caches, etc.)
        rec.process(frame, now, True, "full", 0.9)
        eta.process(frame, now, True, "full", 0.9, {}, None)
        totals = []
        lanes = []
        etas = []
        for i in range(5):
            t0 = time.perf_counter()
            d_lane = rec.process(frame, now + (i + 1) * 1000, True, "full", 0.9)
            t1 = time.perf_counter()
            d_eta = eta.process(frame, now + (i + 1) * 1000, True, "full", 0.9, {}, None)
            t2 = time.perf_counter()
            lanes.append((t1 - t0) * 1000.0)
            etas.append((t2 - t1) * 1000.0)
            totals.append((t2 - t0) * 1000.0)
            self.assertTrue(d_lane["active"], d_lane.get("rejectReason"))
            self.assertIn(d_eta.get("rejectReason"), ("", "cross", "continuity"))
        median_total = statistics.median(totals)
        print("vision perf: lane median %.1f ms, eta median %.1f ms, tick median %.1f ms (budget %.0f ms)" % (
            statistics.median(lanes), statistics.median(etas), median_total, BUDGET_MS))
        self.assertLessEqual(median_total, BUDGET_MS,
                             "single tick lane+eta %.1f ms > %.0f ms" % (median_total, BUDGET_MS))

    def test_screen_gate_is_cheap(self):
        frame = build_perf_frame()
        gate = vision_gate.screen_gate(frame)
        self.assertTrue(gate["ok"])
        times = []
        for _ in range(5):
            t0 = time.perf_counter()
            vision_gate.screen_gate(frame)
            times.append((time.perf_counter() - t0) * 1000.0)
        med = statistics.median(times)
        print("vision perf: screen gate median %.2f ms" % med)
        self.assertLess(med, 60.0, "screen gate %.1f ms too expensive" % med)

    def test_repeat_frame_tick_skips_heavy_work(self):
        frame = build_perf_frame()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root / "run"
            runtime.mkdir()
            nav = root / "nav.json"
            disp = root / "display.json"
            clock = {"now": 1798790000000}
            disp.write_text(json.dumps({"hud": True, "hudShowLanes": True, "etaOnCluster": True}), encoding="utf-8")

            def write_nav():
                nav.write_text(json.dumps({
                    "version": 1, "active": True, "stale": False, "timestamp": clock["now"],
                    "maneuver": {"actionCode": 2, "modifierCode": 5, "roundaboutExit": 0},
                    "distanceToManeuverMeters": 300, "segmentTotalMeters": 1000, "roadName": "东平大道",
                }), encoding="utf-8")

            svc = carwith_vision.VisionService(
                nav_path=str(nav), display_path=str(disp), runtime_dir=str(runtime),
                shm_dir=str(root / "shm"), lane_rois_path=str(VISION_DIR / "lane_rois.json"),
                eta_rois_path=str(VISION_DIR / "eta_rois.json"),
                templates_path=str(VISION_DIR / "eta_templates.json"),
                config_path=None, capture_fn=lambda: frame, clock=lambda: clock["now"],
                eta_processor=None)
            t0 = clock["now"]
            for i in range(4):
                clock["now"] = t0 + i * 2500
                write_nav()
                svc.tick(clock["now"])
            v = json.loads((runtime / "vision.json").read_text(encoding="utf-8"))
            self.assertTrue(v["screenGate"]["ok"])
            self.assertGreaterEqual(v["framesRepeated"], 1, "identical frame uses fast path")
            lanes_before = v["laneRuns"]
            eta_before = v["etaRuns"]
            times = []
            for k in range(4, 9):
                clock["now"] = t0 + k * 2500
                write_nav()
                t_s = time.perf_counter()
                svc.tick(clock["now"])
                times.append((time.perf_counter() - t_s) * 1000.0)
            v2 = json.loads((runtime / "vision.json").read_text(encoding="utf-8"))
            self.assertEqual(v2["laneRuns"], lanes_before, "repeat frames skip lane analysis")
            self.assertEqual(v2["etaRuns"], eta_before, "repeat frames skip ETA OCR")
            med = statistics.median(times)
            print("vision perf: repeated-frame tick median %.2f ms" % med)
            self.assertLess(med, 100.0, "repeat-frame tick %.1f ms too slow" % med)


if __name__ == "__main__":
    unittest.main()

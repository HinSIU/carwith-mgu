import statistics
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(VISION_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import eta_ocr  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()

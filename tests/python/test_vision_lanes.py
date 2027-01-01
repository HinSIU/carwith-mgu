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

import frame_source  # noqa: E402
import vision_fixtures as F  # noqa: E402
import vision_rois  # noqa: E402
import vision_layout  # noqa: E402
import vision_lanes  # noqa: E402

LANE_ROIS = str(VISION_DIR / "lane_rois.json")


class VisionLayoutAndFramesTests(unittest.TestCase):
    def test_roi_file_nav_only_defaults(self):
        data = vision_rois.load_rois(LANE_ROIS)
        names = {r["name"]: r for r in data["rois"]}
        self.assertEqual(set(names), {"laneFullCard", "laneFullCardFallback", "laneSplitTopCenter", "laneSplitTopWide"})
        for legacy in ("laneUpper", "laneDashboard"):
            self.assertNotIn(legacy, names)
        self.assertEqual((names["laneFullCard"]["x"], names["laneFullCard"]["y"], names["laneFullCard"]["w"], names["laneFullCard"]["h"]),
                         (6.0, 15.5, 36.0, 15.0))
        self.assertEqual((names["laneFullCardFallback"]["x"], names["laneFullCardFallback"]["y"], names["laneFullCardFallback"]["w"], names["laneFullCardFallback"]["h"]),
                         (5.0, 12.0, 45.0, 22.0))
        self.assertEqual((names["laneSplitTopCenter"]["x"], names["laneSplitTopCenter"]["y"], names["laneSplitTopCenter"]["w"], names["laneSplitTopCenter"]["h"]),
                         (14.0, 2.5, 42.0, 18.0))
        self.assertEqual((names["laneSplitTopWide"]["x"], names["laneSplitTopWide"]["y"], names["laneSplitTopWide"]["w"], names["laneSplitTopWide"]["h"]),
                         (8.0, 2.0, 62.0, 22.0))
        self.assertEqual(names["laneFullCard"]["states"], ["S1"])
        self.assertEqual(names["laneSplitTopCenter"]["states"], ["S3"])
        self.assertNotIn("laneUpper", LANE_ROIS)

    def test_percent_to_pixel(self):
        data = vision_rois.load_rois(LANE_ROIS)
        px = vision_rois.pct_rect_to_px(data["rois"][0], 1920, 720)
        self.assertEqual((px["x"], px["y"], px["w"], px["h"]), (115, 112, 691, 108))

    def test_rois_for_layout(self):
        rois = vision_rois.load_rois(LANE_ROIS)["rois"]
        self.assertEqual([r["name"] for r in vision_rois.rois_for_layout(rois, "full")],
                         ["laneFullCard", "laneFullCardFallback"])
        self.assertEqual([r["name"] for r in vision_rois.rois_for_layout(rois, "split")],
                         ["laneSplitTopCenter", "laneSplitTopWide"])
        self.assertEqual(vision_rois.rois_for_layout(rois, "unknown"), [])

    def test_config_override_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text('{"rois": {"laneFullCard": {"x": 7.0, "y": 16.0, "w": 30.0, "h": 14.0}, "bogus": {"x": 1, "y": 1, "w": 1, "h": 1}}}', encoding="utf-8")
            data = vision_rois.load_rois(LANE_ROIS, str(cfg))
            full = [r for r in data["rois"] if r["name"] == "laneFullCard"][0]
            self.assertEqual((full["x"], full["w"]), (7.0, 30.0))
            self.assertTrue(data["configError"])
            cfg.write_text('{"rois": {"laneFullCard": {"x": -1, "y": 0, "w": 10, "h": 10}}}', encoding="utf-8")
            data = vision_rois.load_rois(LANE_ROIS, str(cfg))
            full = [r for r in data["rois"] if r["name"] == "laneFullCard"][0]
            self.assertEqual(full["x"], 6.0, "invalid override ignored")
            cfg.write_text('not json', encoding="utf-8")
            self.assertEqual(vision_rois.load_rois(LANE_ROIS, str(cfg))["rois"][0]["x"], 6.0)

    def test_capture_size_table(self):
        for w, h, fmt, n in [
            (1920, 720, "bgra32", 1920 * 720 * 4), (1920, 720, "rgb24", 1920 * 720 * 3),
            (1440, 540, "bgra32", 1440 * 540 * 4), (1440, 540, "rgb24", 1440 * 540 * 3),
            (1280, 480, "bgra32", 1280 * 480 * 4), (1280, 480, "rgb24", 1280 * 480 * 3),
        ]:
            fr = frame_source.parse_capture_bytes(bytes(n), seq=7, capture_ms=12)
            self.assertEqual((fr.w, fr.h, fr.fmt, fr.seq, fr.capture_ms), (w, h, fmt, 7, 12))
        with self.assertRaises(frame_source.CaptureError) as ctx:
            frame_source.parse_capture_bytes(b"\x00" * 100)
        self.assertEqual(ctx.exception.code, "capture_failed")

    def test_frame_pixel_access_bgra_and_rgb(self):
        # 1280x480 = smallest known size; build a tiny BGRA/RGB frame by hand
        n = 1280 * 480
        bgra = bytearray(n * 4)
        bgra[0:4] = bytes((10, 20, 30, 255))  # B,G,R,A -> (30,20,10)
        fr = frame_source.parse_capture_bytes(bytes(bgra))
        self.assertEqual(fr.pixel(0, 0), (30, 20, 10))
        rgb = bytearray(n * 3)
        rgb[0:3] = bytes((30, 20, 10))
        fr2 = frame_source.parse_capture_bytes(bytes(rgb))
        self.assertEqual(fr2.fmt, "rgb24")
        self.assertEqual(fr2.pixel(0, 0), (30, 20, 10))

    def test_state_for_nav_only(self):
        self.assertEqual(vision_layout.state_for("full", True), "S1")
        self.assertEqual(vision_layout.state_for("split", True), "S3")
        self.assertIsNone(vision_layout.state_for("full", False))
        self.assertIsNone(vision_layout.state_for("split", False))
        self.assertIsNone(vision_layout.state_for("unknown", True))
        self.assertIsNone(vision_layout.state_for("unknown", False))
        self.assertEqual(vision_layout.STATES, ("S1", "S2", "S3", "S4"))

    def test_layout_detector_two_frame_split_and_full(self):
        det = vision_layout.LayoutDetector()
        split_frame = F.build_split_frame()
        self.assertEqual(det.update(split_frame, 1000), "unknown")
        self.assertEqual(det.update(split_frame, 2000), "split")
        self.assertGreaterEqual(det.state_confidence(), 0.80)
        self.assertIsNotNone(det.last_seam)
        self.assertAlmostEqual(det.last_seam[0], 1464, delta=3)
        # full frame requires two votes to switch back
        full_frame = F.build_lane_frame()
        self.assertEqual(det.update(full_frame, 3000), "split", "one differing frame keeps previous")
        self.assertEqual(det.update(full_frame, 4000), "full")
        # alternating votes -> cannot decide > 1500ms -> unknown
        self.assertEqual(det.update(split_frame, 5000), "full")
        self.assertEqual(det.update(full_frame, 5100), "full")
        self.assertEqual(det.update(split_frame, 5200), "full")
        self.assertEqual(det.update(full_frame, 7000), "unknown")
        self.assertEqual(det.state_confidence(), 0.0)

    def test_layout_detector_no_seam_full(self):
        det = vision_layout.LayoutDetector()
        full = F.build_lane_frame()
        self.assertEqual(det.update(full, 0), "unknown")
        self.assertEqual(det.update(full, 100), "full")
        self.assertIsNone(det.last_seam)


class BackgroundAndAnalysisTests(unittest.TestCase):
    def test_background_classification(self):
        self.assertEqual(vision_lanes.classify_background((20, 24, 30))["class"], "dark")
        self.assertEqual(vision_lanes.classify_background((230, 232, 236))["class"], "light")
        blue = vision_lanes.classify_background((55, 105, 160))
        self.assertEqual(blue["class"], "color")
        self.assertGreaterEqual(blue["sat"], 0.35)
        self.assertTrue(62 < blue["luma"] < 176)
        self.assertEqual(vision_lanes.classify_background((150, 150, 150))["class"], "unknown")
        # colored card framing implements the third class but is never nav-displayable
        colored = F.build_colored_card_frame()
        cand = vision_lanes.analyze_roi(colored, F.roi_px("laneFullCard"))
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("bgClass"), "color")

    def test_full_six_cells_and_highlight(self):
        fr = F.build_lane_frame()
        cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
        self.assertTrue(cand["ok"], cand)
        self.assertEqual(cand["roi_name"], "laneFullCard")
        self.assertEqual(cand["bgClass"], "dark")
        self.assertTrue(cand["geometryOk"])
        self.assertGreaterEqual(cand["confidence"], 0.65)
        self.assertEqual(len(cand["lanes"]), 6)
        got = cand["lanes"]
        self.assertEqual([l["info"] for l in got], ["NONE"] * 6)
        self.assertEqual(got[0]["follows"], ["uturn_left"])
        self.assertEqual(got[1]["follows"], ["left"])
        self.assertEqual(got[2]["follows"], ["straight"])
        self.assertEqual(got[5]["follows"], ["right"])
        self.assertEqual([l["hi"] for l in got], [False, False, True, False, False, False])
        self.assertEqual(cand["recommendedLaneIndex"], 2)
        self.assertTrue(cand["highlightAdopted"])
        self.assertGreaterEqual(cand["quality"]["highlightContrast"], 1.6)
        self.assertGreaterEqual(cand["quality"]["perimeterMatch"], 0.58)
        self.assertTrue(0.004 <= cand["quality"]["fgRatio"] <= 0.35)
        self.assertLessEqual(cand["quality"]["cellWCV"], 0.12)
        self.assertLessEqual(cand["quality"]["baselineDev"], 0.08)
        # signature stable across identical frames
        cand2 = vision_lanes.analyze_roi(F.build_lane_frame(), F.roi_px("laneFullCard"))
        self.assertEqual(cand["signature"], cand2["signature"])

    def test_label_cell_is_accepted_without_rejecting_row(self):
        fr = F.build_label_frame()
        cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
        self.assertTrue(cand["ok"], cand)
        self.assertEqual(len(cand["lanes"]), 6)
        self.assertEqual(cand["lanes"][5], {"info": "LABEL", "follows": [], "others": [], "hi": False})
        self.assertEqual(cand["lanes"][2]["hi"], True)

    def test_blocked_and_ellipsis_styles(self):
        fr = F.build_blocked_frame()
        cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
        self.assertTrue(cand["ok"], cand)
        self.assertEqual([l["info"] for l in cand["lanes"]], ["BLOCKED", "NONE", "NONE", "BLOCKED"])
        self.assertFalse(cand["lanes"][0]["hi"])
        self.assertEqual(cand["lanes"][0]["follows"], ["left"])
        # ELLIPSIS: 3 tiny dots in a cell
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.roi_px("laneFullCard")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
        n = 2
        cell_w = 64
        sx0 = roi["x"] + (roi["w"] - n * cell_w) // 2
        sy0 = roi["y"] + (roi["h"] - 56) // 2
        for i in range(n + 1):
            b.fill_vline(sx0 + i * cell_w - 1, sy0 - 6, sy0 + 56 + 6, 2, (95, 104, 116))
        b.draw_template("straight", sx0 + 7, sy0 + 4, sx0 + cell_w - 7, sy0 + 52, (242, 246, 251))
        # cell 2: 3 tiny dots centred
        cx = sx0 + cell_w + cell_w // 2
        cy = sy0 + 28
        for k in (-1, 0, 1):
            b.fill_rect(cx + k * 10 - 2, cy - 2, cx + k * 10 + 2, cy + 2, (242, 246, 251))
        fr = b.frame()
        cand = vision_lanes.analyze_roi(fr, roi)
        self.assertTrue(cand["ok"], cand)
        self.assertEqual(cand["lanes"][1]["info"], "ELLIPSIS")
        self.assertEqual(cand["lanes"][0]["info"], "NONE")

    def test_rgb24_frame_same_result(self):
        cand = vision_lanes.analyze_roi(F.build_rgb_lane_frame(), F.roi_px("laneFullCard"))
        self.assertTrue(cand["ok"], cand)
        self.assertEqual(len(cand["lanes"]), 6)
        self.assertEqual(cand["recommendedLaneIndex"], 2)

    def test_split_center_three_and_six_cells(self):
        fr3 = F.build_split_frame(n_cells=3)
        c3 = vision_lanes.analyze_roi(fr3, F.roi_px("laneSplitTopCenter"))
        self.assertTrue(c3["ok"], c3)
        self.assertEqual(c3["roi_name"], "laneSplitTopCenter")
        self.assertEqual(len(c3["lanes"]), 3)
        self.assertEqual(c3["lanes"][0]["follows"], ["straight"])
        fr6 = F.build_split_frame()
        c6 = vision_lanes.analyze_roi(fr6, F.roi_px("laneSplitTopCenter"))
        self.assertTrue(c6["ok"], c6)
        self.assertEqual(len(c6["lanes"]), 6)

    def test_combined_arrows_follows_others(self):
        kinds = ["straight_left", "straight_right"]
        fr = F.build_lane_frame(kinds=kinds, colors=["highlight", "optional"])
        cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
        self.assertTrue(cand["ok"], cand)
        self.assertEqual(cand["lanes"][0]["follows"], ["straight"])
        self.assertEqual(cand["lanes"][0]["others"], ["left"])
        self.assertEqual(cand["lanes"][1]["follows"], ["straight"])
        self.assertEqual(cand["lanes"][1]["others"], ["right"])

    def test_road_spray_outside_roi_rejected(self):
        for fr in (F.build_road_spray_frame(), F.build_wide_spray_frame()):
            rec = vision_lanes.LaneRecognizer(LANE_ROIS)
            layout = "split"
            doc = rec.process(fr, 1000, True, layout, 0.9)
            doc = rec.process(fr, 3000, True, layout, 0.9)
            self.assertFalse(doc["active"], doc.get("rejectReason"))
            self.assertFalse(doc["displayable"])
            self.assertEqual(doc["lanes"], [])
            self.assertIn(doc["rejectReason"], ("no_lanes", "geometry_reject", "low_confidence"))

    def test_cover_menu_limit_light_negatives(self):
        for fr in (F.build_cover_menu_frame(), F.build_limit_circle_frame(),
                   F.build_light_card_frame(), F.build_colored_card_frame()):
            cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
            self.assertFalse(cand.get("ok"), "must reject negative fixture")
            self.assertIn(cand.get("reject"), ("geometry_reject", "perimeter_mismatch", "no_lanes",
                                               "low_confidence", "bg_unknown", "geometry_reject"))


class RecognizerTemporalTests(unittest.TestCase):
    def test_two_frame_confirm_and_schema(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        fr = F.build_lane_frame()
        d1 = rec.process(fr, 1000, True, "full", 0.9)
        self.assertFalse(d1["active"])
        self.assertFalse(d1["displayable"])
        self.assertEqual(d1["rejectReason"], "unstable")
        self.assertEqual(d1["stableFrames"], 1)
        self.assertEqual(d1["lanes"], [])
        d2 = rec.process(fr, 3000, True, "full", 0.9)
        self.assertTrue(d2["active"], d2.get("rejectReason"))
        self.assertTrue(d2["displayable"])
        self.assertEqual(d2["rejectReason"], "")
        self.assertEqual(d2["displayReason"], "nav_lane")
        self.assertEqual(d2["stableFrames"], 2)
        self.assertEqual(d2["timestamp"], 3000)
        self.assertEqual(d2["updatedAt"], 3000)
        self.assertEqual(d2["ageMs"], 0)
        self.assertFalse(d2["stale"])
        self.assertEqual(d2["version"], 2)
        self.assertEqual(d2["profile"], "nav-only")
        self.assertEqual(d2["source"], "vision-lanes")
        self.assertEqual(d2["state"], "S1")
        self.assertEqual(d2["layout"], "full")
        self.assertTrue(d2["navActive"])
        self.assertIsNone(d2["mapContext"])
        self.assertEqual(d2["app"], "amap")
        self.assertEqual(d2["side"], "LHD")
        self.assertEqual(d2["confidenceThreshold"], 0.65)
        self.assertGreaterEqual(d2["confidence"], 0.65)
        self.assertEqual(d2["stateConfidence"], 0.9)
        self.assertIsNotNone(d2["recommendedLaneIndex"])
        self.assertEqual(d2["roi"]["name"], "laneFullCard")
        self.assertEqual(d2["frame"]["w"], 1920)
        self.assertEqual(d2["frame"]["h"], 720)
        self.assertFalse(d2["laneHeld"])
        expected_keys = {"version", "profile", "source", "timestamp", "updatedAt", "ageMs", "stale",
                         "active", "state", "layout", "navActive", "displayable", "displayReason",
                         "rejectReason", "rejectStage", "detail", "bgClass", "bgLuma", "perimeterMatch",
                         "stateConfidence", "confidence", "confidenceThreshold",
                         "stableFrames", "highlightAdopted", "recommendedLaneIndex", "app", "side",
                         "roi", "lanes", "quality", "attempts", "mapContext", "frame", "laneHeld", "reason"}
        self.assertEqual(set(d2.keys()), expected_keys)
        self.assertEqual(d2["rejectStage"], "")
        self.assertEqual(d2["bgClass"], "dark")
        self.assertEqual(d2["attempts"][-1]["reject"], "")
        self.assertTrue(d2["attempts"][-1]["ok"])
        # unchanged confirmed frames refresh timestamp and grow stableFrames
        d3 = rec.process(fr, 5000, True, "full", 0.9)
        self.assertTrue(d3["active"])
        self.assertEqual(d3["stableFrames"], 3)
        self.assertEqual(d3["timestamp"], 5000)

    def test_single_miss_holds_within_1500ms_then_clears(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        fr = F.build_lane_frame()
        rec.process(fr, 1000, True, "full", 0.9)
        confirmed = rec.process(fr, 3000, True, "full", 0.9)
        self.assertTrue(confirmed["active"])
        blank = F.build_lane_frame(blank_card=True)
        held = rec.process(blank, 3100, True, "full", 0.9)
        self.assertTrue(held["active"])
        self.assertTrue(held["displayable"])
        self.assertTrue(held["laneHeld"])
        self.assertEqual(held["timestamp"], 3000, "held timestamp stays at last confirmation")
        self.assertEqual(held["updatedAt"], 3100)
        self.assertEqual(held["ageMs"], 100)
        self.assertEqual(held["rejectReason"], "")
        self.assertEqual(len(held["lanes"]), 6)
        # second consecutive miss clears
        cleared = rec.process(blank, 3200, True, "full", 0.9)
        self.assertFalse(cleared["active"])
        self.assertFalse(cleared["displayable"])
        self.assertEqual(cleared["lanes"], [])
        self.assertEqual(cleared["rejectReason"], "no_lanes")
        self.assertFalse(cleared["laneHeld"])
        # a single miss older than 1500 ms clears immediately
        rec.process(fr, 4000, True, "full", 0.9)
        rec.process(fr, 5000, True, "full", 0.9)
        expired = rec.process(blank, 6600, True, "full", 0.9)
        self.assertFalse(expired["active"])
        self.assertFalse(expired["displayable"])
        self.assertEqual(expired["lanes"], [])

    def test_single_frame_change_holds_previous_signature(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        fr = F.build_lane_frame()
        rec.process(fr, 1000, True, "full", 0.9)
        rec.process(fr, 3000, True, "full", 0.9)
        changed = F.build_label_frame()
        held = rec.process(changed, 3100, True, "full", 0.9)
        self.assertTrue(held["active"])
        self.assertTrue(held["laneHeld"])
        self.assertEqual(held["timestamp"], 3000)
        # same new signature next frame -> confirmed update
        updated = rec.process(changed, 5000, True, "full", 0.9)
        self.assertTrue(updated["active"])
        self.assertFalse(updated["laneHeld"])
        self.assertEqual(updated["lanes"][5]["info"], "LABEL")
        self.assertEqual(updated["timestamp"], 5000)
        self.assertEqual(updated["stableFrames"], 2)

    def test_layout_change_clears_and_split_maps_to_s3(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        full = F.build_lane_frame()
        rec.process(full, 1000, True, "full", 0.9)
        d = rec.process(full, 3000, True, "full", 0.9)
        self.assertEqual(d["state"], "S1")
        split = F.build_split_frame(n_cells=3)
        chg = rec.process(split, 3100, True, "split", 0.9)
        self.assertFalse(chg["active"])
        self.assertEqual(chg["rejectReason"], "layout_changed")
        self.assertEqual(chg["state"], "S3")
        self.assertEqual(chg["layout"], "split")
        self.assertEqual(chg["lanes"], [])
        d2 = rec.process(split, 5000, True, "split", 0.9)
        self.assertTrue(d2["active"], d2.get("rejectReason"))
        self.assertEqual(d2["state"], "S3")
        self.assertEqual(d2["roi"]["name"], "laneSplitTopCenter")
        self.assertEqual(len(d2["lanes"]), 3)

    def test_roi_change_clears(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        full = F.build_lane_frame()
        rec.rois[0]["name"] = "laneFullCard"
        rec.process(full, 1000, True, "full", 0.9)
        d = rec.process(full, 3000, True, "full", 0.9)
        self.assertTrue(d["active"])
        rec.rois[0]["name"] = "laneFullCardRenamed"
        chg = rec.process(full, 3100, True, "full", 0.9)
        self.assertFalse(chg["active"])
        self.assertEqual(chg["rejectReason"], "roi_changed")
        self.assertEqual(chg["roi"]["name"], "laneFullCardRenamed")

    def test_inactive_nav_doc(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        fr = F.build_lane_frame()
        rec.process(fr, 1000, True, "full", 0.9)
        rec.process(fr, 3000, True, "full", 0.9)
        doc = rec.process(None, 4000, False, "full", 0.9)
        self.assertFalse(doc["active"])
        self.assertFalse(doc["displayable"])
        self.assertEqual(doc["rejectReason"], "nav_inactive")
        self.assertEqual(doc["lanes"], [])
        self.assertIsNone(doc["state"])
        self.assertFalse(doc["navActive"])
        self.assertEqual(doc["stateConfidence"], 0.0)
        self.assertEqual(doc["profile"], "nav-only")
        self.assertIsNone(doc["mapContext"])
        self.assertEqual(doc["frame"]["w"], 1920, "inactive doc keeps last frame info")

    def test_low_state_confidence_and_layout_unknown_rejected(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        fr = F.build_lane_frame()
        doc = rec.process(fr, 1000, True, "full", 0.79)
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "low_state_confidence")
        doc = rec.process(fr, 2000, True, "unknown", 0.9)
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "layout_unknown")
        # 0.80 exactly is accepted (two-frame confirm)
        rec.process(fr, 3000, True, "full", 0.80)
        doc = rec.process(fr, 5000, True, "full", 0.80)
        self.assertTrue(doc["active"], doc.get("rejectReason"))

    def test_confidence_threshold_gate(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        fr = F.build_lane_frame()
        cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
        self.assertGreaterEqual(cand["confidence"], 0.65)
        # a low-confidence candidate is converted to rejectReason low_confidence
        orig = rec.try_rois
        low = dict(cand)
        low["confidence"] = 0.60
        rec.try_rois = lambda frame, layout, sc: (low, "", cand["roi"])
        d = rec.process(fr, 1000, True, "full", 0.9)
        self.assertFalse(d["active"])
        self.assertEqual(d["rejectReason"], "low_confidence")
        self.assertEqual(d["rejectStage"], "classify")
        self.assertIn("confidence", d["detail"])
        rec.try_rois = orig

    def test_failure_doc_keeps_real_metrics_and_attempts(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        blank = F.build_lane_frame(blank_card=True)
        d1 = rec.process(blank, 1000, True, "full", 0.9)
        d2 = rec.process(blank, 3000, True, "full", 0.9)
        self.assertFalse(d2["active"])
        self.assertEqual(d2["rejectReason"], "no_lanes")
        self.assertEqual(d2["rejectStage"], "flood")
        self.assertTrue(d2["detail"])
        self.assertIn("no foreground", d2["detail"])
        # quality keeps the real perimeterMatch/bg metrics instead of all zeros
        self.assertEqual(d2["bgClass"], "dark")
        self.assertGreater(d2["bgLuma"], 10)
        self.assertGreaterEqual(d2["perimeterMatch"], 0.58)
        self.assertGreaterEqual(d2["quality"]["perimeterMatch"], 0.58)
        self.assertIn("borderTop2Coverage", d2["quality"])
        # attempts: one entry per candidate full-layout ROI
        self.assertEqual([a["roiName"] for a in d2["attempts"]],
                         ["laneFullCard", "laneFullCardFallback"])
        for a in d2["attempts"]:
            for key in ("roiName", "roiPx", "reject", "stage", "bgClass", "bgLuma",
                        "perimeterMatch", "fgRatio", "detail"):
                self.assertIn(key, a)
            self.assertEqual(a["roiPx"]["w"] > 0, True)
            self.assertEqual(a["reject"], "no_lanes")
        self.assertEqual(d2["roi"]["name"], "laneFullCard")

    def test_perimeter_border_spanning_card_and_backdrop_passes(self):
        # Card fills the ROI except a strip of backdrop on the left border:
        # old raw 2px border primary coverage would fail; inset ring + top-2
        # cluster coverage should accept it as a uniform card.
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.roi_px("laneFullCard")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
        b.fill_rect(roi["x"], roi["y"], roi["x"] + 40, roi["y"] + roi["h"], (18, 22, 28))
        # lane strip inside the card (6 cells)
        n = 6
        cell_w = 64
        sx0 = roi["x"] + (roi["w"] - n * cell_w) // 2
        sy0 = roi["y"] + (roi["h"] - 56) // 2
        for i in range(n + 1):
            b.fill_vline(sx0 + i * cell_w - 1, sy0 - 6, sy0 + 56 + 6, 2, (95, 104, 116))
        kinds = ["uturn_left", "left", "straight", "straight", "straight", "right"]
        for i, kind in enumerate(kinds):
            col = (242, 246, 251) if i == 2 else (142, 166, 191)
            b.draw_template(kind, sx0 + i * cell_w + 7, sy0 + 4, sx0 + (i + 1) * cell_w - 7,
                            sy0 + 52, col)
        frame = b.frame()
        stats = vision_lanes.analyze_roi(frame, roi, {"borderInset": 4})
        self.assertTrue(stats.get("ok"), stats)
        self.assertEqual(len(stats["lanes"]), 6)
        self.assertGreaterEqual(stats["quality"]["perimeterMatch"], 0.58)
        self.assertGreaterEqual(stats["quality"]["borderTop2Coverage"], 0.80)
        # a raw outer-border (inset 1) primary fraction is lower but top-2 still covers
        cand = vision_lanes.analyze_roi(frame, roi)
        self.assertTrue(cand.get("ok"), cand)

    def test_perimeter_rejects_noisy_border(self):
        # High-contrast checkerboard border with no dominant colour pair: rejects
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.roi_px("laneFullCard")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
        for yy in range(roi["y"], roi["y"] + 8):
            for xx in range(roi["x"], roi["x"] + roi["w"]):
                col = (250, 250, 250) if ((xx // 3 + yy // 3) % 2 == 0) else (5, 5, 5)
                b.set_pixel(xx, yy, col)
        for yy in range(roi["y"] + roi["h"] - 8, roi["y"] + roi["h"]):
            for xx in range(roi["x"], roi["x"] + roi["w"]):
                col = (250, 250, 250) if ((xx // 3 + yy // 3) % 2 == 0) else (5, 5, 5)
                b.set_pixel(xx, yy, col)
        frame = b.frame()
        cand = vision_lanes.analyze_roi(frame, roi)
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("reject"), "perimeter_mismatch")
        self.assertEqual(cand.get("stage"), "perimeter")
        self.assertIn("borderTop2Coverage", cand)

    def test_lane_config_overrides_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({
                "lane": {"perimeterMin": 0.9, "perimeterTol": 55, "borderInset": 6,
                         "bogus": 1},
                "eta": {"exclude": [{"x": 1, "y": 2, "w": 3, "h": 4}, {"x": -1}],
                        "filterNoise": False, "nccMin": 0.80},
            }), encoding="utf-8")
            rec = vision_lanes.LaneRecognizer(LANE_ROIS, str(cfg))
            self.assertEqual(rec.analyze_opts["perimeterMin"], 0.9)
            self.assertEqual(rec.analyze_opts["perimeterTol"], 55.0)
            self.assertEqual(rec.analyze_opts["borderInset"], 6)
            self.assertTrue(rec.config_errors, "invalid exclude entry reported")
            eff = rec.effective
            self.assertEqual(eff["lane"]["borderInset"], 6)
            self.assertEqual(eff["eta"]["exclude"][0]["x"], 1.0)
            self.assertEqual(eff["eta"]["filterNoise"], False)
            self.assertEqual(eff["eta"]["nccMin"], 0.80)
            snap = rec.snapshot()
            self.assertIn("configErrors", snap)
            self.assertIn("effective", snap)
            # invalid lane values are ignored (defaults kept)
            cfg.write_text(json.dumps({"lane": {"perimeterMin": 5, "perimeterTol": -1,
                                                "borderInset": 0}}), encoding="utf-8")
            rec2 = vision_lanes.LaneRecognizer(LANE_ROIS, str(cfg))
            self.assertEqual(rec2.analyze_opts["perimeterMin"], 0.58)
            self.assertEqual(rec2.analyze_opts["borderInset"], 4)
            self.assertEqual(len(rec2.config_errors), 3)


if __name__ == "__main__":
    unittest.main()

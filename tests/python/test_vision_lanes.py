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

    def test_fg_guard_rejects_oversized_foreground(self):
        # busy bright block pattern filling most of the lane ROI: no long rim rows
        # (blocks are smaller than the rim threshold) but foreground > 45% -> fg_guard
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.roi_px("laneFullCard")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
        for y in range(roi["y"] + 8, roi["y"] + roi["h"] - 8 - 22, 24):
            for x in range(roi["x"] + 12, roi["x"] + roi["w"] - 12 - 24, 26):
                col = (240, 240, 240) if ((x // 26 + y // 24) % 2 == 0) else (142, 166, 191)
                b.fill_rect(x, y, x + 24, y + 22, col)
        cand = vision_lanes.analyze_roi(b.frame(), roi)
        self.assertFalse(cand.get("ok"), cand)
        self.assertEqual(cand.get("reject"), "geometry_reject")
        self.assertEqual(cand.get("stage"), "fg_guard")
        self.assertIn("fg guard", cand.get("detail", ""))
        self.assertGreater(cand.get("quality", {}).get("fgRatio", 0), vision_lanes.FG_GUARD_MAX)
        # regular lane fixtures are unaffected (keep their normal stage flow)
        ok = vision_lanes.analyze_roi(F.build_lane_frame(), roi)
        self.assertTrue(ok.get("ok"), ok)
        self.assertLess(ok["quality"]["fgRatio"], vision_lanes.FG_GUARD_MAX)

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
                         "roi", "lanes", "quality", "attempts", "mapContext", "frame", "laneHeld", "reason",
                         "seamX"}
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


class RimDualBgSeamPaneTests(unittest.TestCase):
    def setUp(self):
        self.rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        self.opts = self.rec.analyze_opts

    def test_rim_strip_continues_on_realistic_subroi_card(self):
        frame = F.build_lane_subroi_rim_frame()
        px = F.roi_px("laneFullCard")
        cand = vision_lanes.analyze_roi(frame, px, self.opts)
        self.assertTrue(cand.get("ok"), cand.get("detail"))
        self.assertEqual([l["follows"][0] for l in cand["lanes"]], ["left", "straight", "straight", "right"])
        q = cand["quality"]
        self.assertGreater(q["rimRows"], 0.30 * q["fgRows"], "fixture must exceed the rim reject fraction")
        self.assertEqual(q["rimRemoved"], 1)
        self.assertFalse(q["rimExtreme"])
        self.assertLess(q["fgRows"], 80)
        self.assertGreaterEqual(q["fgRows"] - q["rimRows"], max(8, 0.15 * q["fgRows"]))
        # rimMode=reject rejects the same frame with the original 'rim rows x/y' text
        reject_opts = dict(self.opts)
        reject_opts["rimMode"] = "reject"
        rej = vision_lanes.analyze_roi(frame, px, reject_opts)
        self.assertFalse(rej.get("ok"))
        self.assertEqual(rej.get("reject"), "rim_dominated")
        self.assertEqual(rej.get("stage"), "rim")
        self.assertIn("rim rows %d/%d" % (q["rimRows"], q["fgRows"]), rej.get("detail", ""))
        self.assertIn("after-strip", rej.get("detail", ""))
        self.assertEqual(rej["quality"]["rimRows"], q["rimRows"])
        # the same single frame becomes a confirmed candidate on the 2nd process
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        d1 = rec.process(frame, 1000, True, "full", 0.9)
        self.assertFalse(d1["active"])
        self.assertEqual(d1["rejectReason"], "unstable")
        d2 = rec.process(frame, 3000, True, "full", 0.9)
        self.assertTrue(d2["active"], d2.get("rejectReason"))
        self.assertEqual(d2["quality"]["rimRemoved"], 1)
        self.assertEqual(len(d2["lanes"]), 4)

    def test_rim_extreme_and_all_horizontal_lines_rejected(self):
        frame = F.build_lane_all_horizontal_lines_frame()
        px = F.roi_px("laneFullCard")
        cand = vision_lanes.analyze_roi(frame, px, self.opts)
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("reject"), "rim_dominated")
        self.assertEqual(cand.get("stage"), "rim")
        self.assertIn("extreme=True", cand.get("detail", ""))
        self.assertTrue(cand["quality"]["rimExtreme"])
        self.assertEqual(cand["quality"]["rimRemoved"], 0)
        # strip mode with low rim ratio rejects when remaining rows are too few
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = px
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
        # 8 rim rows + a single 4-row blob => remaining rows < max(8, 0.15*fgRows)
        for off in (10, 14, 18, 22):
            b.fill_rect(roi["x"] + 10, roi["y"] + off, roi["x"] + roi["w"] - 10, roi["y"] + off + 2, (240, 244, 248))
        b.fill_rect(roi["x"] + 300, roi["y"] + 60, roi["x"] + 360, roi["y"] + 64, (240, 244, 248))
        cand2 = vision_lanes.analyze_roi(b.frame(), px, self.opts)
        self.assertFalse(cand2.get("ok"))
        self.assertEqual(cand2.get("reject"), "rim_dominated")
        self.assertIn("after-strip remaining rows", cand2.get("detail", ""))
        self.assertEqual(cand2["quality"]["rimRemoved"], 1)

    def test_dual_bg_accepts_card_plus_backdrop(self):
        frame = F.build_lane_dual_bg_frame()
        px = F.roi_px("laneFullCard")
        cand = vision_lanes.analyze_roi(frame, px, self.opts)
        self.assertTrue(cand.get("ok"), cand.get("detail"))
        self.assertTrue(cand["quality"]["dualBg"])
        self.assertEqual(cand["quality"]["cellCount"], 3)
        self.assertTrue(cand["quality"]["geometryOk"])
        # dualBg=false: the bright backdrop stays foreground -> rejected
        off_opts = dict(self.opts)
        off_opts["dualBg"] = False
        rej = vision_lanes.analyze_roi(frame, px, off_opts)
        self.assertFalse(rej.get("ok"), "without dualBg the backdrop is foreground")
        self.assertNotEqual(rej.get("stage"), "ok")
        # image looks like ya lane card; explicit dualBg true in config also works
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({"lane": {"dualBg": True, "rimMode": "strip",
                                                 "clipToSeam": True, "rimWidthFrac": 0.32,
                                                 "rimRowRejectFrac": 0.30, "rimExtremeFrac": 0.85}}), encoding="utf-8")
            rec = vision_lanes.LaneRecognizer(LANE_ROIS, str(cfg))
            self.assertEqual(rec.analyze_opts["dualBg"], True)
            self.assertEqual(rec.analyze_opts["rimMode"], "strip")
            self.assertFalse(rec.config_errors)
            cand2 = vision_lanes.analyze_roi(frame, px, rec.analyze_opts)
            self.assertTrue(cand2.get("ok"))

    def test_clip_to_seam_s3_attempts_and_roi(self):
        frame = F.build_lane_split_clip_frame(seam_x=1000)
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        d1 = rec.process(frame, 1000, True, "split", 0.9, seam_x=1000)
        att = d1["attempts"][0]
        self.assertEqual(att["roiName"], "laneSplitTopCenter")
        self.assertTrue(att["clipped"])
        self.assertEqual(att["seamX"], 1000)
        # attempts[].roiPx keeps the pre-clip rectangle; roiPxFinal is the clipped one
        pre = F.roi_px("laneSplitTopCenter")
        self.assertEqual((att["roiPx"]["x"], att["roiPx"]["w"]), (pre["x"], pre["w"]),
                         "roiPx keeps the pre-clip rectangle")
        self.assertGreater(att["roiPx"]["w"], att["roiPxFinal"]["w"])
        self.assertEqual(att["roiPxFinal"]["x"] + att["roiPxFinal"]["w"], 992, "x2 clipped to seam-8")
        self.assertTrue(att["roiPxFinal"]["w"] > 24)
        self.assertLessEqual(d1["attempts"][0]["roiPxFinal"]["w"], 992 - att["roiPxFinal"]["x"])
        self.assertEqual(d1["seamX"], 1000)
        # second identical frame confirms once
        d2 = rec.process(frame, 3000, True, "split", 0.9, seam_x=1000)
        self.assertTrue(d2["active"], d2.get("rejectReason"))
        self.assertEqual(len(d2["lanes"]), 4)
        self.assertEqual(d2["quality"]["fgRatio"] > 0, True)
        # clipToSeam=false: unclipped ROI includes the bright right pane and rejects
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({"lane": {"clipToSeam": False}}), encoding="utf-8")
            rec2 = vision_lanes.LaneRecognizer(LANE_ROIS, str(cfg))
            n1 = rec2.process(frame, 1000, True, "split", 0.9, seam_x=1000)
            att2 = n1["attempts"][0]
            self.assertFalse(att2["clipped"])
            expected_w = F.roi_px("laneSplitTopCenter")["w"]
            self.assertEqual(att2["roiPxFinal"]["w"], expected_w, "unclipped ROI keeps full width")
            self.assertFalse(n1["active"])
            self.assertNotEqual(n1["rejectReason"], "")
            n2 = rec2.process(frame, 3000, True, "split", 0.9, seam_x=1000)
            self.assertFalse(n2["attempts"][0]["clipped"])
            self.assertEqual(n2["attempts"][0]["roiPxFinal"]["w"], expected_w)
            # unclipped analysis picks up the bright right pane as foreground:
            # fgRatio is larger than the clipped run's fgRatio
            self.assertTrue(n2["quality"]["geometryOk"])
            self.assertNotEqual(n2["seamX"], None)
        # S1 (full) candidates are never clipped
        full_doc = rec.process(F.build_lane_frame(), 5000, True, "full", 0.9, seam_x=1000)
        self.assertFalse(full_doc["attempts"][0]["clipped"])

    def test_pct_rect_to_px_pane_and_fallback(self):
        roi = {"name": "p", "x": 10.0, "y": 10.0, "w": 20.0, "h": 20.0, "pane": "left"}
        px = vision_rois.pct_rect_to_px(roi, 1920, 720, seam_x=1000)
        self.assertEqual((px["x"], px["y"], px["w"], px["h"]), (100, 72, 200, 144))
        self.assertEqual(px["pane"], "left")
        self.assertTrue(px["paneApplied"])
        self.assertEqual(px["seamX"], 1000)
        # right pane is relative to [seam, W]
        roi_r = dict(roi, pane="right")
        pxr = vision_rois.pct_rect_to_px(roi_r, 1920, 720, seam_x=1000)
        self.assertEqual((pxr["x"], pxr["w"]), (1000 + 92, 184))
        # no seam -> fallback to full-frame percentages with diagnostic flag
        px0 = vision_rois.pct_rect_to_px(roi, 1920, 720)
        self.assertEqual((px0["x"], px0["y"], px0["w"], px0["h"]), (192, 72, 384, 144))
        self.assertEqual(px0["pane"], "left")
        self.assertFalse(px0["paneApplied"])
        self.assertNotIn("seamX", px0)
        # legacy signature (no pane) unchanged
        legacy = vision_rois.pct_rect_to_px({"name": "x", "x": 6.0, "y": 15.5, "w": 36.0, "h": 15.0}, 1920, 720)
        self.assertEqual((legacy["x"], legacy["y"], legacy["w"], legacy["h"]), (115, 112, 691, 108))
        self.assertNotIn("pane", legacy)

    def test_pane_roi_process_with_left_pane(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({"rois": {"laneSplitTopCenter": {
                "x": 15.0, "y": 2.5, "w": 30.0, "h": 18.0, "pane": "left"}}}), encoding="utf-8")
            data = vision_rois.load_rois(LANE_ROIS, str(cfg))
            self.assertFalse(data["configErrors"])
            seam = 1464
            b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
            roi_pct = {"name": "laneSplitTopCenter", "x": 15.0, "y": 2.5, "w": 30.0, "h": 18.0, "pane": "left"}
            px = vision_rois.pct_rect_to_px(roi_pct, 1920, 720, seam_x=seam)
            self.assertEqual(px["x"], int(round(0.15 * seam)))
            self.assertEqual(px["w"], int(round(0.30 * seam)))
            b.fill_rect(px["x"], px["y"], px["x"] + px["w"], px["y"] + px["h"], (26, 30, 38))
            F._draw_lane_cells_inside(b, px["x"], px["y"], px["x"] + px["w"], px["y"] + px["h"],
                                      ["left", "straight", "straight", "right"],
                                      ["optional", "highlight", "optional", "optional"])
            frame = b.frame()
            rec = vision_lanes.LaneRecognizer(LANE_ROIS, str(cfg))
            d1 = rec.process(frame, 1000, True, "split", 0.9, seam_x=seam)
            att = d1["attempts"][0]
            self.assertEqual(att["pane"], "left")
            self.assertEqual(att["roiPxFinal"]["x"], px["x"])
            self.assertEqual(att["roiPxFinal"]["w"], px["w"])
            d2 = rec.process(frame, 3000, True, "split", 0.9, seam_x=seam)
            self.assertTrue(d2["active"], d2.get("rejectReason"))
            self.assertEqual(d2["roi"]["x"], 15.0)
            # without seam the pane falls back to full-frame percentages and records paneApplied=false
            rec2 = vision_lanes.LaneRecognizer(LANE_ROIS, str(cfg))
            n1 = rec2.process(frame, 1000, True, "split", 0.9, seam_x=None)
            att2 = n1["attempts"][0]
            self.assertEqual(att2["pane"], "left")
            self.assertFalse(att2["paneApplied"])
            full_px = vision_rois.pct_rect_to_px({"name": "x", "x": 15.0, "y": 2.5, "w": 30.0, "h": 18.0}, 1920, 720)
            self.assertEqual(att2["roiPxFinal"]["x"], full_px["x"])
            self.assertEqual(att2["roiPxFinal"]["w"], full_px["w"])

    def test_new_lane_and_eta_config_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({
                "lane": {"rimMode": "bogus", "dualBg": "yes", "clipToSeam": 1,
                         "rimWidthFrac": 2.0, "rimRowRejectFrac": 0.4, "rimExtremeFrac": 0.9},
                "eta": {"segmentMode": "projection", "charGapMergePx": 1.5,
                        "valleyRatio": 0.2, "multiThreshold": True},
                "calib": {"autoDump": False, "outDir": "/tmp/calib-test", "minIntervalMs": 10,
                          "maxEntries": 999, "maxTotalBytes": 100, "includeMasks": False},
            }), encoding="utf-8")
            parsed = vision_rois.parse_config(str(cfg))
            lane = parsed["lane"]
            self.assertNotIn("rimMode", lane)
            self.assertNotIn("dualBg", lane)
            self.assertNotIn("clipToSeam", lane)
            self.assertNotIn("rimWidthFrac", lane)
            self.assertEqual(lane["rimRowRejectFrac"], 0.4)
            self.assertEqual(lane["rimExtremeFrac"], 0.9)
            eta = parsed["eta"]
            self.assertEqual(eta["segmentMode"], "projection")
            self.assertEqual(eta["charGapMergePx"], 1.5)
            self.assertEqual(eta["valleyRatio"], 0.2)
            self.assertEqual(eta["multiThreshold"], True)
            calib = parsed["calib"]
            self.assertEqual(calib["autoDump"], False)
            self.assertEqual(calib["outDir"], "/tmp/calib-test")
            self.assertEqual(calib["minIntervalMs"], 1000, "minIntervalMs clamped")
            self.assertEqual(calib["maxEntries"], 64, "maxEntries clamped")
            self.assertEqual(calib["maxTotalBytes"], 262144, "maxTotalBytes clamped")
            self.assertEqual(calib["includeMasks"], False)
            self.assertEqual(len(parsed["errors"]), 4)
            for msg in parsed["errors"]:
                self.assertIn("lane.", msg)
            eff = vision_rois.effective_config(parsed)
            self.assertEqual(eff["lane"]["rimMode"], "strip")
            self.assertEqual(eff["eta"]["segmentMode"], "projection")
            self.assertEqual(eff["calib"]["autoDump"], False)


class V0115LaneTests(unittest.TestCase):
    def _patch_match(self, overrides):
        """overrides: {call_index: [(kind, score), ...]}"""
        real = vision_lanes.match_cell_template

        def fake(mask):
            idx = fake.calls
            fake.calls += 1
            if idx in overrides:
                return list(overrides[idx])
            return real(mask)

        fake.calls = 0
        vision_lanes.match_cell_template = fake
        self.addCleanup(setattr, vision_lanes, "match_cell_template", real)

    def test_template_variants_and_carwith_style_arrows(self):
        self.assertEqual(len(vision_lanes.TEMPLATES_VARIANTS["straight"]), 2)
        self.assertNotEqual(vision_lanes.TEMPLATES_VARIANTS["straight"][0],
                            vision_lanes.TEMPLATES_VARIANTS["straight"][1])
        for kinds, expect in [
            (["straight", "left", "right"], [["straight"], ["left"], ["right"]]),
            (["right", "straight", "left", "straight"],
             [["right"], ["straight"], ["left"], ["straight"]]),
            (["left", "straight"], [["left"], ["straight"]]),
        ]:
            fr = F.build_carwith_arrow_frame(kinds)
            cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
            with self.subTest(kinds=kinds):
                self.assertTrue(cand.get("ok"), cand)
                self.assertEqual([l["follows"] for l in cand["lanes"]], expect)
                self.assertEqual(cand["quality"]["weakCells"], [])
        # negative fixtures still reject with the multi-form templates
        for fr in (F.build_cover_menu_frame(), F.build_limit_circle_frame(),
                   F.build_light_card_frame(), F.build_colored_card_frame(),
                   F.build_road_spray_frame(), F.build_wide_spray_frame()):
            cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
            if fr is None:
                pass
            self.assertFalse(cand.get("ok"), "negative must still reject")

    def test_weak_cell_single_ok_and_limits(self):
        frame = F.build_lane_frame(kinds=["straight", "left", "straight", "right"],
                                   colors=["optional", "highlight", "optional", "optional"])
        roi = F.roi_px("laneFullCard")
        # 1 weak cell (0.50, margin 0.11) -> ok, weakCells=[1]
        self._patch_match({1: [("left", 0.50), ("sharp_left", 0.39), ("slight_left", 0.3)]})
        cand = vision_lanes.analyze_roi(frame, roi)
        self.assertTrue(cand.get("ok"), cand)
        self.assertEqual(cand["quality"]["weakCells"], [1])
        self.assertTrue(cand["quality"]["weakPath"])
        self.assertTrue(cand["cells"][1].get("weak"))
        self.assertFalse(cand["cells"][0].get("weak", False))
        self.assertEqual(cand["quality"]["confidenceThreshold"], 0.70)
        self.assertEqual(cand["lanes"][1]["follows"], ["left"])
        # recognizer uses the 0.70 gate on the weak path and still confirms in 2 frames
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        vision_lanes.match_cell_template.calls = 0
        d1 = rec.process(frame, 1000, True, "full", 0.9)
        self.assertFalse(d1["active"])
        self.assertEqual(d1["confidenceThreshold"], 0.70)
        vision_lanes.match_cell_template.calls = 0
        d2 = rec.process(frame, 3000, True, "full", 0.9)
        self.assertTrue(d2["active"], d2.get("rejectReason"))
        self.assertEqual(d2["confidenceThreshold"], 0.70)

    def test_weak_cell_rejections(self):
        frame4 = F.build_lane_frame(kinds=["straight", "left", "straight", "right"],
                                    colors=["optional", "highlight", "optional", "optional"])
        roi = F.roi_px("laneFullCard")
        # 2 weak cells -> low_confidence
        self._patch_match({
            1: [("left", 0.51), ("sharp_left", 0.40), ("slight_left", 0.3)],
            2: [("straight", 0.50), ("straight_left", 0.39), ("straight_right", 0.3)],
        })
        cand = vision_lanes.analyze_roi(frame4, roi)
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("reject"), "low_confidence")
        self.assertIn("weak cells 2 > 1", cand.get("detail", ""))
        # weak margin below 0.08 -> low_confidence
        self._patch_match({1: [("left", 0.50), ("sharp_left", 0.45), ("slight_left", 0.3)]})
        cand = vision_lanes.analyze_roi(frame4, roi)
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("reject"), "low_confidence")
        self.assertIn("weak cell margin", cand.get("detail", ""))
        # below hard min 0.40 -> low_confidence
        self._patch_match({1: [("left", 0.35), ("sharp_left", 0.10), ("slight_left", 0.05)]})
        cand = vision_lanes.analyze_roi(frame4, roi)
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("reject"), "low_confidence")
        self.assertIn("cell template score 0.35 < 0.40", cand.get("detail", ""))
        # weak path average template score < 0.50 -> low_confidence
        frame2 = F.build_lane_frame(kinds=["straight", "left"], colors=["highlight", "optional"])
        self._patch_match({
            0: [("straight", 0.55), ("straight_left", 0.30), ("straight_right", 0.25)],
            1: [("left", 0.41), ("sharp_left", 0.30), ("slight_left", 0.25)],
        })
        cand = vision_lanes.analyze_roi(frame2, roi)
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("reject"), "low_confidence")
        self.assertIn("avg template score", cand.get("detail", ""))

    def test_weak_path_confidence_gate_070_in_recognizer(self):
        rec = vision_lanes.LaneRecognizer(LANE_ROIS)
        roi = F.roi_px("laneFullCard")
        cand = {
            "ok": True, "roi_name": "laneFullCard", "roi": dict(roi, pct={"x": 6.0, "y": 15.5, "w": 36.0, "h": 15.0}),
            "bgClass": "dark", "bgLuma": 24.0, "perimeterMatch": 0.9,
            "lanes": [{"info": "NONE", "follows": ["straight"], "others": [], "hi": False}],
            "signature": "fake|1|NONE:straight::0",
            "confidence": 0.66, "geometryOk": True, "highlightAdopted": False,
            "recommendedLaneIndex": None,
            "quality": {"geometryOk": True, "weakCells": [0], "weakPath": True,
                        "confidenceThreshold": 0.70},
        }
        rec.try_rois = lambda frame, layout, sc, seam_x=None: (dict(cand), "", roi)
        rec.last_attempts = []
        rec.last_reject = None

        # 0.66 >= 0.65 (strong gate) but weak path requires 0.70 -> low_confidence
        d1 = rec.process(None, 1000, True, "full", 0.9)
        self.assertFalse(d1["active"])
        self.assertEqual(d1["rejectReason"], "low_confidence")
        self.assertIn("weak cell path", d1["detail"])
        self.assertIn("0.660 < 0.70", d1["detail"])
        # same candidate with confidence 0.71 passes the weak path (normal 2-frame confirm)
        cand["confidence"] = 0.71
        d2 = rec.process(None, 2000, True, "full", 0.9)
        self.assertFalse(d2["active"])
        self.assertEqual(d2["rejectReason"], "unstable")
        d3 = rec.process(None, 3000, True, "full", 0.9)
        self.assertTrue(d3["active"], d3.get("rejectReason"))
        self.assertEqual(d3["confidenceThreshold"], 0.70)
        self.assertEqual(d3["confidence"], 0.71)

    def test_colored_guard_hue_opt_in_and_default_count(self):
        hue_opts = {"coloredGuard": "hue"}
        # single blue arrow, single green arrow, blue+green two-colour arrows:
        # rejected by count (legacy default), accepted by hue guard
        for colors, expect_first in [
            ([(60, 120, 240), "optional", "highlight"], ["straight"]),
            ([(70, 200, 100), "optional", "highlight"], ["straight"]),
            ([(60, 120, 240), (70, 200, 100), "highlight"], ["straight"]),
        ]:
            fr = F.build_lane_frame(kinds=["straight", "left", "right"], colors=colors)
            with self.subTest(first=colors[0]):
                count_cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"))
                self.assertFalse(count_cand.get("ok"), "count guard keeps legacy reject")
                self.assertEqual(count_cand.get("reject"), "geometry_reject")
                self.assertIn("colored=", count_cand.get("detail", ""))
                hue_cand = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"), hue_opts)
                self.assertTrue(hue_cand.get("ok"), hue_cand)
                self.assertEqual(hue_cand["quality"]["coloredGuard"], "hue")
                clusters = hue_cand["quality"]["coloredClusters"]
                self.assertGreaterEqual(len(clusters), 1)
                self.assertLessEqual(len([c for c in clusters if c["share"] >= 0.15]), 2)
                for c in clusters:
                    self.assertTrue(c["ui"], c)
                self.assertEqual(hue_cand["lanes"][0]["follows"], expect_first)
        # rainbow (>=3 significant non-UI hue clusters) -> rejected in hue mode
        fr_rainbow = F.build_lane_frame(kinds=["straight", "left", "right"],
                                        colors=[(230, 60, 60), (230, 220, 60), (170, 70, 220)])
        cand = vision_lanes.analyze_roi(fr_rainbow, F.roi_px("laneFullCard"), hue_opts)
        self.assertFalse(cand.get("ok"))
        self.assertEqual(cand.get("reject"), "geometry_reject")
        self.assertIn("colored hue guard", cand.get("detail", ""))
        self.assertGreaterEqual(cand.get("quality", {}).get("coloredSignificant", 0), 3)
        # 2 non-UI clusters with non-UI accent share > 60% -> rejected in hue mode
        fr_two = F.build_lane_frame(kinds=["straight", "left", "right"],
                                    colors=[(230, 60, 60), (170, 70, 220), "highlight"])
        cand2 = vision_lanes.analyze_roi(fr_two, F.roi_px("laneFullCard"), hue_opts)
        self.assertFalse(cand2.get("ok"))
        self.assertEqual(cand2.get("reject"), "geometry_reject")
        self.assertIn("non-UI accent share", cand2.get("detail", ""))
        # colored photo/menu background negative still rejected in hue mode
        for fr in (F.build_cover_menu_frame(), F.build_colored_card_frame()):
            cand3 = vision_lanes.analyze_roi(fr, F.roi_px("laneFullCard"), hue_opts)
            self.assertFalse(cand3.get("ok"))
        # default guard is count (legacy behaviour)
        self.assertEqual(vision_lanes.analyze_roi(F.build_lane_frame(), F.roi_px("laneFullCard"))
                         ["quality"]["coloredGuard"], "count")

    def test_colored_guard_config_validation_and_recognizer_opt(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({"lane": {"coloredGuard": "rainbow"}}), encoding="utf-8")
            parsed = vision_rois.parse_config(str(cfg))
            self.assertNotIn("coloredGuard", parsed["lane"])
            self.assertEqual(len(parsed["errors"]), 1)
            self.assertIn("lane.coloredGuard", parsed["errors"][0])
            cfg.write_text(json.dumps({"lane": {"coloredGuard": "hue"}}), encoding="utf-8")
            rec = vision_lanes.LaneRecognizer(LANE_ROIS, str(cfg))
            self.assertEqual(rec.analyze_opts["coloredGuard"], "hue")
            self.assertEqual(rec.config_errors, [])
            rec_default = vision_lanes.LaneRecognizer(LANE_ROIS)
            self.assertEqual(rec_default.analyze_opts["coloredGuard"], "count")
            eff = vision_rois.effective_config(vision_rois.parse_config(None))
            self.assertEqual(eff["lane"]["coloredGuard"], "count")


if __name__ == "__main__":
    unittest.main()

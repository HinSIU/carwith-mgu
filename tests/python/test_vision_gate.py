"""Screen gate tests: pure feature logic + synthetic frames (no screenshots).

Threshold provenance is the offline statistics recorded in vision_gate.py
(20261231 CarWith reference screenshots + two wrong-screen calib dumps); the
frames here are generated from code so the tests never depend on untracked
reference images.
"""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(VISION_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import frame_source  # noqa: E402
import vision_fixtures as F  # noqa: E402
import vision_gate  # noqa: E402


def build_carwith_like_frame():
    return F.build_carwith_like_frame()


def build_applist_like_frame():
    return F.build_wrong_applist_frame()


def build_parking_like_frame():
    return F.build_wrong_parking_frame()


class GateFeatureTests(unittest.TestCase):
    def test_feature_extraction_is_cheap_and_bounded(self):
        fr = build_carwith_like_frame()
        feat = vision_gate.extract_features(fr)
        for key in ("meanSat", "hiSatRatio", "meanLuma", "lumaStd", "dockLuma",
                    "contentLuma", "leftEdgeStrength", "topLuma", "bottomLuma", "hash"):
            self.assertIn(key, feat)
        self.assertTrue(0.0 <= feat["meanSat"] <= 1.0)
        self.assertTrue(0.0 <= feat["hiSatRatio"] <= 1.0)
        self.assertEqual(len(feat["hash"]), 16)
        # same frame -> same fingerprint; different frame -> different fingerprint
        self.assertEqual(feat["hash"], vision_gate.extract_features(fr)["hash"])
        self.assertNotEqual(feat["hash"], vision_gate.extract_features(build_applist_like_frame())["hash"])

    def test_carwith_like_frame_is_carwith_screen(self):
        gate = vision_gate.screen_gate(build_carwith_like_frame())
        self.assertTrue(gate["ok"])
        self.assertEqual(gate["reason"], "carwith_screen")

    def test_greyscale_app_list_is_not_nav_screen(self):
        gate = vision_gate.screen_gate(build_applist_like_frame())
        self.assertFalse(gate["ok"])
        self.assertEqual(gate["reason"], "not_nav_screen")

    def test_low_saturation_parking_is_not_nav_screen(self):
        gate = vision_gate.screen_gate(build_parking_like_frame())
        self.assertFalse(gate["ok"])
        self.assertEqual(gate["reason"], "not_nav_screen")

    def test_dark_blue_mock_is_unknown_but_accepted(self):
        # minified test mocks (dark blue-grey base) must not be rejected
        gate = vision_gate.screen_gate(F.build_lane_frame())
        self.assertTrue(gate["ok"])
        self.assertEqual(gate["reason"], "unknown")

    def test_classify_features_thresholds(self):
        base = {"meanSat": 0.50, "hiSatRatio": 0.80, "meanLuma": 55.0, "lumaStd": 44.0, "dockLuma": 88.0}
        self.assertEqual(vision_gate.classify_features(base), (True, "carwith_screen"))
        # dimmer dock still carwith-like? no -> falls through to unknown (accepted)
        self.assertEqual(vision_gate.classify_features(dict(base, dockLuma=40.0)), (True, "unknown"))
        # wrong app list (grey)
        self.assertEqual(vision_gate.classify_features(
            {"meanSat": 0.036, "hiSatRatio": 0.029, "meanLuma": 15.8, "lumaStd": 45.8, "dockLuma": 34.6}),
            (False, "not_nav_screen"))
        # wrong parking screen values recorded from the 043940 calib thumbnail
        self.assertEqual(vision_gate.classify_features(
            {"meanSat": 0.286, "hiSatRatio": 0.337, "meanLuma": 41.8, "lumaStd": 38.8, "dockLuma": 33.5}),
            (False, "not_nav_screen"))
        # reference screenshot statistics (8/8 -> carwith_screen)
        for sat, hi, luma, std, dock in (
            (0.499, 0.782, 52.8, 41.0, 88.3), (0.531, 0.869, 57.5, 49.0, 90.2),
            (0.520, 0.793, 56.8, 47.0, 90.2), (0.514, 0.788, 55.9, 45.6, 88.9),
        ):
            self.assertEqual(vision_gate.classify_features(
                {"meanSat": sat, "hiSatRatio": hi, "meanLuma": luma, "lumaStd": std, "dockLuma": dock}),
                (True, "carwith_screen"))
        # synthetic mock statistics -> unknown, accepted
        self.assertEqual(vision_gate.classify_features(
            {"meanSat": 0.355, "hiSatRatio": 0.950, "meanLuma": 22.2, "lumaStd": 7.3, "dockLuma": 21.5}),
            (True, "unknown"))

    def test_rgb24_matches_bgra32(self):
        b = F.FrameBuilder(1920, 720, "bgra32", (40, 120, 190))
        b.fill_rect(0, 0, 82, 720, (150, 190, 230))
        frames = []
        for fmt in ("bgra32", "rgb24"):
            fb = F.FrameBuilder(1920, 720, fmt, (40, 120, 190))
            fb.fill_rect(0, 0, 82, 720, (150, 190, 230))
            frames.append(fb.frame())
        g1 = vision_gate.screen_gate(frames[0])
        g2 = vision_gate.screen_gate(frames[1])
        self.assertEqual(g1["features"]["meanSat"], g2["features"]["meanSat"])
        self.assertEqual(g1["hash"], g2["hash"])

    def test_empty_frame_is_safe(self):
        fr = frame_source.Frame(0, 0, "bgra32", b"")
        gate = vision_gate.screen_gate(fr)
        self.assertEqual(gate["hash"], "")
        self.assertIn("features", gate)


if __name__ == "__main__":
    unittest.main()

import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(VISION_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import vision_calib  # noqa: E402
import vision_fixtures as F  # noqa: E402
import vision_rois  # noqa: E402

LANE_ROIS = str(VISION_DIR / "lane_rois.json")
ETA_ROIS = str(VISION_DIR / "eta_rois.json")
TEMPLATES = str(VISION_DIR / "eta_templates.json")


def build_combined_frame():
    """Lane strip (full card) + ETA full two lines + ETA split groups."""
    b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
    roi = F.roi_px("laneFullCard")
    b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
    kinds = ["uturn_left", "left", "straight", "straight", "straight", "right"]
    colors = [(142, 166, 191), (142, 166, 191), (242, 246, 251), (142, 166, 191), (142, 166, 191), (142, 166, 191)]
    n = len(kinds)
    cell_w = 64
    sx0 = roi["x"] + (roi["w"] - n * cell_w) // 2
    sy0 = roi["y"] + (roi["h"] - 56) // 2
    for i in range(n + 1):
        b.fill_vline(sx0 + i * cell_w - 1, sy0 - 6, sy0 + 56 + 6, 2, (95, 104, 116))
    for i, kind in enumerate(kinds):
        b.draw_template(kind, sx0 + i * cell_w + 7, sy0 + 4, sx0 + (i + 1) * cell_w - 7, sy0 + 52, colors[i])
    eta = F.eta_roi_px("F-full")
    b.fill_rect(eta["x"], eta["y"], eta["x"] + eta["w"], eta["y"] + eta["h"], (26, 28, 34))
    x0 = eta["x"] + 16
    F.draw_eta_text(b, x0, eta["y"] + 14, "13分钟 8.6公里", fg=(240, 244, 248), bg=(20, 22, 26))
    F.draw_eta_text(b, x0, eta["y"] + 66, "下午1:02到达", fg=(240, 244, 248), bg=(20, 22, 26))
    # full-layout frame only: F-split is normally not visible at the same time
    return b.frame()


def png_size(path):
    data = Path(path).read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise AssertionError("not a PNG: " + str(path))
    w, h = struct.unpack(">II", data[16:24])
    return w, h


class VisionCalibTests(unittest.TestCase):
    def test_cli_frame_raw_writes_pngs_and_calib_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw = base / "frame.raw"
            frame = build_combined_frame()
            raw.write_bytes(frame.data)
            out = base / "calib"
            r = subprocess.run(
                [sys.executable, str(VISION_DIR / "vision_calib.py"),
                 "--frame", str(raw), "--out", str(out)],
                cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            summary = json.loads(r.stdout.strip().splitlines()[-1])
            self.assertEqual(summary["frame"]["w"], 1920)
            self.assertEqual(summary["frame"]["h"], 720)
            self.assertEqual(summary["frame"]["format"], "bgra32")
            self.assertEqual(summary["frame"]["bytes"], len(frame.data))
            # crop PNGs for every lane ROI and both ETA ROIs
            for name in ("laneFullCard", "laneFullCardFallback", "laneSplitTopCenter", "laneSplitTopWide"):
                png = out / ("lane-%s.png" % name)
                self.assertTrue(png.is_file(), png.name)
                px = vision_rois.pct_rect_to_px(
                    [r for r in vision_rois.load_rois(LANE_ROIS)["rois"] if r["name"] == name][0], 1920, 720)
                self.assertEqual(png_size(png), (px["w"], px["h"]))
            for name in ("F-full", "F-split"):
                png = out / ("eta-%s.png" % name)
                self.assertTrue(png.is_file(), png.name)
                px = vision_rois.pct_rect_to_px(
                    [r for r in vision_rois.load_rois(ETA_ROIS)["rois"] if r["name"] == name][0], 1920, 720)
                self.assertEqual(png_size(png), (px["w"], px["h"]))
            fulls = sorted(out.glob("full-*.png"))
            self.assertEqual(len(fulls), 1)
            self.assertEqual(png_size(fulls[0]), (960, 360))
            # calib.json content
            doc = json.loads((out / "calib.json").read_text(encoding="utf-8"))
            self.assertEqual(doc["frame"]["w"], 1920)
            self.assertIn("generatedAt", doc)
            self.assertIsInstance(doc["configErrors"], list)
            self.assertEqual(len(doc["lane"]["attempts"]), 4)
            first = doc["lane"]["attempts"][0]
            self.assertEqual(first["roiName"], "laneFullCard")
            self.assertTrue(first["ok"])
            self.assertEqual(first["reject"], "")
            self.assertEqual(first["roiPx"], {"x": 115, "y": 112, "w": 691, "h": 108})
            for key in ("roiName", "roiPx", "pct", "bgClass", "bgLuma", "borderTop1", "borderTop2",
                        "borderUniformity", "perimeterMatch", "perimeterPass", "fgRatio", "detail"):
                self.assertIn(key, first)
            self.assertEqual(first["bgClass"], "dark")
            self.assertGreaterEqual(first["perimeterMatch"], 0.58)
            self.assertGreaterEqual(first["borderUniformity"], 0.80)
            self.assertTrue(first["perimeterPass"])
            self.assertIsNotNone(doc["lane"]["processResult"])
            self.assertIn("displayable", doc["lane"]["processResult"])
            # ETA summaries
            eta = doc["eta"]
            self.assertIn("F-full", eta)
            self.assertIn("F-split", eta)
            ff = eta["F-full"]
            self.assertEqual(ff["layout"], "full")
            self.assertEqual(ff["lineCount"], 2)
            self.assertEqual(len(ff["lines"]), 2)
            self.assertTrue(ff["glyphMatches"])
            self.assertGreater(ff["componentsKept"], 0)
            self.assertGreater(ff["maskPixels"], 0)
            self.assertTrue(ff["templatesLoaded"])
            # OCR ran fully; cross/continuity may reject depending on wall clock
            self.assertIn(ff["rejectReason"], ("", "cross", "continuity"))
            self.assertEqual(ff["stage"], "ok" if ff["rejectReason"] == "" else "parse")
            # F-split crop is still produced; on a full-layout frame its OCR
            # summarises what is visible there (usually ocr_missing).
            fs = eta["F-split"]
            self.assertEqual(fs["layout"], "split")
            self.assertIsInstance(fs["lines"], list)
            self.assertIn(fs["rejectReason"], ("", "ocr_missing"))
            self.assertIn("glyphMatches", fs)
            # files map includes every PNG + calib.json
            for name in ("lane-laneFullCard.png", "eta-F-full.png", "eta-F-split.png", "calib.json"):
                self.assertIn(name, doc["files"])
                self.assertGreater(doc["files"][name]["bytes"], 0)
            self.assertIn(fulls[0].name, doc["files"])

    def test_dump_calibration_no_full_and_config_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cfg = base / "vision-config.json"
            cfg.write_text(json.dumps({
                "lane": {"borderInset": 6, "perimeterMin": 0.7},
                "eta": {"exclude": [{"x": 90, "y": 90, "w": 5, "h": 5}], "nccMin": 0.80,
                        "textAreas": "bad"},
            }), encoding="utf-8")
            out = base / "out"
            frame = F.build_split_frame(n_cells=3)
            doc = vision_calib.dump_calibration(
                frame, str(out),
                {"config_path": str(cfg), "no_full": True, "generated_at_ms": 1700000000000})
            self.assertEqual(doc["generatedAt"], "2023-11-14T22:13:20Z")
            self.assertEqual(sorted(out.glob("full-*.png")), [])
            self.assertTrue(doc["configErrors"], "invalid textAreas reported")
            self.assertEqual(doc["effective"]["lane"]["borderInset"], 6)
            self.assertEqual(doc["effective"]["eta"]["nccMin"], 0.80)
            self.assertEqual(len(doc["effective"]["eta"]["exclude"]), 1)
            self.assertEqual(doc["eta"]["F-full"]["excludedPx"], 0)  # exclude rect outside crop
            self.assertTrue((out / "calib.json").is_file())

    def test_calib_v2_masks_seam_and_extra_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            frame = build_combined_frame()
            out = base / "v2"
            doc = vision_calib.dump_calibration(frame, str(out), {
                "generated_at_ms": 1700000002000,
                "processed_at_ms": 1700000002010,
                "proc_ms": 12.5,
                "layout": "split",
                "seam": {"x": 1464, "frameW": 1920},
                "trigger": "lane_eta",
                "nav": {"active": True, "held": False, "holdMode": "", "actionCode": 2,
                        "modifierCode": 7, "distanceMeters": 103, "segmentTotalMeters": 0},
                "include_full_thumb": True,
                "include_full_hd": False,
                "include_masks": True,
            })
            self.assertEqual(doc["version"], 2)
            self.assertEqual(doc["trigger"], "lane_eta")
            self.assertEqual(doc["layout"], "split")
            self.assertEqual(doc["seam"], {"x": 1464, "frameW": 1920})
            self.assertEqual(doc["generatedAtMs"], 1700000002000)
            self.assertEqual(doc["processedAtMs"], 1700000002010)
            self.assertEqual(doc["procMs"], 12.5)
            self.assertEqual(doc["nav"]["modifierCode"], 7)
            self.assertNotIn("roadName", doc["nav"])
            for name in ("eta-mask-F-full.png", "eta-mask-F-split.png"):
                png = out / name
                self.assertTrue(png.is_file(), name)
                self.assertIn(name, doc["files"])
                px = vision_rois.pct_rect_to_px(
                    [r for r in vision_rois.load_rois(ETA_ROIS)["rois"] if r["name"] == name.replace("eta-mask-", "").replace(".png", "")][0],
                    1920, 720)
                self.assertEqual(png_size(png), (px["w"], px["h"]))
            self.assertFalse(list(out.glob("full-hd-*.png")))
            self.assertEqual(len(list(out.glob("full-[0-9]*.png"))), 1)
            # opt-in full HD and opt-out masks/thumb
            out2 = base / "v2opts"
            doc2 = vision_calib.dump_calibration(frame, str(out2), {
                "include_full_thumb": False, "include_full_hd": True, "include_masks": False,
                "generated_at_ms": 1700000002000,
            })
            self.assertEqual(list(out2.glob("full-[0-9]*.png")), [])
            hd = list(out2.glob("full-hd-*.png"))
            self.assertEqual(len(hd), 1)
            self.assertEqual(png_size(hd[0]), (1920, 720))
            self.assertFalse(list(out2.glob("eta-mask-*.png")))
            self.assertNotIn("eta-mask-F-full.png", doc2["files"])
            # eta summaries include the new segmentation diagnostics keys
            ff = doc["eta"]["F-full"]
            for key in ("keptComponents", "groups", "gaps", "segmentMode", "charGapMergePx",
                        "valleyRatio", "multiThreshold", "altThreshold", "procMs"):
                self.assertIn(key, ff)
            self.assertEqual(ff["segmentMode"], "components")

    def test_rotate_calib_dirs_entries_and_total_bytes(self):
        import os
        import time as _time
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for idx, (name, size) in enumerate((("a", 1000), ("b", 2000), ("c", 3000))):
                d = root / name
                d.mkdir()
                (d / "calib.json").write_bytes(b"x" * size)
                ts = 1000 + idx * 100
                os.utime(str(d), (ts, ts))
            kept = vision_calib.rotate_calib_dirs(root, max_entries=2, max_total_bytes=10_000_000)
            self.assertEqual(sorted(kept), ["b", "c"])
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["b", "c"])
            # total bytes limit: b+c = 5000 > 3500 -> only newest c (3000) fits
            kept2 = vision_calib.rotate_calib_dirs(root, max_entries=5, max_total_bytes=3500)
            self.assertEqual(kept2, ["c"])
            self.assertEqual([p.name for p in root.iterdir()], ["c"])
            self.assertEqual(vision_calib.dir_size_bytes(root / "c"), 3000)
            # empty/missing dir is safe
            self.assertEqual(vision_calib.rotate_calib_dirs(root / "missing", 2, 1000), [])

    def test_png_roundtrip_dimensions(self):
        data = vision_calib.png_encode_rgb(3, 2, bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 1, 2, 3, 4, 5, 6, 7, 8, 9]))
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(struct.unpack(">II", data[16:24]), (3, 2))


if __name__ == "__main__":
    unittest.main()

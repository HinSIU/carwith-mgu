import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = ROOT / "packages" / "receiver-tool" / "payload" / "vision"
TESTS_DIR = Path(__file__).resolve().parent
for p in (str(VISION_DIR), str(TESTS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import eta_ocr  # noqa: E402
import vision_fixtures as F  # noqa: E402

ETA_ROIS = str(VISION_DIR / "eta_rois.json")
TEMPLATES = str(VISION_DIR / "eta_templates.json")
FONT_DIR = str(ROOT / "packages" / "receiver-tool" / "payload" / "cluster")


def local_ms(y, m, d, hh, mm, ss=0):
    return int(time.mktime((y, m, d, hh, mm, ss, 0, 0, -1))) * 1000


def nav_doc(road="东平大道", modifier=5, action=2, total=3700):
    return {"maneuver": {"actionCode": action, "modifierCode": modifier},
            "roadName": road, "segmentTotalMeters": total}


class EtaTemplatesTests(unittest.TestCase):
    def test_bundled_templates_check_passes(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "eta_templates_build.py"), "--check"],
                                cwd=str(ROOT), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("26 chars", result.stdout)
        doc = json.loads(Path(TEMPLATES).read_text(encoding="utf-8"))
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["width"], 16)
        self.assertEqual(doc["height"], 24)
        self.assertEqual(len(doc["chars"]), 26)
        self.assertEqual(set(doc["chars"]), set("0123456789.:<" + "分钟时小公里下午上到达剩余"))
        self.assertEqual(len(doc["hash"]), 64)
        for ch in doc["chars"]:
            raw = base64.b64decode(doc["templates"][ch])
            self.assertEqual(len(raw), 16 * 24)
            self.assertGreater(max(raw), 0)
        self.assertEqual(eta_ocr.REQUIRED_CHARS, "".join(doc["chars"]))

    def test_tampered_templates_fail_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "eta_templates.json"
            doc = json.loads(Path(TEMPLATES).read_text(encoding="utf-8"))
            doc["templates"].pop("余")
            path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run([sys.executable, str(ROOT / "tools" / "eta_templates_build.py"),
                                     "--check", "--out", str(path)],
                                    cwd=str(ROOT), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing template", result.stderr)
            # corrupted hash
            doc = json.loads(Path(TEMPLATES).read_text(encoding="utf-8"))
            doc["hash"] = "0" * 64
            path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            result = subprocess.run([sys.executable, str(ROOT / "tools" / "eta_templates_build.py"),
                                     "--check", "--out", str(path)],
                                    cwd=str(ROOT), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("hash mismatch", result.stderr)

    def test_calibration_tool_generates_valid_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "eta-templates.json"
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "eta_templates_calib.py"),
                                "--font-dir", FONT_DIR, "--out", str(out)],
                               cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(out.is_file())
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "eta_templates_calib.py"),
                                "--font-dir", FONT_DIR, "--out", str(out), "--check"],
                               cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            # override is preferred by the processor
            proc = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, templates_override=str(out))
            self.assertEqual(proc.templates_error, "")
            frame = F.build_eta_full_frame()
            now = local_ms(2026, 12, 31, 12, 49)
            doc = proc.process(frame, now, True, "full", 0.9, {}, nav_doc())
            self.assertTrue(doc["active"], doc.get("rejectReason"))

    def test_missing_and_invalid_templates_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = eta_ocr.EtaProcessor(ETA_ROIS, str(Path(tmp) / "nope.json"))
            self.assertEqual(missing.templates_error, "templates_missing")
            doc = missing.process(F.build_eta_full_frame(), local_ms(2026, 12, 31, 12, 49), True, "full", 0.9, {}, nav_doc())
            self.assertFalse(doc["active"])
            self.assertEqual(doc["rejectReason"], "templates_missing")
            self.assertIsNone(doc["remainingMinutes"])
            bad = Path(tmp) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            proc = eta_ocr.EtaProcessor(ETA_ROIS, str(bad))
            self.assertEqual(proc.templates_error, "templates_invalid")
            doc = proc.process(F.build_eta_full_frame(), local_ms(2026, 12, 31, 12, 49), True, "full", 0.9, {}, nav_doc())
            self.assertEqual(doc["rejectReason"], "templates_invalid")
            # override corrupted -> templates_invalid, bundled not silently used
            proc = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, templates_override=str(bad))
            self.assertEqual(proc.templates_error, "templates_invalid")
            # override missing char
            doc_json = json.loads(Path(TEMPLATES).read_text(encoding="utf-8"))
            doc_json["templates"].pop("分")
            bad2 = Path(tmp) / "bad2.json"
            bad2.write_text(json.dumps(doc_json, ensure_ascii=False), encoding="utf-8")
            proc = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, templates_override=str(bad2))
            self.assertEqual(proc.templates_error, "templates_invalid")


class EtaOcrTests(unittest.TestCase):
    def make_proc(self, override=None):
        return eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, templates_override=override)

    def test_full_two_lines_success(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 49)
        frame = F.build_eta_full_frame()
        doc = proc.process(frame, now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["remainingMinutes"], 13)
        self.assertAlmostEqual(doc["remainingKm"], 8.6, places=2)
        self.assertEqual(doc["etaEpochSecond"], local_ms(2026, 12, 31, 13, 2) // 1000)
        self.assertEqual(doc["etaText"], "13分钟 · 8.6公里 · 13:02到达")
        self.assertEqual(doc["checks"], {"present": True, "format": True, "range": True, "continuity": True, "cross": True})
        self.assertEqual(doc["rejectReason"], "")
        self.assertFalse(doc["estimate"])
        self.assertGreaterEqual(doc["confidence"], 0.78)
        self.assertLessEqual(doc["confidence"], 0.95)
        self.assertEqual(doc["state"], "S1")
        self.assertEqual(doc["layout"], "full")
        self.assertEqual(doc["roi"]["name"], "F-full")
        self.assertEqual((doc["roi"]["x"], doc["roi"]["y"], doc["roi"]["w"], doc["roi"]["h"]), (6.8, 78.5, 35.9, 18.8))
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["source"], "vision-ocr")
        self.assertEqual(doc["frame"]["w"], 1920)
        self.assertEqual(doc["frame"]["h"], 720)
        self.assertEqual(doc["frame"]["seq"], 1)

    def test_full_distance_first_order(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 49)
        frame = F.build_eta_full_frame(line1="8.6公里 13分钟")
        doc = proc.process(frame, now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["remainingMinutes"], 13)
        self.assertAlmostEqual(doc["remainingKm"], 8.6, places=2)

    def test_less_than_one_minute(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 13, 1)
        frame = F.build_eta_full_frame(line1="<1分钟 0.5公里", line2="下午1:02到达")
        doc = proc.process(frame, now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["remainingMinutes"], 1)
        self.assertAlmostEqual(doc["remainingKm"], 0.5, places=2)
        self.assertTrue(doc["etaText"].startswith("<1分钟 · 0.5公里 · 13:02到达"))

    def test_ampm_and_twelve_oclock(self):
        # 上午12:xx -> 00:xx (midnight)
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 0, 0)
        doc = proc.process(F.build_eta_full_frame(line1="5分钟 1.0公里", line2="上午12:05到达"),
                           now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["etaText"], "5分钟 · 1.0公里 · 00:05到达")
        self.assertEqual(doc["etaEpochSecond"], local_ms(2026, 12, 31, 0, 5) // 1000)
        # 下午12:xx -> 12:xx (noon)
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 15)
        doc = proc.process(F.build_eta_full_frame(line1="15分钟 3.0公里", line2="下午12:30到达"),
                           now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["etaText"], "15分钟 · 3.0公里 · 12:30到达")
        # 上午9:05 -> 09:05
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 9, 0)
        doc = proc.process(F.build_eta_full_frame(line1="5分钟 2.0公里", line2="上午9:05到达"),
                           now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["etaText"], "5分钟 · 2.0公里 · 09:05到达")

    def test_midnight_rollover_2359_to_0001(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 23, 59)
        doc = proc.process(F.build_eta_full_frame(line1="2分钟 0.9公里", line2="上午12:01到达"),
                           now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["etaText"], "2分钟 · 0.9公里 · 00:01到达")
        self.assertEqual(doc["etaEpochSecond"], local_ms(2027, 1, 1, 0, 1) // 1000)

    def test_arrival_late_adjustment_minus_one_day(self):
        # 00:05 with afternoon arrival 12:30 is > +12h -> shift to previous day
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 0, 20)
        # cross uses now 00:20 + 10 = 00:30 vs 12:30 -> fails cross; test epoch adjustment via
        # a direct call to _eta_epoch
        ep = proc._eta_epoch(now // 1000, 12, 30)
        self.assertEqual(ep, local_ms(2026, 12, 30, 12, 30) // 1000)

    def test_cross_check_failure_plus_minus_three_minutes(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 45)
        doc = proc.process(F.build_eta_full_frame(line1="13分钟 8.6公里", line2="下午1:02到达"),
                           now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "cross")
        self.assertIsNone(doc["remainingMinutes"])
        self.assertIsNone(doc["remainingKm"])
        self.assertIsNone(doc["etaEpochSecond"])
        self.assertIsNone(doc["etaText"])
        self.assertFalse(doc["checks"]["cross"])
        self.assertTrue(doc["checks"]["present"] and doc["checks"]["format"] and doc["checks"]["range"])
        self.assertTrue(doc["checks"]["continuity"], "baseline reset passes on first sample")

    def test_cross_check_across_midnight(self):
        # 23:58 + 4 min = 00:02 (next day) -> circular diff 0
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 23, 58)
        doc = proc.process(F.build_eta_full_frame(line1="4分钟 1.2公里", line2="上午12:02到达"),
                           now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(eta_ocr.circular_minute_diff(0, 1439), 1)
        self.assertEqual(eta_ocr.circular_minute_diff(1, 1439), 2)
        self.assertEqual(eta_ocr.circular_minute_diff(0, 1442), 2)
        self.assertEqual(eta_ocr.circular_minute_diff(10, 720), 710)

    def test_continuity_accepts_small_changes_and_rejects_jumps(self):
        proc = self.make_proc()
        t0 = local_ms(2026, 12, 31, 12, 49)
        d1 = proc.process(F.build_eta_full_frame(line1="13分钟 8.6公里", line2="下午1:02到达"),
                          t0, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(d1["active"], d1.get("rejectReason"))
        # +2s, -2 min, -0.2 km, arrival -2 min (13:00); cross 12:49 + 11 = 13:00
        d2 = proc.process(F.build_eta_full_frame(line1="11分钟 8.4公里", line2="下午1:00到达"),
                          t0 + 2000, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(d2["active"], d2.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(d2["remainingMinutes"], 11)
        # +2s more: minute rises by 9 -> continuity fail (cross would pass: 12:49 + 20 = 13:09)
        d3 = proc.process(F.build_eta_full_frame(line1="20分钟 8.4公里", line2="下午1:09到达"),
                          t0 + 4000, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(d3["active"])
        self.assertEqual(d3["rejectReason"], "continuity")
        self.assertFalse(d3["checks"]["continuity"])
        self.assertIsNone(d3["remainingMinutes"])
        # same jump after > 6 s resets the baseline and passes
        d4 = proc.process(F.build_eta_full_frame(line1="20分钟 8.4公里", line2="下午1:09到达"),
                          t0 + 12000, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(d4["active"], d4.get("rejectReason") + " " + proc.last_detail)
        # different maneuverKey resets baseline (jump accepted)
        d5 = proc.process(F.build_eta_full_frame(line1="25分钟 9.6公里", line2="下午1:20到达"),
                          t0 + 14000, True, "full", 0.9, {}, nav_doc(road="新路"))
        # cross: now 12:49:14 -> 12:49 + 25 = 13:14, arrival 13:20 -> diff 6 -> cross fails;
        # continuity did not fail (baseline reset). Use a cross-consistent arrival:
        self.assertFalse(d5["active"])
        self.assertEqual(d5["rejectReason"], "cross", "continuity baseline reset on key change")
        d6 = proc.process(F.build_eta_full_frame(line1="25分钟 9.6公里", line2="下午1:14到达"),
                          t0 + 15000, True, "full", 0.9, {}, nav_doc(road="另一路"))
        self.assertTrue(d6["active"], d6.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(d6["remainingMinutes"], 25)

    def test_continuity_km_and_arrival_jumps(self):
        # km jump > 0.3
        proc = self.make_proc()
        t0 = local_ms(2026, 12, 31, 12, 49)
        self.assertTrue(proc.process(F.build_eta_full_frame(line1="13分钟 8.6公里", line2="下午1:02到达"),
                                     t0, True, "full", 0.9, {}, nav_doc())["active"])
        d = proc.process(F.build_eta_full_frame(line1="13分钟 9.5公里", line2="下午1:02到达"),
                         t0 + 2000, True, "full", 0.9, {}, nav_doc())
        self.assertEqual(d["rejectReason"], "continuity")
        self.assertTrue(d["checks"]["present"] and d["checks"]["format"] and d["checks"]["range"])
        self.assertFalse(d["checks"]["continuity"])
        # arrival jump > 2 min (minutes same, cross would fail too but continuity is checked first)
        proc = self.make_proc()
        self.assertTrue(proc.process(F.build_eta_full_frame(line1="13分钟 8.6公里", line2="下午1:02到达"),
                                     t0, True, "full", 0.9, {}, nav_doc())["active"])
        d = proc.process(F.build_eta_full_frame(line1="13分钟 8.6公里", line2="下午1:06到达"),
                         t0 + 2000, True, "full", 0.9, {}, nav_doc())
        self.assertEqual(d["rejectReason"], "continuity")

    def test_range_failures(self):
        cases = [
            ("0分钟 8.6公里", "下午1:02到达", 0),
            ("13分钟 9999.9公里", "下午1:02到达", 0),
            ("13分钟 8.6公里", "下午13:02到达", 0),
            ("13分钟 8.6公里", "下午1:99到达", 0),
            ("13分钟 8.6公里", "上午0:02到达", 0),
        ]
        for line1, line2, _ in cases:
            proc = self.make_proc()
            now = local_ms(2026, 12, 31, 12, 49)
            doc = proc.process(F.build_eta_full_frame(line1=line1, line2=line2), now, True, "full", 0.9, {}, nav_doc())
            self.assertFalse(doc["active"], line1 + " / " + line2)
            self.assertEqual(doc["rejectReason"], "range", line1 + " / " + line2)
            self.assertFalse(doc["checks"]["range"])
            self.assertTrue(doc["checks"]["present"] and doc["checks"]["format"])
            self.assertIsNone(doc["remainingMinutes"])

    def test_format_failures(self):
        for line1, line2 in [
            ("13分钟 8.6公里", "下午1:02时达"),
            ("13分钟 8.6里公", "下午1:02到达"),
            ("13分钟8.6到达", "下午1:02到达"),
        ]:
            proc = self.make_proc()
            now = local_ms(2026, 12, 31, 12, 49)
            doc = proc.process(F.build_eta_full_frame(line1=line1, line2=line2), now, True, "full", 0.9, {}, nav_doc())
            self.assertFalse(doc["active"], line1 + " / " + line2)
            self.assertEqual(doc["rejectReason"], "format", line1 + " / " + line2)
            self.assertFalse(doc["checks"]["format"])
            self.assertIsNone(doc["etaText"])

    def test_missing_line_and_occlusion(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 49)
        doc = proc.process(F.build_eta_full_frame(hide_line2=True), now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "ocr_missing")
        self.assertFalse(doc["checks"]["present"])
        # obscure the whole second line
        roi = F.eta_roi_px("F-full")
        doc = proc.process(F.build_eta_full_frame(obscure=(roi["x"] + 10, roi["y"] + 60, 300, 50)),
                           now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "ocr_missing")

    def test_low_ncc_is_not_guessed(self):
        proc = self.make_proc()
        # random noise glyph must score below NCC_MIN against every template
        noise = [((i * 37 + 11) % 17) / 17.0 for i in range(16 * 24)]
        ch, best, second = proc.matcher.match(noise)
        self.assertLess(best, eta_ocr.NCC_MIN)
        # a block pattern in place of a glyph in a real frame -> low_confidence or ocr_missing,
        # never a guessed value
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.eta_roi_px("F-full")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 28, 34))
        x0 = roi["x"] + 16
        F.draw_eta_text(b, x0, roi["y"] + 14, "13分钟 8.6公里", fg=(240, 244, 248), bg=(20, 22, 26))
        F.draw_eta_text(b, x0, roi["y"] + 66, "下午1:02到达", fg=(240, 244, 248), bg=(20, 22, 26))
        # corrupt the '8' glyph (5th displayed glyph: pen x0 + 94) with a stripe block
        gx = x0 + 94
        gy = roi["y"] + 14
        for yy in range(24):
            for xx in range(16):
                if ((xx // 4) + (yy // 4)) % 2 == 0:
                    b.set_pixel(gx + xx, gy + yy, (240, 244, 248))
                else:
                    b.set_pixel(gx + xx, gy + yy, (20, 22, 26))
        doc = proc.process(b.frame(), local_ms(2026, 12, 31, 12, 49), True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertIn(doc["rejectReason"], ("low_confidence", "format", "ocr_missing"))
        self.assertIsNone(doc["remainingMinutes"])

    def test_noise_frame_rejected(self):
        proc = self.make_proc()
        # frame with no text in ROI at all
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        doc = proc.process(b.frame(), local_ms(2026, 12, 31, 12, 49), True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "ocr_missing")

    def test_split_three_groups(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 50)
        frame = F.build_eta_split_frame()
        doc = proc.process(frame, now, True, "split", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + proc.last_detail)
        self.assertEqual(doc["remainingMinutes"], 13)
        self.assertAlmostEqual(doc["remainingKm"], 8.5, places=2)
        self.assertEqual(doc["etaEpochSecond"], local_ms(2026, 12, 31, 13, 3) // 1000)
        self.assertEqual(doc["etaText"], "13分钟 · 8.5公里 · 13:03到达")
        self.assertEqual(doc["state"], "S3")
        self.assertEqual(doc["layout"], "split")
        self.assertEqual(doc["roi"]["name"], "F-split")
        self.assertEqual((doc["roi"]["x"], doc["roi"]["y"], doc["roi"]["w"], doc["roi"]["h"]), (8.3, 84.7, 65.1, 9.0))

    def test_split_groups_missing_or_merged(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 50)
        # merged into one continuous string (no large group gaps) -> ocr_missing
        frame = F.build_eta_split_frame(groups=("8.5公里13分钟下午1:03到达", "", ""),
                                       group_x=[400, 430, 460])
        doc = proc.process(frame, now, True, "split", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "ocr_missing")
        # only two groups drawn -> ocr_missing
        frame = F.build_eta_split_frame(groups=("8.5公里", "13分钟", ""))
        doc = proc.process(frame, now, True, "split", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "ocr_missing")

    def test_split_format_and_range(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 50)
        frame = F.build_eta_split_frame(groups=("8.5公里", "13分钟", "下午1:62到达"))
        doc = proc.process(frame, now, True, "split", 0.9, {}, nav_doc())
        self.assertEqual(doc["rejectReason"], "range")
        proc = self.make_proc()
        frame = F.build_eta_split_frame(groups=("8.5公里", "13分钟", "下午1:03时达"))
        doc = proc.process(frame, now, True, "split", 0.9, {}, nav_doc())
        self.assertEqual(doc["rejectReason"], "format")

    # ---------- diagnostics / noise filtering / vision-config eta options ----------

    def _full_builder(self, line1="13分钟 8.6公里", line2="下午1:02到达"):
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.eta_roi_px("F-full")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 28, 34))
        x0 = roi["x"] + 16
        F.draw_eta_text(b, x0, roi["y"] + 14, line1, fg=(240, 244, 248), bg=(20, 22, 26))
        F.draw_eta_text(b, x0, roi["y"] + 66, line2, fg=(240, 244, 248), bg=(20, 22, 26))
        return b, roi

    @staticmethod
    def _px_rect_pct(x, y, w, h, fw=1920, fh=720):
        return {"x": x * 100.0 / fw, "y": y * 100.0 / fh, "w": w * 100.0 / fw, "h": h * 100.0 / fh}

    def test_failure_and_success_diagnostics(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 49)
        doc = proc.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("detail"))
        diag = doc["diagnostics"]
        self.assertEqual(diag["stage"], "ok")
        self.assertEqual(diag["lineCount"], 2)
        self.assertEqual(len(diag["lines"]), 2)
        self.assertIn("13分钟8.6公里", diag["lines"][0]["chars"])
        self.assertGreater(diag["lines"][0]["avgScore"], 0.78)
        self.assertTrue(diag["templatesLoaded"] is True)
        self.assertTrue(diag["templatesSource"].endswith("eta_templates.json"))
        self.assertIsNotNone(diag["roiPx"])
        self.assertEqual(diag["roiPx"]["x"], F.eta_roi_px("F-full")["x"])
        self.assertIsInstance(diag["bg"], (int, float))
        self.assertIsInstance(diag["thr"], int)
        self.assertIsInstance(diag["bright"], bool)
        self.assertGreater(diag["maskPixels"], 0)
        self.assertGreater(diag["componentsKept"], 0)
        self.assertTrue(diag["glyphMatches"])
        self.assertEqual(set(diag["glyphMatches"][0].keys()), {"char", "best", "second", "x0", "x1"})
        self.assertEqual(doc["detail"], "")
        # failure: hidden line 2 -> ocr_missing diagnostics with 1 band
        proc2 = self.make_proc()
        bad = proc2.process(F.build_eta_full_frame(hide_line2=True), now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(bad["active"])
        self.assertEqual(bad["rejectReason"], "ocr_missing")
        self.assertIn("full lines=1", bad["detail"])
        bd = bad["diagnostics"]
        self.assertEqual(bd["stage"], "line_spans")
        self.assertEqual(bd["lineCount"], 1)
        self.assertEqual(bd["lines"][0]["glyphs"], 9)
        self.assertEqual(bd["lines"][0]["chars"], "")
        self.assertTrue(bd["templatesLoaded"])
        self.assertIn("full lines=1", bd["detail"])
        self.assertEqual(proc2.last_detail, bad["detail"])
        # failure after OCR: cross check -> stage parse with recognized chars
        proc3 = self.make_proc()
        cross = proc3.process(F.build_eta_full_frame(), local_ms(2026, 12, 31, 12, 45),
                              True, "full", 0.9, {}, nav_doc())
        self.assertEqual(cross["rejectReason"], "cross")
        self.assertEqual(cross["diagnostics"]["stage"], "parse")
        self.assertIn("cross check failed", cross["detail"])
        self.assertEqual(cross["diagnostics"]["lineCount"], 2)
        self.assertEqual(len(cross["diagnostics"]["glyphMatches"]), 17)
        self.assertTrue(cross["diagnostics"]["lines"][0]["chars"])

    def test_filter_noise_drops_border_bar_and_tiny_row_band(self):
        now = local_ms(2026, 12, 31, 12, 49)
        b, roi = self._full_builder()
        # drag bar touching the top ROI border (thin -> border component filter)
        b.fill_rect(roi["x"] + 250, roi["y"], roi["x"] + 550, roi["y"] + 9, (190, 194, 200))
        frame = b.frame()
        proc = self.make_proc()
        doc = proc.process(frame, now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + doc.get("detail", ""))
        self.assertGreaterEqual(doc["diagnostics"]["droppedComponents"], 1)
        # filterNoise=false via config keeps the bar -> 3 lines -> ocr_missing
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({"eta": {"filterNoise": False}}), encoding="utf-8")
            off = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(cfg))
            self.assertFalse(off.filter_noise)
            doc2 = off.process(frame, now, True, "full", 0.9, {}, nav_doc())
            self.assertFalse(doc2["active"])
            self.assertEqual(doc2["rejectReason"], "ocr_missing")
            self.assertIn("full lines=3", doc2["detail"])
            self.assertEqual(doc2["diagnostics"]["stage"], "line_spans")
            self.assertEqual(doc2["diagnostics"]["lineCount"], 3)
        # tiny horizontal band in the middle (not border-touching): dropped by row band filter
        b2, roi2 = self._full_builder()
        b2.fill_rect(roi2["x"] + 300, roi2["y"] + 47, roi2["x"] + 520, roi2["y"] + 52, (230, 232, 236))
        frame2 = b2.frame()
        proc2 = self.make_proc()
        doc3 = proc2.process(frame2, now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc3["active"], doc3.get("rejectReason") + " " + doc3.get("detail", ""))
        self.assertGreaterEqual(doc3["diagnostics"]["droppedBands"], 1)

    def test_exclude_and_text_areas_config(self):
        now = local_ms(2026, 12, 31, 12, 49)
        b, roi = self._full_builder()
        # control block inside the ROI bottom (not touching the border, tall
        # enough to survive the row-band filter) -> extra band
        cx, cy, cw, ch = roi["x"] + 330, roi["y"] + 104, 34, 20
        b.fill_rect(cx, cy, cx + cw, cy + ch, (242, 246, 251))
        frame = b.frame()
        base = self.make_proc()
        doc = base.process(frame, now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "ocr_missing")
        self.assertIn("full lines=3", doc["detail"])
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            # exclude the control block (full-frame percent rect)
            ex_rect = self._px_rect_pct(cx - 4, cy - 4, cw + 8, ch + 8)
            cfg.write_text(json.dumps({"eta": {"exclude": [ex_rect]}}), encoding="utf-8")
            proc_ex = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(cfg))
            doc_ex = proc_ex.process(frame, now, True, "full", 0.9, {}, nav_doc())
            self.assertTrue(doc_ex["active"], doc_ex.get("rejectReason") + " " + doc_ex.get("detail", ""))
            expected_px = eta_ocr.vision_rois.pct_rect_to_px(
                {"name": "ex", "x": ex_rect["x"], "y": ex_rect["y"], "w": ex_rect["w"], "h": ex_rect["h"]},
                1920, 720)
            self.assertEqual(doc_ex["diagnostics"]["excludedPx"], expected_px["w"] * expected_px["h"])
            self.assertEqual(doc_ex["diagnostics"]["lineCount"], 2)
            # textAreas replaces the F-full crop: clip above the control block
            cfg.write_text(json.dumps({"eta": {"textAreas": [
                self._px_rect_pct(roi["x"], roi["y"], roi["w"], 100)]}}), encoding="utf-8")
            proc_ta = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(cfg))
            doc_ta = proc_ta.process(frame, now, True, "full", 0.9, {}, nav_doc())
            self.assertTrue(doc_ta["active"], doc_ta.get("rejectReason") + " " + doc_ta.get("detail", ""))
            self.assertEqual(doc_ta["roi"]["name"], "textArea")
            self.assertEqual(doc_ta["diagnostics"]["roiPx"]["h"], 100)
            # invalid config entries are ignored and reported
            cfg.write_text(json.dumps({"eta": {"exclude": [{"x": -5, "y": 1, "w": 2, "h": 2}],
                                                "nccMin": 2, "filterNoise": "yes"}}), encoding="utf-8")
            proc_bad = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(cfg))
            self.assertEqual(proc_bad.exclude_pct, [])
            self.assertEqual(proc_bad.ncc_min, eta_ocr.NCC_MIN)
            self.assertTrue(proc_bad.filter_noise)
            self.assertEqual(len(proc_bad.config_errors), 3)

    def test_ncc_min_config_override(self):
        now = local_ms(2026, 12, 31, 12, 49)
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "vision-config.json"
            cfg.write_text(json.dumps({"eta": {"nccMin": 0.99}}), encoding="utf-8")
            proc = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(cfg))
            self.assertEqual(proc.ncc_min, 0.99)
            doc = proc.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, nav_doc())
            self.assertFalse(doc["active"])
            self.assertEqual(doc["rejectReason"], "low_confidence")
            self.assertEqual(doc["diagnostics"]["stage"], "ocr")

    def test_inactive_and_layout_unknown(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 49)
        doc = proc.process(None, now, False, "full", 0.0, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "nav_inactive")
        self.assertIsNone(doc["state"])
        self.assertIsNone(doc["remainingMinutes"])
        doc = proc.process(F.build_eta_full_frame(), now, True, "unknown", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "ocr_missing")
        self.assertEqual(doc["state"], None)


class EtaSegmentationDiagTests(unittest.TestCase):
    def make_proc(self, cfg=None):
        if cfg is None:
            return eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "vision-config.json"
            path.write_text(json.dumps(cfg), encoding="utf-8")
            return eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(path))

    def make_custom(self):
        def make(over):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            path = Path(tmp.name) / "vision-config.json"
            path.write_text(json.dumps(over), encoding="utf-8")
            return eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(path))

        return make

    def split_frame(self, groups, spacing=None, bridge=None):
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.eta_roi_px("F-split")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 28, 34))
        y = roi["y"] + 20
        xs = [roi["x"] + 40, roi["x"] + 430, roi["x"] + 780]
        spacing = spacing or {}
        for i, text in enumerate(groups):
            F.draw_eta_text(b, xs[i], y, text, fg=(240, 244, 248), bg=(20, 22, 26),
                            spacing=spacing.get(i, 5))
        if bridge:
            # connect adjacent glyph components with a thin top bar so the
            # candidate is one wide component that only valley splitting can cut
            x0, x1, yy, th = bridge
            b.fill_rect(x0, yy, x1, yy + th, (240, 244, 248))
        return b.frame(seq=1, capture_ms=120)

    def test_components_segmentation_and_glued_characters(self):
        now = local_ms(2026, 12, 31, 12, 50)
        # baseline split works with the default components segmentation
        proc = self.make_proc()
        doc = proc.process(F.build_eta_split_frame(), now, True, "split", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason"))
        diag = doc["diagnostics"]
        self.assertEqual(diag["segmentMode"], "components")
        self.assertEqual(diag["charGapMergePx"], 0.0)
        self.assertEqual(diag["valleyRatio"], 0.15)
        self.assertEqual(diag["groups"], ["8.5公里", "13分钟", "下午1:03到达"])
        self.assertTrue(diag["keptComponents"])
        for comp in diag["keptComponents"]:
            for key in ("x0", "x1", "y0", "y1", "size"):
                self.assertIn(key, comp)
        self.assertLessEqual(len(diag["keptComponents"]), 32)
        self.assertGreater(diag["procMs"], 0)
        # projection mode still works as a fallback (old segmentation)
        proc_proj = self.make_custom()({"eta": {"segmentMode": "projection"}})
        doc_proj = proc_proj.process(F.build_eta_split_frame(), now, True, "split", 0.9, {}, nav_doc())
        self.assertTrue(doc_proj["active"], doc_proj.get("rejectReason"))
        self.assertEqual(doc_proj["diagnostics"]["segmentMode"], "projection")
        # glued glyphs (spacing 0, no pixel gap) in the minute group must split and match
        glued = self.split_frame(("8.5公里", "13分钟", "下午1:03到达"), spacing={1: 0})
        proc2 = self.make_proc()
        doc2 = proc2.process(glued, now, True, "split", 0.9, {}, nav_doc())
        self.assertTrue(doc2["active"], doc2.get("rejectReason") + " " + str(doc2.get("detail")))
        self.assertEqual(doc2["remainingKm"], 8.5)
        self.assertEqual(doc2["remainingMinutes"], 13)
        self.assertEqual(doc2["diagnostics"]["groups"], ["8.5公里", "13分钟", "下午1:03到达"])
        # 1 px spacing (spacing 1) stays separate by default and also with charGapMergePx=1
        spaced = self.split_frame(("8.5公里", "13分钟", "下午1:03到达"), spacing={0: 1})
        doc3 = self.make_proc().process(spaced, now, True, "split", 0.9, {}, nav_doc())
        self.assertTrue(doc3["active"], doc3.get("rejectReason") + " " + str(doc3.get("detail")))
        self.assertEqual(doc3["remainingKm"], 8.5)
        proc_merge = self.make_custom()({"eta": {"charGapMergePx": 1}})
        doc4 = proc_merge.process(spaced, now, True, "split", 0.9, {}, nav_doc())
        self.assertEqual(proc_merge.char_gap_merge_px, 1.0)
        self.assertTrue(doc4["active"], doc4.get("rejectReason") + " " + str(doc4.get("detail")))
        self.assertEqual(doc4["remainingKm"], 8.5)
        self.assertEqual(doc4["diagnostics"]["charGapMergePx"], 1.0)

    def test_collect_all_glyph_matches_on_failures(self):
        now = local_ms(2026, 12, 31, 12, 49)
        proc = self.make_proc()
        # low confidence on the first glyph still matches every glyph on both lines
        proc.matcher.match = lambda glyph: ("?", 0.5, 0.4)
        doc = proc.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "low_confidence")
        diag = doc["diagnostics"]
        self.assertEqual(len(diag["glyphMatches"]), 17, "all glyphs of both lines collected")
        for entry in diag["glyphMatches"]:
            for key in ("char", "best", "second", "x0", "x1"):
                self.assertIn(key, entry)
        self.assertEqual(len(diag["lines"]), 2)
        self.assertEqual(diag["lines"][0]["glyphs"], 9)
        self.assertEqual(diag["lines"][0]["chars"], "")
        self.assertLessEqual(len(diag["glyphMatches"]), 32)
        # format failure also carries complete matches
        doc2 = self.make_proc().process(F.build_eta_full_frame(line2="下午1:02时达"), now, True, "full", 0.9, {}, nav_doc())
        self.assertEqual(doc2["rejectReason"], "format")
        self.assertEqual(len(doc2["diagnostics"]["glyphMatches"]), 17)
        chars = doc2["diagnostics"]["lines"][1]["chars"]
        self.assertIn("时", chars)
        # split failure: all glyphs collected even when grouping fails (2 groups only)
        frame = F.build_eta_split_frame(groups=("8.5公里", "13分钟", ""))
        doc3 = self.make_proc().process(frame, now, True, "split", 0.9, {}, nav_doc())
        self.assertEqual(doc3["rejectReason"], "ocr_missing")
        self.assertTrue(doc3["diagnostics"]["glyphMatches"])
        self.assertIn("gaps", doc3["diagnostics"])

    def test_multi_threshold_alt_diagnostic(self):
        now = local_ms(2026, 12, 31, 12, 49)
        # default: multiThreshold false -> no altThreshold
        doc_off = self.make_proc().process(F.build_eta_full_frame(line2="下午1:02时达"), now, True, "full", 0.9, {}, nav_doc())
        self.assertEqual(doc_off["rejectReason"], "format")
        self.assertIsNone(doc_off["diagnostics"]["altThreshold"])
        # enabled: second threshold bg+0.5*(fg-bg) re-run recorded on failure
        proc = self.make_custom()({"eta": {"multiThreshold": True}})
        doc = proc.process(F.build_eta_full_frame(line2="下午1:02时达"), now, True, "full", 0.9, {}, nav_doc())
        self.assertEqual(doc["rejectReason"], "format")
        alt = doc["diagnostics"]["altThreshold"]
        self.assertIsInstance(alt, dict)
        self.assertIn("thr", alt)
        self.assertIn("lineCount", alt)
        self.assertIsInstance(alt["glyphMatches"], list)
        self.assertLessEqual(len(alt["glyphMatches"]), 3)
        for entry in alt["glyphMatches"]:
            self.assertIn("char", entry)
            self.assertIn("best", entry)
        # success does not add altThreshold
        doc_ok = proc.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc_ok["active"], doc_ok.get("rejectReason"))
        self.assertIsNone(doc_ok["diagnostics"]["altThreshold"])

    def test_roi_not_text_guard_and_diagnostics(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 49)
        # speckle noise in the ETA ROI: mask ratio ~0.38 > 0.25 -> guard, no OCR
        doc = proc.process(F.build_speckle_eta_frame(), now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "roi_not_text")
        self.assertIn("roi_not_text", eta_ocr.REJECT_ENUM)
        diag = doc["diagnostics"]
        self.assertEqual(diag["stage"], "guard")
        self.assertTrue(diag["guard"])
        self.assertGreater(diag["maskRatio"], eta_ocr.GUARD_MASK_RATIO_MAX)
        self.assertGreater(diag["maskRatio"], 0.25)
        self.assertIn("maxCompRatio", diag)
        self.assertIn("mask ratio", doc["detail"])
        self.assertIn("max comp", doc["detail"])
        self.assertEqual(diag["glyphMatches"], [])
        self.assertEqual(diag["lines"], [])
        # positive: normal frame never trips the guard and reports the ratios
        proc2 = self.make_proc()
        ok = proc2.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(ok["active"], ok.get("rejectReason"))
        od = ok["diagnostics"]
        self.assertFalse(od["guard"])
        self.assertLess(od["maskRatio"], eta_ocr.GUARD_MASK_RATIO_MAX)
        self.assertLess(od["maxCompRatio"], eta_ocr.GUARD_MAX_COMP_RATIO_MAX)
        self.assertEqual(od["stage"], "ok")
        # pure guard metrics: max-component branch (mask ratio <= 25%, one
        # component > 20% of the ROI area) and non-tripped text-like values
        g_comp = eta_ocr.text_guard_metrics(22000, [{"size": 22000}], 100000)
        self.assertEqual(g_comp["maskRatio"], 0.22)
        self.assertEqual(g_comp["maxCompRatio"], 0.22)
        self.assertTrue(g_comp["guard"])
        g_text = eta_ocr.text_guard_metrics(2789, [{"size": 252}, {"size": 240}], 93704)
        self.assertFalse(g_text["guard"])
        self.assertLess(g_text["maskRatio"], 0.05)
        self.assertLess(g_text["maxCompRatio"], 0.01)
        g_many = eta_ocr.text_guard_metrics(30000, [{"size": 100}] * 300, 100000)
        self.assertEqual(g_many["maskRatio"], 0.3)
        self.assertEqual(g_many["maxCompRatio"], 0.001)
        self.assertTrue(g_many["guard"], "many small components still trip the mask-ratio guard")
        # exactly at the limits is not tripped (strict >)
        g_edge = eta_ocr.text_guard_metrics(25000, [{"size": 20000}], 100000)
        self.assertFalse(g_edge["guard"])

    def test_text_areas_layout_and_pane_and_exclude_pane(self):
        now = local_ms(2026, 12, 31, 12, 49)
        proc = self.make_custom()({
            "eta": {
                "textAreas": [
                    {"x": 5.0, "y": 10.0, "w": 20.0, "h": 20.0, "layout": "split", "pane": "left"},
                    {"x": 6.0, "y": 78.0, "w": 36.0, "h": 19.0, "layout": "full"},
                ],
                "exclude": [
                    {"x": 1.0, "y": 1.0, "w": 3.0, "h": 3.0, "pane": "left"},
                ],
            }
        })
        self.assertEqual(len(proc.text_area_pct), 2)
        self.assertEqual(proc.text_area_pct[0]["layout"], "split")
        self.assertEqual(proc.text_area_pct[0]["pane"], "left")
        self.assertEqual(proc.exclude_pct[0]["pane"], "left")
        frame = F.build_eta_full_frame()
        # full layout picks the explicit layout=full entry
        area_full = proc._pick_text_area("full", frame)
        exp_full = eta_ocr.vision_rois.pct_rect_to_px(
            {"name": "t", "x": 6.0, "y": 78.0, "w": 36.0, "h": 19.0}, 1920, 720)
        self.assertEqual((area_full["x"], area_full["y"], area_full["w"], area_full["h"]),
                         (exp_full["x"], exp_full["y"], exp_full["w"], exp_full["h"]))
        # split layout picks the left-pane entry relative to seam_x
        area_split = proc._pick_text_area("split", frame, seam_x=1000)
        exp_split = eta_ocr.vision_rois.pct_rect_to_px(
            {"name": "t", "x": 5.0, "y": 10.0, "w": 20.0, "h": 20.0, "pane": "left"}, 1920, 720, seam_x=1000)
        self.assertEqual((area_split["x"], area_split["w"]), (exp_split["x"], exp_split["w"]))
        self.assertEqual((area_split["x"], area_split["w"]), (50, 200))
        self.assertEqual(area_split["pane"], "left")
        # split without seam falls back to full-frame percentages (paneApplied false)
        area_fb = proc._pick_text_area("split", frame, seam_x=None)
        self.assertEqual((area_fb["x"], area_fb["w"]), (96, 384))
        self.assertFalse(area_fb["paneApplied"])
        # exclude pane: boxes are converted relative to seam_x
        roi_px = eta_ocr.vision_rois.pct_rect_to_px(
            [r for r in eta_ocr.vision_rois.load_rois(ETA_ROIS)["rois"] if r["name"] == "F-split"][0], 1920, 720)
        boxes = proc._exclude_boxes(frame, roi_px, seam_x=1000)
        self.assertEqual(len(boxes), 1)
        self.assertEqual((boxes[0]["x"], boxes[0]["y"], boxes[0]["w"], boxes[0]["h"]), (10, 7, 30, 22))
        self.assertEqual(boxes[0]["pane"], "left")
        self.assertTrue(boxes[0]["paneApplied"])
        # invalid layout/pane values are rejected in configErrors
        bad = self.make_custom()({"eta": {"textAreas": [
            {"x": 1, "y": 1, "w": 10, "h": 10, "layout": "weird"},
            {"x": 1, "y": 1, "w": 10, "h": 10, "pane": "middle"},
        ]}})
        self.assertEqual(bad.text_area_pct, [])
        self.assertEqual(len(bad.config_errors), 2)

    def test_legacy_text_areas_untagged_rules_preserved(self):
        proc = self.make_custom()({"eta": {"textAreas": [
            {"x": 1, "y": 2, "w": 10, "h": 10},
            {"x": 5, "y": 6, "w": 20, "h": 10},
        ]}})
        frame = F.build_eta_full_frame()
        full_area = proc._pick_text_area("full", frame)
        self.assertEqual((full_area["x"], full_area["y"]), (int(round(1 / 100.0 * 1920)), int(round(2 / 100.0 * 720))))
        split_area = proc._pick_text_area("split", frame)
        self.assertEqual((split_area["x"], split_area["y"]), (int(round(5 / 100.0 * 1920)), int(round(6 / 100.0 * 720))))

    def test_glued_wide_component_valley_split_direct(self):
        proc = self.make_proc()
        # synthetic mask: two 8px-wide blocks joined by a 1px top bridge; valley at center
        w, h = 48, 30
        mask = [0] * (w * h)
        for y in range(2, h - 2):
            for x in range(2, 13):
                mask[y * w + x] = 1
            for x in range(22, 33):
                mask[y * w + x] = 1
        for x in range(2, 33):
            mask[2 * w + x] = 1
        proc._last_components = [{"x0": 2, "x1": 32, "y0": 2, "y1": h - 3, "size": 400}]
        cand = {"x0": 2, "x1": 32, "y0": 2, "y1": h - 3, "size": 400}
        pieces = proc._split_wide_candidate(mask, w, cand, h - 4)
        self.assertEqual(len(pieces), 2, pieces)
        self.assertLess(pieces[0]["x1"], pieces[1]["x0"])
        self.assertEqual((pieces[0]["x0"], pieces[1]["x1"]), (2, 32))
        self.assertLess(pieces[0]["x1"], pieces[1]["x0"])


class EtaV0115Tests(unittest.TestCase):
    """v0.11.5: width model / soft glyph path / pixel row projection / spanning blocks."""

    def make_proc(self, cfg=None):
        if cfg is None:
            return eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "vision-config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(path))

    @staticmethod
    def now_ms(hh, mm, ss=0):
        return local_ms(2026, 12, 31, hh, mm, ss)

    def split_frame_custom(self, km="52公里", mn="46分钟", parts=("下午", "6", ":", "42到达"),
                           gap6=1, x3=None, seq=1):
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.eta_roi_px("F-split")
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 28, 34))
        y = roi["y"] + 20
        F.draw_eta_text(b, roi["x"] + 40, y, km)
        F.draw_eta_text(b, roi["x"] + 430, y, mn)
        pen = roi["x"] + (780 if x3 is None else x3)
        pen, _ = F.draw_eta_text(b, pen, y, parts[0])
        pen, _ = F.draw_eta_text(b, pen, y, parts[1])
        pen += gap6
        pen, _ = F.draw_eta_text(b, pen, y, parts[2])
        F.draw_eta_text(b, pen, y, parts[3])
        return b.frame(seq=seq, capture_ms=120)

    def full_frame_with_blocks(self, blocks, extra_left=0):
        b = F.FrameBuilder(1920, 720, "bgra32", (18, 22, 28))
        roi = F.eta_roi_px("F-full")
        b.fill_rect(roi["x"] - extra_left, roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 28, 34))
        x0 = roi["x"] + 16
        F.draw_eta_text(b, x0, roi["y"] + 14, "13分钟 8.6公里", fg=(240, 244, 248), bg=(20, 22, 26))
        F.draw_eta_text(b, x0, roi["y"] + 66, "下午1:02到达", fg=(240, 244, 248), bg=(20, 22, 26))
        for (bx0, by0) in blocks:
            b.fill_rect(bx0, by0, bx0 + 36, by0 + 38, (240, 244, 248))
        return b.frame(seq=1, capture_ms=120)

    def test_split_realistic_text_and_punctuation_boundaries(self):
        # 52公里 46分钟 下午6:42到达 -> strict path success
        proc = self.make_proc()
        now = self.now_ms(17, 56)
        doc = proc.process(F.build_eta_split_frame(groups=("52公里", "46分钟", "下午6:42到达")),
                           now, True, "split", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + str(doc.get("detail")))
        self.assertEqual(doc["remainingMinutes"], 46)
        self.assertEqual(doc["remainingKm"], 52)
        self.assertEqual(doc["etaText"], "46分钟 · 52公里 · 18:42到达")
        # 6 + ':' with 0/1/2 px gap: '6:' must stay two glyphs (not merged)
        for gap in (0, 1, 2):
            proc = self.make_proc()
            frame = self.split_frame_custom(gap6=gap)
            doc = proc.process(frame, now, True, "split", 0.9, {}, nav_doc())
            with self.subTest(gap=gap):
                self.assertTrue(doc["active"], doc.get("rejectReason") + " " + str(doc.get("detail")))
                diag = doc["diagnostics"]
                self.assertEqual(diag["groups"], ["52公里", "46分钟", "下午6:42到达"])
                self.assertEqual(diag["lines"][0]["glyphs"], 16, "6 and : remain separate glyphs")
                self.assertEqual(doc["remainingKm"], 52)
                self.assertEqual(doc["remainingMinutes"], 46)

    def test_width_model_keeps_cjk_and_splits_glued(self):
        proc = self.make_proc()
        # model from kept components: digits ~14 px, CJK ~30 px at bh=32
        comps = [
            {"x0": 0, "x1": 13, "y0": 0, "y1": 31},
            {"x0": 20, "x1": 33, "y0": 0, "y1": 31},
            {"x0": 40, "x1": 69, "y0": 0, "y1": 31},
            {"x0": 80, "x1": 109, "y0": 0, "y1": 31},
        ]
        model = proc._char_width_model(comps, 32)
        self.assertEqual(model["cjkW"], 30.0)
        self.assertEqual(model["digitW"], 18.56)
        # empty wide -> fallback 0.9*bh
        self.assertEqual(proc._char_width_model([], 30)["cjkW"], 27.0)
        # a 30 px wide CJK glyph (like 午) at bh=32 is NOT valley-split
        w, h = 60, 40
        mask = [0] * (w * h)
        for y in range(2, 34):
            for x in range(6, 36):
                mask[y * w + x] = 1
        # light middle column so a naive splitter would cut it
        for y in range(10, 26):
            for x in range(20, 23):
                mask[y * w + x] = 0
        cand = {"x0": 6, "x1": 35, "y0": 2, "y1": 33, "size": 0}
        pieces = proc._split_wide_candidate(mask, w, cand, 32, cjk_w=30.0, digit_w=18.56)
        self.assertEqual(len(pieces), 1, "30px CJK glyph must not be split")
        # two glued 14 px digits (combined 34 px > 1.05*cjk) are split in two
        w2, h2 = 80, 40
        mask2 = [0] * (w2 * h2)
        for y in range(2, 34):
            for x in list(range(4, 18)) + list(range(22, 36)):
                mask2[y * w2 + x] = 1
        for y in range(2, 34):
            mask2[y * w2 + 19] = 1
        mask2[2 * w2 + 19] = 1
        cand2 = {"x0": 4, "x1": 35, "y0": 2, "y1": 33, "size": 0}
        pieces2 = proc._split_wide_candidate(mask2, w2, cand2, 32, cjk_w=30.0, digit_w=18.56)
        self.assertEqual(len(pieces2), 2, pieces2)
        self.assertEqual((pieces2[0]["x0"], pieces2[1]["x1"]), (4, 35))

    def _soft_wrapper(self, proc, soft_chars, best=0.71, second=0.66):
        real = proc.matcher.match
        calls = {"n": 0}

        def wrapped(glyph):
            ch, b, s = real(glyph)
            if ch in soft_chars:
                return ch, best, second
            return ch, b, s

        proc.matcher.match = wrapped
        return calls

    def test_soft_glyph_km_pending_then_confirmed(self):
        now = self.now_ms(17, 56)
        proc = self.make_proc()
        self._soft_wrapper(proc, ("5",), best=0.71, second=0.66)  # margin 0.05 >= 0.015
        frame = self.split_frame_custom()
        d1 = proc.process(frame, now, True, "split", 0.9, {}, nav_doc())
        self.assertFalse(d1["active"])
        self.assertEqual(d1["rejectReason"], "soft_pending")
        self.assertEqual(d1["checks"], {"present": True, "format": True, "range": True,
                                        "continuity": True, "cross": True})
        self.assertIsNone(d1["remainingKm"])
        self.assertIsNone(d1["remainingMinutes"])
        self.assertIsNone(d1["etaText"])
        self.assertEqual(d1["diagnostics"]["groupSoft"], [1, 0, 0])
        self.assertEqual(d1["diagnostics"]["stage"], "soft_pending")
        self.assertIn("soft_pending", d1["detail"])
        self.assertTrue(d1["diagnostics"]["softGlyphs"])
        # next frame reproduces the same km token (still soft) -> accepted
        d2 = proc.process(self.split_frame_custom(seq=2), now + 5000, True, "split", 0.9, {}, nav_doc())
        self.assertTrue(d2["active"], d2.get("rejectReason") + " " + str(d2.get("detail")))
        self.assertEqual(d2["remainingKm"], 52)
        self.assertEqual(d2["remainingMinutes"], 46)
        self.assertEqual(d2["etaText"], "46分钟 · 52公里 · 18:42到达")
        self.assertEqual(d2["diagnostics"]["softUsed"], 1)
        self.assertTrue(d2["diagnostics"]["softPendingConfirmed"])
        self.assertLessEqual(d2["confidence"], 0.95)
        self.assertIsNone(proc.soft_pending)

    def test_soft_glyph_km_pending_different_answer_keeps_waiting(self):
        now = self.now_ms(17, 56)
        proc = self.make_proc()
        self._soft_wrapper(proc, ("5",), best=0.71, second=0.66)
        d1 = proc.process(self.split_frame_custom(km="52公里"), now, True, "split", 0.9, {}, nav_doc())
        self.assertEqual(d1["rejectReason"], "soft_pending")
        # second frame reads a different km (54) with a soft glyph: never publish,
        # stay pending with the new candidate value
        d2 = proc.process(self.split_frame_custom(km="54公里", seq=2), now + 5000, True, "split",
                          0.9, {}, nav_doc())
        self.assertFalse(d2["active"])
        self.assertEqual(d2["rejectReason"], "soft_pending")
        self.assertIsNone(d2["remainingKm"])
        self.assertEqual(proc.soft_pending["km"], "54")
        # a third frame reproduces 54 -> accepted
        d3 = proc.process(self.split_frame_custom(km="54公里", seq=3), now + 10000, True, "split",
                          0.9, {}, nav_doc())
        self.assertTrue(d3["active"], d3.get("rejectReason"))
        self.assertEqual(d3["remainingKm"], 54)

    def test_soft_glyph_minute_group_accepts_immediately(self):
        now = self.now_ms(17, 56)
        proc = self.make_proc()
        # '4' soft in the minute group: km group all strong -> published
        self._soft_wrapper(proc, ("4",), best=0.72, second=0.66)
        proc.matcher.set_candidates = proc.matcher.set_candidates
        doc = proc.process(self.split_frame_custom(), now, True, "split", 0.9, {}, nav_doc())
        # '4' also appears in the arrival group; both are soft -> 2 soft total
        self.assertTrue(doc["active"], doc.get("rejectReason") + " " + str(doc.get("detail")))
        self.assertEqual(doc["remainingMinutes"], 46)
        self.assertEqual(doc["etaText"], "46分钟 · 52公里 · 18:42到达")
        self.assertEqual(doc["diagnostics"]["softUsed"], 2)
        self.assertLessEqual(doc["confidence"], 0.95)
        self.assertEqual(doc["diagnostics"]["groupSoft"], [0, 1, 1])

    def test_soft_limits_and_margin_rejections(self):
        now = self.now_ms(17, 56)
        # soft glyphs over softMaxGlyphs (2) in one group -> low_confidence
        proc = self.make_proc()
        self._soft_wrapper(proc, ("5", "2", "公"), best=0.71, second=0.66)
        doc = proc.process(self.split_frame_custom(), now, True, "split", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "low_confidence")
        self.assertIn("soft_glyphs_over_limit", str(doc["detail"]) + str(doc["diagnostics"].get("softGlyphs")))
        # strong anchors < 2 in a group -> low_confidence
        proc = self.make_proc()
        self._soft_wrapper(proc, ("5", "公"), best=0.71, second=0.66)
        frame = self.split_frame_custom(km="5公里", mn="46分钟")
        doc = proc.process(frame, self.now_ms(17, 55), True, "split", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "low_confidence")
        self.assertEqual(len(doc["diagnostics"]["softGlyphs"]), 2)
        # softGlyph=false disables the soft path
        proc = self.make_proc({"eta": {"softGlyph": False}})
        self.assertFalse(proc.soft_glyph)
        self._soft_wrapper(proc, ("5",), best=0.71, second=0.66)
        doc = proc.process(self.split_frame_custom(), now, True, "split", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "low_confidence")
        # margin below softMarginMin (0.015) is rejected (0.71 - 0.70 = 0.01)
        proc = self.make_proc()
        self._soft_wrapper(proc, ("5",), best=0.71, second=0.70)
        doc = proc.process(self.split_frame_custom(), now, True, "split", 0.9, {}, nav_doc())
        self.assertFalse(doc["active"])
        self.assertEqual(doc["rejectReason"], "low_confidence")

    def test_full_layout_soft_line_pending_and_confirm(self):
        now = self.now_ms(12, 49)
        proc = self.make_proc()
        self._soft_wrapper(proc, ("6",), best=0.71, second=0.66)
        d1 = proc.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, nav_doc())
        self.assertFalse(d1["active"])
        self.assertEqual(d1["rejectReason"], "soft_pending")
        d2 = proc.process(F.build_eta_full_frame(seq=2), now + 5000, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(d2["active"], d2.get("rejectReason"))
        self.assertEqual(d2["etaText"], "13分钟 · 8.6公里 · 13:02到达")
        self.assertLessEqual(d2["confidence"], 0.95)
        # soft in arrival line (line 2) accepts immediately with lower confidence
        proc2 = self.make_proc()
        self._soft_wrapper(proc2, ("下",), best=0.72, second=0.66)
        d3 = proc2.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(d3["active"], d3.get("rejectReason"))
        self.assertEqual(d3["diagnostics"]["softUsed"], 1)
        self.assertLessEqual(d3["confidence"], 0.95)

    def test_soft_config_validation(self):
        parsed = eta_ocr.vision_rois.parse_config(None)
        eff = eta_ocr.vision_rois.effective_config(parsed)["eta"]
        self.assertIs(eff["softGlyph"], True)
        self.assertEqual(eff["softNccMin"], 0.60)
        self.assertEqual(eff["softMarginMin"], 0.015)
        self.assertEqual(eff["softMaxGlyphs"], 2)
        self.assertEqual(eff["softRepeatFrames"], 2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "vision-config.json"
            path.write_text(json.dumps({"eta": {
                "softGlyph": "yes", "softNccMin": 0.9, "softMarginMin": 2,
                "softMaxGlyphs": 9, "softRepeatFrames": 0,
            }}), encoding="utf-8")
            proc = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(path))
            self.assertEqual(len(proc.config_errors), 5, proc.config_errors)
            self.assertTrue(proc.soft_glyph)
            self.assertEqual(proc.soft_ncc_min, 0.60)
            path.write_text(json.dumps({"eta": {
                "softGlyph": False, "softNccMin": 0.7, "softMarginMin": 0.05,
                "softMaxGlyphs": 1, "softRepeatFrames": 3,
            }}), encoding="utf-8")
            proc = eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES, config_path=str(path))
            self.assertEqual(proc.config_errors, [])
            self.assertFalse(proc.soft_glyph)
            self.assertEqual(proc.soft_ncc_min, 0.7)
            self.assertEqual(proc.soft_margin_min, 0.05)
            self.assertEqual(proc.soft_max_glyphs, 1)
            self.assertEqual(proc.soft_repeat_frames, 3)
            self.assertEqual(proc._diag_snapshot("ok")["softMaxGlyphs"], 1)

    def test_full_spanning_block_excluded_and_still_parses(self):
        now = self.now_ms(12, 49)
        roi = F.eta_roi_px("F-full")
        x0 = roi["x"] + 16
        y0 = roi["y"]

        def pct(x, y, w, h):
            return {"x": x * 100.0 / 1920, "y": y * 100.0 / 720,
                    "w": w * 100.0 / 1920, "h": h * 100.0 / 720}

        cases = [
            ("line_end", [(x0 + 260, y0 + 8)], 0),
            ("line2_end", [(x0 + 300, y0 + 62)], 0),
            ("line_start", [(roi["x"] - 32, y0 + 10)], 40),
            ("below_text_columns", [(x0 + 120, y0 + 96)], 0),
        ]
        for name, blocks, extra_left in cases:
            with self.subTest(case=name):
                proc = self.make_proc() if not extra_left else self.make_proc({"eta": {"textAreas": [
                    pct(roi["x"] - extra_left, roi["y"], roi["w"] + extra_left, roi["h"])]}})
                doc = proc.process(self.full_frame_with_blocks(blocks, extra_left), now, True,
                                   "full", 0.9, {}, nav_doc())
                self.assertTrue(doc["active"], name + " " + str(doc.get("rejectReason")) + " " +
                                str(doc.get("detail")))
                self.assertEqual(doc["remainingMinutes"], 13)
                self.assertAlmostEqual(doc["remainingKm"], 8.6, places=2)
                diag = doc["diagnostics"]
                self.assertEqual(diag["lineCount"], 2)
                self.assertEqual(len(diag["spanningComponents"]), 1)
                sc = diag["spanningComponents"][0]
                self.assertEqual((sc["x1"] - sc["x0"] + 1, sc["y1"] - sc["y0"] + 1), (36, 38))
                self.assertIn("bandMeta", diag)
                self.assertEqual(diag["bandMeta"]["spanning"], 1)
        # clean frame has no spanning components
        proc = self.make_proc()
        doc = proc.process(self.full_frame_with_blocks([]), now, True, "full", 0.9, {}, nav_doc())
        self.assertTrue(doc["active"])
        self.assertEqual(doc["diagnostics"]["spanningComponents"], [])
        self.assertEqual(doc["diagnostics"]["bandMeta"]["spanning"], 0)
        self.assertGreater(doc["diagnostics"]["bandMeta"]["rowMin"], 0)
        self.assertGreater(doc["diagnostics"]["bandMeta"]["maxRowInk"], 0)


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

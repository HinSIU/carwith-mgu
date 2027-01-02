import json
from pathlib import Path
import sys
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

ETA_KEYS = {
    "version", "source", "timestamp", "updatedAt", "active", "stale", "ageMs", "layout", "state",
    "roi", "remainingMinutes", "remainingKm", "etaEpochSecond", "etaText", "estimate", "confidence",
    "checks", "rejectReason", "frame", "detail", "diagnostics",
}
DIAG_KEYS = {
    "stage", "detail", "lineCount", "lines", "roiPx", "bg", "thr", "bright", "maskPixels",
    "componentsKept", "glyphMatches", "templatesLoaded", "templatesSource",
}
CHECK_KEYS = {"present", "format", "range", "continuity", "cross"}


def local_ms(y, m, d, hh, mm, ss=0):
    return int(time.mktime((y, m, d, hh, mm, ss, 0, 0, -1))) * 1000


NAV = {"maneuver": {"actionCode": 2, "modifierCode": 5}, "roadName": "东平大道", "segmentTotalMeters": 3700}


class EtaContractTests(unittest.TestCase):
    def make_proc(self):
        return eta_ocr.EtaProcessor(ETA_ROIS, TEMPLATES)

    def assert_shape(self, doc):
        self.assertEqual(set(doc.keys()), ETA_KEYS)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["source"], "vision-ocr")
        self.assertEqual(set(doc["checks"].keys()), CHECK_KEYS)
        for k in CHECK_KEYS:
            self.assertIsInstance(doc["checks"][k], bool)
        self.assertIs(doc["estimate"], False)
        self.assertIsInstance(doc["timestamp"], int)
        self.assertIsInstance(doc["updatedAt"], int)
        self.assertIsInstance(doc["ageMs"], int)
        self.assertGreaterEqual(doc["ageMs"], 0)
        self.assertIsInstance(doc["stale"], bool)
        self.assertIsInstance(doc["active"], bool)
        self.assertIn(doc["rejectReason"], eta_ocr.REJECT_ENUM + ("",))
        self.assertIsInstance(doc["layout"], str)
        self.assertIn(doc["state"], ("S1", "S3", None))
        self.assertEqual(set(doc["frame"].keys()), {"w", "h", "seq", "captureMs"})
        self.assertNotIn("--", json.dumps(doc, ensure_ascii=False))
        for key in doc:
            self.assertNotIn("lane", key.lower())
        self.assertNotIn("mapContext", doc)
        self.assertNotIn("raw", doc)
        self.assertNotIn("text", doc)
        self.assertIsInstance(doc["detail"], str)
        self.assertIsInstance(doc["diagnostics"], dict)
        for key in DIAG_KEYS:
            self.assertIn(key, doc["diagnostics"])
        self.assertIsInstance(doc["diagnostics"]["templatesLoaded"], bool)
        self.assertIsInstance(doc["diagnostics"]["templatesSource"], str)
        self.assertIsInstance(doc["diagnostics"]["lines"], list)
        self.assertIsInstance(doc["diagnostics"]["glyphMatches"], list)
        for line in doc["diagnostics"]["lines"]:
            self.assertEqual(set(line.keys()), {"y0", "y1", "glyphs", "chars", "avgScore"})
        for gm in doc["diagnostics"]["glyphMatches"]:
            self.assertEqual(set(gm.keys()), {"char", "best", "second", "x0", "x1"})
        return doc

    def test_success_schema_and_types(self):
        proc = self.make_proc()
        now = local_ms(2026, 12, 31, 12, 49)
        doc = self.assert_shape(proc.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, NAV))
        self.assertTrue(doc["active"])
        self.assertEqual(doc["rejectReason"], "")
        self.assertFalse(doc["stale"])
        self.assertEqual(doc["ageMs"], 0)
        self.assertEqual(doc["timestamp"], now)
        self.assertEqual(doc["updatedAt"], now)
        self.assertEqual(doc["remainingMinutes"], 13)
        self.assertIsInstance(doc["remainingKm"], (int, float))
        self.assertIsInstance(doc["etaEpochSecond"], int)
        self.assertEqual(doc["etaText"], "13分钟 · 8.6公里 · 13:02到达")
        self.assertEqual(doc["roi"], {"name": "F-full", "x": 6.8, "y": 78.5, "w": 35.9, "h": 18.8})
        self.assertEqual(doc["state"], "S1")
        self.assertEqual(doc["checks"], {"present": True, "format": True, "range": True, "continuity": True, "cross": True})
        self.assertNotIn("--", doc["etaText"])
        # split success roi and state
        proc = self.make_proc()
        doc = self.assert_shape(proc.process(F.build_eta_split_frame(), local_ms(2026, 12, 31, 12, 50),
                                             True, "split", 0.9, {}, NAV))
        self.assertTrue(doc["active"])
        self.assertEqual(doc["state"], "S3")
        self.assertEqual(doc["roi"], {"name": "F-split", "x": 8.3, "y": 84.7, "w": 65.1, "h": 9.0})

    def assert_null_failure(self, doc, reason=None):
        self.assert_shape(doc)
        self.assertFalse(doc["active"])
        self.assertIsNone(doc["remainingMinutes"])
        self.assertIsNone(doc["remainingKm"])
        self.assertIsNone(doc["etaEpochSecond"])
        self.assertIsNone(doc["etaText"])
        self.assertIs(doc["estimate"], False)
        self.assertIn(doc["rejectReason"], eta_ocr.REJECT_ENUM)
        self.assertNotEqual(doc["rejectReason"], "")
        if reason is not None:
            self.assertEqual(doc["rejectReason"], reason)
        return doc

    def test_all_reject_reason_enum_values(self):
        now = local_ms(2026, 12, 31, 12, 49)
        full = F.build_eta_full_frame()
        # templates_missing
        t0 = eta_ocr.EtaProcessor(ETA_ROIS, str(Path("/nonexistent/eta_templates.json")))
        self.assert_null_failure(t0.process(full, now, True, "full", 0.9, {}, NAV), "templates_missing")
        # templates_invalid (tmp file)
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{}", encoding="utf-8")
            ti = eta_ocr.EtaProcessor(ETA_ROIS, str(bad))
            self.assert_null_failure(ti.process(full, now, True, "full", 0.9, {}, NAV), "templates_invalid")
        # nav_inactive
        proc = self.make_proc()
        self.assert_null_failure(proc.process(None, now, False, "full", 0.0, {}, NAV), "nav_inactive")
        self.assertIsNone(proc.process(None, now, False, "full", 0.0, {}, NAV)["state"])
        # disabled
        self.assert_null_failure(proc.disabled_doc(now, "full"), "disabled")
        # ocr_missing
        self.assert_null_failure(proc.process(F.build_eta_full_frame(hide_line2=True), now, True, "full", 0.9, {}, NAV),
                                 "ocr_missing")
        # format
        self.assert_null_failure(proc.process(F.build_eta_full_frame(line2="下午1:02时达"), now, True, "full", 0.9, {}, NAV),
                                 "format")
        # range
        self.assert_null_failure(proc.process(F.build_eta_full_frame(line1="0分钟 8.6公里"), now, True, "full", 0.9, {}, NAV),
                                 "range")
        # continuity
        proc = self.make_proc()
        self.assertTrue(proc.process(full, now, True, "full", 0.9, {}, NAV)["active"])
        self.assert_null_failure(proc.process(F.build_eta_full_frame(line1="20分钟 8.6公里", line2="下午1:02到达"),
                                              now + 2000, True, "full", 0.9, {}, NAV), "continuity")
        # cross
        proc = self.make_proc()
        self.assert_null_failure(proc.process(full, local_ms(2026, 12, 31, 12, 45), True, "full", 0.9, {}, NAV),
                                 "cross")
        # low_confidence
        proc = self.make_proc()
        proc.matcher.match = lambda glyph: ("?", 0.5, 0.4)
        self.assert_null_failure(proc.process(full, now, True, "full", 0.9, {}, NAV), "low_confidence")
        # soft_pending: km group with soft glyphs waits one frame for confirmation
        proc = self.make_proc()
        real_match = proc.matcher.match
        state = {"first": True}

        def soft_once(glyph):
            ch, best, second = real_match(glyph)
            if ch == "6" and state["first"]:
                return ch, 0.71, 0.40
            return ch, best, second

        proc.matcher.match = soft_once
        pend = proc.process(F.build_eta_full_frame(), now, True, "full", 0.9, {}, NAV)
        self.assert_null_failure(pend, "soft_pending")
        self.assertEqual(pend["checks"], {"present": True, "format": True, "range": True,
                                          "continuity": True, "cross": True})
        state["first"] = False
        ok = proc.process(F.build_eta_full_frame(), now + 5000, True, "full", 0.9, {}, NAV)
        self.assertTrue(ok["active"], ok.get("rejectReason"))
        self.assertEqual(ok["remainingKm"], 8.6)

    def test_stale_threshold_20000(self):
        self.assertEqual(eta_ocr.STALE_MS, 20000)
        proc = self.make_proc()
        t0 = local_ms(2026, 12, 31, 12, 49)
        d1 = proc.process(F.build_eta_full_frame(), t0, True, "full", 0.9, {}, NAV)
        self.assertTrue(d1["active"])
        hide = F.build_eta_full_frame(hide_line2=True)
        # failure 2 s later: timestamp/age anchored to last success, not stale yet
        d2 = proc.process(hide, t0 + 2000, True, "full", 0.9, {}, NAV)
        self.assert_null_failure(d2, "ocr_missing")
        self.assertEqual(d2["timestamp"], t0)
        self.assertEqual(d2["updatedAt"], t0 + 2000)
        self.assertEqual(d2["ageMs"], 2000)
        self.assertFalse(d2["stale"])
        # failure at exactly 15 s: still inside the 20 s window (was stale at 15 s before v0.11.5)
        d3a = proc.process(hide, t0 + 15000, True, "full", 0.9, {}, NAV)
        self.assertEqual(d3a["ageMs"], 15000)
        self.assertFalse(d3a["stale"])
        self.assertEqual(d3a["rejectReason"], "ocr_missing")
        # failure at exactly 20 s: not stale yet (>20000)
        d3 = proc.process(hide, t0 + 20000, True, "full", 0.9, {}, NAV)
        self.assertEqual(d3["ageMs"], 20000)
        self.assertFalse(d3["stale"])
        self.assertEqual(d3["rejectReason"], "ocr_missing")
        # > 20 s: stale overrides rejectReason
        d4 = proc.process(hide, t0 + 20001, True, "full", 0.9, {}, NAV)
        self.assert_null_failure(d4, "stale")
        self.assertTrue(d4["stale"])
        self.assertEqual(d4["ageMs"], 20001)
        # success refreshes timestamp/age
        d5 = proc.process(F.build_eta_full_frame(line1="13分钟 8.6公里", line2="下午1:02到达"),
                          t0 + 20001, True, "full", 0.9, {}, NAV)
        # continuity compared to t0 sample: gap 20001 > 6000 -> baseline reset; cross uses now 12:49:20 + 13 = 13:02
        self.assertTrue(d5["active"], d5.get("rejectReason"))
        self.assertEqual(d5["ageMs"], 0)
        self.assertFalse(d5["stale"])

    def test_failure_doc_capture_and_enum(self):
        proc = self.make_proc()
        now = 1000000
        for code, expect in (("capture_failed", "stale"), ("grabber_missing", "stale"),
                             ("ocr_missing", "ocr_missing"), ("bogus", "stale")):
            doc = proc.failure_doc(now, code, "full", {"w": 1920, "h": 720, "seq": 3, "captureMs": 90})
            self.assert_null_failure(doc, expect)
            self.assertEqual(doc["frame"]["seq"], 3)
            self.assertEqual(doc["state"], "S1")

    def test_cluster_eta_has_no_lanes(self):
        eta_js = ROOT / "packages" / "receiver-tool" / "payload" / "cluster" / "cluster_eta.js"
        if eta_js.is_file():
            src = eta_js.read_text(encoding="utf-8").lower()
            self.assertNotIn("lanes", src, "cluster-eta service must not consume lanes")
            self.assertNotIn("mapcontext", src)
        # templated doc itself never has lanes fields
        proc = self.make_proc()
        doc = proc.process(F.build_eta_full_frame(), local_ms(2026, 12, 31, 12, 49), True, "full", 0.9, {}, NAV)
        for k in doc:
            self.assertNotIn("lane", k.lower())


if __name__ == "__main__":
    unittest.main()

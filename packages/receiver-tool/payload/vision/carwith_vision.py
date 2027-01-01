"""carwith-vision daemon: shared center-display capture + lanes + (phase 4) ETA OCR.

Python 3.12 stdlib only. Captures at most one frame every 2 s; lanes and ETA
consume the same in-memory frame. Navigation-only: when nav is inactive no
frame is grabbed and a single inactive result is written on state change.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

import frame_source
import vision_layout
import vision_rois
import vision_lanes

try:  # phase 4 module; optional so lanes still work without it
    import eta_ocr  # type: ignore
except Exception:  # pragma: no cover - optional during phase 3
    eta_ocr = None

try:  # local calibration dump (optional)
    import vision_calib  # type: ignore
except Exception:  # pragma: no cover
    vision_calib = None

DEFAULT_RUNTIME = "/run/carwith"
DEFAULT_NAV = "/run/carwith/nav.json"
DEFAULT_DISPLAY = "/run/carwith/display.json"
DEFAULT_SHM = "/run/carwith/vision"
DEFAULT_CONFIG = "/var/opt/carwith/vision-config.json"
DEFAULT_TEMPLATES_OVERRIDE = "/var/opt/carwith/eta-templates.json"
DEFAULT_GRABBER = "/usr/bin/winston-grabber"
NAV_MAX_AGE_MS = 7000
NAV_HARD_MAX_AGE_MS = 120000
CAPTURE_INTERVAL_MS = 2000
POLL_S = 0.25
DEFAULT_CALIB_CONFIG = {
    "autoDump": True,
    "outDir": "/var/opt/carwith/calib",
    "minIntervalMs": 300000,
    "maxEntries": 6,
    "maxTotalBytes": 12582912,
    "includeFullThumb": True,
    "includeFullHd": False,
    "includeMasks": True,
}
CALIB_MIN_INTERVAL_RANGE = (1000, 86400000)
CALIB_MAX_ENTRIES_RANGE = (1, 64)
CALIB_MAX_BYTES_RANGE = (262144, 268435456)


def log(message):
    print("carwith-vision: " + str(message), file=sys.stderr, flush=True)


def now_ms():
    return int(time.time() * 1000)


def atomic_write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    tmp = path.with_name(path.name + ".tmp-" + str(os.getpid()))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(str(tmp), 0o644)
        except OSError:
            pass
        os.replace(str(tmp), str(path))
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def parse_display(raw):
    d = raw
    if isinstance(raw, dict) and isinstance(raw.get("display"), dict):
        d = raw["display"]
    if not isinstance(d, dict):
        d = {}
    return {
        "hud": d.get("hud") is True,
        "hudShowLanes": d.get("hudShowLanes") is not False,
        "etaOnCluster": d.get("etaOnCluster") is True,
        "etaShowEstimate": d.get("etaShowEstimate") is True,
    }


def _finite_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v not in (float("inf"), float("-inf"))


def nav_held_info(nav, now):
    """Held-nav acceptance shared with hud_nav.js / cluster_eta.js."""
    out = {"held": False, "holdMode": "", "holdUntil": 0, "holdRemainingMs": 0}
    if not isinstance(nav, dict) or nav.get("active") is not True or nav.get("held") is not True:
        return out
    man = nav.get("maneuver")
    if not isinstance(man, dict) or man.get("actionCode") not in (1, 2):
        return out
    ts = nav.get("timestamp")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return out
    age = now - int(ts)
    hold_until = nav.get("holdUntil")
    if not _finite_num(hold_until):
        return out
    hold_until = int(hold_until)
    if hold_until <= now or age < 0 or age > NAV_HARD_MAX_AGE_MS:
        return out
    out["held"] = True
    out["holdMode"] = nav.get("holdMode") if isinstance(nav.get("holdMode"), str) else ""
    out["holdUntil"] = hold_until
    out["holdRemainingMs"] = max(0, hold_until - now)
    return out


def nav_active_now(nav, now):
    """Same navigation-only trigger used by carwith-hud (2 poll confirm is HUD-side).

    Held guidance (source silent <= hold limit, e.g. 60 s stopped / 20 s moving)
    is still active navigation; held never resurfaces after holdUntil/hard max.
    """
    if not isinstance(nav, dict):
        return False
    if nav.get("active") is not True:
        return False
    man = nav.get("maneuver")
    if not isinstance(man, dict):
        return False
    action = man.get("actionCode")
    if action not in (1, 2):
        return False
    ts = nav.get("timestamp")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return False
    now = int(now)
    # explicit held window (holdUntil > now, age <= hard max)
    if nav_held_info(nav, now)["held"]:
        return True
    if nav.get("stale") is True:
        return False
    age = now - int(ts)
    return 0 <= age <= NAV_MAX_AGE_MS


def lanes_disabled_doc(now, reason="disabled", layout="unknown", frame_info=None):
    doc = {
        "version": 2, "profile": "nav-only", "source": "vision-lanes",
        "timestamp": int(now), "updatedAt": int(now), "ageMs": 0, "stale": False,
        "active": False, "state": None, "layout": layout, "navActive": True,
        "displayable": False, "displayReason": "", "rejectReason": reason,
        "stateConfidence": 0.0, "confidence": 0.0, "confidenceThreshold": 0.65,
        "stableFrames": 0, "highlightAdopted": False, "recommendedLaneIndex": None,
        "app": "amap", "side": "LHD", "roi": None, "lanes": [],
        "quality": {"geometryOk": False, "perimeterMatch": 0.0, "fgRatio": 0.0, "arrowCount": 0,
                    "brightRatio": 0.0, "frameStable": 0, "cellWCV": 0.0, "baselineDev": 0.0,
                    "highlightContrast": 0.0},
        "mapContext": None,
        "frame": frame_info or {"w": 0, "h": 0, "format": "", "seq": 0, "captureMs": 0},
        "laneHeld": False, "reason": "",
        "rejectStage": "", "detail": "", "bgClass": "", "bgLuma": None,
        "perimeterMatch": None, "attempts": [],
    }
    return doc


def lanes_capture_fail_doc(now, reason, layout, state_conf, frame_info):
    doc = lanes_disabled_doc(now, reason=reason, layout=layout, frame_info=frame_info)
    doc["state"] = None
    doc["stateConfidence"] = round(float(state_conf), 3)
    doc["navActive"] = True
    return doc


class VisionService:
    @staticmethod
    def _fallback_eta_doc(now, reason, layout, frame_info):
        return {
            "version": 1, "source": "vision-ocr", "timestamp": int(now), "updatedAt": int(now),
            "active": False, "stale": False, "ageMs": 0, "layout": layout, "state": None,
            "roi": None, "remainingMinutes": None, "remainingKm": None, "etaEpochSecond": None,
            "etaText": None, "estimate": False, "confidence": 0.0,
            "checks": {"present": False, "format": False, "range": False, "continuity": False, "cross": False},
            "rejectReason": reason or "templates_missing",
            "frame": frame_info or {"w": 0, "h": 0, "seq": 0, "captureMs": 0},
            "detail": reason or "templates_missing",
            "diagnostics": {
                "stage": "fallback", "detail": reason or "templates_missing", "lineCount": 0,
                "lines": [], "roiPx": None, "bg": None, "thr": None, "bright": None,
                "maskPixels": 0, "componentsKept": 0, "glyphMatches": [],
                "templatesLoaded": False, "templatesSource": "",
            },
        }

    def __init__(self, nav_path, display_path, runtime_dir, shm_dir,
                 lane_rois_path, eta_rois_path=None, templates_path=None,
                 templates_override=None, config_path=None, grabber=DEFAULT_GRABBER,
                 no_grab=False, capture_fn=None, clock=now_ms,
                 eta_processor=None, recognizer=None, detector=None, frame_src=None,
                 capture_interval_ms=CAPTURE_INTERVAL_MS, calib_dir=None):
        self.nav_path = Path(nav_path)
        self.display_path = Path(display_path)
        self.runtime_dir = Path(runtime_dir)
        self.shm_dir = Path(shm_dir)
        self.lane_rois_path = lane_rois_path
        self.eta_rois_path = eta_rois_path
        self.templates_path = templates_path
        self.templates_override = templates_override
        self.config_path = config_path
        self.no_grab = no_grab
        self.clock = clock
        self.capture_interval_ms = int(capture_interval_ms)
        self.recognizer = recognizer or vision_lanes.LaneRecognizer(lane_rois_path, config_path)
        self.detector = detector or vision_layout.LayoutDetector()
        self.frame_source = frame_src or frame_source.FrameSource(
            grabber=grabber, shm_dir=shm_dir, capture_fn=capture_fn,
            clock=lambda: self.clock() / 1000.0)
        self.eta = eta_processor
        if self.eta is None and eta_ocr is not None and templates_path and eta_rois_path:
            try:
                self.eta = eta_ocr.EtaProcessor(
                    eta_rois_path=eta_rois_path, templates_path=templates_path,
                    templates_override=templates_override, config_path=config_path)
            except Exception as exc:
                log("eta init failed: " + str(exc))
                self.eta = None
        self.lanes_path = self.runtime_dir / "lanes.json"
        self.eta_path = self.runtime_dir / "eta.json"
        self.vision_path = self.runtime_dir / "vision.json"
        self.state = {
            "version": 1,
            "updatedAt": 0,
            "lastError": "",
            "navActive": False,
            "layout": "unknown",
            "stateConfidence": 0.0,
            "captureMs": 0,
            "frames": 0,       # captured frames (all)
            "captures": 0,     # successful captures
            "laneRuns": 0,
            "etaRuns": 0,
            "lanesWrites": 0,
            "etaWrites": 0,
            "failStreak": 0,
            "backoffMs": 0,
            "grabberAlive": True,
            "daemonAlive": True,
            "lastCaptureAt": 0,
            "framesSkipped": 0,
            "shouldCapture": False,
            "counters": {},
            "eta": {
                "templatesLoaded": False,
                "templatesError": "",
                "templatesSource": "",
                "lastDetail": "",
                "lastDiag": None,
            },
            "lane": {"lastDetail": "", "roiPx": None},
            "configErrors": [],
            "layoutSeam": None,
            "calib": {"lastRunAt": 0, "lastDir": "", "trigger": "", "files": []},
            "navHeld": False,
            "holdMode": "",
            "holdRemainingMs": 0,
            "lastProcMs": 0,
            "avgProcMs": 0,
            "captureIntervalMs": int(capture_interval_ms),
            "badStreak": 0,
            "autoCalib": {
                "enabled": True,
                "outDir": DEFAULT_CALIB_CONFIG["outDir"],
                "lastRunAt": 0,
                "lastDir": "",
                "trigger": "",
                "dumps": 0,
            },
        }
        self.calib_dir = Path(calib_dir) if calib_dir else None
        self.calib_done = False
        self.calib_cfg = dict(DEFAULT_CALIB_CONFIG)
        self.last_auto_dump_ms = 0
        self.bad_streak = 0
        self._last_nav_active = None
        self._proc_samples = []
        self._config_sig = None
        self._config_loaded = False
        self._apply_config(vision_rois.parse_config(config_path), initial=True)
        self._refresh_eta_meta()
        self.last_nav_active = None
        self.last_capture_ms = None
        self.last_vision_write_ms = 0
        self.last_lane_doc_text = ""
        self.last_eta_doc_text = ""
        self.last_eta_state = None
        self.last_lanes_enabled = None
        self.last_eta_enabled = None
        self.lanes_ever_active = False
        self.eta_ever_active = False
        self.last_frame_info = {"w": 0, "h": 0, "format": "", "seq": 0, "captureMs": 0}
        self.runtime_dir.mkdir(parents=True, exist_ok=True)

    # ---- config hot reload (mtime) ----
    def _reload_config_if_changed(self):
        if not self.config_path:
            return False
        try:
            st = os.stat(str(self.config_path))
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        if self._config_loaded and sig == self._config_sig:
            return False
        self._config_sig = sig
        self._config_loaded = True
        parsed = vision_rois.parse_config(self.config_path)
        self._apply_config(parsed)
        return True

    def _apply_config(self, parsed, initial=False):
        parsed = parsed if isinstance(parsed, dict) else {}
        errors = []
        for item in parsed.get("errors") or []:
            if item not in errors:
                errors.append(item)
        rois = parsed.get("rois") or {}
        lane_rois = getattr(self.recognizer, "rois", None)
        eta_rois = getattr(self.eta, "rois", None) if self.eta is not None else None
        matched = set()
        if isinstance(lane_rois, list):
            for roi in lane_rois:
                name = roi.get("name")
                if name in rois:
                    rect = rois[name]
                    for key in ("x", "y", "w", "h"):
                        roi[key] = float(rect[key])
                    roi["overridden"] = True
                    matched.add(name)
        if isinstance(eta_rois, list):
            for roi in eta_rois:
                name = roi.get("name")
                if name in rois:
                    rect = rois[name]
                    for key in ("x", "y", "w", "h"):
                        roi[key] = float(rect[key])
                    roi["overridden"] = True
                    matched.add(name)
        for name in rois:
            if name not in matched:
                msg = "unknown roi override ignored: %s" % name
                if msg not in errors:
                    errors.append(msg)
        lane_cfg = parsed.get("lane") or {}
        if isinstance(lane_cfg, dict) and lane_cfg:
            opts = getattr(self.recognizer, "analyze_opts", None)
            if isinstance(opts, dict):
                opts.update(lane_cfg)
            apply_lane = getattr(self.recognizer, "apply_lane_config", None)
            if callable(apply_lane):
                try:
                    apply_lane(lane_cfg)
                except Exception:
                    pass
        eta_cfg = parsed.get("eta") or {}
        if self.eta is not None and isinstance(eta_cfg, dict):
            apply_eta = getattr(self.eta, "apply_config", None)
            if callable(apply_eta):
                try:
                    apply_eta(eta_cfg)
                except Exception as exc:
                    errors.append("eta config apply failed: %s" % (exc,))
        calib_cfg = parsed.get("calib")
        if isinstance(calib_cfg, dict) and calib_cfg:
            # keep previous effective values for keys absent/invalid in this reload
            merged = dict(self.calib_cfg)
            merged.update(calib_cfg)
            self.calib_cfg = merged
        auto = self.state.setdefault("autoCalib", {})
        auto["enabled"] = bool(self.calib_cfg.get("autoDump", True))
        auto["outDir"] = str(self.calib_cfg.get("outDir") or DEFAULT_CALIB_CONFIG["outDir"])
        self.state["configErrors"] = errors
        if not initial:
            self._refresh_eta_meta()

    # ---- writers ----
    def _write_doc(self, path, doc, key):
        text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        if getattr(self, "last_" + key + "_doc_text", "") == text:
            return False
        atomic_write_json(path, doc)
        setattr(self, "last_" + key + "_doc_text", text)
        if key == "lane":
            self.state["lanesWrites"] += 1
        else:
            self.state["etaWrites"] += 1
        return True

    def _write_lanes(self, doc, now):
        if self._write_doc(self.lanes_path, doc, "lane"):
            self.last_lanes_doc_text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        self.lanes_ever_active = bool(doc.get("displayable"))

    def _write_eta(self, doc, now):
        if self._write_doc(self.eta_path, doc, "eta"):
            self.last_eta_doc_text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        self.eta_ever_active = bool(doc.get("active"))

    def _write_vision(self, now, force=False):
        text = json.dumps(self.state, ensure_ascii=False, separators=(",", ":"))
        if force or text != getattr(self, "_last_vision_text", "") or now - self.last_vision_write_ms >= 1000:
            atomic_write_json(self.vision_path, self.state)
            self._last_vision_text = text
            self.last_vision_write_ms = now

    def _set_error(self, code, message=""):
        self.state["lastError"] = (str(code) + ((": " + str(message)) if message else ""))[:200]
        self.state["grabberAlive"] = self.state["lastError"].startswith("capture_failed") or not self.state["lastError"]

    # ---- diagnostic state mirrors (vision.json) ----
    def _eta_snapshot(self):
        if self.eta is not None and hasattr(self.eta, "snapshot"):
            try:
                snap = self.eta.snapshot()
                return snap if isinstance(snap, dict) else {}
            except Exception:
                return {}
        return {}

    def _refresh_eta_meta(self):
        snap = self._eta_snapshot()
        cur = dict(self.state.get("eta") or {})
        cur["templatesLoaded"] = bool(snap.get("templatesLoaded", cur.get("templatesLoaded", False)))
        cur["templatesError"] = str(snap.get("templatesError", cur.get("templatesError", "")) or "")
        cur["templatesSource"] = str(snap.get("templatesSource", cur.get("templatesSource", "")) or "")
        self.state["eta"] = cur

    def _update_lane_state(self, doc, proc_ms=None):
        if not isinstance(doc, dict):
            return
        attempts = doc.get("attempts") if isinstance(doc.get("attempts"), list) else []
        roi_px = None
        for item in attempts:
            if isinstance(item, dict) and isinstance(item.get("roiPx"), dict):
                roi_px = dict(item["roiPx"])
                break
        lane_state = {
            "lastDetail": str(doc.get("detail", "") or "")[:240],
            "roiPx": roi_px,
        }
        if proc_ms is not None:
            lane_state["lastProcMs"] = proc_ms
        self.state["lane"] = lane_state

    def _update_eta_state(self, doc):
        snap = self._eta_snapshot()
        diag = doc.get("diagnostics") if isinstance(doc, dict) and isinstance(doc.get("diagnostics"), dict) else {}
        loaded = diag.get("templatesLoaded", snap.get("templatesLoaded", False))
        source = diag.get("templatesSource", snap.get("templatesSource", ""))
        err = str(snap.get("templatesError", "") or "")
        if not err and not loaded and isinstance(doc, dict):
            reason = doc.get("rejectReason")
            if reason in ("templates_missing", "templates_invalid"):
                err = reason
        last_detail = (doc.get("detail", "") if isinstance(doc, dict) else "") or snap.get("lastDetail", "")
        last_diag = diag if diag else snap.get("lastDiag")
        self.state["eta"] = {
            "templatesLoaded": bool(loaded),
            "templatesError": err,
            "templatesSource": str(source or ""),
            "lastDetail": str(last_detail or "")[:240],
            "lastDiag": last_diag,
        }

    def _refresh_detector_meta(self):
        if hasattr(self.detector, "snapshot"):
            try:
                snap = self.detector.snapshot()
                if isinstance(snap, dict):
                    self.state["layoutSeam"] = snap.get("seam")
            except Exception:
                self.state["layoutSeam"] = None

    # ---- doc timestamp helpers ----
    @staticmethod
    def _stamp_doc(doc, captured_at, processed_at, proc_ms):
        if not isinstance(doc, dict):
            return doc
        age = max(0, int(processed_at) - int(captured_at))
        doc["timestamp"] = int(captured_at)
        doc["capturedAt"] = int(captured_at)
        doc["processedAt"] = int(processed_at)
        doc["updatedAt"] = int(processed_at)
        doc["procMs"] = round(float(proc_ms), 2)
        doc["ageMs"] = age
        if doc.get("source") == "vision-lanes":
            doc["stale"] = bool(age > vision_lanes.LANE_STALE_MS)
        else:
            limit = getattr(eta_ocr, "STALE_MS", 15000) if eta_ocr is not None else 15000
            doc["stale"] = bool(age > limit)
        frame = doc.get("frame")
        if isinstance(frame, dict):
            frame["capturedAt"] = int(captured_at)
            frame["processedAt"] = int(processed_at)
            frame["procMs"] = round(float(proc_ms), 2)
        return doc

    @staticmethod
    def _stamp_failure_doc(doc, now, processed_at):
        if not isinstance(doc, dict):
            return doc
        doc["timestamp"] = int(now)
        doc["capturedAt"] = int(now)
        doc["processedAt"] = int(processed_at)
        doc["updatedAt"] = int(processed_at)
        doc["ageMs"] = 0
        doc["stale"] = False
        frame = doc.get("frame")
        if isinstance(frame, dict):
            frame["capturedAt"] = int(now)
            frame["processedAt"] = int(processed_at)
        return doc

    def _nav_summary(self, nav, now):
        if not isinstance(nav, dict):
            return {"active": False, "held": False, "holdMode": "", "actionCode": None,
                    "modifierCode": None, "distanceMeters": None, "segmentTotalMeters": None}
        man = nav.get("maneuver") if isinstance(nav.get("maneuver"), dict) else {}
        held = nav_held_info(nav, now)
        return {
            "active": bool(nav_active_now(nav, now)),
            "held": bool(held["held"]),
            "holdMode": held["holdMode"],
            "actionCode": man.get("actionCode"),
            "modifierCode": man.get("modifierCode"),
            "distanceMeters": nav.get("distanceToManeuverMeters"),
            "segmentTotalMeters": nav.get("segmentTotalMeters"),
        }

    def _calib_opts(self, frame, now, layout, seam_x, extra):
        opts = {
            "config_path": self.config_path,
            "lane_rois_path": self.lane_rois_path,
            "eta_rois_path": self.eta_rois_path,
            "templates_path": self.templates_path,
            "templates_override": self.templates_override,
            "generated_at_ms": int(now),
            "layout": layout,
            "seam": None if seam_x is None else {"x": int(seam_x), "frameW": int(frame.w)},
            "include_full_thumb": bool(self.calib_cfg.get("includeFullThumb", True)),
            "include_full_hd": bool(self.calib_cfg.get("includeFullHd", False)),
            "include_masks": bool(self.calib_cfg.get("includeMasks", True)),
        }
        if isinstance(extra, dict):
            opts.update(extra)
        return opts

    def _maybe_dump_calibration(self, frame, now, layout=None, seam_x=None, proc_ms=0, processed_at=None):
        if not self.calib_dir or self.calib_done:
            return
        self.calib_done = True
        if vision_calib is None:
            log("calibration dump unavailable (vision_calib missing)")
            self.state["calib"] = {"lastRunAt": int(now), "lastDir": "", "trigger": "manual",
                                   "files": []}
            return
        opts = self._calib_opts(frame, now, layout or getattr(self.detector, "layout", "unknown"),
                                seam_x, {"trigger": "manual", "proc_ms": proc_ms,
                                         "processed_at_ms": processed_at or int(now)})
        try:
            doc = vision_calib.dump_calibration(frame, str(self.calib_dir), opts)
            files = doc.get("files") if isinstance(doc, dict) else {}
            names = sorted(files.keys()) if isinstance(files, dict) else []
            self.state["calib"] = {"lastRunAt": int(now), "lastDir": str(self.calib_dir),
                                   "trigger": "manual", "files": names}
            log("calibration dumped: %d files -> %s" % (len(names), self.calib_dir))
        except Exception as exc:
            log("calibration dump failed: " + str(exc))
            self.state["calib"] = {"lastRunAt": int(now), "lastDir": "", "trigger": "manual", "files": []}

    def _auto_dump_calibration(self, frame, now, layout, seam_x, reason, nav, proc_ms, processed_at):
        if vision_calib is None:
            return
        cfg = self.calib_cfg
        out_root = Path(str(cfg.get("outDir") or DEFAULT_CALIB_CONFIG["outDir"]))
        ts = time.strftime("%Y%m%d-%H%M%S", time.gmtime(int(now) / 1000.0))
        layout_name = layout if layout in ("full", "split") else "unknown"
        dir_name = "%s-%s-%s" % (ts, layout_name, reason)
        out_dir = out_root / dir_name
        extra = {
            "trigger": reason,
            "processed_at_ms": processed_at,
            "proc_ms": proc_ms,
            "nav": self._nav_summary(nav, now),
        }
        opts = self._calib_opts(frame, now, layout_name, seam_x, extra)
        try:
            doc = vision_calib.dump_calibration(frame, str(out_dir), opts)
            files = doc.get("files") if isinstance(doc, dict) else {}
            names = sorted(files.keys()) if isinstance(files, dict) else []
            self.last_auto_dump_ms = int(now)
            self.bad_streak = 0
            self.state["badStreak"] = 0
            self.state["calib"] = {"lastRunAt": int(now), "lastDir": str(out_dir),
                                   "trigger": reason, "files": names}
            self.state["autoCalib"]["lastRunAt"] = int(now)
            self.state["autoCalib"]["lastDir"] = str(out_dir)
            self.state["autoCalib"]["trigger"] = reason
            self.state["autoCalib"]["dumps"] = int(self.state["autoCalib"].get("dumps", 0)) + 1
            # retention: keep newest maxEntries dirs and total <= maxTotalBytes
            if hasattr(vision_calib, "rotate_calib_dirs"):
                vision_calib.rotate_calib_dirs(
                    out_root, int(cfg.get("maxEntries", 6)), int(cfg.get("maxTotalBytes", 12582912)))
            log("auto calib dumped: %d files -> %s" % (len(names), out_dir))
        except Exception as exc:
            log("auto calib dump failed: " + str(exc))

    def _inactive_outputs(self, now, layout):
        # lanes inactive doc
        doc = self.recognizer.process(None, now, nav_active=False, layout=layout, state_confidence=0.0)
        # process(None,...) does not touch the frame; inactive_doc uses last frame info
        self._write_lanes(doc, now)
        self._update_lane_state(doc)
        if self.eta is not None:
            eta_doc = self.eta.inactive_doc(now, layout)
        else:
            eta_doc = self._fallback_eta_doc(now, "nav_inactive", layout, self.last_frame_info)
        self._write_eta(eta_doc, now)
        self._update_eta_state(eta_doc)

    def tick(self, now=None):
        now = int(now if now is not None else self.clock())
        tick_start = now
        self._reload_config_if_changed()
        nav = read_json(self.nav_path)
        disp = parse_display(read_json(self.display_path))
        active = nav_active_now(nav, now)
        held = nav_held_info(nav, now) if active else {"held": False, "holdMode": "", "holdUntil": 0, "holdRemainingMs": 0}
        lanes_enabled = active and disp["hud"] and disp["hudShowLanes"]
        eta_enabled = active and disp["etaOnCluster"]
        should_capture = bool(active and (lanes_enabled or eta_enabled))

        self.state["updatedAt"] = now
        self.state["navActive"] = bool(active)
        self.state["navHeld"] = bool(held["held"])
        self.state["holdMode"] = held["holdMode"]
        self.state["holdRemainingMs"] = held["holdRemainingMs"]
        self.state["shouldCapture"] = should_capture
        self.state["captureIntervalMs"] = int(self.capture_interval_ms)
        self.state["badStreak"] = int(self.bad_streak)

        # State change into non-navigation: write one inactive result, no capture.
        if not active:
            self.bad_streak = 0
            self.state["badStreak"] = 0
            if self.last_nav_active is not False:
                self._inactive_outputs(now, self.detector.layout)
                self.last_nav_active = False
            self.last_lanes_enabled = False
            self.last_eta_enabled = False
            self.state["layout"] = self.detector.layout
            self.state["stateConfidence"] = round(self.detector.state_confidence(), 3)
            self._refresh_detector_meta()
            self._write_vision(now)
            return

        self.last_nav_active = True

        # Consumer disabled while navigating: one inactive "disabled" document.
        if not lanes_enabled and self.last_lanes_enabled is True:
            doc = lanes_disabled_doc(now, "disabled", self.detector.layout, self.last_frame_info)
            self._write_lanes(doc, now)
            self._update_lane_state(doc)
        if not eta_enabled and self.last_eta_enabled is True:
            if self.eta is not None:
                eta_doc = self.eta.disabled_doc(now, self.detector.layout)
            else:
                eta_doc = self._fallback_eta_doc(now, "disabled", self.detector.layout, self.last_frame_info)
            self._write_eta(eta_doc, now)
            self._update_eta_state(eta_doc)
        self.last_lanes_enabled = bool(lanes_enabled)
        self.last_eta_enabled = bool(eta_enabled)

        if not should_capture or self.no_grab:
            self._write_vision(now)
            return

        # Capture throttling: one frame per 2 s, shared by lanes + ETA.
        if self.last_capture_ms is not None and now - self.last_capture_ms < self.capture_interval_ms:
            self.state["framesSkipped"] += 1
            self._write_vision(now)
            return
        if not self.frame_source.ready_to_capture(now / 1000.0):
            self._write_vision(now)
            return

        self.state["frames"] += 1
        try:
            frame = self.frame_source.capture()
        except frame_source.CaptureError as exc:
            ms = self.frame_source.note_failure(exc.code, str(exc), now / 1000.0)
            self.last_capture_ms = now
            self.state["failStreak"] = self.frame_source.fail_streak
            self.state["backoffMs"] = ms
            self.state["grabberAlive"] = exc.code != "grabber_missing"
            self._set_error(exc.code, str(exc))
            layout = self.detector.layout
            sc = self.detector.state_confidence()
            processed_at = int(self.clock())
            if lanes_enabled:
                doc = lanes_capture_fail_doc(now, exc.code, layout, sc, self.last_frame_info)
                self._stamp_failure_doc(doc, now, processed_at)
                self._write_lanes(doc, now)
                self._update_lane_state(doc)
            if eta_enabled:
                if self.eta is not None:
                    eta_doc = self.eta.failure_doc(now, exc.code, layout, self.last_frame_info)
                else:
                    eta_doc = self._fallback_eta_doc(now, "stale", layout, self.last_frame_info)
                self._stamp_failure_doc(eta_doc, now, processed_at)
                self._write_eta(eta_doc, now)
                self._update_eta_state(eta_doc)
            self._write_vision(now)
            return

        self.frame_source.note_success()
        captured_at = int(self.clock())
        self.last_capture_ms = captured_at
        self.state["captures"] += 1
        self.state["failStreak"] = 0
        self.state["backoffMs"] = 0
        self.state["lastCaptureAt"] = captured_at
        self.state["captureMs"] = frame.capture_ms
        self.state["grabberAlive"] = True
        self.state["lastError"] = ""
        self.last_frame_info = {
            "w": frame.w, "h": frame.h, "format": frame.fmt,
            "seq": frame.seq, "captureMs": frame.capture_ms,
            "capturedAt": captured_at,
        }

        layout = self.detector.update(frame, captured_at)
        state_conf = self.detector.state_confidence()
        self.state["layout"] = layout
        self.state["stateConfidence"] = round(state_conf, 3)
        self._refresh_detector_meta()
        seam_x = None
        seam = getattr(self.detector, "last_seam", None)
        if isinstance(seam, (tuple, list)) and seam:
            seam_x = seam[0]

        lane_doc = None
        eta_doc = None
        lane_proc_ms = None
        if lanes_enabled:
            lane_t0 = time.perf_counter()
            try:
                lane_doc = self.recognizer.process(frame, captured_at, nav_active=True, layout=layout,
                                                   state_confidence=state_conf, seam_x=seam_x)
            except TypeError:
                lane_doc = self.recognizer.process(frame, captured_at, nav_active=True, layout=layout,
                                                   state_confidence=state_conf)
            lane_proc_ms = round((time.perf_counter() - lane_t0) * 1000.0, 2)
        if eta_enabled:
            if self.eta is not None:
                try:
                    eta_doc = self.eta.process(frame, captured_at, nav_active=True, layout=layout,
                                               state_confidence=state_conf, display=disp, nav=nav,
                                               seam_x=seam_x)
                except TypeError:
                    eta_doc = self.eta.process(frame, captured_at, nav_active=True, layout=layout,
                                               state_confidence=state_conf, display=disp, nav=nav)
            else:
                eta_doc = self._fallback_eta_doc(captured_at, "templates_missing", layout, self.last_frame_info)

        processed_at = int(self.clock())
        proc_ms = max(0, processed_at - tick_start)
        if lane_doc is not None:
            self._stamp_doc(lane_doc, captured_at, processed_at, proc_ms)
            self._write_lanes(lane_doc, captured_at)
            self._update_lane_state(lane_doc, lane_proc_ms)
            self.state["laneRuns"] += 1
        if eta_doc is not None:
            self._stamp_doc(eta_doc, captured_at, processed_at, proc_ms)
            self._write_eta(eta_doc, captured_at)
            self._update_eta_state(eta_doc)
            self.state["etaRuns"] += 1
        if proc_ms or self.state.get("lastProcMs") == 0:
            self.state["lastProcMs"] = int(proc_ms)
            self._proc_samples.append(float(proc_ms))
            if len(self._proc_samples) > 20:
                self._proc_samples = self._proc_samples[-20:]
            self.state["avgProcMs"] = round(sum(self._proc_samples) / len(self._proc_samples), 1)

        # Auto calibration dump trigger: nav active (incl. held) and lane/eta
        # failed (non-nav_inactive reject) for 2 consecutive captures without both succeeding.
        failed = []
        if lane_doc is not None:
            lane_ok = lane_doc.get("displayable") is True
            lr = lane_doc.get("rejectReason") or ""
            if not lane_ok and lr not in ("", "nav_inactive", "disabled"):
                failed.append("lane")
        if eta_doc is not None:
            eta_ok = eta_doc.get("active") is True
            er = eta_doc.get("rejectReason") or ""
            if not eta_ok and er not in ("", "nav_inactive", "disabled"):
                failed.append("eta")
        if failed:
            self.bad_streak += 1
        else:
            self.bad_streak = 0
        self.state["badStreak"] = int(self.bad_streak)
        auto_cfg = self.calib_cfg
        auto_enabled = bool(auto_cfg.get("autoDump", True)) and self.calib_dir is None
        min_interval = int(auto_cfg.get("minIntervalMs", DEFAULT_CALIB_CONFIG["minIntervalMs"]))
        if auto_enabled and self.bad_streak >= 2 and (
                self.last_auto_dump_ms == 0 or now - self.last_auto_dump_ms >= min_interval):
            reason = "lane_eta" if len(failed) >= 2 else (failed[0] if failed else "lane_eta")
            self._auto_dump_calibration(frame, now, layout, seam_x, reason, nav, proc_ms, processed_at)
        if self.calib_dir and not self.calib_done:
            self._maybe_dump_calibration(frame, now, layout, seam_x, proc_ms, processed_at)
        self._refresh_eta_meta()
        self._write_vision(now)
        return

    def run_once(self, now=None):
        self.tick(now if now is not None else self.clock())
        self._write_vision(self.clock() if now is None else now, force=True)

    def run_forever(self):
        self._write_vision(self.clock(), force=True)
        while True:
            try:
                self.tick(self.clock())
            except Exception as exc:  # keep daemon alive
                log("tick error: " + str(exc))
                self.state["lastError"] = ("tick_error: " + str(exc))[:200]
                try:
                    self._write_vision(self.clock(), force=True)
                except Exception:
                    pass
            time.sleep(POLL_S)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nav", default=DEFAULT_NAV)
    parser.add_argument("--display-settings", default=DEFAULT_DISPLAY)
    parser.add_argument("--runtime-dir", default=DEFAULT_RUNTIME)
    parser.add_argument("--shm-dir", default=DEFAULT_SHM)
    parser.add_argument("--lane-rois", default=None)
    parser.add_argument("--eta-rois", default=None)
    parser.add_argument("--templates", default=None)
    parser.add_argument("--templates-override", default=DEFAULT_TEMPLATES_OVERRIDE)
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--grabber", default=DEFAULT_GRABBER)
    parser.add_argument("--no-grab", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--calib-dir", "--calib-once", dest="calib_dir", default="",
                        help="write calibration crops + calib.json once after the next successful capture")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    here = Path(__file__).resolve().parent
    lane_rois = args.lane_rois or str(here / "lane_rois.json")
    eta_rois = args.eta_rois or str(here / "eta_rois.json")
    templates = args.templates or str(here / "eta_templates.json")
    service = VisionService(
        nav_path=args.nav, display_path=args.display_settings,
        runtime_dir=args.runtime_dir, shm_dir=args.shm_dir,
        lane_rois_path=lane_rois, eta_rois_path=eta_rois,
        templates_path=templates, templates_override=args.templates_override,
        config_path=args.config, grabber=args.grabber, no_grab=args.no_grab,
        calib_dir=args.calib_dir or None,
    )
    if args.once:
        service.run_once()
        return 0
    log("starting vision service runtime=" + str(args.runtime_dir))
    try:
        service.run_forever()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

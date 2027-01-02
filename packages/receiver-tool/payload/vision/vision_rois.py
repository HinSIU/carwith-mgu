"""ROI JSON loading, percent->pixel conversion and optional local overrides.

vision-config.json (all keys optional, invalid entries are ignored and
reported in configErrors):
  {
    "rois": {"laneFullCard": {"x": 7, "y": 16, "w": 30, "h": 14}},   // or roiOverrides
    "lane": {"perimeterMin": 0.58, "perimeterTol": 60, "borderInset": 4},
    "eta":  {"exclude": [{"x":..,"y":..,"w":..,"h":..}],             // cleared before OCR
             "textAreas": [{"x":..,"y":..,"w":..,"h":..}],            // full-frame % text clip
             "filterNoise": true,                                     // border/tiny-row filter
             "nccMin": 0.78,                                          // 0.5..0.99
             "everyFrames": 2},                                       // ETA OCR every N frames (1..4)
    "calib": {"autoDump": false, "includeFullThumb": false, ...}      // defaults since v0.11.4
  }
"""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_VISION_CONFIG = "/var/opt/carwith/vision-config.json"

DEFAULT_LANE_CONFIG = {
    "perimeterMin": 0.58,
    "perimeterTol": 60.0,
    "borderInset": 4,
    "rimMode": "strip",
    "dualBg": True,
    "clipToSeam": True,
    "rimWidthFrac": 0.32,
    "rimRowRejectFrac": 0.30,
    "rimExtremeFrac": 0.85,
    "coloredGuard": "count",
}
DEFAULT_ETA_CONFIG = {
    "exclude": [],
    "textAreas": [],
    "filterNoise": True,
    "nccMin": None,
    "segmentMode": "components",
    "charGapMergePx": 0,
    "valleyRatio": 0.15,
    "multiThreshold": False,
    "everyFrames": 2,
    "softGlyph": True,
    "softNccMin": 0.60,
    "softMarginMin": 0.015,
    "softMaxGlyphs": 2,
    "softRepeatFrames": 2,
}
DEFAULT_CALIB_CONFIG = {
    "autoDump": False,
    "outDir": "/var/opt/carwith/calib",
    "minIntervalMs": 300000,
    "maxEntries": 6,
    "maxTotalBytes": 12582912,
    "includeFullThumb": False,
    "includeFullHd": False,
    "includeMasks": True,
}
PANE_VALUES = ("left", "right")


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _valid_pct_rect(obj):
    if not isinstance(obj, dict):
        return False
    for key in ("x", "y", "w", "h"):
        v = obj.get(key)
        if not _is_number(v):
            return False
        if v < 0.0:
            return False
    if obj["w"] <= 0.0 or obj["h"] <= 0.0:
        return False
    if obj["x"] + obj["w"] > 100.0 or obj["y"] + obj["h"] > 100.0:
        return False
    return True


def _norm_rect(obj, allow_layout=False):
    out = {k: float(obj[k]) for k in ("x", "y", "w", "h")}
    if isinstance(obj.get("pane"), str):
        out["pane"] = obj["pane"]
    if allow_layout and isinstance(obj.get("layout"), str):
        out["layout"] = obj["layout"]
    return out


def _valid_rect_ext(obj, allow_layout=False):
    if not _valid_pct_rect(obj):
        return False
    if "pane" in obj and obj.get("pane") not in PANE_VALUES:
        return False
    if allow_layout and "layout" in obj and obj.get("layout") not in ("full", "split"):
        return False
    return True


def load_json_file(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def parse_config(config_path=None):
    """Validate the local vision-config.json (never raises).

    Returns {"rois": {...}, "lane": {...}, "eta": {...}, "errors": [...]}
    where lane/eta only contain validated overrides and errors are messages.
    """
    out = {"rois": {}, "lane": {}, "eta": {}, "calib": {}, "errors": []}
    if not config_path or not Path(config_path).is_file():
        return out
    cfg = load_json_file(config_path)
    if not isinstance(cfg, dict):
        out["errors"].append("invalid vision-config")
        return out
    source = cfg.get("rois") if isinstance(cfg.get("rois"), dict) else cfg.get("roiOverrides")
    if isinstance(source, dict):
        for name, rect in source.items():
            if _valid_pct_rect(rect):
                out["rois"][name] = _norm_rect(rect)
            else:
                out["errors"].append("invalid override ignored: %s" % name)
    elif cfg.get("rois") is not None or cfg.get("roiOverrides") is not None:
        out["errors"].append("vision-config has no rois map")

    lane = cfg.get("lane")
    if lane is not None:
        if not isinstance(lane, dict):
            out["errors"].append("lane config ignored: not an object")
        else:
            if "perimeterMin" in lane:
                v = lane.get("perimeterMin")
                if _is_number(v) and 0.0 < float(v) <= 1.0:
                    out["lane"]["perimeterMin"] = float(v)
                else:
                    out["errors"].append("lane.perimeterMin ignored: %r" % (v,))
            if "perimeterTol" in lane:
                v = lane.get("perimeterTol")
                if _is_number(v) and 0.0 <= float(v) <= 255.0:
                    out["lane"]["perimeterTol"] = float(v)
                else:
                    out["errors"].append("lane.perimeterTol ignored: %r" % (v,))
            if "borderInset" in lane:
                v = lane.get("borderInset")
                if _is_number(v) and float(v) == int(v) and 1 <= int(v) <= 16:
                    out["lane"]["borderInset"] = int(v)
                else:
                    out["errors"].append("lane.borderInset ignored: %r" % (v,))
            if "rimMode" in lane:
                v = lane.get("rimMode")
                if v in ("strip", "reject"):
                    out["lane"]["rimMode"] = v
                else:
                    out["errors"].append("lane.rimMode ignored: %r" % (v,))
            for key in ("dualBg", "clipToSeam"):
                if key in lane:
                    v = lane.get(key)
                    if isinstance(v, bool):
                        out["lane"][key] = v
                    else:
                        out["errors"].append("lane.%s ignored: %r" % (key, v))
            if "coloredGuard" in lane:
                v = lane.get("coloredGuard")
                if v in ("count", "hue"):
                    out["lane"]["coloredGuard"] = v
                else:
                    out["errors"].append("lane.coloredGuard ignored: %r" % (v,))
            for key, lo, hi in (("rimWidthFrac", 0.05, 0.9),
                                ("rimRowRejectFrac", 0.05, 1.0),
                                ("rimExtremeFrac", 0.5, 1.0)):
                if key in lane:
                    v = lane.get(key)
                    if _is_number(v) and lo <= float(v) <= hi:
                        out["lane"][key] = float(v)
                    else:
                        out["errors"].append("lane.%s ignored: %r" % (key, v))

    eta = cfg.get("eta")
    if eta is not None:
        if not isinstance(eta, dict):
            out["errors"].append("eta config ignored: not an object")
        else:
            for key in ("exclude", "textAreas"):
                if key not in eta:
                    continue
                items = eta.get(key)
                if not isinstance(items, list):
                    out["errors"].append("eta.%s ignored: not a list" % key)
                    continue
                valid = []
                for idx, rect in enumerate(items):
                    if _valid_rect_ext(rect, allow_layout=(key == "textAreas")):
                        valid.append(_norm_rect(rect, allow_layout=(key == "textAreas")))
                    else:
                        out["errors"].append("eta.%s[%d] ignored" % (key, idx))
                out["eta"][key] = valid
            if "filterNoise" in eta:
                v = eta.get("filterNoise")
                if isinstance(v, bool):
                    out["eta"]["filterNoise"] = v
                else:
                    out["errors"].append("eta.filterNoise ignored: %r" % (v,))
            if "nccMin" in eta:
                v = eta.get("nccMin")
                if _is_number(v) and 0.5 <= float(v) <= 0.99:
                    out["eta"]["nccMin"] = float(v)
                else:
                    out["errors"].append("eta.nccMin ignored: %r" % (v,))
            if "segmentMode" in eta:
                v = eta.get("segmentMode")
                if v in ("components", "projection"):
                    out["eta"]["segmentMode"] = v
                else:
                    out["errors"].append("eta.segmentMode ignored: %r" % (v,))
            if "charGapMergePx" in eta:
                v = eta.get("charGapMergePx")
                if _is_number(v) and 0.0 <= float(v) <= 2.0:
                    out["eta"]["charGapMergePx"] = float(v)
                else:
                    out["errors"].append("eta.charGapMergePx ignored: %r" % (v,))
            if "valleyRatio" in eta:
                v = eta.get("valleyRatio")
                if _is_number(v) and 0.01 <= float(v) <= 0.5:
                    out["eta"]["valleyRatio"] = float(v)
                else:
                    out["errors"].append("eta.valleyRatio ignored: %r" % (v,))
            if "multiThreshold" in eta:
                v = eta.get("multiThreshold")
                if isinstance(v, bool):
                    out["eta"]["multiThreshold"] = v
                else:
                    out["errors"].append("eta.multiThreshold ignored: %r" % (v,))
            if "everyFrames" in eta:
                v = eta.get("everyFrames")
                if _is_number(v) and float(v) == int(v) and 1 <= int(v) <= 4:
                    out["eta"]["everyFrames"] = int(v)
                else:
                    out["errors"].append("eta.everyFrames ignored: %r" % (v,))
            for key in ("softGlyph",):
                if key in eta:
                    v = eta.get(key)
                    if isinstance(v, bool):
                        out["eta"][key] = v
                    else:
                        out["errors"].append("eta.%s ignored: %r" % (key, v))
            for key, lo, hi in (("softNccMin", 0.4, 0.78),
                                ("softMarginMin", 0.0, 0.1)):
                if key in eta:
                    v = eta.get(key)
                    if _is_number(v) and lo <= float(v) <= hi:
                        out["eta"][key] = float(v)
                    else:
                        out["errors"].append("eta.%s ignored: %r" % (key, v))
            for key, lo, hi in (("softMaxGlyphs", 0, 4), ("softRepeatFrames", 1, 4)):
                if key in eta:
                    v = eta.get(key)
                    if _is_number(v) and float(v) == int(v) and lo <= int(v) <= hi:
                        out["eta"][key] = int(v)
                    else:
                        out["errors"].append("eta.%s ignored: %r" % (key, v))

    calib = cfg.get("calib")
    if calib is not None:
        if not isinstance(calib, dict):
            out["errors"].append("calib config ignored: not an object")
        else:
            for key in ("autoDump", "includeFullThumb", "includeFullHd", "includeMasks"):
                if key in calib:
                    v = calib.get(key)
                    if isinstance(v, bool):
                        out["calib"][key] = v
                    else:
                        out["errors"].append("calib.%s ignored: %r" % (key, v))
            if "outDir" in calib:
                v = calib.get("outDir")
                if isinstance(v, str) and v.strip() and len(v) <= 200:
                    out["calib"]["outDir"] = v.strip()
                else:
                    out["errors"].append("calib.outDir ignored: %r" % (v,))
            for key, lo, hi in (("minIntervalMs", 1000, 86400000),
                                ("maxEntries", 1, 64),
                                ("maxTotalBytes", 262144, 268435456)):
                if key in calib:
                    v = calib.get(key)
                    if _is_number(v) and float(v) == int(v):
                        out["calib"][key] = int(max(lo, min(hi, float(v))))
                    else:
                        out["errors"].append("calib.%s ignored: %r" % (key, v))
    return out


def effective_config(parsed):
    """Merge validated overrides with defaults into a summary."""
    lane = dict(DEFAULT_LANE_CONFIG)
    lane.update(parsed.get("lane") or {})
    eta_parsed = parsed.get("eta") or {}
    eta = {
        "exclude": list(eta_parsed.get("exclude", [])),
        "textAreas": list(eta_parsed.get("textAreas", [])),
        "filterNoise": eta_parsed.get("filterNoise", DEFAULT_ETA_CONFIG["filterNoise"]),
        "nccMin": eta_parsed.get("nccMin", DEFAULT_ETA_CONFIG["nccMin"]),
        "segmentMode": eta_parsed.get("segmentMode", DEFAULT_ETA_CONFIG["segmentMode"]),
        "charGapMergePx": eta_parsed.get("charGapMergePx", DEFAULT_ETA_CONFIG["charGapMergePx"]),
        "valleyRatio": eta_parsed.get("valleyRatio", DEFAULT_ETA_CONFIG["valleyRatio"]),
        "multiThreshold": eta_parsed.get("multiThreshold", DEFAULT_ETA_CONFIG["multiThreshold"]),
        "everyFrames": eta_parsed.get("everyFrames", DEFAULT_ETA_CONFIG["everyFrames"]),
        "softGlyph": eta_parsed.get("softGlyph", DEFAULT_ETA_CONFIG["softGlyph"]),
        "softNccMin": eta_parsed.get("softNccMin", DEFAULT_ETA_CONFIG["softNccMin"]),
        "softMarginMin": eta_parsed.get("softMarginMin", DEFAULT_ETA_CONFIG["softMarginMin"]),
        "softMaxGlyphs": eta_parsed.get("softMaxGlyphs", DEFAULT_ETA_CONFIG["softMaxGlyphs"]),
        "softRepeatFrames": eta_parsed.get("softRepeatFrames", DEFAULT_ETA_CONFIG["softRepeatFrames"]),
    }
    calib = dict(DEFAULT_CALIB_CONFIG)
    calib.update(parsed.get("calib") or {})
    return {"lane": lane, "eta": eta, "calib": calib, "rois": dict(parsed.get("rois") or {})}


def load_rois(path, config_path=None):
    """Load an ROI JSON file (lane or eta) and apply optional config overrides.

    Each ROI: {name, x, y, w, h (percent), states (optional list), priority (optional)}.
    config_path: JSON with {"rois": {name: {x,y,w,h}}} or {"roiOverrides": {...}}.
    Invalid config/overrides are ignored (logged by the caller via returned info).
    """
    data = load_json_file(path)
    if not isinstance(data, dict) or not isinstance(data.get("rois"), list):
        raise ValueError("invalid ROI file: %s" % path)
    rois = []
    for item in data["rois"]:
        if not isinstance(item, dict) or not item.get("name") or not _valid_pct_rect(item):
            raise ValueError("invalid ROI entry in %s" % path)
        roi = {
            "name": str(item["name"]),
            "x": float(item["x"]),
            "y": float(item["y"]),
            "w": float(item["w"]),
            "h": float(item["h"]),
        }
        if isinstance(item.get("states"), list):
            roi["states"] = [str(s) for s in item["states"]]
        if isinstance(item.get("priority"), (int, float)) and not isinstance(item.get("priority"), bool):
            roi["priority"] = int(item["priority"])
        rois.append(roi)
    rois.sort(key=lambda r: (r.get("priority", 99), r["name"]))
    parsed = parse_config(config_path)
    errors = list(parsed["errors"])
    overrides = {}
    by_name = {r["name"]: r for r in rois}
    for name, rect in parsed["rois"].items():
        if name in by_name:
            overrides[name] = dict(rect)
        else:
            errors.append("unknown roi override ignored: %s" % name)
    for r in rois:
        if r["name"] in overrides:
            r.update(overrides[r["name"]])
            r["overridden"] = True
    effective = effective_config(parsed)
    return {
        "version": data.get("version", 1),
        "profile": data.get("profile", "nav-only"),
        "rois": rois,
        "configError": errors[0] if errors else "",
        "configErrors": errors,
        "effective": effective,
    }


def pct_rect_to_px(roi, frame_w, frame_h, seam_x=None):
    """Percent rect -> pixel rect (legacy signature kept).

    Optional roi["pane"] = "left" | "right": percentages are relative to the
    pane [0, seam_x) / [seam_x, frame_w].  Without a valid seam_x the rect
    falls back to full-frame percentages and records paneApplied=False.
    """
    pane = roi.get("pane") if isinstance(roi.get("pane"), str) else None
    base_x = 0
    base_w = frame_w
    pane_applied = True
    if pane in PANE_VALUES:
        seam = seam_x
        if isinstance(seam, bool) or not isinstance(seam, (int, float)) or not (0 < int(seam) < frame_w):
            pane_applied = False
        else:
            seam_i = int(seam)
            if pane == "left":
                base_x = 0
                base_w = seam_i
            else:
                base_x = seam_i
                base_w = frame_w - seam_i
    x = base_x + int(round(roi["x"] / 100.0 * base_w))
    x2 = base_x + int(round((roi["x"] + roi["w"]) / 100.0 * base_w))
    y = int(round(roi["y"] / 100.0 * frame_h))
    y2 = int(round((roi["y"] + roi["h"]) / 100.0 * frame_h))
    x = max(0, min(frame_w - 1, x))
    y = max(0, min(frame_h - 1, y))
    x2 = max(x + 1, min(frame_w, x2))
    y2 = max(y + 1, min(frame_h, y2))
    out = {
        "name": roi["name"],
        "pct": {"x": roi["x"], "y": roi["y"], "w": roi["w"], "h": roi["h"]},
        "x": x, "y": y, "w": x2 - x, "h": y2 - y,
    }
    if pane in PANE_VALUES:
        out["pane"] = pane
        out["paneApplied"] = bool(pane_applied)
        if pane_applied:
            out["seamX"] = int(seam_x)
    return out


def rois_for_state(rois, state):
    """Candidate ROIs for a state (in priority order)."""
    return [r for r in rois if not r.get("states") or state in r["states"]]


def rois_for_layout(rois, layout):
    if layout == "split":
        return rois_for_state(rois, "S3")
    if layout == "full":
        return rois_for_state(rois, "S1")
    return []

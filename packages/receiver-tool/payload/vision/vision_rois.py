"""ROI JSON loading, percent->pixel conversion and optional local overrides.

vision-config.json (all keys optional, invalid entries are ignored and
reported in configErrors):
  {
    "rois": {"laneFullCard": {"x": 7, "y": 16, "w": 30, "h": 14}},   // or roiOverrides
    "lane": {"perimeterMin": 0.58, "perimeterTol": 60, "borderInset": 4},
    "eta":  {"exclude": [{"x":..,"y":..,"w":..,"h":..}],             // cleared before OCR
             "textAreas": [{"x":..,"y":..,"w":..,"h":..}],            // full-frame % text clip
             "filterNoise": true,                                     // border/tiny-row filter
             "nccMin": 0.78}                                          // 0.5..0.99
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
}
DEFAULT_ETA_CONFIG = {
    "exclude": [],
    "textAreas": [],
    "filterNoise": True,
    "nccMin": None,
}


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


def _norm_rect(obj):
    return {k: float(obj[k]) for k in ("x", "y", "w", "h")}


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
    out = {"rois": {}, "lane": {}, "eta": {}, "errors": []}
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
                    if _valid_pct_rect(rect):
                        valid.append(_norm_rect(rect))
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
    return out


def effective_config(parsed):
    """Merge validated overrides with defaults into a summary."""
    lane = dict(DEFAULT_LANE_CONFIG)
    lane.update(parsed.get("lane") or {})
    eta = {
        "exclude": list((parsed.get("eta") or {}).get("exclude", [])),
        "textAreas": list((parsed.get("eta") or {}).get("textAreas", [])),
        "filterNoise": (parsed.get("eta") or {}).get("filterNoise", DEFAULT_ETA_CONFIG["filterNoise"]),
        "nccMin": (parsed.get("eta") or {}).get("nccMin", DEFAULT_ETA_CONFIG["nccMin"]),
    }
    return {"lane": lane, "eta": eta, "rois": dict(parsed.get("rois") or {})}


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


def pct_rect_to_px(roi, frame_w, frame_h):
    x = int(round(roi["x"] / 100.0 * frame_w))
    y = int(round(roi["y"] / 100.0 * frame_h))
    x2 = int(round((roi["x"] + roi["w"]) / 100.0 * frame_w))
    y2 = int(round((roi["y"] + roi["h"]) / 100.0 * frame_h))
    x = max(0, min(frame_w - 1, x))
    y = max(0, min(frame_h - 1, y))
    x2 = max(x + 1, min(frame_w, x2))
    y2 = max(y + 1, min(frame_h, y2))
    return {
        "name": roi["name"],
        "pct": {"x": roi["x"], "y": roi["y"], "w": roi["w"], "h": roi["h"]},
        "x": x, "y": y, "w": x2 - x, "h": y2 - y,
    }


def rois_for_state(rois, state):
    """Candidate ROIs for a state (in priority order)."""
    return [r for r in rois if not r.get("states") or state in r["states"]]


def rois_for_layout(rois, layout):
    if layout == "split":
        return rois_for_state(rois, "S3")
    if layout == "full":
        return rois_for_state(rois, "S1")
    return []

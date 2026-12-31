"""ROI JSON loading, percent->pixel conversion and optional local overrides."""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_VISION_CONFIG = "/var/opt/carwith/vision-config.json"


def _valid_pct_rect(obj):
    if not isinstance(obj, dict):
        return False
    for key in ("x", "y", "w", "h"):
        v = obj.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if v < 0.0:
            return False
    if obj["w"] <= 0.0 or obj["h"] <= 0.0:
        return False
    if obj["x"] + obj["w"] > 100.0 or obj["y"] + obj["h"] > 100.0:
        return False
    return True


def load_json_file(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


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
    overrides = {}
    cfg_error = ""
    if config_path and Path(config_path).is_file():
        cfg = load_json_file(config_path)
        if isinstance(cfg, dict):
            source = cfg.get("rois") if isinstance(cfg.get("rois"), dict) else cfg.get("roiOverrides")
            if isinstance(source, dict):
                by_name = {r["name"]: r for r in rois}
                for name, rect in source.items():
                    if name in by_name and _valid_pct_rect(rect):
                        overrides[name] = {k: float(rect[k]) for k in ("x", "y", "w", "h")}
                    else:
                        cfg_error = cfg_error or ("invalid override ignored: %s" % name)
            else:
                cfg_error = "vision-config has no rois map"
        else:
            cfg_error = "invalid vision-config"
    for r in rois:
        if r["name"] in overrides:
            r.update(overrides[r["name"]])
            r["overridden"] = True
    return {"version": data.get("version", 1), "profile": data.get("profile", "nav-only"),
            "rois": rois, "configError": cfg_error}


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

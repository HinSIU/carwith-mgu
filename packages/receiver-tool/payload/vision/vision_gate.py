"""Cheap center-display screen gate for carwith-vision (Python 3.12 stdlib only).

The 2027-01-02 two bundles dumped wrong screens as auto-calibration
(iDrive app list, BMW 360 parking) because the center display was not showing
the CarWith map. This module classifies the captured frame with a 64x36
downsample (2304 pixel samples, no OCR / lane work) so the service can skip
layout voting, lane analysis and ETA OCR on non-CarWith screens.

Threshold provenance (offline statistics, images not bundled in the repo):
  - 8 CarWith reference screenshots from docs/20261231截图 (full screen and
    non-full-screen x navigation/cruise, 1920x720):
      meanSat 0.499..0.531, hiSatRatio 0.782..0.869, meanLuma 52.8..57.5,
      lumaStd 41.0..49.0, dockLuma 88.3..90.2
  - Wrong-screen calib thumbnails full-20270102-041542.png (iDrive app list):
      meanSat 0.036, hiSatRatio 0.029, meanLuma 15.8, lumaStd 45.8, dockLuma 34.6
    and full-20270102-043918.png (BMW 360 parking):
      meanSat 0.286, hiSatRatio 0.337, meanLuma 41.8, lumaStd 38.8, dockLuma 33.5
  - Synthetic vision test frames (dark blue-grey map mock, e.g. base
    RGB(18,22,28)): meanSat 0.355, hiSatRatio 0.950 -> "unknown" (accepted).

Decision:
  carwith_screen (ok=True):  meanSat >= 0.42 and hiSatRatio >= 0.55 and
                             meanLuma >= 30 and lumaStd >= 18 and dockLuma >= 60
  not_nav_screen (ok=False): meanSat < 0.40 and hiSatRatio < 0.55
                             (low-colour UI: greyscale app list / camera view)
  unknown (ok=True):         anything else (conservative: only clearly
                             non-CarWith screens are rejected)

The gate never rejects on its own beyond "not_nav_screen"; the service keeps
the last valid results until two consecutive gate failures (anti-flicker).
"""

from __future__ import annotations

import hashlib

GRID_COLS = 64
GRID_ROWS = 36

# ---- thresholds (see module docstring: offline statistics 20261231 refs + wrong calib) ----
CARWITH_MIN_MEAN_SAT = 0.42
CARWITH_MIN_HISAT_RATIO = 0.55
CARWITH_MIN_MEAN_LUMA = 30.0
CARWITH_MIN_LUMA_STD = 18.0
CARWITH_MIN_DOCK_LUMA = 60.0
NOT_NAV_MAX_MEAN_SAT = 0.40
NOT_NAV_MAX_HISAT_RATIO = 0.55
HI_SAT_THRESHOLD = 0.35
HASH_QUANT_SHIFT = 3  # 5 bits per channel for the frame fingerprint


def _saturation(r, g, b):
    mx = r if r >= g else g
    if b > mx:
        mx = b
    mn = r if r <= g else g
    if b < mn:
        mn = b
    if mx <= 0:
        return 0.0
    return (mx - mn) / float(mx)


def _luma(r, g, b):
    return 0.299 * r + 0.587 * g + 0.114 * b


def sample_grid(frame, cols=GRID_COLS, rows=GRID_ROWS):
    """Sample one pixel at each grid cell centre -> list of (r, g, b) row-major."""
    w, h = frame.w, frame.h
    if w <= 0 or h <= 0:
        return []
    cols = max(1, int(cols))
    rows = max(1, int(rows))
    xs = [min(w - 1, int((gx + 0.5) * w / cols)) for gx in range(cols)]
    out = []
    pixel = frame.pixel
    for gy in range(rows):
        y = min(h - 1, int((gy + 0.5) * h / rows))
        for x in xs:
            out.append(pixel(x, y))
    return out


def extract_features(frame, cols=GRID_COLS, rows=GRID_ROWS):
    """Cheap downsampled features + frame fingerprint (dict)."""
    cols = max(1, int(cols))
    rows = max(1, int(rows))
    pixels = sample_grid(frame, cols, rows)
    if not pixels:
        return {
            "meanSat": 0.0, "hiSatRatio": 0.0, "meanLuma": 0.0, "lumaStd": 0.0,
            "dockLuma": 0.0, "contentLuma": 0.0, "leftEdgeStrength": 0.0,
            "topLuma": 0.0, "bottomLuma": 0.0, "hash": "empty",
        }
    lumas = []
    sat_sum = 0.0
    hi = 0
    col_luma = [0.0] * cols
    col_count = [0] * cols
    top_l = []
    bottom_l = []
    quant = bytearray()
    for idx, (r, g, b) in enumerate(pixels):
        gy, gx = divmod(idx, cols)
        lm = _luma(r, g, b)
        st = _saturation(r, g, b)
        lumas.append(lm)
        sat_sum += st
        if st > HI_SAT_THRESHOLD:
            hi += 1
        col_luma[gx] += lm
        col_count[gx] += 1
        if gy < 2:
            top_l.append(lm)
        if gy >= rows - 2:
            bottom_l.append(lm)
        quant.append((r >> HASH_QUANT_SHIFT) & 0x1f)
        quant.append((g >> HASH_QUANT_SHIFT) & 0x1f)
        quant.append((b >> HASH_QUANT_SHIFT) & 0x1f)
    n = len(lumas)
    mean_luma = sum(lumas) / float(n)
    var = sum((v - mean_luma) * (v - mean_luma) for v in lumas) / float(n)
    col_mean = [col_luma[c] / col_count[c] if col_count[c] else 0.0 for c in range(cols)]

    def _band(lo_col, hi_col):
        part = col_mean[lo_col:hi_col]
        return (sum(part) / len(part)) if part else 0.0

    # left dock strip: grid columns 0..2 (centres ~0.8%, 2.3%, 3.9% of width)
    dock_cols = max(1, int(round(cols * 0.043)))
    dock_luma = _band(0, dock_cols)
    # content region right of the dock: centres ~9.4%..14.1%
    content_luma = _band(int(cols * 0.09), max(int(cols * 0.09) + 1, int(cols * 0.15)))
    # dock vertical boundary strength around x in ~4%..6% of width
    edge = 0.0
    lo_c = max(1, int(cols * 0.04))
    hi_c = max(lo_c + 1, int(cols * 0.06))
    for c in range(lo_c, min(cols - 1, hi_c) + 1):
        d = abs(col_mean[c + 1] - col_mean[c - 1])
        if d > edge:
            edge = d
    return {
        "meanSat": round(sat_sum / float(n), 4),
        "hiSatRatio": round(hi / float(n), 4),
        "meanLuma": round(mean_luma, 2),
        "lumaStd": round(var ** 0.5, 2),
        "dockLuma": round(dock_luma, 2),
        "contentLuma": round(content_luma, 2),
        "leftEdgeStrength": round(edge, 2),
        "topLuma": round(sum(top_l) / float(len(top_l)), 2) if top_l else 0.0,
        "bottomLuma": round(sum(bottom_l) / float(len(bottom_l)), 2) if bottom_l else 0.0,
        "hash": hashlib.sha1(bytes(quant)).hexdigest()[:16],
    }


def classify_features(feat):
    """Pure decision on extracted features -> (ok, reason)."""
    if not isinstance(feat, dict):
        return True, "unknown"
    mean_sat = float(feat.get("meanSat", 0.0) or 0.0)
    hi = float(feat.get("hiSatRatio", 0.0) or 0.0)
    mean_luma = float(feat.get("meanLuma", 0.0) or 0.0)
    std = float(feat.get("lumaStd", 0.0) or 0.0)
    dock = float(feat.get("dockLuma", 0.0) or 0.0)
    if (mean_sat >= CARWITH_MIN_MEAN_SAT and hi >= CARWITH_MIN_HISAT_RATIO
            and mean_luma >= CARWITH_MIN_MEAN_LUMA and std >= CARWITH_MIN_LUMA_STD
            and dock >= CARWITH_MIN_DOCK_LUMA):
        return True, "carwith_screen"
    if mean_sat < NOT_NAV_MAX_MEAN_SAT and hi < NOT_NAV_MAX_HISAT_RATIO:
        return False, "not_nav_screen"
    return True, "unknown"


def screen_gate(frame):
    """Classify a frame. Returns {ok, reason, hash, features}."""
    if frame is None or getattr(frame, "w", 0) <= 0 or getattr(frame, "h", 0) <= 0:
        return {"ok": True, "reason": "unknown", "hash": "", "features": {}}
    feat = extract_features(frame)
    ok, reason = classify_features(feat)
    return {"ok": bool(ok), "reason": reason, "hash": feat.get("hash", ""), "features": feat}

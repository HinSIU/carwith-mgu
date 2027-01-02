"""Navigation-only lane strip vision (S1/S3) — Node-free Python 3.12 stdlib.

Pipeline (v3 §4.2, nav-only):
  ROI candidates -> background classification -> perimeter match -> flood-fill
  foreground -> rim/separator row removal -> bbox centering / fgRatio / colour
  guard -> column-projection cells (equal width, same baseline) -> cell
  classification (arrow templates IoU+NCC, LABEL text cells, BLOCKED) ->
  relative-luminance highlight -> confidence -> 2-frame temporal filter ->
  lanes.json v2 (profile nav-only, mapContext always null).
"""

from __future__ import annotations

from collections import deque
import math

import vision_rois as rois_mod

# ---------- constants ----------

BG_DARK_MAX = 62.0
BG_LIGHT_MIN = 176.0
BG_COLOR_S_MIN = 0.35
PERIMETER_MIN = 0.58
PERIMETER_TOL = 60.0
BORDER_INSET = 4
BORDER_RING = 2
BORDER_TOP2_MIN = 0.80
FLOOD_TOL = 48.0
FG_RATIO_MIN = 0.004
FG_RATIO_MAX = 0.35
# early guard right after flood fill: a foreground this large is never a lane
# strip (busy photo / whole-screen content); reject before rim/bright/column work.
FG_GUARD_MAX = 0.45
RIM_WIDTH_FRAC = 0.32
RIM_ROW_REJECT_FRAC = 0.30
RIM_EXTREME_FRAC = 0.85
RIM_STRIP_MIN_ROWS_FRAC = 0.15
RIM_STRIP_MIN_ROWS_ABS = 8
DUAL_BG_LUMA_DELTA = 20.0
CLIP_SEAM_MARGIN = 8
CELL_WIDTH_CV_MAX = 0.12
BASELINE_DEV_MAX = 0.08
MIN_BRIGHT_FG = 20
CONF_THRESHOLD = 0.65
STATE_CONF_MIN = 0.80
TEMPLATE_SCORE_MIN = 0.55
CELL_SCORE_HARD_MIN = 0.40
CELL_WEAK_MARGIN_MIN = 0.08
CELL_WEAK_MAX = 1
CELL_WEAK_AVG_T_MIN = 0.50
CELL_WEAK_CONF_MIN = 0.70
COLOR_CLUSTER_BIN_DEG = 10
COLOR_CLUSTER_GAP_DEG = 30
COLOR_SIGNIFICANT_SHARE_MIN = 0.15
COLOR_NON_UI_SHARE_MAX = 0.60
COLOR_UI_HUE_RANGES = ((20.0, 45.0), (95.0, 160.0), (195.0, 245.0))
COLOR_UI_VALUE_MIN = 120.0
HOLD_MS = 1500
LANE_STALE_MS = 5000
STABLE_FRAMES = 2
MAX_CELLS = 8
MIN_CELLS = 1
TEMPLATE_SIZE = 24
INFO_VALUES = ("NONE", "BLOCKED", "ELLIPSIS", "LABEL")

# relative-brightness highlight (v3 §4.4): contrast >= 1.6 and brightRatio >= 0.55
# with "bright" measured relative to the card background.
HILITE_CONTRAST_MIN = 1.6
HILITE_BRIGHT_RATIO_MIN = 0.55
BRIGHT_REL_DELTA = 150.0


def luma(r, g, b):
    return 0.299 * r + 0.587 * g + 0.114 * b


def saturation(r, g, b):
    mx = max(r, g, b)
    mn = min(r, g, b)
    if mx <= 0:
        return 0.0
    return (mx - mn) / float(mx)


def color_dist(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def classify_background(rgb):
    """Three background classes required by v3: dark / light / color (or unknown)."""
    r, g, b = rgb
    lm = luma(r, g, b)
    sat = saturation(r, g, b)
    if lm <= BG_DARK_MAX:
        return {"class": "dark", "luma": lm, "sat": sat}
    if lm >= BG_LIGHT_MIN:
        return {"class": "light", "luma": lm, "sat": sat}
    if sat >= BG_COLOR_S_MIN and BG_DARK_MAX < lm < BG_LIGHT_MIN:
        return {"class": "color", "luma": lm, "sat": sat}
    return {"class": "unknown", "luma": lm, "sat": sat}


def _median(values):
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return float(s[mid])
    return (s[mid - 1] + s[mid]) / 2.0


# ---------- 24x24 arrow templates ----------

def _raster_line(mask, p0, p1, width):
    half = width / 2.0
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    for y in range(TEMPLATE_SIZE):
        for x in range(TEMPLATE_SIZE):
            qx, qy = x + 0.5 - x0, y + 0.5 - y0
            t = 0.0 if l2 == 0 else max(0.0, min(1.0, (qx * dx + qy * dy) / l2))
            d = math.hypot(qx - dx * t, qy - dy * t)
            if d <= half:
                mask[y][x] = 1.0


def _raster_poly(mask, pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ymin = max(0, int(math.floor(min(ys))))
    ymax = min(TEMPLATE_SIZE - 1, int(math.ceil(max(ys))))
    for y in range(ymin, ymax + 1):
        sy = y + 0.5
        crossings = []
        n = len(pts)
        for i in range(n):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % n]
            if (ay <= sy < by) or (by <= sy < ay):
                t = (sy - ay) / (by - ay)
                crossings.append(ax + (bx - ax) * t)
        crossings.sort()
        for i in range(0, len(crossings) - 1, 2):
            xa, xb = crossings[i], crossings[i + 1]
            for x in range(TEMPLATE_SIZE):
                if xa <= x + 0.5 <= xb:
                    mask[y][x] = 1.0


def _raster_head(mask, tip, t, length, half):
    tx, ty = t
    mag = math.hypot(tx, ty) or 1.0
    tx, ty = tx / mag, ty / mag
    nx, ny = -ty, tx
    bx, by = tip[0] - tx * length, tip[1] - ty * length
    _raster_poly(mask, [
        tip,
        (bx + nx * half, by + ny * half),
        (bx - nx * half, by - ny * half),
    ])


def _blank():
    return [[0.0] * TEMPLATE_SIZE for _ in range(TEMPLATE_SIZE)]


def _mirror_mask(mask):
    out = _blank()
    for y in range(TEMPLATE_SIZE):
        for x in range(TEMPLATE_SIZE):
            out[y][x] = mask[y][TEMPLATE_SIZE - 1 - x]
    return out


def _build_templates():
    t = {}

    m = _blank()
    _raster_line(m, (12, 23), (12, 11), 4.0)
    _raster_head(m, (12, 2), (0, -1), 9.0, 7.0)
    t["straight"] = m

    m = _blank()
    _raster_line(m, (18, 23), (18, 12), 4.0)
    _raster_line(m, (18, 12), (10, 12), 4.0)
    _raster_head(m, (2, 12), (-1, 0), 8.0, 7.0)
    t["left"] = m
    t["right"] = _mirror_mask(m)

    m = _blank()
    _raster_line(m, (15, 23), (15, 17), 4.0)
    _raster_line(m, (15, 17), (10, 11), 4.0)
    _raster_head(m, (4, 4), (-0.6, -0.8), 9.0, 6.0)
    t["slight_left"] = m
    t["slight_right"] = _mirror_mask(m)

    m = _blank()
    _raster_line(m, (17, 23), (17, 15), 4.0)
    _raster_line(m, (17, 15), (10, 16), 4.0)
    _raster_head(m, (3, 20), (-0.886, 0.464), 8.0, 6.0)
    t["sharp_left"] = m
    t["sharp_right"] = _mirror_mask(m)

    m = _blank()
    cx, cy, rr = 11.5, 9.0, 5.5
    prev = None
    for i in range(13):
        ang = -math.pi * i / 12.0
        p = (cx + math.cos(ang) * rr, cy + math.sin(ang) * rr)
        if prev is not None:
            _raster_line(m, prev, p, 4.0)
        prev = p
    _raster_line(m, (17, 23), (17, 9), 4.0)
    _raster_line(m, (6, 9), (6, 14), 4.0)
    _raster_head(m, (6, 21), (0, 1), 7.0, 6.0)
    t["uturn_left"] = m
    t["uturn_right"] = _mirror_mask(m)

    m = _blank()
    _raster_line(m, (12, 23), (12, 12), 4.0)
    _raster_head(m, (12, 2), (0, -1), 9.0, 6.0)
    _raster_line(m, (12, 15), (9, 12), 3.5)
    _raster_head(m, (3, 12), (-1, 0), 6.0, 5.0)
    t["straight_left"] = m
    t["straight_right"] = _mirror_mask(m)

    return t


def _normalize_template(mask):
    """Crop to the ink bounding box and resample to 24x24 (shape-normalised)."""
    xs = []
    ys = []
    for y in range(TEMPLATE_SIZE):
        for x in range(TEMPLATE_SIZE):
            if mask[y][x] >= 0.5:
                xs.append(x)
                ys.append(y)
    if not xs:
        return [[0.0] * TEMPLATE_SIZE for _ in range(TEMPLATE_SIZE)]
    x0, x1, y0, y1 = min(xs), max(xs) + 1, min(ys), max(ys) + 1
    bw, bh = x1 - x0, y1 - y0
    out = [[0.0] * TEMPLATE_SIZE for _ in range(TEMPLATE_SIZE)]
    for oy in range(TEMPLATE_SIZE):
        sy = y0 + (oy + 0.5) * bh / TEMPLATE_SIZE - 0.5
        iy0 = max(y0, min(y1 - 1, int(sy)))
        iy1 = min(y1 - 1, iy0 + 1)
        fy = max(0.0, min(1.0, sy - iy0))
        for ox in range(TEMPLATE_SIZE):
            sx = x0 + (ox + 0.5) * bw / TEMPLATE_SIZE - 0.5
            ix0 = max(x0, min(x1 - 1, int(sx)))
            ix1 = min(x1 - 1, ix0 + 1)
            fx = max(0.0, min(1.0, sx - ix0))
            v00 = mask[iy0][ix0]
            v10 = mask[iy0][ix1]
            v01 = mask[iy1][ix0]
            v11 = mask[iy1][ix1]
            out[oy][ox] = (v00 * (1 - fx) + v10 * fx) * (1 - fy) + (v01 * (1 - fx) + v11 * fx) * fy
    return out


def _erode_mask(mask):
    """1 px erosion (8-neighbour) of a binary template mask."""
    out = _blank()
    for y in range(TEMPLATE_SIZE):
        for x in range(TEMPLATE_SIZE):
            if mask[y][x] < 0.5:
                continue
            ok = True
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if ny < 0 or ny >= TEMPLATE_SIZE or nx < 0 or nx >= TEMPLATE_SIZE:
                        ok = False
                        break
                    if mask[ny][nx] < 0.5:
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                out[y][x] = 1.0
    return out


TEMPLATES = _build_templates()
TEMPLATES_NORM = {name: _normalize_template(mask) for name, mask in TEMPLATES.items()}
# v0.11.5 multi-form templates: original + 1 px eroded (thinner) variant; the
# cell score is the max over variants (real CarWith arrows vary stroke weight).
TEMPLATES_VARIANTS = {
    name: [TEMPLATES_NORM[name], _normalize_template(_erode_mask(mask))]
    for name, mask in TEMPLATES.items()
}
TEMPLATE_NAMES = list(TEMPLATES.keys())
TEMPLATE_FOLLOWS = {
    "straight_left": (["straight"], ["left"]),
    "straight_right": (["straight"], ["right"]),
}


def template_for(kind):
    return TEMPLATES[kind]


def _template_ncc(a, b):
    n = TEMPLATE_SIZE * TEMPLATE_SIZE
    sa = 0.0
    sb = 0.0
    saa = 0.0
    sbb = 0.0
    sab = 0.0
    for y in range(TEMPLATE_SIZE):
        ra, rb = a[y], b[y]
        for x in range(TEMPLATE_SIZE):
            va, vb = ra[x], rb[x]
            sa += va
            sb += vb
            saa += va * va
            sbb += vb * vb
            sab += va * vb
    ma, mb = sa / n, sb / n
    cov = sab / n - ma * mb
    va = saa / n - ma * ma
    vb = sbb / n - mb * mb
    if va <= 1e-9 or vb <= 1e-9:
        return 0.0
    return cov / math.sqrt(va * vb)


def _template_iou(a, b, thr=0.3):
    inter = 0
    union = 0
    for y in range(TEMPLATE_SIZE):
        ra, rb = a[y], b[y]
        for x in range(TEMPLATE_SIZE):
            ia = ra[x] >= thr
            ib = rb[x] >= thr
            if ia and ib:
                inter += 1
            if ia or ib:
                union += 1
    return 1.0 if union == 0 else inter / float(union)


def match_cell_template(norm_mask):
    """Return sorted list of (kind, score) using IoU + NCC.

    v0.11.5: each template has an original and a 1 px eroded variant; the
    score per kind is the max over its variants.
    """
    scores = []
    for name in TEMPLATE_NAMES:
        best = -1.0
        for tmpl in TEMPLATES_VARIANTS[name]:
            iou = _template_iou(norm_mask, tmpl)
            ncc = max(0.0, _template_ncc(norm_mask, tmpl))
            score = 0.5 * iou + 0.5 * ncc
            if score > best:
                best = score
        scores.append((name, best))
    scores.sort(key=lambda kv: -kv[1])
    return scores


def _rgb_hue(r, g, b):
    """HSV hue in degrees (0..360) and value (max channel)."""
    mx = max(r, g, b)
    mn = min(r, g, b)
    if mx == mn:
        return 0.0, float(mx)
    d = float(mx - mn)
    if mx == r:
        h = ((g - b) / d) % 6.0
    elif mx == g:
        h = (b - r) / d + 2.0
    else:
        h = (r - g) / d + 4.0
    return (h * 60.0) % 360.0, float(mx)


def _colored_hue_stats(hues):
    """Cluster colored foreground hues on a circular 10 deg histogram.

    hues: list of (hue_deg, value). Returns {clusters:[{hue, share, ui}],
    significant, nonUiShare, colored}.
    """
    n = len(hues)
    if n <= 0:
        return {"clusters": [], "significant": 0, "nonUiShare": 0.0, "colored": 0}
    nbins = int(360 // COLOR_CLUSTER_BIN_DEG)
    bin_count = [0] * nbins
    bin_value = [0.0] * nbins
    for (h, v) in hues:
        idx = int(h // COLOR_CLUSTER_BIN_DEG) % nbins
        bin_count[idx] += 1
        bin_value[idx] += v
    occupied = [i for i in range(nbins) if bin_count[i] > 0]
    gap_bins = int(round(COLOR_CLUSTER_GAP_DEG / COLOR_CLUSTER_BIN_DEG))
    # group occupied bins whose circular gap to the next occupied bin <= gap_bins
    groups = []
    if occupied:
        cur = [occupied[0]]
        for i in occupied[1:]:
            if i - cur[-1] <= gap_bins:
                cur.append(i)
            else:
                groups.append(cur)
                cur = [i]
        groups.append(cur)
        # wrap-around merge of first and last groups on the hue circle
        if len(groups) > 1 and (occupied[0] + nbins - occupied[-1]) <= gap_bins:
            merged = groups[-1] + groups[0]
            groups = [merged] + groups[1:-1]
    clusters = []
    for g in groups:
        cnt = sum(bin_count[i] for i in g)
        if cnt <= 0:
            continue
        sx = 0.0
        sy = 0.0
        vsum = 0.0
        for i in g:
            ang = math.radians((i + 0.5) * COLOR_CLUSTER_BIN_DEG)
            sx += math.cos(ang) * bin_count[i]
            sy += math.sin(ang) * bin_count[i]
            vsum += bin_value[i]
        hue = math.degrees(math.atan2(sy, sx)) % 360.0
        mean_v = vsum / float(cnt)
        ui = False
        if mean_v >= COLOR_UI_VALUE_MIN:
            for (lo, hi) in COLOR_UI_HUE_RANGES:
                if lo <= hue <= hi:
                    ui = True
                    break
        clusters.append({"hue": round(hue, 1), "share": round(cnt / float(n), 3),
                         "value": round(mean_v, 1), "ui": bool(ui)})
    clusters.sort(key=lambda c: -c["share"])
    significant = sum(1 for c in clusters if c["share"] >= COLOR_SIGNIFICANT_SHARE_MIN)
    non_ui = sum(c["share"] for c in clusters if not c["ui"])
    return {"clusters": clusters, "significant": int(significant),
            "nonUiShare": round(non_ui, 3), "colored": int(n)}


# ---------- ROI pixel extraction / analysis ----------

def _extract_roi(frame, roi_px):
    w, h = roi_px["w"], roi_px["h"]
    rx, ry = roi_px["x"], roi_px["y"]
    R = []
    G = []
    B = []
    L = []
    fw = frame.w
    ch = frame.channels
    data = frame.data
    bgra = frame.bgra
    for y in range(ry, ry + h):
        row = y * fw * ch
        for x in range(rx, rx + w):
            i = row + x * ch
            if bgra:
                b = data[i]
                g = data[i + 1]
                r = data[i + 2]
            else:
                r = data[i]
                g = data[i + 1]
                b = data[i + 2]
            R.append(r)
            G.append(g)
            B.append(b)
            L.append(0.299 * r + 0.587 * g + 0.114 * b)
    return R, G, B, L, w, h


def _reject(reason, roi_px, stage="", detail="", **kw):
    out = {"ok": False, "reject": reason, "roi": roi_px, "stage": stage, "detail": detail}
    out.update(kw)
    return out


def _border_ring_indices(w, h, inset, ring=BORDER_RING):
    """Indices of an inset border ring (keeps rounded corners/edges out)."""
    max_inset = max(0, (min(w, h) - 2 * ring - 2) // 2)
    inset = max(0, min(int(inset), max_inset))
    x0, x1 = inset, w - inset
    y0, y1 = inset, h - inset
    if x1 - x0 < 2 * ring or y1 - y0 < 2 * ring or inset == 0:
        # fallback to the old outermost 2px border
        inset = 0
        x0, x1 = 0, w
        y0, y1 = 0, h
    idx = []
    for y in range(y0, y1):
        base = y * w
        edge_y = (y < y0 + ring) or (y >= y1 - ring)
        for x in range(x0, x1):
            if edge_y or x < x0 + ring or x >= x1 - ring:
                idx.append(base + x)
    return idx, inset


def border_stats(R, G, B, ring_idx, tol):
    """Primary/secondary colour coverage of the border ring (L1 tolerance)."""
    total = len(ring_idx)
    if total <= 0:
        return {"bgColor": (0, 0, 0), "perimeterMatch": 0.0, "borderTop2Coverage": 0.0,
                "borderUniformity": 0.0, "borderTop1": 0.0, "borderTop2": 0.0}
    br = [float(R[i]) for i in ring_idx]
    bg = [float(G[i]) for i in ring_idx]
    bb = [float(B[i]) for i in ring_idx]
    med = (int(round(_median(br))), int(round(_median(bg))), int(round(_median(bb))))
    close = 0
    residual = []
    for i in ring_idx:
        if abs(R[i] - med[0]) + abs(G[i] - med[1]) + abs(B[i] - med[2]) <= tol:
            close += 1
        else:
            residual.append(i)
    primary = close / float(total)
    top2 = primary
    second = None
    if residual:
        sr = [float(R[i]) for i in residual]
        sg = [float(G[i]) for i in residual]
        sb = [float(B[i]) for i in residual]
        sec = (int(round(_median(sr))), int(round(_median(sg))), int(round(_median(sb))))
        sec_close = 0
        for i in residual:
            if abs(R[i] - sec[0]) + abs(G[i] - sec[1]) + abs(B[i] - sec[2]) <= tol:
                sec_close += 1
        if sec_close > 0:
            second = sec
            top2 = (close + sec_close) / float(total)
    return {
        "bgColor": med,
        "secondColor": second,
        "perimeterMatch": round(primary, 3),
        "borderTop2Coverage": round(top2, 3),
        "borderUniformity": round(top2, 3),
        "borderTop1": round(primary, 3),
        "borderTop2": round(top2, 3),
    }


def analyze_roi(frame, roi_px, opts=None):
    """Analyze one ROI rectangle (pixel coordinates). Returns candidate or reject."""
    cfg = {
        "perimeterMin": PERIMETER_MIN, "perimeterTol": PERIMETER_TOL, "borderInset": BORDER_INSET,
        "rimMode": "strip", "dualBg": True, "rimWidthFrac": RIM_WIDTH_FRAC,
        "rimRowRejectFrac": RIM_ROW_REJECT_FRAC, "rimExtremeFrac": RIM_EXTREME_FRAC,
        "coloredGuard": "count",
    }
    if isinstance(opts, dict):
        if opts.get("coloredGuard") in ("count", "hue"):
            cfg["coloredGuard"] = opts.get("coloredGuard")
        v = opts.get("perimeterMin")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 < v <= 1.0:
            cfg["perimeterMin"] = float(v)
        v = opts.get("perimeterTol")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 <= v <= 255.0:
            cfg["perimeterTol"] = float(v)
        v = opts.get("borderInset")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and 1 <= v <= 16:
            cfg["borderInset"] = int(v)
        if opts.get("rimMode") in ("strip", "reject"):
            cfg["rimMode"] = opts.get("rimMode")
        if isinstance(opts.get("dualBg"), bool):
            cfg["dualBg"] = opts.get("dualBg")
        for key, lo, hi in (("rimWidthFrac", 0.05, 0.9),
                            ("rimRowRejectFrac", 0.05, 1.0),
                            ("rimExtremeFrac", 0.5, 1.0)):
            v = opts.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi:
                cfg[key] = float(v)
    w, h = roi_px["w"], roi_px["h"]
    if w < 24 or h < 16:
        return _reject("geometry_reject", roi_px, stage="geometry",
                       detail="roi too small: %dx%d < 24x16" % (w, h))
    R, G, B, L, w, h = _extract_roi(frame, roi_px)
    n = w * h

    # 1. background median from an inset border ring (robust against rounded
    #    corners / card edges crossing the ROI boundary)
    ring_idx, inset = _border_ring_indices(w, h, cfg["borderInset"])
    if len(ring_idx) < 8:
        return _reject("geometry_reject", roi_px, stage="geometry",
                       detail="roi border ring too small (%d px)" % len(ring_idx))
    stats = border_stats(R, G, B, ring_idx, cfg["perimeterTol"])
    med = stats["bgColor"]
    bg_info = classify_background(med)
    bg_luma = bg_info["luma"]
    bg_class = bg_info["class"]
    perimeter_pass = (stats["perimeterMatch"] >= cfg["perimeterMin"]) or (stats["borderTop2Coverage"] >= BORDER_TOP2_MIN)
    base_metrics = {
        "bgClass": bg_class,
        "bgLuma": round(bg_luma, 2),
        "bgColor": [med[0], med[1], med[2]],
        "perimeterMatch": stats["perimeterMatch"],
        "perimeterPass": bool(perimeter_pass),
        "borderTop1": stats["borderTop1"],
        "borderTop2": stats["borderTop2"],
        "borderTop2Coverage": stats["borderTop2Coverage"],
        "borderUniformity": stats["borderUniformity"],
        "borderInset": inset,
        "borderPixels": len(ring_idx),
    }
    if bg_class == "unknown":
        return _reject("geometry_reject", roi_px, stage="bg",
                       detail="background class unknown luma=%.1f sat=%.2f" % (bg_luma, bg_info["sat"]),
                       **base_metrics)

    # 2. perimeter match: primary colour coverage OR top-2 cluster coverage
    #    (border spanning card + backdrop / rounded corner / gradient).
    perimeter = stats["perimeterMatch"]
    top2 = stats["borderTop2Coverage"]
    if not perimeter_pass:
        return _reject(
            "perimeter_mismatch", roi_px, stage="perimeter",
            detail="perimeter %.2f top2 %.2f < %.2f/%.2f (inset %d)" % (
                perimeter, top2, BORDER_TOP2_MIN, cfg["perimeterMin"], inset),
            **base_metrics)

    # 3. flood-fill background-like pixels from the ROI border (4-neighbour)
    #    dualBg: when the border ring is covered by two clearly different
    #    colours (card + backdrop, top2 >= 0.80 and luma diff > 20), both are
    #    accepted as background so the card interior is not taken as foreground.
    bgmask = bytearray(n)  # 1 = filled background
    dq = deque()
    tol = FLOOD_TOL
    mr, mg, mb = med
    second = stats.get("secondColor")
    dual_bg = False
    sr = sg = sb = 0
    if cfg["dualBg"] and second is not None and stats["borderTop2Coverage"] >= BORDER_TOP2_MIN:
        l1 = luma(med[0], med[1], med[2])
        l2 = luma(second[0], second[1], second[2])
        if abs(l2 - l1) > DUAL_BG_LUMA_DELTA:
            dual_bg = True
            sr, sg, sb = second
    dq_append = dq.append
    dq_popleft = dq.popleft
    Rl, Gl, Bl = R, G, B
    if dual_bg:
        def is_bg(i):
            return (abs(Rl[i] - mr) + abs(Gl[i] - mg) + abs(Bl[i] - mb) <= tol or
                    abs(Rl[i] - sr) + abs(Gl[i] - sg) + abs(Bl[i] - sb) <= tol)
    else:
        def is_bg(i):
            return abs(Rl[i] - mr) + abs(Gl[i] - mg) + abs(Bl[i] - mb) <= tol

    for x in range(w):
        i = (h - 1) * w + x
        if not bgmask[i] and is_bg(i):
            bgmask[i] = 1
            dq_append(i)
        if not bgmask[x] and is_bg(x):
            bgmask[x] = 1
            dq_append(x)
    for y in range(1, h - 1):
        base = y * w
        i = base + w - 1
        if not bgmask[i] and is_bg(i):
            bgmask[i] = 1
            dq_append(i)
        if not bgmask[base] and is_bg(base):
            bgmask[base] = 1
            dq_append(base)
    wm1 = w - 1
    hm1 = h - 1
    while dq:
        i = dq_popleft()
        y, x = divmod(i, w)
        if x > 0:
            j = i - 1
            if not bgmask[j] and is_bg(j):
                bgmask[j] = 1
                dq_append(j)
        if x < wm1:
            j = i + 1
            if not bgmask[j] and is_bg(j):
                bgmask[j] = 1
                dq_append(j)
        if y > 0:
            j = i - w
            if not bgmask[j] and is_bg(j):
                bgmask[j] = 1
                dq_append(j)
        if y < hm1:
            j = i + w
            if not bgmask[j] and is_bg(j):
                bgmask[j] = 1
                dq_append(j)

    fg = bytearray(n)
    for i in range(n):
        if not bgmask[i]:
            fg[i] = 1

    # 4. rim/separator rows: strip (default) then continue, or reject when the
    #    remaining foreground is too thin or the frame is almost all rim rows.
    fg_rows = 0
    rim_rows = 0
    rim_flags = bytearray(h)
    limit = cfg["rimWidthFrac"] * w
    for y in range(h):
        row = y * w
        longest = 0
        run = 0
        any_fg = False
        for x in range(w):
            if fg[row + x]:
                run += 1
                any_fg = True
                if run > longest:
                    longest = run
            else:
                run = 0
        if any_fg:
            fg_rows += 1
            if longest > limit:
                rim_rows += 1
                rim_flags[y] = 1

    def rej(reason, stage, detail, quality=None, **kw):
        payload = dict(base_metrics)
        payload.update(kw)
        if quality is not None:
            payload["quality"] = quality
        return _reject(reason, roi_px, stage=stage, detail=detail, **payload)

    rim_removed = False
    rim_extreme = bool(fg_rows > 0 and (rim_rows / float(fg_rows)) > cfg["rimExtremeFrac"])
    rim_over = rim_rows > cfg["rimRowRejectFrac"] * max(1, fg_rows)
    rim_quality = {
        "geometryOk": False,
        "rimRows": int(rim_rows),
        "fgRows": int(fg_rows),
        "rimRemoved": 0,
        "rimExtreme": rim_extreme,
        "dualBg": bool(dual_bg),
    }
    if rim_over:
        base_detail = "rim rows %d/%d > %.2f" % (rim_rows, fg_rows, cfg["rimRowRejectFrac"])
        if cfg["rimMode"] == "reject":
            return rej("rim_dominated", "rim",
                       base_detail + "; rimMode=reject after-strip=skipped extreme=%s" % rim_extreme,
                       quality=rim_quality)
        if rim_extreme:
            return rej("rim_dominated", "rim",
                       base_detail + "; after-strip=extreme rimRemoved=0 extreme=True",
                       quality=rim_quality)
        for y in range(h):
            if rim_flags[y]:
                row = y * w
                for x in range(w):
                    fg[row + x] = 0
        rim_removed = True
        remaining_rows = fg_rows - rim_rows
        remaining_px = sum(fg)
        min_rows = max(RIM_STRIP_MIN_ROWS_ABS, RIM_STRIP_MIN_ROWS_FRAC * fg_rows)
        rim_quality["rimRemoved"] = 1
        if remaining_rows < min_rows or (fg_rows < 20 and remaining_px <= 0):
            rim_quality["remainingRows"] = int(remaining_rows)
            rim_quality["remainingPx"] = int(remaining_px)
            return rej("rim_dominated", "rim",
                       base_detail + "; after-strip remaining rows=%d px=%d < min rows=%.1f" % (
                           remaining_rows, remaining_px, min_rows),
                       quality=rim_quality)

    # 5. foreground stats
    fg_idx = [i for i in range(n) if fg[i]]
    fg_count = len(fg_idx)
    if fg_count == 0:
        rq = dict(rim_quality)
        rq["rimRemoved"] = 1 if rim_removed else 0
        return rej("no_lanes", "flood", "no foreground pixels after flood fill",
                   quality=rq)
    fg_ratio = fg_count / float(n)
    if fg_ratio > FG_GUARD_MAX:
        return rej("geometry_reject", "fg_guard",
                   "fg guard: fgRatio=%.4f > %.2f (foreground too large for a lane strip)" % (
                       fg_ratio, FG_GUARD_MAX),
                   fgRatio=round(fg_ratio, 4),
                   quality={"geometryOk": False, "fgRatio": round(fg_ratio, 4),
                            "perimeterMatch": round(perimeter, 3)})
    minx, maxx = w, -1
    miny, maxy = h, -1
    colored = 0
    bright = 0
    bright_lum = bg_luma + BRIGHT_REL_DELTA
    colored_hues = []
    for i in fg_idx:
        y, x = divmod(i, w)
        if x < minx: minx = x
        if x > maxx: maxx = x
        if y < miny: miny = y
        if y > maxy: maxy = y
        r, g, b = R[i], G[i], B[i]
        sat = saturation(r, g, b)
        if sat >= 0.40 and not (r > 190 and g > 190 and b > 190) and not (r > 200 and g > 130 and g < 190 and b < 130):
            colored += 1
            if cfg["coloredGuard"] == "hue":
                colored_hues.append(_rgb_hue(r, g, b))
        if L[i] >= bright_lum:
            bright += 1
    center_x = (minx + maxx + 1) / 2.0
    center_tol = max(72.0, 0.22 * w)
    geometry_ok = True
    if fg_ratio < FG_RATIO_MIN or fg_ratio > FG_RATIO_MAX:
        geometry_ok = False
    if abs(center_x - w / 2.0) > center_tol:
        geometry_ok = False
    guard_mode = cfg["coloredGuard"]
    colored_guard = {"coloredGuard": guard_mode, "colored": int(colored), "coloredClusters": []}
    colored_reject_detail = ""
    if guard_mode == "hue":
        hue_stats = _colored_hue_stats(colored_hues)
        colored_guard["coloredClusters"] = hue_stats["clusters"]
        colored_guard["coloredSignificant"] = hue_stats["significant"]
        colored_guard["coloredNonUiShare"] = hue_stats["nonUiShare"]
        if colored > fg_count / 6.0:
            # hue guard: pass coloured arrows / few accent colours, reject photo
            # content (>=3 significant hue clusters or non-UI accents > 60%)
            if hue_stats["significant"] >= 3:
                geometry_ok = False
                colored_reject_detail = "colored hue guard: %d significant hue clusters" % hue_stats["significant"]
            elif hue_stats["nonUiShare"] > COLOR_NON_UI_SHARE_MAX:
                geometry_ok = False
                colored_reject_detail = "colored hue guard: non-UI accent share %.2f > %.2f" % (
                    hue_stats["nonUiShare"], COLOR_NON_UI_SHARE_MAX)
    else:
        if colored > fg_count / 6.0:
            geometry_ok = False
    if bright < MIN_BRIGHT_FG:
        geometry_ok = False
    if not geometry_ok:
        detail = "fg guard failed ratio=%.4f centerOffset=%.1f colored=%d bright=%d" % (
            fg_ratio, abs(center_x - w / 2.0), colored, bright)
        if colored_reject_detail:
            detail += "; " + colored_reject_detail
        q = {"geometryOk": False, "fgRatio": round(fg_ratio, 4),
             "perimeterMatch": round(perimeter, 3)}
        q.update(colored_guard)
        return rej("geometry_reject", "geom", detail, fgRatio=round(fg_ratio, 4), quality=q)

    # 6. column profile -> separators and cells
    col_count = [0] * w
    col_top = [h] * w
    col_bot = [-1] * w
    for i in fg_idx:
        y, x = divmod(i, w)
        col_count[x] += 1
        if y < col_top[x]: col_top[x] = y
        if y > col_bot[x]: col_bot[x] = y

    runs = []
    x = 0
    while x < w:
        if col_count[x] > 0:
            x0 = x
            while x + 1 < w and col_count[x + 1] > 0:
                x += 1
            runs.append((x0, x))
        x += 1

    seps = []
    for (a, b) in runs:
        width = b - a + 1
        if width > 4:
            continue
        top = min(col_top[a:b + 1])
        bot = max(col_bot[a:b + 1])
        span = bot - top + 1
        fg_in = sum(col_count[a:b + 1])
        if span >= 0.45 * h and fg_in >= 0.45 * h:
            seps.append((a + b) / 2.0)

    # zero separator columns out of the foreground mask
    if seps:
        for i in fg_idx[:]:
            y, x = divmod(i, w)
            for sx in seps:
                if abs(x - sx) <= 2.0:
                    fg[i] = 0
                    break
        fg_idx = [i for i in range(n) if fg[i]]
        # recompute column info on cleaned mask
        col_count = [0] * w
        for i in fg_idx:
            y, x = divmod(i, w)
            col_count[x] += 1
        runs = []
        x = 0
        while x < w:
            if col_count[x] > 0:
                x0 = x
                while x + 1 < w and col_count[x + 1] > 0:
                    x += 1
                runs.append((x0, x))
            x += 1

    cell_ranges = []
    sep_count = len(seps)
    if sep_count >= 2:
        seps_sorted = sorted(seps)
        pitch = (seps_sorted[-1] - seps_sorted[0]) / (sep_count - 1)
        if pitch <= 4:
            return rej("geometry_reject", "geom", "separator pitch %.2f <= 4" % pitch,
                       fgRatio=round(fg_ratio, 4), quality={"geometryOk": False})
        for idx, s in enumerate(seps_sorted):
            expect = seps_sorted[0] + idx * pitch
            if abs(s - expect) > 0.15 * pitch:
                return rej("geometry_reject", "geom",
                           "separator spacing irregular: %.1f vs %.1f" % (s, expect),
                           fgRatio=round(fg_ratio, 4), quality={"geometryOk": False})
        bounds = [seps_sorted[0] - pitch] + seps_sorted + [seps_sorted[-1] + pitch]
        for i in range(len(bounds) - 1):
            a = int(max(0, round(bounds[i])))
            b = int(min(w, round(bounds[i + 1])))
            if b - a >= 4:
                # keep only intervals that actually contain foreground (handles
                # both outer-border separators and internal-only separators)
                cnt = 0
                for fi in fg_idx:
                    fx = fi % w
                    if a <= fx < b:
                        cnt += 1
                if cnt >= 4:
                    cell_ranges.append((a, b, float(pitch)))
    elif sep_count == 1:
        s = seps[0]
        left = [i for i in fg_idx if (i % w) < s]
        right = [i for i in fg_idx if (i % w) >= s]
        if not left or not right:
            return rej("geometry_reject", "geom", "single separator with empty side",
                       fgRatio=round(fg_ratio, 4), quality={"geometryOk": False})
        lx0 = min(i % w for i in left)
        lx1 = max(i % w for i in left) + 1
        rx0 = min(i % w for i in right)
        rx1 = max(i % w for i in right) + 1
        cell_ranges.append((lx0, lx1, float(lx1 - lx0)))
        cell_ranges.append((rx0, rx1, float(rx1 - rx0)))
    else:
        # no separators: use wide column runs as cells (arrow spans)
        for (a, b) in runs:
            if (b - a + 1) >= 6:
                cell_ranges.append((a, b + 1, float(b - a + 1)))
        if "Wide" in roi_px["name"] and len(cell_ranges) < 2:
            return rej("geometry_reject", "geom",
                       "wide ROI cells=%d < 2" % len(cell_ranges),
                       fgRatio=round(fg_ratio, 4), quality={"geometryOk": False})

    if len(cell_ranges) < MIN_CELLS or len(cell_ranges) > MAX_CELLS:
        return rej("geometry_reject" if cell_ranges else "no_lanes", "geom",
                   "cells=%d out of range %d..%d" % (len(cell_ranges), MIN_CELLS, MAX_CELLS),
                   fgRatio=round(fg_ratio, 4), quality={"geometryOk": False})

    cells = []
    for (x0, x1, grid_w) in cell_ranges:
        idxs = [i for i in fg_idx if x0 <= (i % w) < x1]
        if not idxs:
            return rej("geometry_reject", "geom", "empty cell range %d..%d" % (x0, x1),
                       fgRatio=round(fg_ratio, 4), quality={"geometryOk": False})
        cx0 = min(i % w for i in idxs)
        cx1 = max(i % w for i in idxs) + 1
        cy0 = min(i // w for i in idxs)
        cy1 = max(i // w for i in idxs) + 1
        cells.append({
            "x0": x0, "x1": x1, "grid_w": grid_w,
            "bx0": cx0, "bx1": cx1, "by0": cy0, "by1": cy1,
            "idxs": idxs,
        })

    # equal-width CV (grid width when separators exist, content width otherwise)
    widths = [c["grid_w"] for c in cells]
    mean_w = sum(widths) / len(widths)
    var_w = sum((v - mean_w) ** 2 for v in widths) / len(widths)
    cv = (math.sqrt(var_w) / mean_w) if mean_w > 0 else 1.0
    if cv > CELL_WIDTH_CV_MAX:
        return rej("geometry_reject", "geom", "cell width CV %.3f > %.2f" % (cv, CELL_WIDTH_CV_MAX),
                   fgRatio=round(fg_ratio, 4),
                   quality={"geometryOk": False, "cellWCV": round(cv, 3)})

    # 7. classify each cell
    def resample_cell(cell):
        bx0, bx1, by0, by1 = cell["bx0"], cell["bx1"], cell["by0"], cell["by1"]
        bw, bh = max(1, bx1 - bx0), max(1, by1 - by0)
        mask = [[0.0] * TEMPLATE_SIZE for _ in range(TEMPLATE_SIZE)]
        for oy in range(TEMPLATE_SIZE):
            sy = by0 + (oy + 0.5) * bh / TEMPLATE_SIZE
            for ox in range(TEMPLATE_SIZE):
                sx = bx0 + (ox + 0.5) * bw / TEMPLATE_SIZE
                # 3x3 subsamples for anti-aliased ink coverage
                cov = 0.0
                for dy in (-0.33, 0.0, 0.33):
                    yy = int(sy + dy * bh / TEMPLATE_SIZE)
                    if yy < by0 or yy >= by1:
                        continue
                    for dx in (-0.33, 0.0, 0.33):
                        xx = int(sx + dx * bw / TEMPLATE_SIZE)
                        if bx0 <= xx < bx1 and 0 <= yy < h and fg[yy * w + xx]:
                            cov += 1.0
                mask[oy][ox] = cov / 9.0
        return mask

    def components_of(cell):
        idxs = set(cell["idxs"])
        seen = set()
        comps = []
        for start in idxs:
            if start in seen:
                continue
            dq2 = deque([start])
            seen.add(start)
            size = 0
            sy, sx = divmod(start, w)
            minx2 = maxx2 = sx
            miny2 = maxy2 = sy
            while dq2:
                i = dq2.popleft()
                size += 1
                yy, xx = divmod(i, w)
                if xx < minx2: minx2 = xx
                if xx > maxx2: maxx2 = xx
                if yy < miny2: miny2 = yy
                if yy > maxy2: maxy2 = yy
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx2, ny2 = xx + dx, yy + dy
                        if nx2 < 0 or ny2 < 0 or nx2 >= w or ny2 >= h:
                            continue
                        j = ny2 * w + nx2
                        if j in idxs and j not in seen:
                            seen.add(j)
                            dq2.append(j)
            comps.append({"size": size, "x0": minx2, "x1": maxx2, "y0": miny2, "y1": maxy2})
        return comps

    cell_results = []
    tmpl_scores = []
    any_arrow = False
    weak_cells = []
    for cell_index, cell in enumerate(cells):
        idxs = cell["idxs"]
        area_cell = max(1, (cell["x1"] - cell["x0"]) * (cell["by1"] - cell["by0"]))
        ink = len(idxs)
        comps = components_of(cell)
        max_comp = max((c["size"] for c in comps), default=0)
        # LABEL / ELLIPSIS: several small disconnected components, no dominant arrow
        if len(comps) >= 2 and max_comp <= 0.40 * max(1, ink) and ink <= 0.35 * area_cell:
            if len(comps) <= 3 and max_comp <= 24:
                info = "ELLIPSIS"
            else:
                info = "LABEL"
            cell_results.append({"info": info, "follows": [], "others": [], "hi": False,
                                 "kind": info, "tmplScore": 1.0, "contrast": 0.0, "brightRatio": 0.0,
                                 "box": [cell["bx0"], cell["by0"], cell["bx1"], cell["by1"]]})
            continue
        if len(comps) >= 3 and max_comp <= 0.35 * ink and ink <= 0.5 * area_cell:
            cell_results.append({"info": "LABEL", "follows": [], "others": [], "hi": False,
                                 "kind": "LABEL", "tmplScore": 1.0, "contrast": 0.0, "brightRatio": 0.0,
                                 "box": [cell["bx0"], cell["by0"], cell["bx1"], cell["by1"]]})
            continue

        mask = resample_cell(cell)
        scores = match_cell_template(mask)
        best_kind, best_score = scores[0]
        second = scores[1][1] if len(scores) > 1 else 0.0
        weak_margin = best_score - second
        weak = False
        if best_score < TEMPLATE_SCORE_MIN:
            # v0.11.5 weak-cell tolerance: a single cell in 0.40..0.55 with a
            # clear margin may pass; anything lower or ambiguous is rejected.
            if best_score < CELL_SCORE_HARD_MIN:
                return rej("low_confidence", "classify",
                           "cell template score %.2f < %.2f" % (best_score, CELL_SCORE_HARD_MIN),
                           fgRatio=round(fg_ratio, 4),
                           quality={"geometryOk": True, "cellWCV": round(cv, 3)})
            if weak_margin < CELL_WEAK_MARGIN_MIN:
                return rej("low_confidence", "classify",
                           "weak cell margin %.3f < %.2f (score %.2f)" % (
                               weak_margin, CELL_WEAK_MARGIN_MIN, best_score),
                           fgRatio=round(fg_ratio, 4),
                           quality={"geometryOk": True, "cellWCV": round(cv, 3)})
            weak = True
            weak_cells.append(cell_index)
        # cell luminance stats
        lums = sorted(L[i] for i in idxs)
        p95 = lums[int(round(0.95 * (len(lums) - 1)))]
        contrast = (p95 + 5.0) / (bg_luma + 5.0)
        bright_ct = sum(1 for i in idxs if L[i] >= bright_lum)
        bright_ratio = bright_ct / float(max(1, len(idxs)))
        blocked = (bg_luma <= BG_DARK_MAX and p95 < 140.0)
        info = "BLOCKED" if blocked else "NONE"
        hi = (not blocked) and contrast >= HILITE_CONTRAST_MIN and bright_ratio >= HILITE_BRIGHT_RATIO_MIN
        if best_kind in TEMPLATE_FOLLOWS:
            follows, others = TEMPLATE_FOLLOWS[best_kind]
        else:
            follows, others = [best_kind], []
        cell_entry = {
            "info": info, "follows": follows, "others": others, "hi": bool(hi),
            "kind": best_kind, "tmplScore": round(best_score, 3), "secondScore": round(second, 3),
            "contrast": round(contrast, 3), "brightRatio": round(bright_ratio, 3),
            "blocked": bool(blocked),
            "box": [cell["bx0"], cell["by0"], cell["bx1"], cell["by1"]],
        }
        if weak:
            cell_entry["weak"] = True
        cell_results.append(cell_entry)
        tmpl_scores.append(best_score)
        if not blocked:
            any_arrow = True

    if len(weak_cells) > CELL_WEAK_MAX:
        return rej("low_confidence", "classify",
                   "weak cells %d > %d (%s)" % (len(weak_cells), CELL_WEAK_MAX, weak_cells),
                   fgRatio=round(fg_ratio, 4),
                   quality={"geometryOk": True, "cellWCV": round(cv, 3),
                            "weakCells": list(weak_cells)})

    # baseline check over non-LABEL cells (v3: LABEL cells skip arrow baseline)
    base_cells = [c for c in cell_results if c["info"] not in ("LABEL", "ELLIPSIS")]
    if base_cells:
        bottoms = [c["box"][3] for c in base_cells]
        heights = [c["box"][3] - c["box"][1] for c in base_cells]
        ref_h = max(1.0, _median([float(v) for v in heights]))
        baseline_dev = (max(bottoms) - min(bottoms)) / ref_h
    else:
        baseline_dev = 0.0
    if baseline_dev > BASELINE_DEV_MAX:
        return rej("geometry_reject", "geom",
                   "baseline deviation %.3f > %.2f" % (baseline_dev, BASELINE_DEV_MAX),
                   fgRatio=round(fg_ratio, 4),
                   quality={"geometryOk": False, "cellWCV": round(cv, 3),
                            "baselineDev": round(baseline_dev, 3)})

    # 8. confidence composition
    avg_t = (sum(tmpl_scores) / len(tmpl_scores)) if tmpl_scores else 1.0
    if weak_cells and avg_t < CELL_WEAK_AVG_T_MIN:
        return rej("low_confidence", "classify",
                   "weak cell path avg template score %.3f < %.2f (weak cells %s)" % (
                       avg_t, CELL_WEAK_AVG_T_MIN, weak_cells),
                   fgRatio=round(fg_ratio, 4),
                   quality={"geometryOk": True, "cellWCV": round(cv, 3),
                            "weakCells": list(weak_cells)})
    geom_score = (1.0 - min(1.0, cv / CELL_WIDTH_CV_MAX)) * 0.5 + (1.0 - min(1.0, baseline_dev / BASELINE_DEV_MAX)) * 0.5
    confidence = 0.55 * avg_t + 0.25 * min(1.0, perimeter) + 0.20 * geom_score
    confidence = max(0.0, min(1.0, confidence))

    lanes = [{"info": c["info"], "follows": list(c["follows"]), "others": list(c["others"]), "hi": bool(c["hi"])}
             for c in cell_results]
    hi_indices = [i for i, c in enumerate(cell_results) if c["hi"]]
    max_contrast = max([c["contrast"] for c in cell_results] + [0.0])
    max_bright_ratio = max([c["brightRatio"] for c in cell_results] + [0.0])
    quality = {
        "perimeterMatch": round(perimeter, 3),
        "borderTop2Coverage": stats["borderTop2Coverage"],
        "borderUniformity": stats["borderUniformity"],
        "fgRatio": round(fg_ratio, 4),
        "arrowCount": sum(1 for c in cell_results if c["info"] == "NONE"),
        "cellCount": len(cell_results),
        "brightRatio": round(max_bright_ratio, 3),
        "geometryOk": True,
        "cellWCV": round(cv, 3),
        "baselineDev": round(baseline_dev, 3),
        "highlightContrast": round(max_contrast, 3),
        "rimRows": int(rim_rows),
        "fgRows": int(fg_rows),
        "rimRemoved": 1 if rim_removed else 0,
        "rimExtreme": bool(rim_extreme),
        "dualBg": bool(dual_bg),
        "weakCells": list(weak_cells),
        "weakPath": bool(weak_cells),
        "confidenceThreshold": CELL_WEAK_CONF_MIN if weak_cells else CONF_THRESHOLD,
        "coloredGuard": guard_mode,
        "coloredClusters": colored_guard.get("coloredClusters", []),
    }
    return {
        "ok": True,
        "roi": roi_px,
        "roi_name": roi_px["name"],
        "bgClass": bg_class,
        "bgLuma": round(bg_luma, 2),
        "bgColor": [med[0], med[1], med[2]],
        "perimeterMatch": round(perimeter, 3),
        "perimeterPass": True,
        "borderTop1": stats["borderTop1"],
        "borderTop2": stats["borderTop2"],
        "borderTop2Coverage": stats["borderTop2Coverage"],
        "borderUniformity": stats["borderUniformity"],
        "borderInset": inset,
        "rimRows": int(rim_rows),
        "fgRows": int(fg_rows),
        "rimRemoved": 1 if rim_removed else 0,
        "rimExtreme": bool(rim_extreme),
        "dualBg": bool(dual_bg),
        "stage": "ok",
        "detail": "",
        "lanes": lanes,
        "cells": cell_results,
        "confidence": round(confidence, 3),
        "geometryOk": True,
        "highlightAdopted": bool(hi_indices),
        "recommendedLaneIndex": hi_indices[0] if hi_indices else None,
        "quality": quality,
        "signature": make_signature(roi_px["name"], lanes),
    }


def make_signature(roi_name, lanes):
    parts = []
    for l in lanes:
        parts.append("%s:%s:%s:%d" % (l["info"], "+".join(l["follows"]), "+".join(l["others"]), 1 if l["hi"] else 0))
    return "%s|%d|%s" % (roi_name, len(lanes), ";".join(parts))


# ---------- recognizer / temporal filter ----------

DEFAULT_QUALITY_KEYS = ("geometryOk", "perimeterMatch", "fgRatio", "arrowCount", "brightRatio",
                        "frameStable", "cellWCV", "baselineDev", "highlightContrast")


def _empty_quality():
    return {"geometryOk": False, "perimeterMatch": 0.0, "fgRatio": 0.0, "arrowCount": 0,
            "brightRatio": 0.0, "frameStable": 0, "cellWCV": 0.0, "baselineDev": 0.0,
            "highlightContrast": 0.0}


def quality_from_reject(rej):
    """Build a failure quality dict preserving real metrics from a reject."""
    q = _empty_quality()
    if not isinstance(rej, dict):
        return q
    sub = rej.get("quality") if isinstance(rej.get("quality"), dict) else {}
    for key in ("geometryOk", "perimeterMatch", "fgRatio", "arrowCount", "brightRatio",
                "cellWCV", "baselineDev", "highlightContrast", "borderTop2Coverage", "borderUniformity",
                "rimRows", "fgRows", "rimRemoved", "rimExtreme", "dualBg",
                "weakCells", "weakPath", "confidenceThreshold", "coloredGuard", "coloredClusters"):
        if key in sub:
            q[key] = sub[key]
        elif key in rej:
            q[key] = rej[key]
    for key in ("perimeterMatch", "fgRatio", "borderTop2Coverage", "borderUniformity"):
        if key in rej and key not in sub:
            q[key] = rej[key]
    return q


class LaneRecognizer:
    def __init__(self, lane_rois_path, config_path=None):
        self.rois_data = rois_mod.load_rois(lane_rois_path, config_path)
        self.rois = self.rois_data["rois"]
        effective = self.rois_data.get("effective") or {}
        self.config_errors = list(self.rois_data.get("configErrors") or [])
        self.effective = effective
        lane_cfg = effective.get("lane") or {}
        self.analyze_opts = {
            "perimeterMin": lane_cfg.get("perimeterMin", PERIMETER_MIN),
            "perimeterTol": lane_cfg.get("perimeterTol", PERIMETER_TOL),
            "borderInset": lane_cfg.get("borderInset", BORDER_INSET),
            "rimMode": lane_cfg.get("rimMode", "strip"),
            "dualBg": lane_cfg.get("dualBg", True),
            "clipToSeam": lane_cfg.get("clipToSeam", True),
            "rimWidthFrac": lane_cfg.get("rimWidthFrac", RIM_WIDTH_FRAC),
            "rimRowRejectFrac": lane_cfg.get("rimRowRejectFrac", RIM_ROW_REJECT_FRAC),
            "rimExtremeFrac": lane_cfg.get("rimExtremeFrac", RIM_EXTREME_FRAC),
            "coloredGuard": lane_cfg.get("coloredGuard", "count"),
        }
        self.last_attempts = []
        self.last_reject = None
        self.last_seam_x = None
        self.reset_state()
        self.last_frame_info = {"w": 0, "h": 0, "format": "", "seq": 0, "captureMs": 0}
        self.last_error_detail = ""

    def reset_state(self):
        self.confirmed_sig = None
        self.confirmed = None
        self.pending_sig = None
        self.pending_count = 0
        self.stable_frames = 0
        self.last_timestamp = 0
        self.last_layout = None
        self.last_roi_name = None
        self.missing_count = 0
        self.lane_held = False

    def _frame_info(self, frame):
        info = {
            "w": frame.w if frame else 0,
            "h": frame.h if frame else 0,
            "format": frame.fmt if frame else "",
            "seq": frame.seq if frame else 0,
            "captureMs": frame.capture_ms if frame else 0,
        }
        return info

    @staticmethod
    def _attempt_entry(roi_name, px_roi, cand, extra=None):
        ok = bool(cand.get("ok"))
        sub = cand.get("quality") if isinstance(cand.get("quality"), dict) else {}
        entry = {
            "roiName": roi_name,
            "roiPx": {"x": px_roi["x"], "y": px_roi["y"], "w": px_roi["w"], "h": px_roi["h"]},
            "reject": "" if ok else (cand.get("reject") or "geometry_reject"),
            "stage": cand.get("stage") or "",
            "ok": ok,
            "bgClass": cand.get("bgClass", ""),
            "bgLuma": cand.get("bgLuma"),
            "perimeterMatch": cand.get("perimeterMatch", sub.get("perimeterMatch")),
            "borderTop2Coverage": cand.get("borderTop2Coverage", sub.get("borderTop2Coverage")),
            "borderUniformity": cand.get("borderUniformity", sub.get("borderUniformity")),
            "fgRatio": cand.get("fgRatio", sub.get("fgRatio")),
            "detail": cand.get("detail", ""),
        }
        if isinstance(extra, dict):
            entry.update(extra)
        return entry

    def _clip_to_seam(self, px_roi, layout, seam_x, clip_enabled):
        clipped = False
        if (clip_enabled and layout == "split" and isinstance(seam_x, (int, float))
                and not isinstance(seam_x, bool) and 0 < seam_x < 100000):
            limit = int(round(seam_x - CLIP_SEAM_MARGIN))
            x2 = px_roi["x"] + px_roi["w"]
            if x2 > limit:
                new_w = limit - px_roi["x"]
                if new_w < 1:
                    new_w = 1
                px_roi["w"] = int(new_w)
                clipped = True
        return px_roi, clipped

    def try_rois(self, frame, layout, state_confidence, seam_x=None):
        candidates = rois_mod.rois_for_layout(self.rois, layout)
        if not candidates:
            self.last_attempts = []
            self.last_reject = None
            return None, "roi_missing", None
        first_reject = None
        first_roi = None
        first_info = None
        attempts = []
        clip_enabled = self.analyze_opts.get("clipToSeam", True) is not False
        for roi in candidates:
            px_roi = rois_mod.pct_rect_to_px(roi, frame.w, frame.h, seam_x=seam_x)
            pane = px_roi.get("pane") or ""
            # keep the pre-clip rectangle as attempts[].roiPx; roiPxFinal is the
            # rectangle actually analyzed after clipToSeam.
            roi_pre = {"x": px_roi["x"], "y": px_roi["y"], "w": px_roi["w"], "h": px_roi["h"]}
            px_roi, clipped = self._clip_to_seam(px_roi, layout, seam_x, clip_enabled)
            cand = analyze_roi(frame, px_roi, self.analyze_opts)
            extra = {
                "clipped": bool(clipped),
                "pane": pane,
                "seamX": seam_x if isinstance(seam_x, (int, float)) and not isinstance(seam_x, bool) else None,
                "roiPxFinal": {"x": px_roi["x"], "y": px_roi["y"], "w": px_roi["w"], "h": px_roi["h"]},
            }
            if pane:
                extra["paneApplied"] = bool(px_roi.get("paneApplied", False))
            attempts.append(self._attempt_entry(roi["name"], roi_pre, cand, extra=extra))
            if cand.get("ok"):
                self.last_attempts = attempts
                self.last_reject = None
                return cand, "", px_roi
            if first_reject is None:
                first_reject = cand.get("reject", "geometry_reject")
                first_roi = px_roi
                first_info = cand
        self.last_attempts = attempts
        self.last_reject = first_info
        return None, first_reject or "no_lanes", first_roi

    def _doc(self, now_ms, layout, nav_active, state_confidence, frame_info,
             active, displayable, reject, lanes, roi_pct, confidence, quality,
             stable_frames, highlight_adopted, recommended,
             timestamp=None, lane_held=False, reason="", confidence_override=None,
             attempts=None, reject_stage="", bg_class="", bg_luma=None,
             perimeter_match=None, detail="", confidence_threshold=None):
        state = None
        if nav_active:
            if layout == "full":
                state = "S1"
            elif layout == "split":
                state = "S3"
        ts = now_ms if timestamp is None else timestamp
        age = max(0, int(now_ms - ts))
        return {
            "version": 2,
            "profile": "nav-only",
            "source": "vision-lanes",
            "timestamp": int(ts),
            "updatedAt": int(now_ms),
            "ageMs": age,
            "stale": bool(age > LANE_STALE_MS),
            "active": bool(active),
            "state": state,
            "layout": layout,
            "navActive": bool(nav_active),
            "displayable": bool(displayable),
            "displayReason": "nav_lane" if displayable else "",
            "rejectReason": reject or "",
            "rejectStage": reject_stage or "",
            "detail": detail or "",
            "bgClass": bg_class or "",
            "bgLuma": bg_luma,
            "perimeterMatch": perimeter_match,
            "stateConfidence": round(float(state_confidence), 3),
            "confidence": round(float(confidence_override if confidence_override is not None else confidence), 3),
            "confidenceThreshold": round(float(confidence_threshold if confidence_threshold is not None else CONF_THRESHOLD), 3),
            "stableFrames": int(stable_frames),
            "highlightAdopted": bool(highlight_adopted),
            "recommendedLaneIndex": recommended,
            "app": "amap",
            "side": "LHD",
            "roi": None if roi_pct is None else {
                "name": roi_pct["name"],
                "x": roi_pct["pct"]["x"], "y": roi_pct["pct"]["y"],
                "w": roi_pct["pct"]["w"], "h": roi_pct["pct"]["h"],
            },
            "lanes": lanes if displayable else [],
            "quality": quality,
            "attempts": attempts if isinstance(attempts, list) else [],
            "mapContext": None,
            "frame": frame_info,
            "laneHeld": bool(lane_held),
            "reason": reason or "",
            "seamX": getattr(self, "last_seam_x", None),
        }

    def _confirmed_doc(self, now_ms, layout, nav_active, state_confidence, frame_info, cand,
                       timestamp, lane_held, reason, stable_frames, reject="", attempts=None):
        sub = cand.get("quality") if isinstance(cand.get("quality"), dict) else {}
        return self._doc(
            now_ms, layout, nav_active, state_confidence, frame_info,
            active=True, displayable=True, reject=reject, lanes=cand["lanes"],
            roi_pct=cand["roi"], confidence=cand["confidence"], quality=cand["quality"],
            stable_frames=stable_frames, highlight_adopted=cand["highlightAdopted"],
            recommended=cand["recommendedLaneIndex"], timestamp=timestamp,
            lane_held=lane_held, reason=reason,
            attempts=attempts if attempts is not None else [],
            bg_class=cand.get("bgClass", ""), bg_luma=cand.get("bgLuma"),
            perimeter_match=cand.get("perimeterMatch", sub.get("perimeterMatch")),
            confidence_threshold=cand.get("confidenceThreshold"),
        )

    def inactive_doc(self, now_ms, layout="unknown"):
        fi = self._doc(
            now_ms, layout, False, 0.0, self.last_frame_info,
            active=False, displayable=False, reject="nav_inactive", lanes=[], roi_pct=None,
            confidence=0.0, quality=_empty_quality(), attempts=[],
            stable_frames=0, highlight_adopted=False, recommended=None, timestamp=now_ms,
            lane_held=False, reason="",
        )
        return fi

    def process(self, frame, now_ms, nav_active=True, layout="full", state_confidence=0.9,
                seam_x=None):
        now_ms = int(now_ms)
        self.last_seam_x = seam_x if isinstance(seam_x, (int, float)) and not isinstance(seam_x, bool) else None
        frame_info = self._frame_info(frame) if frame is not None else dict(self.last_frame_info)
        if frame is not None:
            self.last_frame_info = frame_info
        if not nav_active:
            self.reset_state()
            self.last_layout = layout
            return self.inactive_doc(now_ms, layout)
        if layout not in ("full", "split"):
            self.reset_state()
            self.last_layout = None
            return self._doc(
                now_ms, layout, True, 0.0, frame_info,
                active=False, displayable=False, reject="layout_unknown", lanes=[],
                roi_pct=None, confidence=0.0,
                quality=_empty_quality(), attempts=[],
                stable_frames=0, highlight_adopted=False, recommended=None,
                timestamp=now_ms, lane_held=False, reason="",
            )
        if state_confidence < STATE_CONF_MIN:
            self.reset_state()
            self.last_layout = None
            return self._doc(
                now_ms, layout, True, state_confidence, frame_info,
                active=False, displayable=False, reject="low_state_confidence", lanes=[],
                roi_pct=None, confidence=0.0,
                quality=_empty_quality(), attempts=[],
                stable_frames=0, highlight_adopted=False, recommended=None,
                timestamp=now_ms, lane_held=False, reason="",
            )

        layout_changed = self.last_layout is not None and layout != self.last_layout
        try:
            cand, reject, attempted_roi = self.try_rois(frame, layout, state_confidence,
                                                        seam_x=self.last_seam_x)
        except TypeError:
            # tests may monkeypatch try_rois with the legacy 3-arg signature
            cand, reject, attempted_roi = self.try_rois(frame, layout, state_confidence)
        attempts = list(self.last_attempts or [])
        reject_info = self.last_reject
        conf_thr = CONF_THRESHOLD
        if cand is not None:
            cand_quality0 = cand.get("quality") if isinstance(cand.get("quality"), dict) else {}
            if cand_quality0.get("weakCells"):
                conf_thr = CELL_WEAK_CONF_MIN
                cand["confidenceThreshold"] = conf_thr
        if cand is not None and cand["confidence"] < conf_thr:
            cand_quality = cand.get("quality") if isinstance(cand.get("quality"), dict) else {}
            reject_info = {
                "reject": "low_confidence", "stage": "classify",
                "detail": "confidence %.3f < %.2f%s" % (cand["confidence"], conf_thr,
                                                       " (weak cell path)" if conf_thr != CONF_THRESHOLD else ""),
                "bgClass": cand.get("bgClass", ""), "bgLuma": cand.get("bgLuma"),
                "perimeterMatch": cand.get("perimeterMatch", cand_quality.get("perimeterMatch")),
                "fgRatio": cand_quality.get("fgRatio"),
                "quality": cand_quality,
            }
            for entry in reversed(attempts):
                if entry.get("ok"):
                    entry["ok"] = False
                    entry["reject"] = "low_confidence"
                    entry["stage"] = "classify"
                    entry["detail"] = reject_info["detail"]
                    break
            cand = None
            reject = "low_confidence"
        roi_changed = cand is not None and self.last_roi_name is not None and cand["roi_name"] != self.last_roi_name
        self.last_layout = layout

        if layout_changed or roi_changed:
            # layout / ROI change clears the confirmed signature immediately
            self.confirmed_sig = None
            self.confirmed = None
            self.pending_sig = None
            self.pending_count = 0
            self.stable_frames = 0
            self.missing_count = 0
            self.lane_held = False
            self.last_layout = layout

        if cand is not None:
            sig = cand["signature"]
            if self.pending_sig == sig:
                self.pending_count += 1
            else:
                self.pending_sig = sig
                self.pending_count = 1

            if layout_changed or roi_changed:
                # first frame after a clear: record pending but output a failure
                self.last_roi_name = cand["roi_name"]
                return self._doc(
                    now_ms, layout, True, state_confidence, frame_info,
                    active=False, displayable=False,
                    reject="layout_changed" if layout_changed else "roi_changed",
                    lanes=[], roi_pct=cand["roi"], confidence=cand["confidence"],
                    quality=cand["quality"], stable_frames=1, highlight_adopted=False,
                    recommended=None, timestamp=now_ms, lane_held=False, reason="",
                    attempts=attempts,
                    bg_class=cand.get("bgClass", ""), bg_luma=cand.get("bgLuma"),
                    perimeter_match=cand.get("perimeterMatch",
                                             (cand.get("quality") or {}).get("perimeterMatch")),
                )

            if self.confirmed_sig == sig and self.confirmed is not None:
                self.last_roi_name = cand["roi_name"]
                self.last_timestamp = now_ms
                self.stable_frames = min(99, self.pending_count)
                self.missing_count = 0
                self.lane_held = False
                return self._confirmed_doc(now_ms, layout, True, state_confidence, frame_info, cand,
                                           now_ms, False, "", self.stable_frames, attempts=attempts)

            if self.pending_count >= STABLE_FRAMES:
                self.confirmed_sig = sig
                self.confirmed = cand
                self.last_roi_name = cand["roi_name"]
                self.last_timestamp = now_ms
                self.stable_frames = self.pending_count
                self.missing_count = 0
                self.lane_held = False
                return self._confirmed_doc(now_ms, layout, True, state_confidence, frame_info, cand,
                                           now_ms, False, "", self.stable_frames, attempts=attempts)

            # first frame of a new signature not yet confirmed
            if self.confirmed is not None:
                # single-frame change: hold previous confirmed signature
                self.missing_count += 1
                age = now_ms - self.last_timestamp
                if self.missing_count <= 1 and age <= HOLD_MS:
                    self.lane_held = True
                    return self._confirmed_doc(now_ms, layout, True, state_confidence, frame_info,
                                               self.confirmed, self.last_timestamp, True, "lane_held",
                                               self.stable_frames)
                self.confirmed_sig = None
                self.confirmed = None
            self.stable_frames = 1
            return self._doc(
                now_ms, layout, True, state_confidence, frame_info,
                active=False, displayable=False, reject="unstable", lanes=[],
                roi_pct=cand["roi"], confidence=cand["confidence"], quality=cand["quality"],
                stable_frames=1, highlight_adopted=False, recommended=None,
                timestamp=now_ms, lane_held=False, reason="",
                attempts=attempts,
                bg_class=cand.get("bgClass", ""), bg_luma=cand.get("bgLuma"),
                perimeter_match=cand.get("perimeterMatch", (cand.get("quality") or {}).get("perimeterMatch")),
                confidence_threshold=cand.get("confidenceThreshold"),
            )

        # no valid candidate this frame
        self.last_layout = layout
        if self.confirmed is not None:
            self.missing_count += 1
            age = now_ms - self.last_timestamp
            if self.missing_count <= 1 and age <= HOLD_MS and not layout_changed and not roi_changed:
                self.lane_held = True
                return self._confirmed_doc(now_ms, layout, True, state_confidence, frame_info,
                                           self.confirmed, self.last_timestamp, True, "lane_held",
                                           self.stable_frames)
        # hard failure: clear signature
        self.confirmed_sig = None
        self.confirmed = None
        self.pending_sig = None
        self.pending_count = 0
        self.stable_frames = 0
        self.lane_held = False
        self.last_roi_name = None
        ri = reject_info if isinstance(reject_info, dict) else {}
        quality = quality_from_reject(ri)
        roi_pct = None
        if attempted_roi is not None:
            roi_pct = {
                "name": attempted_roi["name"],
                "pct": attempted_roi["pct"],
            }
        return self._doc(
            now_ms, layout, True, state_confidence, frame_info,
            active=False, displayable=False, reject=reject or "geometry_reject", lanes=[],
            roi_pct=roi_pct, confidence=0.0, quality=quality, stable_frames=0,
            highlight_adopted=False, recommended=None, timestamp=now_ms,
            lane_held=False, reason="",
            attempts=attempts,
            reject_stage=ri.get("stage", ""),
            bg_class=ri.get("bgClass", ""),
            bg_luma=ri.get("bgLuma"),
            perimeter_match=ri.get("perimeterMatch"),
            detail=ri.get("detail", ""),
        )

    def snapshot(self):
        return {
            "profile": "nav-only",
            "rois": [r["name"] for r in self.rois],
            "configError": self.rois_data.get("configError", ""),
            "configErrors": list(self.config_errors),
            "effective": self.effective,
            "confirmed": self.confirmed_sig,
            "pending": self.pending_sig,
            "pendingCount": self.pending_count,
            "stableFrames": self.stable_frames,
            "lastLayout": self.last_layout,
            "lastRoi": self.last_roi_name,
            "lastAttempts": list(self.last_attempts or []),
            "laneHeld": self.lane_held,
        }

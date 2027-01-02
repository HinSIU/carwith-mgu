"""ETA OCR for the center-display bottom panel (Python 3.12 stdlib only).

Reads F-full (full layout, two lines) or F-split (split layout, one line in
three groups) from the shared frame, matches glyphs against the bundled
16x24 templates (zero-mean NCC with +-1 px shifts and +-8% scale), parses the
fixed whitelist formats and applies the 5 cross-checks:
present / format / range / continuity / cross (arrival clock vs remaining).
"""

from __future__ import annotations

import base64
from collections import deque
import json
import math
from pathlib import Path
import time

import vision_rois
import vision_layout

TEMPLATE_W = 16
TEMPLATE_H = 24
VERSION = 1
REQUIRED_CHARS = "0123456789.:<" + "分钟时小公里下午上到达剩余"

NCC_MIN = 0.78
NCC_MARGIN = 0.05
GAP_SPLIT_COLS = 3
ROW_LINE_GAP = 3
MIN_COMP_AREA = 4
NOISE_ROW_MIN_FRAC = 0.30
BORDER_TOUCH_PX = 2
BORDER_THIN_PX = 12
BORDER_SMALL_AREA = 64
SEGMENT_MODE_DEFAULT = "components"
CHAR_GAP_MERGE_DEFAULT = 0.0
VALLEY_RATIO_DEFAULT = 0.15
EXPECTED_CHAR_W_FACTOR = 0.75
SPLIT_MAX_WIDTH_FACTOR = 1.15
# v0.11.5 character width model (per line, from kept components)
CJK_WIDTH_FALLBACK_FACTOR = 0.9
DIGIT_WIDTH_FACTOR = 0.58
PUNCT_WIDTH_FRAC = 0.22
PUNCT_HEIGHT_FRAC = 0.6
CJK_WIDTH_MIN_FRAC = 0.85
SPLIT_CJK_TOLERANCE = 1.05
SPLIT_MIN_PIECE_FRAC = 0.35
SOFT_NCC_MIN_DEFAULT = 0.60
SOFT_MARGIN_MIN_DEFAULT = 0.015
SOFT_MAX_GLYPHS_DEFAULT = 2
SOFT_REPEAT_FRAMES_DEFAULT = 2
ROW_LINE_INK_MIN_FRAC = 0.08
SPANNING_BLANK_FRAC = 0.20
SPANNING_TALL_FACTOR = 1.25
SPANNING_MAX_DIAG = 8
MAX_GLYPH_MATCHES = 32
MAX_KEPT_COMPONENTS = 32
SUBSET_KM = "0123456789.公里到达时"
SUBSET_MIN = "0123456789<分钟到达时"
SUBSET_ARRIVE = "0123456789:上午下午到达时"
SUBSET_FULL_LINE1 = "0123456789.<分钟公里到达时"
SUBSET_FULL_LINE2 = SUBSET_ARRIVE
EARLY_EXIT_NCC = 0.93
EARLY_EXIT_MARGIN = 0.15
STALE_MS = 20000
SOFT_PENDING_MAX_MS = 30000
CONTINUITY_GAP_MS = 6000
MAX_KM_DELTA = 0.30
MAX_ARRIVAL_DELTA_S = 120
MINUTE_DOWN_MAX = 2
MINUTE_UP_MAX = 1
CROSS_TOLERANCE_MIN = 2
# Early ROI guard after _read_alpha: a real ETA card mask is ~3-4% of the ROI
# (synthetic 13分钟 8.6公里/下午1:02到达 frames: maskRatio 0.03, maxCompRatio 0.003).
# Speckle/photo content exceeds these limits -> reject as roi_not_text before
# line bands / grouping / template matching.
GUARD_MASK_RATIO_MAX = 0.25
GUARD_MAX_COMP_RATIO_MAX = 0.20

REJECT_ENUM = (
    "ocr_missing", "format", "range", "continuity", "cross",
    "templates_missing", "templates_invalid", "low_confidence",
    "nav_inactive", "disabled", "stale", "roi_not_text", "not_nav_screen",
    "soft_pending",
)


def text_guard_metrics(mask_pixels, components, area_px):
    """Cheap ROI guard metrics after _read_alpha (pure helper, unit-testable)."""
    area = max(1, int(area_px))
    max_comp = 0
    for comp in (components or []):
        if isinstance(comp, dict):
            size = int(comp.get("size", 0) or 0)
            if size > max_comp:
                max_comp = size
    mask_ratio = float(mask_pixels) / float(area)
    max_comp_ratio = float(max_comp) / float(area)
    tripped = (mask_ratio > GUARD_MASK_RATIO_MAX) or (max_comp_ratio > GUARD_MAX_COMP_RATIO_MAX)
    return {
        "maskRatio": round(mask_ratio, 4),
        "maxCompRatio": round(max_comp_ratio, 4),
        "guard": bool(tripped),
    }


def _median(values):
    if not values:
        return 0.0
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def circular_minute_diff(a, b):
    d = abs(int(a) - int(b)) % 1440
    return min(d, 1440 - d)


def otsu_threshold(hist):
    total = sum(hist)
    if total <= 0:
        return 0
    sum_all = sum(i * hist[i] for i in range(256))
    sum_b = 0.0
    w_b = 0
    best = -1.0
    best_t = 0
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        var = w_b * w_f * (m_b - m_f) ** 2
        if var > best:
            best = var
            best_t = t
    if best <= 0:
        # uniform image: threshold at the dominant value
        return max(range(256), key=lambda i: hist[i])
    return best_t


def _decode_templates(doc):
    if not isinstance(doc, dict) or doc.get("version") != VERSION:
        raise ValueError("bad templates version")
    if doc.get("width") != TEMPLATE_W or doc.get("height") != TEMPLATE_H:
        raise ValueError("bad template dimensions")
    chars = doc.get("chars")
    raw = doc.get("templates")
    if not isinstance(chars, list) or not isinstance(raw, dict):
        raise ValueError("templates map missing")
    if any(ch not in chars for ch in REQUIRED_CHARS):
        raise ValueError("missing required chars")
    out = {}
    for ch in chars:
        b64 = raw.get(ch)
        if not isinstance(b64, str):
            raise ValueError("missing template for " + ch)
        data = base64.b64decode(b64, validate=True)
        if len(data) != TEMPLATE_W * TEMPLATE_H:
            raise ValueError("bad template size for " + ch)
        if max(data) == 0:
            raise ValueError("empty template for " + ch)
        out[ch] = [v / 255.0 for v in data]
    return out


def load_templates(path):
    """Returns (templates, char_order, error_code, detail)."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None, "templates_missing", "templates file not found"
    except (OSError, ValueError) as exc:
        return None, None, "templates_invalid", str(exc)
    try:
        templates = _decode_templates(doc)
    except Exception as exc:
        return None, None, "templates_invalid", str(exc)
    return templates, list(doc["chars"]), "", ""


def _norm_vec(vec):
    n = len(vec)
    mean = sum(vec) / n
    out = [v - mean for v in vec]
    norm = math.sqrt(sum(v * v for v in out))
    if norm <= 1e-9:
        return None
    return [v / norm for v in out]


def _sample_glyph(alpha, w, h, x0, x1, y0, y1):
    """Resample the ink bounding box [x0..x1] x [y0..y1] to 16x24 (3x3 subsamples)."""
    sw = max(1, x1 - x0 + 1)
    sh = max(1, y1 - y0 + 1)
    out = [0.0] * (TEMPLATE_W * TEMPLATE_H)
    ys = []
    for oy in range(TEMPLATE_H):
        base = y0 + (oy + 0.5) * sh / TEMPLATE_H
        row = []
        for j in (-0.33, 0.0, 0.33):
            iy = int(base + j * sh / TEMPLATE_H)
            if iy < y0:
                iy = y0
            elif iy > y1:
                iy = y1
            row.append(iy * w)
        ys.append(row)
    xs = []
    for ox in range(TEMPLATE_W):
        base = x0 + (ox + 0.5) * sw / TEMPLATE_W
        col = []
        for i in (-0.33, 0.0, 0.33):
            ix = int(base + i * sw / TEMPLATE_W)
            if ix < x0:
                ix = x0
            elif ix > x1:
                ix = x1
            col.append(ix)
        xs.append(col)
    a = alpha
    for oy in range(TEMPLATE_H):
        r0, r1, r2 = ys[oy]
        for ox in range(TEMPLATE_W):
            c0, c1, c2 = xs[ox]
            out[oy * TEMPLATE_W + ox] = (
                a[r0 + c0] + a[r0 + c1] + a[r0 + c2] +
                a[r1 + c0] + a[r1 + c1] + a[r1 + c2] +
                a[r2 + c0] + a[r2 + c1] + a[r2 + c2]) / 9.0
    return out


def _transform_glyph(glyph, dx, dy, scale):
    """Shift (dx,dy px) and scale around the template centre."""
    out = [0.0] * (TEMPLATE_W * TEMPLATE_H)
    cx = TEMPLATE_W / 2.0
    cy = TEMPLATE_H / 2.0
    for oy in range(TEMPLATE_H):
        py = cy + (oy + 0.5 - dy - cy) / scale - 0.5
        iy0 = int(math.floor(py))
        fy = py - iy0
        if iy0 < -1 or iy0 >= TEMPLATE_H:
            continue
        for ox in range(TEMPLATE_W):
            px = cx + (ox + 0.5 - dx - cx) / scale - 0.5
            ix0 = int(math.floor(px))
            fx = px - ix0
            if ix0 < -1 or ix0 >= TEMPLATE_W:
                continue
            v00 = glyph[iy0 * TEMPLATE_W + ix0] if 0 <= iy0 < TEMPLATE_H and 0 <= ix0 < TEMPLATE_W else 0.0
            v10 = glyph[iy0 * TEMPLATE_W + ix0 + 1] if 0 <= iy0 < TEMPLATE_H and 0 <= ix0 + 1 < TEMPLATE_W else 0.0
            v01 = glyph[(iy0 + 1) * TEMPLATE_W + ix0] if 0 <= iy0 + 1 < TEMPLATE_H and 0 <= ix0 < TEMPLATE_W else 0.0
            v11 = glyph[(iy0 + 1) * TEMPLATE_W + ix0 + 1] if 0 <= iy0 + 1 < TEMPLATE_H and 0 <= ix0 + 1 < TEMPLATE_W else 0.0
            out[oy * TEMPLATE_W + ox] = (v00 * (1 - fx) + v10 * fx) * (1 - fy) + (v01 * (1 - fx) + v11 * fx) * fy
    return out


class TemplateMatcher:
    def __init__(self, templates, chars):
        self.chars = list(chars)
        self.templates = templates
        self.normed = {}
        self.vecs = {}
        self.candidates = None  # optional subset for group-restricted matching
        self._variant_maps = {}
        for ch in self.chars:
            vec = templates[ch]
            nv = _norm_vec(vec)
            if nv is None:
                continue
            self.normed[ch] = nv
            self.vecs[ch] = vec

    def set_candidates(self, chars):
        if chars is None:
            self.candidates = None
        else:
            self.candidates = [ch for ch in chars if ch in self.normed]
        return self

    def _active_chars(self):
        if self.candidates:
            return self.candidates
        return [ch for ch in self.chars if ch in self.normed]

    def _get_variant_map(self, scale, dx, dy):
        key = (scale, dx, dy)
        cached = self._variant_maps.get(key)
        if cached is not None:
            return cached
        entries = []
        cx = TEMPLATE_W / 2.0
        cy = TEMPLATE_H / 2.0
        for oy in range(TEMPLATE_H):
            py = cy + (oy + 0.5 - dy - cy) / scale - 0.5
            iy0 = int(math.floor(py))
            fy = py - iy0
            for ox in range(TEMPLATE_W):
                px = cx + (ox + 0.5 - dx - cx) / scale - 0.5
                ix0 = int(math.floor(px))
                fx = px - ix0
                i00 = iy0 * TEMPLATE_W + ix0
                i10 = iy0 * TEMPLATE_W + ix0 + 1
                i01 = (iy0 + 1) * TEMPLATE_W + ix0
                i11 = (iy0 + 1) * TEMPLATE_W + ix0 + 1
                ok00 = 0 <= iy0 < TEMPLATE_H and 0 <= ix0 < TEMPLATE_W
                ok10 = 0 <= iy0 < TEMPLATE_H and 0 <= ix0 + 1 < TEMPLATE_W
                ok01 = 0 <= iy0 + 1 < TEMPLATE_H and 0 <= ix0 < TEMPLATE_W
                ok11 = 0 <= iy0 + 1 < TEMPLATE_H and 0 <= ix0 + 1 < TEMPLATE_W
                entries.append((oy * TEMPLATE_W + ox,
                                i00 if ok00 else -1, i10 if ok10 else -1,
                                i01 if ok01 else -1, i11 if ok11 else -1,
                                (1 - fx) * (1 - fy), fx * (1 - fy),
                                (1 - fx) * fy, fx * fy))
        self._variant_maps[key] = entries
        return entries

    def _transform_cached(self, glyph, scale, dx, dy):
        out = [0.0] * (TEMPLATE_W * TEMPLATE_H)
        for (oi, i00, i10, i01, i11, w00, w10, w01, w11) in self._get_variant_map(scale, dx, dy):
            v = 0.0
            if i00 >= 0:
                v += glyph[i00] * w00
            if i10 >= 0:
                v += glyph[i10] * w10
            if i01 >= 0:
                v += glyph[i01] * w01
            if i11 >= 0:
                v += glyph[i11] * w11
            out[oi] = v
        return out

    def _score_variant(self, nv, per_char, active, normed):
        dim = TEMPLATE_W * TEMPLATE_H
        for ch in active:
            tv = normed[ch]
            score = 0.0
            for i in range(dim):
                score += nv[i] * tv[i]
            if score > per_char.get(ch, -2.0):
                per_char[ch] = score

    def match(self, glyph):
        # Stage 1: 1:1 centred comparison against all active candidates.
        # Stage 2: only when the centre match is not decisive, scan the
        # +-1 px shift / +-8% scale variants (cached coordinate maps).
        active = self._active_chars()
        normed = self.normed
        per_char = {}
        if not active:
            return "", -1.0, -1.0
        nv = _norm_vec(glyph)
        if nv is not None:
            self._score_variant(nv, per_char, active, normed)
            ranked = sorted(per_char.items(), key=lambda kv: -kv[1])
            best = ranked[0]
            second = ranked[1] if len(ranked) > 1 else ("", -2.0)
            if best[1] >= EARLY_EXIT_NCC and (best[1] - second[1]) >= EARLY_EXIT_MARGIN:
                return best[0], best[1], second[1]
        for scale in (0.92, 1.0, 1.08):
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if scale == 1.0 and dx == 0 and dy == 0:
                        continue
                    variant = self._transform_cached(glyph, scale, dx, dy)
                    nv = _norm_vec(variant)
                    if nv is None:
                        continue
                    self._score_variant(nv, per_char, active, normed)
        ranked = sorted(per_char.items(), key=lambda kv: -kv[1])
        if not ranked:
            return "", -1.0, -1.0
        best = ranked[0]
        second = ranked[1] if len(ranked) > 1 else ("", -1.0)
        return best[0], best[1], second[1]


class EtaProcessor:
    def __init__(self, eta_rois_path, templates_path, templates_override=None, config_path=None):
        self.rois_data = vision_rois.load_rois(eta_rois_path, config_path)
        self.rois = self.rois_data["rois"]
        self.config_errors = list(self.rois_data.get("configErrors") or [])
        effective = self.rois_data.get("effective") or {}
        eta_cfg = effective.get("eta") or {}
        self.exclude_pct = list(eta_cfg.get("exclude") or [])
        self.text_area_pct = list(eta_cfg.get("textAreas") or [])
        self.filter_noise = eta_cfg.get("filterNoise", True) is not False
        ncc_min = eta_cfg.get("nccMin")
        self.ncc_min = float(ncc_min) if isinstance(ncc_min, (int, float)) and not isinstance(ncc_min, bool) else NCC_MIN
        mode = eta_cfg.get("segmentMode", SEGMENT_MODE_DEFAULT)
        self.segment_mode = mode if mode in ("components", "projection") else SEGMENT_MODE_DEFAULT
        gap = eta_cfg.get("charGapMergePx", CHAR_GAP_MERGE_DEFAULT)
        self.char_gap_merge_px = max(0.0, min(2.0, float(gap))) if isinstance(gap, (int, float)) and not isinstance(gap, bool) else CHAR_GAP_MERGE_DEFAULT
        vr = eta_cfg.get("valleyRatio", VALLEY_RATIO_DEFAULT)
        self.valley_ratio = max(0.01, min(0.5, float(vr))) if isinstance(vr, (int, float)) and not isinstance(vr, bool) else VALLEY_RATIO_DEFAULT
        self.multi_threshold = eta_cfg.get("multiThreshold", False) is True
        self.soft_glyph = eta_cfg.get("softGlyph", True) is not False
        sn = eta_cfg.get("softNccMin", SOFT_NCC_MIN_DEFAULT)
        self.soft_ncc_min = max(0.4, min(0.78, float(sn))) if isinstance(sn, (int, float)) and not isinstance(sn, bool) else SOFT_NCC_MIN_DEFAULT
        sm = eta_cfg.get("softMarginMin", SOFT_MARGIN_MIN_DEFAULT)
        self.soft_margin_min = max(0.0, min(0.1, float(sm))) if isinstance(sm, (int, float)) and not isinstance(sm, bool) else SOFT_MARGIN_MIN_DEFAULT
        sg = eta_cfg.get("softMaxGlyphs", SOFT_MAX_GLYPHS_DEFAULT)
        self.soft_max_glyphs = max(0, min(4, int(sg))) if isinstance(sg, (int, float)) and not isinstance(sg, bool) else SOFT_MAX_GLYPHS_DEFAULT
        sr = eta_cfg.get("softRepeatFrames", SOFT_REPEAT_FRAMES_DEFAULT)
        self.soft_repeat_frames = max(1, min(4, int(sr))) if isinstance(sr, (int, float)) and not isinstance(sr, bool) else SOFT_REPEAT_FRAMES_DEFAULT
        self.soft_pending = None
        self._seam_x = None
        self._last_components = []
        self._last_group_meta = {}
        self._last_spanning = []
        self._last_char_model = {}
        self.templates = None
        self.template_chars = None
        self.templates_error = ""
        self.templates_detail = ""
        self.templates_loaded = False
        self.templates_source = ""
        chosen = templates_path
        try:
            import os
            if templates_override and os.path.isfile(templates_override):
                chosen = templates_override
        except Exception:
            chosen = templates_path
        if chosen:
            self.templates_source = str(chosen)
            self.templates, self.template_chars, self.templates_error, self.templates_detail = load_templates(chosen)
            self.templates_loaded = self.templates is not None
            if self.templates is not None:
                self.matcher = TemplateMatcher(self.templates, self.template_chars)
            else:
                self.matcher = None
        else:
            self.templates_error = "templates_missing"
            self.templates_detail = "no templates path"
            self.matcher = None
        self.last_valid = None
        self.last_success_ts = None
        self.last_frame_info = {"w": 0, "h": 0, "seq": 0, "captureMs": 0}
        self.last_detail = ""
        self._last_read_meta = {}
        self._last_band_meta = {}
        self._diag = self._empty_diag()

    # ---------- config hot reload ----------
    def apply_config(self, eta_cfg):
        """Apply validated eta overrides from vision-config.json (hot reload)."""
        if not isinstance(eta_cfg, dict):
            return
        if "exclude" in eta_cfg and isinstance(eta_cfg.get("exclude"), list):
            self.exclude_pct = list(eta_cfg["exclude"])
        if "textAreas" in eta_cfg and isinstance(eta_cfg.get("textAreas"), list):
            self.text_area_pct = list(eta_cfg["textAreas"])
        if "filterNoise" in eta_cfg and isinstance(eta_cfg.get("filterNoise"), bool):
            self.filter_noise = eta_cfg["filterNoise"]
        if "nccMin" in eta_cfg and isinstance(eta_cfg.get("nccMin"), (int, float)) and not isinstance(eta_cfg.get("nccMin"), bool):
            self.ncc_min = float(eta_cfg["nccMin"])
        if eta_cfg.get("segmentMode") in ("components", "projection"):
            self.segment_mode = eta_cfg["segmentMode"]
        if "charGapMergePx" in eta_cfg and isinstance(eta_cfg.get("charGapMergePx"), (int, float)) and not isinstance(eta_cfg.get("charGapMergePx"), bool):
            self.char_gap_merge_px = max(0.0, min(2.0, float(eta_cfg["charGapMergePx"])))
        if "valleyRatio" in eta_cfg and isinstance(eta_cfg.get("valleyRatio"), (int, float)) and not isinstance(eta_cfg.get("valleyRatio"), bool):
            self.valley_ratio = max(0.01, min(0.5, float(eta_cfg["valleyRatio"])))
        if "multiThreshold" in eta_cfg and isinstance(eta_cfg.get("multiThreshold"), bool):
            self.multi_threshold = eta_cfg["multiThreshold"]
        if "softGlyph" in eta_cfg and isinstance(eta_cfg.get("softGlyph"), bool):
            self.soft_glyph = eta_cfg["softGlyph"]
        if "softNccMin" in eta_cfg and isinstance(eta_cfg.get("softNccMin"), (int, float)) and not isinstance(eta_cfg.get("softNccMin"), bool):
            self.soft_ncc_min = max(0.4, min(0.78, float(eta_cfg["softNccMin"])))
        if "softMarginMin" in eta_cfg and isinstance(eta_cfg.get("softMarginMin"), (int, float)) and not isinstance(eta_cfg.get("softMarginMin"), bool):
            self.soft_margin_min = max(0.0, min(0.1, float(eta_cfg["softMarginMin"])))
        if "softMaxGlyphs" in eta_cfg and isinstance(eta_cfg.get("softMaxGlyphs"), (int, float)) and not isinstance(eta_cfg.get("softMaxGlyphs"), bool):
            self.soft_max_glyphs = max(0, min(4, int(eta_cfg["softMaxGlyphs"])))
        if "softRepeatFrames" in eta_cfg and isinstance(eta_cfg.get("softRepeatFrames"), (int, float)) and not isinstance(eta_cfg.get("softRepeatFrames"), bool):
            self.soft_repeat_frames = max(1, min(4, int(eta_cfg["softRepeatFrames"])))

    # ---------- diagnostics ----------

    def _empty_diag(self):
        return {
            "stage": "",
            "detail": "",
            "lineCount": 0,
            "lines": [],
            "roiPx": None,
            "bg": None,
            "thr": None,
            "bright": None,
            "maskPixels": 0,
            "maskRatio": 0.0,
            "maxCompRatio": 0.0,
            "guard": False,
            "componentsKept": 0,
            "glyphMatches": [],
            "templatesLoaded": bool(getattr(self, "templates_loaded", False)),
            "templatesSource": getattr(self, "templates_source", ""),
            "nccMin": getattr(self, "ncc_min", NCC_MIN),
            "filterNoise": bool(getattr(self, "filter_noise", True)),
            "excludedPx": 0,
            "droppedComponents": 0,
            "droppedBands": 0,
            "keptComponents": [],
            "groups": [],
            "gaps": [],
            "procMs": 0,
            "segmentMode": getattr(self, "segment_mode", SEGMENT_MODE_DEFAULT),
            "charGapMergePx": getattr(self, "char_gap_merge_px", CHAR_GAP_MERGE_DEFAULT),
            "valleyRatio": getattr(self, "valley_ratio", VALLEY_RATIO_DEFAULT),
            "multiThreshold": bool(getattr(self, "multi_threshold", False)),
            "altThreshold": None,
            "softGlyph": bool(getattr(self, "soft_glyph", True)),
            "softNccMin": getattr(self, "soft_ncc_min", SOFT_NCC_MIN_DEFAULT),
            "softMarginMin": getattr(self, "soft_margin_min", SOFT_MARGIN_MIN_DEFAULT),
            "softMaxGlyphs": getattr(self, "soft_max_glyphs", SOFT_MAX_GLYPHS_DEFAULT),
            "softRepeatFrames": getattr(self, "soft_repeat_frames", SOFT_REPEAT_FRAMES_DEFAULT),
            "softGlyphs": [],
            "bandMeta": {},
            "spanningComponents": [],
            "charModel": dict(getattr(self, "_last_char_model", {}) or {}),
            "charModels": [],
            "mergedComponents": 0,
            "splitComponents": 0,
            "lastSuccessAt": getattr(self, "last_success_ts", None),
        }

    def _diag_snapshot(self, stage, detail="", extra=None):
        d = dict(self._diag)
        d["stage"] = stage or ""
        d["detail"] = detail or ""
        d["lineCount"] = len(d.get("lines") or [])
        d["templatesLoaded"] = self.templates is not None
        d["templatesSource"] = self.templates_source
        d["nccMin"] = self.ncc_min
        d["filterNoise"] = bool(self.filter_noise)
        d["segmentMode"] = self.segment_mode
        d["charGapMergePx"] = self.char_gap_merge_px
        d["valleyRatio"] = self.valley_ratio
        d["multiThreshold"] = bool(self.multi_threshold)
        d["softGlyph"] = bool(self.soft_glyph)
        d["softNccMin"] = self.soft_ncc_min
        d["softMarginMin"] = self.soft_margin_min
        d["softMaxGlyphs"] = self.soft_max_glyphs
        d["softRepeatFrames"] = self.soft_repeat_frames
        d["charModel"] = dict(getattr(self, "_last_char_model", {}) or {})
        d["lastSuccessAt"] = self.last_success_ts
        if extra:
            d.update(extra)
        return d

    # ---------- docs ----------

    def _checks_false(self):
        return {"present": False, "format": False, "range": False, "continuity": False, "cross": False}

    def _base_doc(self, now_ms, layout, state, timestamp=None):
        ts = int(now_ms if timestamp is None else timestamp)
        age = max(0, int(now_ms) - ts)
        return {
            "version": 1,
            "source": "vision-ocr",
            "timestamp": ts,
            "updatedAt": int(now_ms),
            "active": False,
            "stale": bool(age > STALE_MS),
            "ageMs": age,
            "layout": layout,
            "state": state,
            "roi": None,
            "remainingMinutes": None,
            "remainingKm": None,
            "etaEpochSecond": None,
            "etaText": None,
            "estimate": False,
            "confidence": 0.0,
            "checks": self._checks_false(),
            "rejectReason": "",
            "frame": dict(self.last_frame_info),
            "detail": "",
            "diagnostics": self._empty_diag(),
        }

    def inactive_doc(self, now_ms, layout="unknown"):
        doc = self._base_doc(now_ms, layout, None, timestamp=now_ms)
        doc["rejectReason"] = "nav_inactive"
        doc["layout"] = layout if layout in ("full", "split") else "unknown"
        doc["detail"] = "nav_inactive"
        doc["diagnostics"] = self._empty_diag()
        return doc

    def disabled_doc(self, now_ms, layout="unknown"):
        doc = self._base_doc(now_ms, layout, vision_layout.state_for(layout, True), timestamp=now_ms)
        doc["rejectReason"] = "disabled"
        doc["detail"] = "disabled"
        doc["diagnostics"] = self._empty_diag()
        return doc

    def failure_doc(self, now_ms, code, layout="unknown", frame_info=None):
        if frame_info:
            self.last_frame_info = dict(frame_info)
        reason = code if code in REJECT_ENUM else "stale"
        ts = self.last_success_ts if self.last_success_ts else now_ms
        doc = self._base_doc(now_ms, layout, vision_layout.state_for(layout, True), timestamp=ts)
        if doc["stale"]:
            reason = "stale"
        doc["rejectReason"] = reason
        doc["detail"] = "capture failure: " + str(code)
        diag = self._empty_diag()
        diag["stage"] = "capture"
        diag["detail"] = doc["detail"]
        diag["lastSuccessAt"] = self.last_success_ts
        doc["diagnostics"] = diag
        return doc

    def _fail_doc(self, now_ms, layout, reason, checks, roi_pct=None, detail="", stage="",
                  diagnostics=None):
        self.last_detail = detail
        state = vision_layout.state_for(layout, True)
        diag = diagnostics if isinstance(diagnostics, dict) else self._diag_snapshot(stage or reason, detail)
        diag = dict(diag) if isinstance(diag, dict) else self._diag_snapshot(stage or reason, detail)
        diag["lastSuccessAt"] = self.last_success_ts
        if reason == "templates_missing" or reason == "templates_invalid":
            doc = self._base_doc(now_ms, layout, state, timestamp=now_ms)
            doc["rejectReason"] = reason
            doc["detail"] = detail
            doc["diagnostics"] = diag
            return doc
        if reason == "soft_pending":
            doc = self._base_doc(now_ms, layout, state, timestamp=now_ms)
            doc["checks"] = dict(checks)
            doc["rejectReason"] = reason
            doc["detail"] = detail or ""
            doc["diagnostics"] = diag
            if roi_pct is not None:
                doc["roi"] = self._roi_json(roi_pct)
            return doc
        ts = self.last_success_ts if self.last_success_ts else now_ms
        doc = self._base_doc(now_ms, layout, state, timestamp=ts)
        if doc["stale"]:
            reason = "stale"
        doc["checks"] = dict(checks)
        doc["rejectReason"] = reason
        doc["detail"] = detail or ""
        doc["diagnostics"] = diag
        if roi_pct is not None:
            doc["roi"] = self._roi_json(roi_pct)
        return doc

    def _roi_json(self, roi_px):
        if roi_px is None:
            return None
        if "pct" not in roi_px:
            return roi_px
        return {
            "name": roi_px["name"],
            "x": roi_px["pct"]["x"], "y": roi_px["pct"]["y"],
            "w": roi_px["pct"]["w"], "h": roi_px["pct"]["h"],
        }

    # ---------- OCR ----------

    def _select_roi(self, layout):
        state = "S1" if layout == "full" else ("S3" if layout == "split" else None)
        if state is None:
            return None
        candidates = vision_rois.rois_for_state(self.rois, state)
        if not candidates:
            return None
        return candidates[0]

    def _exclude_boxes(self, frame, roi_px, seam_x=None):
        """Config exclude percent rects converted to pixel boxes (pane-aware)."""
        if not self.exclude_pct:
            return []
        out = []
        seam = seam_x if seam_x is not None else self._seam_x
        for idx, rect in enumerate(self.exclude_pct):
            roi = {"name": "exclude%d" % idx, "x": rect["x"], "y": rect["y"],
                   "w": rect["w"], "h": rect["h"]}
            if isinstance(rect.get("pane"), str):
                roi["pane"] = rect["pane"]
            px = vision_rois.pct_rect_to_px(roi, frame.w, frame.h, seam_x=seam)
            out.append(px)
        return out

    def _read_alpha(self, frame, roi_px, exclude_px=None, filter_noise=None,
                    threshold_override=None):
        if exclude_px is None:
            exclude_px = self._exclude_boxes(frame, roi_px)
        filter_noise = self.filter_noise if filter_noise is None else filter_noise
        w, h = roi_px["w"], roi_px["h"]
        rx, ry = roi_px["x"], roi_px["y"]
        n = w * h
        lums = [0.0] * n
        data = frame.data
        chn = frame.channels
        fw = frame.w
        bgra = frame.bgra
        for yy in range(h):
            base = ((ry + yy) * fw + rx) * chn
            out_base = yy * w
            if bgra:
                for xx in range(w):
                    i = base + xx * chn
                    lums[out_base + xx] = 0.299 * data[i + 2] + 0.587 * data[i + 1] + 0.114 * data[i]
            else:
                for xx in range(w):
                    i = base + xx * chn
                    lums[out_base + xx] = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]
        # config exclude regions: cleared before binarisation (mask exclusion)
        excluded = bytearray(n)
        excluded_count = 0
        for ex in exclude_px or []:
            x0 = max(0, ex["x"] - rx)
            y0 = max(0, ex["y"] - ry)
            x1 = min(w, ex["x"] + ex["w"] - rx)
            y1 = min(h, ex["y"] + ex["h"] - ry)
            if x1 <= x0 or y1 <= y0:
                continue
            for yy in range(y0, y1):
                base = yy * w
                for xx in range(x0, x1):
                    excluded[base + xx] = 1
        if any(excluded):
            excluded_count = sum(excluded)
        hist = [0] * 256
        for i in range(n):
            if excluded[i]:
                continue
            v = int(lums[i])
            if v < 0:
                v = 0
            elif v > 255:
                v = 255
            hist[v] += 1
        border = []
        for y in range(h):
            rows = (y, y * w)
            if y < 2 or y >= h - 2:
                xs = range(w)
            else:
                xs = list(range(min(2, w))) + list(range(max(0, w - 2), w))
            for x in xs:
                i = y * w + x
                if not excluded[i]:
                    border.append(lums[i])
        bg = sorted(border)[len(border) // 2] if border else 0.0
        thr = otsu_threshold(hist) if threshold_override is None else float(threshold_override)
        bright = bg <= (thr if threshold_override is None else otsu_threshold(hist))
        active_lums = [lums[i] for i in range(n) if not excluded[i]]
        if bright:
            side = sorted(v for v in active_lums if v > thr)
            fg_ref = side[int(len(side) * 0.99)] if side else 255.0
            denom = max(1.0, fg_ref - bg)
            alpha = [max(0.0, min(1.0, (v - bg) / denom)) for v in lums]
            if threshold_override is None:
                mask = [1 if v > thr else 0 for v in lums]
            else:
                mask = [1 if v > thr else 0 for v in lums]
        else:
            side = sorted(v for v in active_lums if v < thr)
            fg_ref = side[int(len(side) * 0.01)] if side else 0.0
            denom = max(1.0, bg - fg_ref)
            alpha = [max(0.0, min(1.0, (bg - v) / denom)) for v in lums]
            mask = [1 if v < thr else 0 for v in lums]
        for i in range(n):
            if excluded[i]:
                mask[i] = 0
                alpha[i] = 0.0
        alt_thr = None
        if threshold_override is None:
            alt_thr = bg + 0.5 * (fg_ref - bg) if bright else bg - 0.5 * (bg - fg_ref)
        # remove small connected components (noise) and, when enabled, thin /
        # small components touching the ROI border (drag bars, corner icons).
        seen = bytearray(n)
        kept = 0
        dropped = 0
        kept_comps = []
        wm1 = w - 1
        hm1 = h - 1
        for i in range(n):
            if not mask[i] or seen[i]:
                continue
            dq = deque([i])
            seen[i] = 1
            comp = []
            minx = maxx = i % w
            miny = maxy = i // w
            while dq:
                j = dq.popleft()
                comp.append(j)
                yy, xx = divmod(j, w)
                if xx < minx: minx = xx
                if xx > maxx: maxx = xx
                if yy < miny: miny = yy
                if yy > maxy: maxy = yy
                for dy in (-1, 0, 1):
                    ny = yy + dy
                    if ny < 0 or ny > hm1:
                        continue
                    row = ny * w
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx = xx + dx
                        if nx < 0 or nx > wm1:
                            continue
                        k = row + nx
                        if mask[k] and not seen[k]:
                            seen[k] = 1
                            dq.append(k)
            size = len(comp)
            drop = size < MIN_COMP_AREA
            if not drop and filter_noise:
                cw = maxx - minx + 1
                ch = maxy - miny + 1
                touches = (minx <= BORDER_TOUCH_PX or miny <= BORDER_TOUCH_PX or
                           maxx >= w - 1 - BORDER_TOUCH_PX or maxy >= h - 1 - BORDER_TOUCH_PX)
                thin = cw <= BORDER_THIN_PX or ch <= BORDER_THIN_PX
                small = size <= BORDER_SMALL_AREA
                if touches and (thin or small):
                    drop = True
            if drop:
                dropped += 1
                for j in comp:
                    mask[j] = 0
                    alpha[j] = 0.0
            else:
                kept += 1
                kept_comps.append({"x0": minx, "x1": maxx, "y0": miny, "y1": maxy, "size": size})
        self._last_components = kept_comps
        self._last_read_meta = {
            "bg": round(bg, 2),
            "thr": int(thr),
            "bright": bool(bright),
            "maskPixels": int(sum(mask)),
            "componentsKept": kept,
            "droppedComponents": dropped,
            "excludedPx": excluded_count,
            "w": w,
            "h": h,
            "fgRef": float(fg_ref),
            "altThr": None if alt_thr is None else int(round(alt_thr)),
        }
        return alpha, mask, w, h, bg, thr

    def _ink_extent(self, mask, w, x0, x1, y0, y1):
        r0, r1 = None, None
        c0, c1 = None, None
        for yy in range(y0, y1 + 1):
            base = yy * w
            has = False
            for x in range(x0, x1 + 1):
                if mask[base + x]:
                    has = True
                    if c0 is None or x < c0:
                        c0 = x
                    if c1 is None or x > c1:
                        c1 = x
            if has:
                if r0 is None:
                    r0 = yy
                r1 = yy
        return c0, c1, r0, r1

    @staticmethod
    def _char_width_model(comps, band_h):
        """v0.11.5 per-line character width model from kept components."""
        digit_w = max(4.0, float(band_h) * DIGIT_WIDTH_FACTOR)
        full_h = [c for c in (comps or []) if (c["y1"] - c["y0"] + 1) >= 0.8 * band_h]
        wide = sorted(float(c["x1"] - c["x0"] + 1) for c in full_h
                      if (c["x1"] - c["x0"] + 1) >= CJK_WIDTH_MIN_FRAC * band_h)
        if wide:
            cjk_w = _median(wide)
        else:
            cjk_w = max(digit_w, float(band_h) * CJK_WIDTH_FALLBACK_FACTOR)
        return {"cjkW": round(cjk_w, 2), "digitW": round(digit_w, 2)}

    @staticmethod
    def _pick_split_class(cw, cjk_w, digit_w):
        """Choose the model width that best explains a too-wide candidate."""
        k_d = max(2, int(round(cw / digit_w)))
        k_c = max(2, int(round(cw / cjk_w)))
        err_d = abs(cw - k_d * digit_w) / digit_w
        err_c = abs(cw - k_c * cjk_w) / cjk_w
        if err_d <= err_c:
            return digit_w, k_d
        return cjk_w, k_c

    def _split_wide_candidate(self, mask, w, cand, band_h, cjk_w=None, digit_w=None):
        """Split a too-wide component aggregate at vertical-projection valleys.

        v0.11.5 width model: only split when the candidate is wider than
        1.05 * the class width (so a real 30 px CJK glyph like 午 is never cut)
        and keep pieces >= 0.35 * class width.
        """
        digit_w = float(digit_w) if digit_w else max(4.0, float(band_h) * DIGIT_WIDTH_FACTOR)
        cjk_w = float(cjk_w) if cjk_w else max(digit_w, float(band_h) * CJK_WIDTH_FALLBACK_FACTOR)
        out = []
        queue = [dict(cand)]
        splits = 0
        guard = 0
        while queue and guard < 32:
            guard += 1
            c = queue.pop(0)
            cw = c["x1"] - c["x0"] + 1
            if cw <= SPLIT_CJK_TOLERANCE * cjk_w:
                out.append(c)
                continue
            class_w, _k = self._pick_split_class(float(cw), cjk_w, digit_w)
            if cw <= SPLIT_CJK_TOLERANCE * class_w:
                out.append(c)
                continue
            min_piece = max(2, int(math.floor(class_w * SPLIT_MIN_PIECE_FRAC)))
            cols = [0] * cw
            for yy in range(c["y0"], c["y1"] + 1):
                base = yy * w
                for xx in range(c["x0"], c["x1"] + 1):
                    if mask[base + xx]:
                        cols[xx - c["x0"]] += 1
            peak = max(cols) if cols else 0
            thr = self.valley_ratio * peak
            # valley columns (allow 1-column valleys: count <= valleyRatio*peak)
            best = None
            for i in range(min_piece, cw - min_piece + 1):
                if cols[i] <= thr:
                    # prefer the deepest valley; tie-break nearest expected width
                    cand_key = (cols[i], abs(i - class_w))
                    if best is None or cand_key < best[0]:
                        best = (cand_key, i)
            if best is None:
                out.append(c)
                continue
            split_i = c["x0"] + best[1]
            left_x0, left_x1 = c["x0"], split_i
            right_x0, right_x1 = split_i + 1, c["x1"]
            if right_x0 > right_x1:
                out.append(c)
                continue
            splits += 1
            for (px0, px1) in ((left_x0, left_x1), (right_x0, right_x1)):
                c0, c1, r0, r1 = self._ink_extent(mask, w, px0, px1, c["y0"], c["y1"])
                if c0 is None:
                    continue
                queue.append({"x0": c0, "x1": c1, "y0": r0, "y1": r1, "size": 0})
        out.extend(queue)
        out.sort(key=lambda q: q["x0"])
        self._last_split_count = int(getattr(self, "_last_split_count", 0)) + splits
        return out

    def _components_glyphs(self, mask, alpha, w, h, band):
        ly0, ly1 = band
        bh = ly1 - ly0 + 1
        min_h = max(2.0, 0.25 * bh)
        spanning = set()
        for sc in self._last_spanning or []:
            spanning.add((int(sc["x0"]), int(sc["x1"]), int(sc["y0"]), int(sc["y1"]), int(sc.get("size", 0))))
        comps = []
        for c in self._last_components or []:
            ov = min(c["y1"], ly1) - max(c["y0"], ly0) + 1
            if ov <= 0:
                continue
            key = (int(c["x0"]), int(c["x1"]), int(c["y0"]), int(c["y1"]), int(c.get("size", 0)))
            if key in spanning:
                continue
            hh = c["y1"] - c["y0"] + 1
            # keep small punctuation (e.g. '.'/'<') near the baseline; only
            # drop low-height noise components
            if (hh < min_h and c["size"] < 12) or ov < 0.5 * hh:
                continue
            if c["x1"] < 0 or c["x0"] >= w:
                continue
            comps.append(c)
        comps.sort(key=lambda c: (c["x0"], c["y0"]))
        if comps:
            # effective text-line height from the non-spanning glyph components
            # (a spanning block must not inflate bh / the width model)
            ey0 = min(c["y0"] for c in comps)
            ey1 = max(c["y1"] for c in comps)
            bh = max(1, int(ey1 - ey0 + 1))
        model = self._char_width_model(comps, bh)
        cjk_w = model["cjkW"]
        digit_w = model["digitW"]
        merged = []
        merge_px = self.char_gap_merge_px
        merged_count = 0
        for c in comps:
            do_merge = False
            if merged:
                cur = merged[-1]
                gap_px = c["x0"] - cur["x1"] - 1
                cw = c["x1"] - c["x0"] + 1
                ch = c["y1"] - c["y0"] + 1
                combined_w = max(cur["x1"], c["x1"]) - min(cur["x0"], c["x0"]) + 1
                if gap_px < 0:
                    # horizontally overlapping pieces are vertically stacked
                    # strokes of the same character (e.g. 到/达/colon dots)
                    punct = False
                else:
                    # punctuation (: .) to the right is never merged into the
                    # preceding character
                    punct = (cw <= PUNCT_WIDTH_FRAC * bh) and (ch < PUNCT_HEIGHT_FRAC * bh)
                if not punct and gap_px <= merge_px and combined_w <= cjk_w:
                    do_merge = True
                elif not punct and gap_px <= 2 and combined_w <= cjk_w:
                    # intra-character strokes (e.g. 到/达) may leave a 1-2 px
                    # gap; merge only when the union still fits one character.
                    do_merge = True
            if do_merge:
                cur = merged[-1]
                cur["x1"] = max(cur["x1"], c["x1"])
                cur["x0"] = min(cur["x0"], c["x0"])
                cur["y0"] = min(cur["y0"], c["y0"])
                cur["y1"] = max(cur["y1"], c["y1"])
                cur["size"] += c["size"]
                merged_count += 1
            else:
                merged.append({"x0": c["x0"], "x1": c["x1"], "y0": c["y0"], "y1": c["y1"],
                               "size": c["size"]})
        prev_split = int(getattr(self, "_last_split_count", 0))
        self._last_split_count = 0
        candidates = []
        for m in merged:
            candidates.extend(self._split_wide_candidate(mask, w, m, bh, cjk_w=cjk_w, digit_w=digit_w))
        split_count = int(getattr(self, "_last_split_count", 0))
        self._last_split_count = prev_split
        self._last_char_model = {
            "cjkW": model["cjkW"], "digitW": model["digitW"],
            "merged": merged_count, "split": split_count, "glyphs": len(candidates),
        }
        self._diag["charModel"] = dict(self._last_char_model)
        self._diag.setdefault("charModels", []).append(dict(self._last_char_model, band=[ly0, ly1]))
        self._diag["mergedComponents"] = int(self._diag.get("mergedComponents", 0)) + merged_count
        self._diag["splitComponents"] = int(self._diag.get("splitComponents", 0)) + split_count
        glyphs = []
        for cand in sorted(candidates, key=lambda q: q["x0"]):
            x0 = max(0, cand["x0"])
            x1 = min(w - 1, cand["x1"])
            if x1 < x0:
                continue
            glyph = _sample_glyph(alpha, w, h, x0, x1, cand["y0"], cand["y1"])
            glyphs.append({"x0": x0, "x1": x1, "y0": cand["y0"], "y1": cand["y1"], "glyph": glyph})
        return glyphs

    def _line_spans(self, mask, alpha, w, h, filter_noise=None):
        filter_noise = self.filter_noise if filter_noise is None else filter_noise
        # v0.11.5: pixel-count row projection (a single speckle pixel no longer
        # creates a line row); solid blocks that span between lines are removed
        # as spanning components below.
        rc = [0] * h
        for y in range(h):
            base = y * w
            rc[y] = sum(mask[base:base + w])
        max_rc = max(rc) if rc else 0
        row_min = max(2, int(ROW_LINE_INK_MIN_FRAC * max_rc))
        rows = [rc[y] >= row_min for y in range(h)]
        lines = []
        last = -100
        y0 = None
        for yy in range(h):
            if rows[yy]:
                if y0 is None:
                    y0 = yy
                    last = yy
                elif yy - last - 1 >= ROW_LINE_GAP:
                    lines.append((y0, last))
                    y0 = yy
                    last = yy
                else:
                    last = yy
        if y0 is not None:
            lines.append((y0, last))
        band_meta = {
            "bandsBefore": len(lines), "droppedBands": 0, "expectedLineH": 0,
            "heights": [], "rowMin": int(row_min), "maxRowInk": int(max_rc),
        }
        if filter_noise and len(lines) > 1:
            heights = [b - a + 1 for (a, b) in lines]
            expected = max(heights)
            min_h = expected * NOISE_ROW_MIN_FRAC
            kept_lines = [band for band in lines if (band[1] - band[0] + 1) >= min_h]
            if kept_lines:
                band_meta["droppedBands"] = len(lines) - len(kept_lines)
                band_meta["expectedLineH"] = expected
                band_meta["heights"] = heights
                lines = kept_lines
        # spanning components: a component that reaches into two adjacent bands,
        # intrudes > 20% of its height into the blank rows between bands, or is
        # clearly taller than a text glyph (solid block / icon) is marked and
        # dropped from every band assignment; bands left with no normal ink are
        # dropped as well.
        spanning = []
        comps = list(self._last_components or [])
        if len(lines) >= 2 and comps:
            gaps = []
            for i in range(len(lines) - 1):
                gy0 = lines[i][1] + 1
                gy1 = lines[i + 1][0] - 1
                if gy1 >= gy0:
                    gaps.append((gy0, gy1))
            tall_heights = [c["y1"] - c["y0"] + 1 for c in comps
                            if (c["y1"] - c["y0"] + 1) >= 8]
            typical_h = _median(tall_heights) if tall_heights else 24.0
            tall_max = SPANNING_TALL_FACTOR * typical_h if typical_h > 0 else 1e9
            for c in comps:
                hh = c["y1"] - c["y0"] + 1
                if hh <= 0:
                    continue
                spans_two = False
                for i in range(len(lines) - 1):
                    if c["y0"] < lines[i][1] and c["y1"] > lines[i + 1][0]:
                        spans_two = True
                        break
                gap_overlap = 0
                for (gy0, gy1) in gaps:
                    ov = min(c["y1"], gy1) - max(c["y0"], gy0) + 1
                    if ov > gap_overlap:
                        gap_overlap = ov
                intrudes = gap_overlap > SPANNING_BLANK_FRAC * hh
                if spans_two or intrudes or hh > tall_max:
                    spanning.append(c)
            if spanning:
                span_keys = set((int(c["x0"]), int(c["x1"]), int(c["y0"]), int(c["y1"]),
                                 int(c.get("size", 0))) for c in spanning)
                normal = [c for c in comps
                          if (int(c["x0"]), int(c["x1"]), int(c["y0"]), int(c["y1"]),
                              int(c.get("size", 0))) not in span_keys]
                kept_lines = []
                for band in lines:
                    has_ink = False
                    for c in normal:
                        if min(c["y1"], band[1]) - max(c["y0"], band[0]) + 1 > 0:
                            has_ink = True
                            break
                    if has_ink:
                        kept_lines.append(band)
                if len(kept_lines) != len(lines):
                    band_meta["droppedBandsSpanning"] = len(lines) - len(kept_lines)
                    lines = kept_lines
                band_meta["typicalGlyphH"] = round(float(typical_h), 2)
        self._last_spanning = spanning
        band_meta["bandsAfter"] = len(lines)
        band_meta["spanning"] = len(spanning)
        self._last_band_meta = band_meta
        self._diag["bandMeta"] = dict(band_meta)
        self._diag["spanningComponents"] = [
            {"x0": int(c["x0"]), "x1": int(c["x1"]), "y0": int(c["y0"]), "y1": int(c["y1"]),
             "size": int(c.get("size", 0))}
            for c in spanning[:SPANNING_MAX_DIAG]
        ]
        out = []
        use_components = self.segment_mode == "components" and self._last_components
        for (ly0, ly1) in lines:
            if use_components:
                glyphs = self._components_glyphs(mask, alpha, w, h, (ly0, ly1))
            else:
                glyphs = self._projection_glyphs(mask, alpha, w, h, ly0, ly1)
            out.append({"y0": ly0, "y1": ly1, "glyphs": glyphs})
        return out

    def _projection_glyphs(self, mask, alpha, w, h, ly0, ly1):
        col_active = [False] * w
        for yy in range(ly0, ly1 + 1):
            base = yy * w
            for x in range(w):
                if mask[base + x]:
                    col_active[x] = True
        spans = []
        x = 0
        last_x = -100
        cur0 = None
        while x < w:
            if col_active[x]:
                if cur0 is None:
                    cur0 = x
                elif x - last_x - 1 >= GAP_SPLIT_COLS:
                    spans.append((cur0, last_x))
                    cur0 = x
                last_x = x
            x += 1
        if cur0 is not None:
            spans.append((cur0, last_x))
        glyphs = []
        for (c0, c1) in spans:
            r0, r1 = None, None
            for yy in range(ly0, ly1 + 1):
                if any(mask[yy * w + x] for x in range(c0, c1 + 1)):
                    if r0 is None:
                        r0 = yy
                    r1 = yy
            if r0 is None:
                continue
            glyph = _sample_glyph(alpha, w, h, c0, c1, r0, r1)
            glyphs.append({"x0": c0, "x1": c1, "y0": r0, "y1": r1, "glyph": glyph})
        return glyphs

    def _ocr_line(self, line, candidates=None):
        """Match every glyph on the line (collectAll) so diagnostics are
        complete even when the line fails low_confidence."""
        chars = []
        scores = []
        matches = []
        soft_list = []
        strong_count = 0
        soft_count = 0
        soft_max_glyphs = int(self.soft_max_glyphs)
        allow_soft = bool(self.soft_glyph) and soft_max_glyphs > 0
        first_err = None
        first_detail = None
        matcher = self.matcher
        set_candidates = getattr(matcher, "set_candidates", None) if candidates is not None else None
        if callable(set_candidates):
            set_candidates(candidates)
        try:
            for g in line["glyphs"]:
                ch, best, second = matcher.match(g["glyph"])
                entry = {"char": ch, "best": round(best, 3), "second": round(second, 3),
                         "x0": int(g["x0"]), "x1": int(g["x1"])}
                if len(matches) < MAX_GLYPH_MATCHES:
                    matches.append(entry)
                margin = best - second
                is_strong = (best >= self.ncc_min and margin >= NCC_MARGIN)
                is_soft = (not is_strong and allow_soft and best >= self.soft_ncc_min
                           and margin >= self.soft_margin_min)
                if not is_strong and not is_soft:
                    if first_err is None:
                        first_err = "low_confidence"
                        first_detail = {"char": ch, "best": round(best, 3), "second": round(second, 3)}
                    continue
                chars.append(ch)
                scores.append(best)
                g["char"] = ch
                g["score"] = best
                if is_strong:
                    strong_count += 1
                    g["tier"] = "strong"
                else:
                    soft_count += 1
                    soft_list.append({"char": ch, "best": round(best, 3), "second": round(second, 3),
                                      "x0": int(g["x0"]), "x1": int(g["x1"])})
                    g["tier"] = "soft"
        finally:
            if callable(set_candidates):
                set_candidates(None)
        line["matches"] = matches
        line["text"] = "".join(chars)
        line["avgScore"] = (sum(scores) / float(len(scores))) if scores else 0.0
        line["softCount"] = int(soft_count)
        line["strongCount"] = int(strong_count)
        line["softChars"] = soft_list
        if first_err is not None:
            return None, first_err, first_detail
        if soft_count > 0:
            self._diag.setdefault("softGlyphs", []).extend(soft_list[:max(0, MAX_GLYPH_MATCHES - len(self._diag.get("softGlyphs", [])))])
        if soft_count > soft_max_glyphs:
            detail = {"reason": "soft_glyphs_over_limit", "soft": soft_count, "max": soft_max_glyphs}
            return None, "low_confidence", detail
        if strong_count < 2:
            detail = {"reason": "strong_anchors_insufficient", "strong": strong_count,
                      "strongChar": line.get("text", ""), "soft": soft_count}
            return None, "low_confidence", detail
        return line["text"], "", ""

    # ---------- parsing ----------

    @staticmethod
    def _norm_km(tok):
        if "." in tok:
            ip, fp = tok.split(".", 1)
            ip = ip.lstrip("0") or "0"
            return ip + "." + fp, float(ip + "." + fp)
        ip = tok.lstrip("0") or "0"
        return ip, float(int(ip))

    def _parse_full_line1(self, text):
        import re
        s = re.sub(r"\s+", "", text)
        m = re.match(r"^(?:(<1|[0-9]{1,3})分钟([0-9]{1,4}(?:\.[0-9])?)公里|([0-9]{1,4}(?:\.[0-9])?)公里(<1|[0-9]{1,3})分钟)$", s)
        if not m:
            return None
        if m.group(1) is not None:
            t_tok, d_tok = m.group(1), m.group(2)
        else:
            d_tok, t_tok = m.group(3), m.group(4)
        return t_tok, d_tok

    def _parse_arrival(self, text):
        import re
        s = re.sub(r"\s+", "", text)
        m = re.match(r"^(上午|下午)([0-9]{1,2}):([0-9]{2})到达$", s)
        if not m:
            return None
        return m.group(1), int(m.group(2)), int(m.group(3))

    def _parse_split_group(self, text, kind):
        import re
        s = re.sub(r"\s+", "", text)
        if kind == "km":
            m = re.match(r"^([0-9]{1,4}(?:\.[0-9])?)公里$", s)
            return m.group(1) if m else None
        if kind == "min":
            m = re.match(r"^(<1|[0-9]{1,3})分钟$", s)
            return m.group(1) if m else None
        if kind == "arrive":
            return self._parse_arrival(s)
        return None

    def _group_ranges(self, glyphs):
        """Locate the 3 split-layout groups by the two largest x gaps.

        Returns (ranges|None, meta{gaps, cuts|reason}).
        """
        meta = {"gaps": [], "cuts": []}
        if len(glyphs) < 3:
            meta["reason"] = "glyphs<3"
            return None, meta
        gaps = []
        for i in range(1, len(glyphs)):
            gaps.append((glyphs[i]["x0"] - glyphs[i - 1]["x1"], i))
        meta["gaps"] = [{"index": i, "gap": g} for (g, i) in gaps]
        if len(gaps) < 2:
            meta["reason"] = "gaps<2"
            return None, meta
        ordered = sorted(gaps, key=lambda g: -g[0])
        big = ordered[:2]
        idx = sorted(g[1] for g in big)
        median_gap = sorted(g[0] for g in gaps)[len(gaps) // 2]
        min_big = max(8, int(median_gap * 1.8) + 1)
        if big[0][0] < min_big or big[1][0] < min_big:
            meta["reason"] = "gap_too_small"
            return None, meta
        cuts = [0, idx[0], idx[1], len(glyphs)]
        meta["cuts"] = cuts
        return [(cuts[i], cuts[i + 1]) for i in range(3)], meta

    def _split_groups(self, glyphs):
        ranges, _meta = self._group_ranges(glyphs)
        if ranges is None:
            return None
        groups = []
        for (a, b) in ranges:
            part = glyphs[a:b]
            groups.append("".join(g["char"] for g in part if "char" in g))
        return groups

    def _eta_epoch(self, now_s, hh24, mm):
        tm = time.localtime(now_s)
        epoch = int(time.mktime((tm.tm_year, tm.tm_mon, tm.tm_mday, hh24, mm, 0, 0, 0, -1)))
        if epoch < now_s - 12 * 3600:
            epoch += 86400
        elif epoch > now_s + 12 * 3600:
            epoch -= 86400
        return epoch

    def _check_and_doc(self, now_ms, layout, roi_px, frame_info, line_texts, glyph_scores, nav,
                       soft_info=None):
        checks = self._checks_false()
        soft_info = soft_info if isinstance(soft_info, dict) else {}
        now_s = int(now_ms // 1000)
        roi_json = self._roi_json(roi_px)
        full = layout == "full"

        def fail(reason, detail):
            return self._fail_doc(now_ms, layout, reason, checks, roi_json, detail, "parse",
                                  self._diag_snapshot("parse", detail))

        # present: expected lines / groups located and non-empty
        if full:
            if len(line_texts) != 2 or not line_texts[0] or not line_texts[1]:
                return fail("ocr_missing", "full expects 2 non-empty lines (got %d)" % len(line_texts))
            present = True
            l1, l2 = line_texts[0], line_texts[1]
            p1 = self._parse_full_line1(l1)
            p2 = self._parse_arrival(l2)
            parsed = (p1, p2)
        else:
            groups = self._split_groups_from_texts(line_texts)
            if groups is None:
                return fail("ocr_missing", "split expects 3 groups")
            present = True
            g_km = self._parse_split_group(groups[0], "km")
            g_min = self._parse_split_group(groups[1], "min")
            g_arr = self._parse_split_group(groups[2], "arrive")
            parsed = ((g_min, g_km), g_arr)
        checks["present"] = bool(present)
        if not present:
            return fail("ocr_missing", "no non-empty OCR text")

        # format: whitelist regex matched all three fields
        if full:
            p1, p2 = parsed
            ok_format = p1 is not None and p2 is not None
        else:
            ok_format = parsed[0][0] is not None and parsed[0][1] is not None and parsed[1] is not None
        checks["format"] = bool(ok_format)
        if not ok_format:
            return fail("format", "whitelist format mismatch")

        if full:
            t_tok, d_tok = parsed[0]
            period, hh12, mm = parsed[1]
        else:
            t_tok = parsed[0][0]
            d_tok = parsed[0][1]
            period, hh12, mm = parsed[1]

        # range
        if t_tok == "<1":
            t_val = 1
            t_shown = "<1"
            t_raw = 1
        else:
            t_shown = str(int(t_tok))
            t_raw = int(t_tok)
            t_val = t_raw
        d_shown, d_val = self._norm_km(d_tok)
        hh24 = hh12 % 12
        if period == "下午":
            hh24 += 12
        range_ok = (1 <= t_raw <= 999) and (0.0 <= d_val <= 9999.0) and (1 <= hh12 <= 12) and (0 <= mm <= 59) and (0 <= hh24 <= 23)
        checks["range"] = bool(range_ok)
        if not range_ok:
            return fail("range", "range failed minutes=%s km=%s arrival=%s:%s" % (
                t_raw, d_tok, hh12, mm))

        eta_epoch = self._eta_epoch(now_s, hh24, mm)

        # continuity against last valid sample (same maneuverKey within 6 s)
        key = ""
        if isinstance(nav, dict):
            man = nav.get("maneuver") if isinstance(nav.get("maneuver"), dict) else {}
            key = "%s:%s:%s:%s" % (man.get("actionCode"), man.get("modifierCode"),
                                   nav.get("roadName", ""), nav.get("segmentTotalMeters"))
        prev = self.last_valid
        cont_ok = True
        if prev is not None and prev.get("key") == key and 0 <= now_ms - prev["now"] <= CONTINUITY_GAP_MS:
            dm = t_val - prev["minutes"]
            if dm < -MINUTE_DOWN_MAX or dm > MINUTE_UP_MAX:
                cont_ok = False
            if abs(d_val - prev["km"]) > MAX_KM_DELTA + 1e-9:
                cont_ok = False
            if abs(eta_epoch - prev["epoch"]) > MAX_ARRIVAL_DELTA_S:
                cont_ok = False
        checks["continuity"] = bool(cont_ok)
        if not cont_ok:
            return fail("continuity", "continuity mismatch vs previous sample (minutes=%s km=%s)" % (
                t_val, d_tok))

        # cross: arrival clock vs now + remaining minutes (24h wrap)
        tm_now = time.localtime(now_s)
        now_min = tm_now.tm_hour * 60 + tm_now.tm_min
        eta_min = hh24 * 60 + mm
        cross_ok = circular_minute_diff(eta_min, now_min + t_val) <= CROSS_TOLERANCE_MIN
        checks["cross"] = bool(cross_ok)
        if not cross_ok:
            return fail("cross", "cross check failed: arrival %02d:%02d vs now+%d differs > %d min" % (
                hh24, mm, t_val, CROSS_TOLERANCE_MIN))

        # v0.11.5 soft-glyph confirmation: a km/km-line reading that uses soft
        # glyphs is held pending until the next frame reproduces the same km
        # token (or a stronger read arrives). Other groups accept immediately
        # with a naturally lowered confidence.
        if soft_info.get("kmSoft"):
            prev = self.soft_pending if isinstance(self.soft_pending, dict) else None
            same = bool(prev is not None and prev.get("km") == d_tok
                        and 0 <= now_ms - int(prev.get("at", -10 ** 12)) <= SOFT_PENDING_MAX_MS)
            if not same:
                self.soft_pending = {"km": d_tok, "at": now_ms, "layout": layout}
                detail = "soft_pending: km group '%s' uses soft glyphs, awaiting confirmation" % d_tok
                self.last_detail = detail
                return self._fail_doc(now_ms, layout, "soft_pending", checks, roi_json, detail,
                                      "soft_pending", self._diag_snapshot("soft_pending", detail))
            self.soft_pending = None
        else:
            self.soft_pending = None

        # success
        avg_score = sum(glyph_scores) / float(max(1, len(glyph_scores)))
        confidence = round(min(avg_score, 0.95), 3)
        eta_text = "%s分钟 · %s公里 · %02d:%02d到达" % (t_shown, d_shown, hh24, mm)
        self.last_success_ts = now_ms
        self.last_valid = {"now": now_ms, "key": key, "minutes": t_val, "km": d_val, "epoch": eta_epoch}
        doc = self._base_doc(now_ms, layout, vision_layout.state_for(layout, True), timestamp=now_ms)
        doc.update({
            "active": True,
            "stale": False,
            "ageMs": 0,
            "roi": roi_json,
            "remainingMinutes": t_val,
            "remainingKm": round(d_val, 3),
            "etaEpochSecond": eta_epoch,
            "etaText": eta_text,
            "estimate": False,
            "confidence": confidence,
            "checks": {"present": True, "format": True, "range": True, "continuity": True, "cross": True},
            "rejectReason": "",
            "frame": dict(frame_info),
            "detail": "",
            "diagnostics": self._diag_snapshot("ok", "", {
                "softUsed": int(soft_info.get("softUsed", 0)),
                "softPendingConfirmed": bool(soft_info.get("kmSoft")),
            }),
        })
        return doc

    def _split_groups_from_texts(self, texts):
        # texts is a single concatenated line text for split layout; groups are
        # separated earlier via glyph gaps, so here we accept pre-split groups.
        if isinstance(texts, list) and len(texts) == 3:
            return texts
        return None

    def _pick_text_area(self, layout, frame, seam_x=None):
        """Configured text areas replace the F-full/F-split crop.

        Entries may carry layout ("full"|"split") and pane ("left"|"right").
        Legacy rules: untagged entries -> full uses the first, split the last;
        an explicit layout match wins over untagged entries.
        """
        if not self.text_area_pct:
            return None
        tagged = [r for r in self.text_area_pct if r.get("layout") == layout]
        if tagged:
            rect = tagged[0]
        else:
            untagged = [r for r in self.text_area_pct if not r.get("layout")]
            if not untagged:
                return None
            if layout == "split" and len(untagged) > 1:
                rect = untagged[-1]
            else:
                rect = untagged[0]
        roi = {"name": "textArea", "x": rect["x"], "y": rect["y"], "w": rect["w"], "h": rect["h"]}
        if isinstance(rect.get("pane"), str):
            roi["pane"] = rect["pane"]
        seam = seam_x if seam_x is not None else self._seam_x
        return vision_rois.pct_rect_to_px(roi, frame.w, frame.h, seam_x=seam)

    def _set_diag_lines(self, lines):
        out = []
        for ln in lines:
            out.append({
                "y0": int(ln.get("y0", 0)),
                "y1": int(ln.get("y1", 0)),
                "glyphs": len(ln.get("glyphs") or []),
                "chars": ln.get("text", "") if isinstance(ln.get("text"), str) else "",
                "avgScore": round(float(ln.get("avgScore", 0.0) or 0.0), 3),
            })
        self._diag["lines"] = out
        self._diag["lineCount"] = len(out)

    def _alt_threshold_summary(self, frame, layout):
        """Re-run the binarisation with the mid threshold bg+0.5*(fg-bg) and
        report top-3 glyph matches (diagnostic only; never changes the result)."""
        meta = dict(self._last_read_meta or {})
        alt = meta.get("altThr")
        if alt is None:
            return None
        ctx = getattr(self, "_last_alt_ctx", None)
        if not isinstance(ctx, dict):
            return None
        roi_px = ctx["roi_px"]
        exclude_px = ctx["exclude_px"]
        saved_meta = self._last_read_meta
        saved_comps = self._last_components
        saved_band = self._last_band_meta
        saved_spanning = self._last_spanning
        saved_diag = self._diag
        try:
            self._diag = self._empty_diag()
            alpha, mask, w, h, bg, thr = self._read_alpha(
                frame, roi_px, exclude_px=exclude_px, threshold_override=alt)
            lines = self._line_spans(mask, alpha, w, h, filter_noise=self.filter_noise)
            matches = []
            for line in lines:
                if not line["glyphs"]:
                    continue
                self._ocr_line(line, candidates=None)
                matches.extend(line.get("matches") or [])
            matches.sort(key=lambda e: -float(e.get("best") or 0.0))
            top = matches[:3]
            self._diag = saved_diag
            return {"thr": int(thr), "lineCount": len(lines), "glyphMatches": top}
        except Exception:
            self._diag = saved_diag
            return None
        finally:
            self._last_read_meta = saved_meta
            self._last_components = saved_comps
            self._last_band_meta = saved_band
            self._last_spanning = saved_spanning

    def process(self, frame, now_ms, nav_active=True, layout="full", state_confidence=0.9,
                display=None, nav=None, seam_x=None):
        now_ms = int(now_ms)
        if isinstance(seam_x, (int, float)) and not isinstance(seam_x, bool):
            self._seam_x = seam_x
        elif seam_x is None:
            self._seam_x = None
        else:
            self._seam_x = None
        self._process_t0 = time.perf_counter()
        doc = self._process_frame(frame, now_ms, nav_active, layout, state_confidence, display, nav)
        if (isinstance(doc, dict) and doc.get("active") is not True and self.multi_threshold
                and self.matcher is not None and frame is not None
                and doc.get("rejectReason") not in ("nav_inactive", "disabled",
                                                    "templates_missing", "templates_invalid")):
            diag = doc.get("diagnostics") if isinstance(doc.get("diagnostics"), dict) else {}
            stage = diag.get("stage") or ""
            if stage not in ("templates", "layout", "roi", "capture", "line_spans") and isinstance(diag.get("roiPx"), dict):
                alt = self._alt_threshold_summary(frame, layout)
                if alt is not None:
                    diag["altThreshold"] = alt
                    doc["diagnostics"] = diag
                    self._diag["altThreshold"] = alt
        self._diag["procMs"] = round((time.perf_counter() - self._process_t0) * 1000.0, 2)
        if isinstance(doc, dict) and isinstance(doc.get("diagnostics"), dict):
            doc["diagnostics"]["procMs"] = self._diag["procMs"]
        return doc

    def _process_frame(self, frame, now_ms, nav_active=True, layout="full", state_confidence=0.9,
                       display=None, nav=None):
        self._diag = self._empty_diag()
        self._last_alt_ctx = None
        self._last_char_model = {}
        self._last_split_count = 0
        self._last_spanning = []
        if frame is not None:
            self.last_frame_info = {"w": frame.w, "h": frame.h, "seq": frame.seq, "captureMs": frame.capture_ms}
        if not nav_active:
            return self.inactive_doc(now_ms, layout)
        if self.templates_error:
            detail = self.templates_detail or self.templates_error
            return self._fail_doc(now_ms, layout, self.templates_error, self._checks_false(),
                                  detail=detail, stage="templates",
                                  diagnostics=self._diag_snapshot("templates", detail))
        if layout not in ("full", "split"):
            detail = "layout unknown: %s" % layout
            return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(),
                                  detail=detail, stage="layout",
                                  diagnostics=self._diag_snapshot("layout", detail))
        roi = self._select_roi(layout)
        if roi is None:
            detail = "no ROI for layout %s" % layout
            return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(),
                                  detail=detail, stage="roi",
                                  diagnostics=self._diag_snapshot("roi", detail))
        roi_px = vision_rois.pct_rect_to_px(roi, frame.w, frame.h, seam_x=self._seam_x)
        area_px = self._pick_text_area(layout, frame)
        if area_px is not None:
            roi_px = area_px
        self._diag["roiPx"] = {"x": roi_px["x"], "y": roi_px["y"], "w": roi_px["w"], "h": roi_px["h"]}
        roi_json = self._roi_json(roi_px)
        exclude_px = self._exclude_boxes(frame, roi_px)
        self._last_alt_ctx = {"roi_px": roi_px, "exclude_px": exclude_px}
        alpha, mask, w, h, bg, thr = self._read_alpha(frame, roi_px, exclude_px=exclude_px)
        meta = self._last_read_meta or {}
        self._diag.update({
            "bg": meta.get("bg"),
            "thr": meta.get("thr"),
            "bright": meta.get("bright"),
            "maskPixels": int(meta.get("maskPixels", 0)),
            "componentsKept": int(meta.get("componentsKept", 0)),
            "droppedComponents": int(meta.get("droppedComponents", 0)),
            "excludedPx": int(meta.get("excludedPx", 0)),
            "keptComponents": [
                {"x0": int(c["x0"]), "x1": int(c["x1"]), "y0": int(c["y0"]),
                 "y1": int(c["y1"]), "size": int(c["size"])}
                for c in (self._last_components or [])[:MAX_KEPT_COMPONENTS]
            ],
        })
        # cheap guard before line bands / grouping / template work: reject a ROI
        # whose text mask is clearly not a two-line ETA card.
        area_px = max(1, int(w) * int(h))
        guard = text_guard_metrics(int(meta.get("maskPixels", 0)), self._last_components, area_px)
        self._diag["maskRatio"] = guard["maskRatio"]
        self._diag["maxCompRatio"] = guard["maxCompRatio"]
        if guard["guard"]:
            detail = "roi_not_text: mask ratio %.3f (max %.2f) max comp %.3f (max %.2f)" % (
                guard["maskRatio"], GUARD_MASK_RATIO_MAX, guard["maxCompRatio"], GUARD_MAX_COMP_RATIO_MAX)
            self._diag["guard"] = True
            return self._fail_doc(now_ms, layout, "roi_not_text", self._checks_false(), roi_json,
                                  detail, "guard", self._diag_snapshot("guard", detail))
        lines = self._line_spans(mask, alpha, w, h)
        band_meta = self._last_band_meta or {}
        self._diag["droppedBands"] = int(band_meta.get("droppedBands", 0))
        self._set_diag_lines(lines)
        if layout == "full":
            if len(lines) != 2:
                detail = "full lines=%d (droppedBands=%d bandsBefore=%d)" % (
                    len(lines), int(band_meta.get("droppedBands", 0)), int(band_meta.get("bandsBefore", 0)))
                return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(), roi_json,
                                      detail, "line_spans",
                                      self._diag_snapshot("line_spans", detail))
        else:
            if len(lines) != 1:
                detail = "split lines=%d (droppedBands=%d bandsBefore=%d)" % (
                    len(lines), int(band_meta.get("droppedBands", 0)), int(band_meta.get("bandsBefore", 0)))
                return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(), roi_json,
                                      detail, "line_spans",
                                      self._diag_snapshot("line_spans", detail))

        scores = []
        first_err = None  # (reason, detail_text, stage)
        if layout == "full":
            line_texts = []
            for idx, line in enumerate(lines):
                if not line["glyphs"]:
                    if first_err is None:
                        detail = "empty line y=%s..%s" % (line.get("y0"), line.get("y1"))
                        first_err = ("ocr_missing", detail, "ocr")
                    continue
                subsets = (SUBSET_FULL_LINE1, SUBSET_FULL_LINE2)
                text, err, detail = self._ocr_line(line, candidates=subsets[idx] if idx < 2 else None)
                matches = line.get("matches") or []
                self._diag["glyphMatches"].extend(matches)
                self._diag["glyphMatches"] = self._diag["glyphMatches"][:MAX_GLYPH_MATCHES]
                self._set_diag_lines(lines)
                if err and first_err is None:
                    self.last_detail = str(detail)
                    first_err = ("low_confidence", "low_confidence %s" % (detail,), "ocr")
                if not err:
                    for g in line["glyphs"]:
                        if "score" in g:
                            scores.append(g.get("score", 0.0))
                line_texts.append(line)
            if first_err is not None:
                reason, detail_text, stage = first_err
                return self._fail_doc(now_ms, layout, reason, self._checks_false(), roi_json,
                                      detail_text, stage, self._diag_snapshot(stage, detail_text))
            texts = ["".join(g.get("char", "") for g in ln["glyphs"]) for ln in line_texts]
            soft_used = sum(int(ln.get("softCount", 0) or 0) for ln in line_texts)
            # full line 1 carries both minutes and km: any soft glyph on it is
            # treated like the split km group (needs next-frame confirmation).
            km_soft = bool(line_texts and int(line_texts[0].get("softCount", 0) or 0) > 0)
            return self._check_and_doc(now_ms, layout, roi_px, dict(self.last_frame_info), texts, scores,
                                       nav, {"softUsed": soft_used, "kmSoft": km_soft})

        # split: one line, locate the three groups by large x gaps, then match
        # each group with its restricted character subset.
        line = lines[0]
        if not line["glyphs"]:
            detail = "empty line y=%s..%s" % (line.get("y0"), line.get("y1"))
            return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(), roi_json,
                                  detail, "ocr", self._diag_snapshot("ocr", detail))
        ranges, gmeta = self._group_ranges(line["glyphs"])
        self._diag["gaps"] = gmeta.get("gaps", [])
        if ranges is None:
            self._ocr_line(line, candidates=None)
            self._diag["glyphMatches"].extend((line.get("matches") or [])[:MAX_GLYPH_MATCHES])
            self._diag["glyphMatches"] = self._diag["glyphMatches"][:MAX_GLYPH_MATCHES]
            self._set_diag_lines(lines)
            detail = "no 3 groups (glyphs=%d reason=%s)" % (
                len(line["glyphs"]), gmeta.get("reason", ""))
            return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(), roi_json,
                                  detail, "split", self._diag_snapshot("split", detail))
        subsets = (SUBSET_KM, SUBSET_MIN, SUBSET_ARRIVE)
        group_texts = []
        group_soft = []
        for gi, (a, b) in enumerate(ranges):
            sub = {"y0": line["y0"], "y1": line["y1"], "glyphs": line["glyphs"][a:b]}
            text, err, detail = self._ocr_line(sub, candidates=subsets[gi])
            self._diag["glyphMatches"].extend((sub.get("matches") or [])[:MAX_GLYPH_MATCHES])
            self._diag["glyphMatches"] = self._diag["glyphMatches"][:MAX_GLYPH_MATCHES]
            group_soft.append(int(sub.get("softCount", 0) or 0))
            if err and first_err is None:
                self.last_detail = str(detail)
                first_err = ("low_confidence", "low_confidence %s" % (detail,), "ocr")
            else:
                for g in sub["glyphs"]:
                    if "score" in g:
                        scores.append(g.get("score", 0.0))
            if not err:
                group_texts.append(text)
            else:
                group_texts.append("".join(g.get("char", "") for g in sub["glyphs"] if "char" in g))
        self._diag["groups"] = list(group_texts)
        self._diag["groupSoft"] = list(group_soft)
        line["text"] = "".join(group_texts)
        self._set_diag_lines(lines)
        if first_err is not None:
            reason, detail_text, stage = first_err
            return self._fail_doc(now_ms, layout, reason, self._checks_false(), roi_json,
                                  detail_text, stage, self._diag_snapshot(stage, detail_text))
        return self._check_and_doc(now_ms, layout, roi_px, dict(self.last_frame_info), group_texts, scores,
                                   nav, {"softUsed": sum(group_soft), "kmSoft": bool(group_soft and group_soft[0] > 0)})

    def snapshot(self):
        return {
            "templatesLoaded": self.templates is not None,
            "templatesError": self.templates_error,
            "templatesDetail": self.templates_detail,
            "templatesSource": self.templates_source,
            "lastSuccessTs": self.last_success_ts,
            "lastValid": dict(self.last_valid) if self.last_valid else None,
            "lastDetail": self.last_detail,
            "lastDiag": dict(self._diag) if self._diag else self._empty_diag(),
            "configErrors": list(self.config_errors),
        }

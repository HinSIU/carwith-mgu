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
STALE_MS = 15000
CONTINUITY_GAP_MS = 6000
MAX_KM_DELTA = 0.30
MAX_ARRIVAL_DELTA_S = 120
MINUTE_DOWN_MAX = 2
MINUTE_UP_MAX = 1
CROSS_TOLERANCE_MIN = 2

REJECT_ENUM = (
    "ocr_missing", "format", "range", "continuity", "cross",
    "templates_missing", "templates_invalid", "low_confidence",
    "nav_inactive", "disabled", "stale",
)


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
    for oy in range(TEMPLATE_H):
        for ox in range(TEMPLATE_W):
            acc = 0.0
            for j in (-0.33, 0.0, 0.33):
                sy = y0 + (oy + 0.5 + j) * sh / TEMPLATE_H
                iy = max(y0, min(y1, int(sy)))
                row = iy * w
                for i in (-0.33, 0.0, 0.33):
                    sx = x0 + (ox + 0.5 + i) * sw / TEMPLATE_W
                    ix = max(x0, min(x1, int(sx)))
                    acc += alpha[row + ix]
            out[oy * TEMPLATE_W + ox] = acc / 9.0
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
        for ch in self.chars:
            vec = templates[ch]
            nv = _norm_vec(vec)
            if nv is None:
                continue
            self.normed[ch] = nv
            self.vecs[ch] = vec

    def match(self, glyph):
        # best score per character over all shift/scale variants, then rank
        # distinct characters (top1 and top2 must be different glyphs).
        per_char = {}
        for scale in (0.92, 1.0, 1.08):
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    variant = glyph if (scale == 1.0 and dx == 0 and dy == 0) else _transform_glyph(glyph, dx, dy, scale)
                    nv = _norm_vec(variant)
                    if nv is None:
                        continue
                    for ch in self.chars:
                        tv = self.normed.get(ch)
                        if tv is None:
                            continue
                        # dot product of zero-mean unit vectors = NCC
                        score = 0.0
                        for i in range(TEMPLATE_W * TEMPLATE_H):
                            score += nv[i] * tv[i]
                        if score > per_char.get(ch, -2.0):
                            per_char[ch] = score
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
            "componentsKept": 0,
            "glyphMatches": [],
            "templatesLoaded": bool(getattr(self, "templates_loaded", False)),
            "templatesSource": getattr(self, "templates_source", ""),
            "nccMin": getattr(self, "ncc_min", NCC_MIN),
            "filterNoise": bool(getattr(self, "filter_noise", True)),
            "excludedPx": 0,
            "droppedComponents": 0,
            "droppedBands": 0,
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
        doc["diagnostics"] = diag
        return doc

    def _fail_doc(self, now_ms, layout, reason, checks, roi_pct=None, detail="", stage="",
                  diagnostics=None):
        self.last_detail = detail
        state = vision_layout.state_for(layout, True)
        diag = diagnostics if isinstance(diagnostics, dict) else self._diag_snapshot(stage or reason, detail)
        if reason == "templates_missing" or reason == "templates_invalid":
            doc = self._base_doc(now_ms, layout, state, timestamp=now_ms)
            doc["rejectReason"] = reason
            doc["detail"] = detail
            doc["diagnostics"] = diag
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

    def _exclude_boxes(self, frame, roi_px):
        """Config exclude/textArea percent rects converted to pixel boxes."""
        if not self.exclude_pct:
            return []
        out = []
        for idx, rect in enumerate(self.exclude_pct):
            px = vision_rois.pct_rect_to_px(
                {"name": "exclude%d" % idx, "x": rect["x"], "y": rect["y"],
                 "w": rect["w"], "h": rect["h"]}, frame.w, frame.h)
            out.append(px)
        return out

    def _read_alpha(self, frame, roi_px, exclude_px=None, filter_noise=None):
        if exclude_px is None:
            exclude_px = self._exclude_boxes(frame, roi_px)
        filter_noise = self.filter_noise if filter_noise is None else filter_noise
        w, h = roi_px["w"], roi_px["h"]
        rx, ry = roi_px["x"], roi_px["y"]
        lums = []
        for y in range(ry, ry + h):
            for x in range(rx, rx + w):
                r, g, b = frame.pixel(x, y)
                lums.append(0.299 * r + 0.587 * g + 0.114 * b)
        # config exclude regions: cleared before binarisation (mask exclusion)
        excluded = bytearray(w * h)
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
        for i in range(w * h):
            if excluded[i]:
                excluded_count += 1
        hist = [0] * 256
        for i, v in enumerate(lums):
            if excluded[i]:
                continue
            hist[max(0, min(255, int(v)))] += 1
        border = []
        for y in range(h):
            for x in range(w):
                if y < 2 or y >= h - 2 or x < 2 or x >= w - 2:
                    i = y * w + x
                    if not excluded[i]:
                        border.append(lums[i])
        bg = sorted(border)[len(border) // 2] if border else 0.0
        thr = otsu_threshold(hist)
        bright = bg <= thr
        # foreground reference luma: 99th (bright text) / 1st (dark text) percentile
        active_lums = [v for i, v in enumerate(lums) if not excluded[i]]
        if bright:
            side = sorted(v for v in active_lums if v > thr)
            fg_ref = side[int(len(side) * 0.99)] if side else 255.0
            denom = max(1.0, fg_ref - bg)
            alpha = [max(0.0, min(1.0, (v - bg) / denom)) for v in lums]
            mask = [1 if v > thr else 0 for v in lums]
        else:
            side = sorted(v for v in active_lums if v < thr)
            fg_ref = side[int(len(side) * 0.01)] if side else 0.0
            denom = max(1.0, bg - fg_ref)
            alpha = [max(0.0, min(1.0, (bg - v) / denom)) for v in lums]
            mask = [1 if v < thr else 0 for v in lums]
        for i in range(w * h):
            if excluded[i]:
                mask[i] = 0
                alpha[i] = 0.0
        # remove small connected components (noise) and, when enabled, thin /
        # small components touching the ROI border (drag bars, corner icons).
        seen = bytearray(w * h)
        kept = 0
        dropped = 0
        for i in range(w * h):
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
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = xx + dx, yy + dy
                        if nx < 0 or ny < 0 or nx >= w or ny >= h:
                            continue
                        k = ny * w + nx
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
        }
        return alpha, mask, w, h, bg, thr

    def _line_spans(self, mask, alpha, w, h, filter_noise=None):
        filter_noise = self.filter_noise if filter_noise is None else filter_noise
        rows = [any(mask[y * w + x] for x in range(w)) for y in range(h)]
        lines = []
        y = 0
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
        band_meta = {"bandsBefore": len(lines), "droppedBands": 0, "expectedLineH": 0, "heights": []}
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
        self._last_band_meta = band_meta
        out = []
        for (ly0, ly1) in lines:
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
                # row extent inside this span
                r0, r1 = None, None
                for yy in range(ly0, ly1 + 1):
                    base = yy * w
                    has = False
                    for x in range(c0, c1 + 1):
                        if mask[base + x]:
                            has = True
                            break
                    if has:
                        if r0 is None:
                            r0 = yy
                        r1 = yy
                if r0 is None:
                    continue
                glyph = _sample_glyph(alpha, w, h, c0, c1, r0, r1)
                glyphs.append({"x0": c0, "x1": c1, "y0": r0, "y1": r1, "glyph": glyph})
            out.append({"y0": ly0, "y1": ly1, "glyphs": glyphs})
        return out

    def _ocr_line(self, line):
        chars = []
        scores = []
        matches = []
        line["matches"] = matches
        for g in line["glyphs"]:
            ch, best, second = self.matcher.match(g["glyph"])
            matches.append({"char": ch, "best": round(best, 3), "second": round(second, 3)})
            if best < self.ncc_min or (best - second) < NCC_MARGIN:
                return None, "low_confidence", {"char": ch, "best": round(best, 3), "second": round(second, 3)}
            chars.append(ch)
            scores.append(best)
            g["char"] = ch
            g["score"] = best
        line["text"] = "".join(chars)
        line["avgScore"] = sum(scores) / float(max(1, len(scores)))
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

    def _split_groups(self, glyphs):
        if len(glyphs) < 3:
            return None
        gaps = []
        for i in range(1, len(glyphs)):
            gaps.append((glyphs[i]["x0"] - glyphs[i - 1]["x1"], i))
        if len(gaps) < 2:
            return None
        ordered = sorted(gaps, key=lambda g: -g[0])
        big = ordered[:2]
        idx = sorted(g[1] for g in big)
        median_gap = sorted(g[0] for g in gaps)[len(gaps) // 2]
        min_big = max(8, int(median_gap * 1.8) + 1)
        if big[0][0] < min_big or big[1][0] < min_big:
            return None
        cuts = [0, idx[0], idx[1], len(glyphs)]
        groups = []
        for i in range(3):
            part = glyphs[cuts[i]:cuts[i + 1]]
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

    def _check_and_doc(self, now_ms, layout, roi_px, frame_info, line_texts, glyph_scores, nav):
        checks = self._checks_false()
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
            "diagnostics": self._diag_snapshot("ok", ""),
        })
        return doc

    def _split_groups_from_texts(self, texts):
        # texts is a single concatenated line text for split layout; groups are
        # separated earlier via glyph gaps, so here we accept pre-split groups.
        if isinstance(texts, list) and len(texts) == 3:
            return texts
        return None

    def _pick_text_area(self, layout, frame):
        """Configured full-frame text areas replace the F-full/F-split crop."""
        if not self.text_area_pct:
            return None
        if layout == "split" and len(self.text_area_pct) > 1:
            rect = self.text_area_pct[-1]
        else:
            rect = self.text_area_pct[0]
        roi = {"name": "textArea", "x": rect["x"], "y": rect["y"], "w": rect["w"], "h": rect["h"]}
        return vision_rois.pct_rect_to_px(roi, frame.w, frame.h)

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

    def process(self, frame, now_ms, nav_active=True, layout="full", state_confidence=0.9,
                display=None, nav=None):
        now_ms = int(now_ms)
        self._diag = self._empty_diag()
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
        roi_px = vision_rois.pct_rect_to_px(roi, frame.w, frame.h)
        area_px = self._pick_text_area(layout, frame)
        if area_px is not None:
            roi_px = area_px
        self._diag["roiPx"] = {"x": roi_px["x"], "y": roi_px["y"], "w": roi_px["w"], "h": roi_px["h"]}
        roi_json = self._roi_json(roi_px)
        exclude_px = self._exclude_boxes(frame, roi_px)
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
        })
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
        line_texts = []
        for line in lines:
            if not line["glyphs"]:
                detail = "empty line y=%s..%s" % (line.get("y0"), line.get("y1"))
                return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(), roi_json,
                                      detail, "ocr", self._diag_snapshot("ocr", detail))
            text, err, detail = self._ocr_line(line)
            matches = line.get("matches") or []
            self._diag["glyphMatches"].extend(matches)
            self._set_diag_lines(lines)
            if err:
                self.last_detail = str(detail)
                detail_text = "low_confidence %s" % (detail,)
                return self._fail_doc(now_ms, layout, "low_confidence", self._checks_false(), roi_json,
                                      detail_text, "ocr",
                                      self._diag_snapshot("ocr", detail_text))
            for g in line["glyphs"]:
                scores.append(g.get("score", 0.0))
            line_texts.append(line)
        if layout == "full":
            texts = ["".join(g.get("char", "") for g in ln["glyphs"]) for ln in line_texts]
            return self._check_and_doc(now_ms, layout, roi_px, dict(self.last_frame_info), texts, scores, nav)
        # split: one line, split glyphs into three groups by large x gaps
        glyphs = line_texts[0]["glyphs"]
        groups = self._split_groups(glyphs)
        if groups is None:
            detail = "no 3 groups (glyphs=%d)" % len(glyphs)
            return self._fail_doc(now_ms, layout, "ocr_missing", self._checks_false(), roi_json,
                                  detail, "split", self._diag_snapshot("split", detail))
        return self._check_and_doc(now_ms, layout, roi_px, dict(self.last_frame_info), groups, scores, nav)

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

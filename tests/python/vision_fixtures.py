"""Synthetic in-memory frames for vision tests (no screenshots / real captures).

Everything is generated from code: 1920x720 BGRA32/RGB24 frames with dark
cards, lane strips using the same 24x24 arrow templates as vision_lanes,
separators, LABEL cells, blocked/optional/highlight colours, a split-screen
vertical seam at x~1464, and outside-ROI road spray arrows.
"""

from __future__ import annotations

from pathlib import Path

import frame_source
import vision_rois
import vision_lanes

HERE = Path(__file__).resolve().parent
VISION_DIR = HERE.parents[1] / "packages" / "receiver-tool" / "payload" / "vision"
LANE_ROIS_PATH = VISION_DIR / "lane_rois.json"

_W, _H = 1920, 720

COLORS = {
    "highlight": (242, 246, 251),
    "optional": (142, 166, 191),
    "blocked": (110, 112, 116),
    "white": (242, 246, 251),
    "dim": (142, 166, 191),
}


def lane_rois():
    return vision_rois.load_rois(str(LANE_ROIS_PATH), None)["rois"]


def roi_px(name, w=_W, h=_H):
    for r in lane_rois():
        if r["name"] == name:
            return vision_rois.pct_rect_to_px(r, w, h)
    raise KeyError(name)


class FrameBuilder:
    def __init__(self, w=_W, h=_H, fmt="bgra32", base=(18, 22, 28)):
        self.w = w
        self.h = h
        self.fmt = fmt
        self.ch = 4 if fmt == "bgra32" else 3
        self.data = bytearray(self._pattern(base) * w * h)

    def _pattern(self, rgb):
        r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
        if self.fmt == "bgra32":
            return bytes((b, g, r, 255))
        return bytes((r, g, b))

    def fill_rect(self, x0, y0, x1, y1, rgb):
        x0 = max(0, int(x0)); y0 = max(0, int(y0))
        x1 = min(self.w, int(x1)); y1 = min(self.h, int(y1))
        if x1 <= x0 or y1 <= y0:
            return
        row = self._pattern(rgb) * (x1 - x0)
        base_off = x0 * self.ch
        for y in range(y0, y1):
            start = y * self.w * self.ch + base_off
            self.data[start:start + len(row)] = row

    def fill_vline(self, x, y0, y1, width, rgb):
        self.fill_rect(x, y0, x + width, y1, rgb)

    def set_pixel(self, x, y, rgb):
        if x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        i = (y * self.w + x) * self.ch
        r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
        if self.fmt == "bgra32":
            self.data[i] = b
            self.data[i + 1] = g
            self.data[i + 2] = r
            self.data[i + 3] = 255
        else:
            self.data[i] = r
            self.data[i + 1] = g
            self.data[i + 2] = b

    def draw_template(self, kind, x0, y0, x1, y1, rgb):
        mask = vision_lanes.template_for(kind)
        cw = max(1, x1 - x0)
        chh = max(1, y1 - y0)
        for row in range(24):
            mrow = mask[row]
            c = 0
            while c < 24:
                if mrow[c] < 0.5:
                    c += 1
                    continue
                c0 = c
                while c < 24 and mrow[c] >= 0.5:
                    c += 1
                c1 = c
                px0 = x0 + int(c0 * cw / 24.0)
                px1 = x0 + max(int(c1 * cw / 24.0), int(c0 * cw / 24.0) + 1)
                py0 = y0 + int(row * chh / 24.0)
                py1 = y0 + max(int((row + 1) * chh / 24.0), int(row * chh / 24.0) + 1)
                self.fill_rect(px0, py0, px1, py1, rgb)

    def draw_label(self, x0, y0, x1, y1, rgb):
        # 4 small disconnected blocks -> LABEL text cell
        cy = (y0 + y1) // 2
        step = max(8, (x1 - x0) // 5)
        bx = x0 + max(0, (x1 - x0 - step * 4) // 2)
        for k in range(4):
            self.fill_rect(bx + k * step, cy - 4, bx + k * step + 5, cy + 4, rgb)

    def bytes(self):
        return bytes(self.data)

    def frame(self, seq=1, capture_ms=120):
        return frame_source.parse_capture_bytes(self.bytes(), seq=seq, capture_ms=capture_ms)


def _cell_colors(n, colors):
    if colors is None:
        colors = ["optional"] * n
    out = []
    for i in range(n):
        c = colors[i] if i < len(colors) else "optional"
        if isinstance(c, str):
            c = COLORS.get(c, c)
        out.append(tuple(c))
    return out


def build_lane_frame(layout="full", kinds=None, colors=None, labels=None, blocked=None,
                     fmt="bgra32", bg=(18, 22, 28), card_bg=(26, 30, 38),
                     right_bg=None, seam_x=None, blank_card=False, draw_spray=False,
                     roi_name=None, seq=1, capture_ms=120, with_separators=True):
    if layout == "split":
        roi_name = roi_name or "laneSplitTopCenter"
        if seam_x is None:
            seam_x = 1464
        if right_bg is None:
            right_bg = (80, 86, 94)
    else:
        roi_name = roi_name or "laneFullCard"
    if kinds is None:
        kinds = ["uturn_left", "left", "straight", "straight", "straight", "right"]
        if colors is None:
            colors = ["optional", "optional", "highlight", "optional", "optional", "optional"]
    n = len(kinds)
    b = FrameBuilder(_W, _H, fmt, bg)
    if right_bg is not None and seam_x is not None:
        b.fill_rect(0, 0, seam_x, _H, bg)
        b.fill_rect(seam_x, 0, _W, _H, right_bg)
    roi = roi_px(roi_name)
    if card_bg is not None:
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], card_bg)
    if draw_spray:
        # road-surface sprayed arrow well below the lane card ROI
        b.fill_rect(520, 448, 660, 458, (235, 238, 240))
        b.draw_template("straight", 500, 440, 700, 492, (230, 234, 238))
    if blank_card:
        return b.frame(seq=seq, capture_ms=capture_ms)
    labels = set(labels or [])
    blocked = set(blocked or [])
    cols = _cell_colors(n, colors)
    cell_w = min(64, max(24, (roi["w"] - 60) // max(1, n)))
    cell_h = 56
    strip_w = n * cell_w
    sx0 = roi["x"] + (roi["w"] - strip_w) // 2
    sy0 = roi["y"] + (roi["h"] - cell_h) // 2
    sep_color = (95, 104, 116)
    if with_separators:
        for i in range(n + 1):
            bx = sx0 + i * cell_w - 1
            b.fill_vline(bx, sy0 - 6, sy0 + cell_h + 6, 2, sep_color)
    for i in range(n):
        cx0 = sx0 + i * cell_w + 7
        cx1 = sx0 + (i + 1) * cell_w - 7
        cy0 = sy0 + 4
        cy1 = sy0 + cell_h - 4
        if i in labels:
            b.draw_label(cx0, cy0, cx1, cy1, cols[i])
            continue
        kind = kinds[i]
        if i in blocked:
            cols[i] = COLORS["blocked"]
        if kind == "LABEL":
            b.draw_label(cx0, cy0, cx1, cy1, cols[i])
        elif kind.startswith("arc_"):
            cx = (cx0 + cx1) // 2
            cy = (cy0 + cy1) // 2
            b.draw_label(cx - 10, cy - 10, cx + 10, cy + 10, cols[i])
        else:
            b.draw_template(kind, cx0, cy0, cx1, cy1, cols[i])
    return b.frame(seq=seq, capture_ms=capture_ms)


def build_rgb_lane_frame(seq=1):
    return build_lane_frame(layout="full", fmt="rgb24", seq=seq)


def build_split_frame(kinds=None, n_cells=None, seq=1):
    if kinds is None:
        if n_cells == 3:
            kinds = ["straight", "straight", "straight"]
        else:
            kinds = ["uturn_left", "left", "straight", "straight", "straight", "right"]
    colors = ["highlight"] + ["optional"] * (len(kinds) - 1)
    return build_lane_frame(layout="split", kinds=kinds, colors=colors, seq=seq)


def build_label_frame(seq=1):
    kinds = ["uturn_left", "left", "straight", "straight", "straight", "LABEL"]
    colors = ["optional", "optional", "highlight", "optional", "optional", "optional"]
    return build_lane_frame(layout="full", kinds=kinds, colors=colors, seq=seq)


def build_blocked_frame(seq=1):
    kinds = ["left", "straight", "straight", "straight"]
    colors = ["optional", "highlight", "highlight", "optional"]
    return build_lane_frame(layout="full", kinds=kinds, colors=colors, blocked=[0, 3], seq=seq)


def _draw_lane_cells_inside(b, x0, y0, x1, y1, kinds, colors=None, cell_w=44, cell_h=38):
    """Draw an equal-width lane strip with separators inside [x0..x1]x[y0..y1]."""
    n = len(kinds)
    cols = _cell_colors(n, colors)
    total_w = n * cell_w
    sx0 = x0 + max(0, ((x1 - x0) - total_w) // 2)
    sy0 = y0 + max(0, ((y1 - y0) - cell_h) // 2)
    sep_color = (95, 104, 116)
    for i in range(n + 1):
        bx = sx0 + i * cell_w - 1
        b.fill_vline(bx, sy0 - 4, sy0 + cell_h + 4, 2, sep_color)
    for i in range(n):
        cx0 = sx0 + i * cell_w + 6
        cx1 = sx0 + (i + 1) * cell_w - 6
        cy0 = sy0 + 3
        cy1 = sy0 + cell_h - 3
        b.draw_template(kinds[i], cx0, cy0, cx1, cy1, cols[i])


def build_lane_subroi_rim_frame(seq=1):
    """Realistic full-layout frame: the lane card occupies only a sub-area of
    the ROI, while bright horizontal map lines outside the card cross the ROI.
    Rim-strip mode must remove the map lines and still detect the lane strip."""
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = roi_px("laneFullCard")
    # bright map horizontal road lines outside the card (rim rows)
    for off in (0, 1, 2, 3, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        b.fill_rect(roi["x"] + 6, roi["y"] + off, roi["x"] + roi["w"] - 6, roi["y"] + off + 1, (236, 240, 244))
    for off in (96, 97, 100, 101, 104, 105, 106, 107):
        b.fill_rect(roi["x"] + 6, roi["y"] + off, roi["x"] + roi["w"] - 6, roi["y"] + off + 1, (236, 240, 244))
    # card sub-area in the middle of the ROI
    cx0, cy0 = roi["x"] + 110, roi["y"] + 24
    cx1, cy1 = roi["x"] + roi["w"] - 110, roi["y"] + 90
    b.fill_rect(cx0, cy0, cx1, cy1, (26, 30, 38))
    _draw_lane_cells_inside(b, cx0, cy0, cx1, cy1,
                            ["left", "straight", "straight", "right"],
                            ["optional", "highlight", "optional", "optional"])
    return b.frame(seq=seq)


def build_lane_dual_bg_frame(seq=1):
    """ROI border spans a dark card area (65%) and a bright backdrop (35%):
    dualBg accepts both as background so the arrow strip stays foreground."""
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = roi_px("laneFullCard")
    split_x = roi["x"] + int(roi["w"] * 0.65)
    b.fill_rect(roi["x"], roi["y"], split_x, roi["y"] + roi["h"], (18, 22, 28))
    b.fill_rect(split_x, roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (176, 220, 240))
    _draw_lane_cells_inside(b, roi["x"] + 20, roi["y"] + 20, split_x - 12, roi["y"] + roi["h"] - 20,
                            ["left", "straight", "right"],
                            ["optional", "highlight", "optional"],
                            cell_w=40, cell_h=40)
    return b.frame(seq=seq)


def build_lane_split_clip_frame(seam_x=1000, seq=1):
    """Split layout where the S3 lane card sits in the left pane and the right
    pane is bright; clipToSeam keeps the ROI/analysis left of seam-8."""
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    b.fill_rect(0, 0, seam_x, _H, (18, 22, 28))
    b.fill_rect(seam_x, 0, _W, _H, (86, 92, 100))
    roi = roi_px("laneSplitTopCenter")
    # card only in the left pane (does not cross the seam)
    cx0, cy0 = max(roi["x"], 280), roi["y"]
    cx1, cy1 = seam_x - 12, roi["y"] + roi["h"]
    b.fill_rect(cx0, cy0, cx1, cy1, (26, 30, 38))
    _draw_lane_cells_inside(b, cx0, cy0, cx1, cy1,
                            ["left", "straight", "straight", "right"],
                            ["optional", "highlight", "optional", "optional"])
    return b.frame(seq=seq)


def build_lane_all_horizontal_lines_frame(seq=1):
    """Negative: foreground is only long bright horizontal lines (rim rows)."""
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = roi_px("laneFullCard")
    for off in range(8, roi["h"] - 8, 6):
        b.fill_rect(roi["x"] + 8, roi["y"] + off, roi["x"] + roi["w"] - 8, roi["y"] + off + 3, (240, 244, 248))
    return b.frame(seq=seq)


def _carwith_arrow_inside(kind, px, py, stem=4.8, head_half=10.0, head_len=9.0):
    """CarWith-style lane arrow geometry in normalised 24x24 arrow space."""
    if kind == "straight":
        if 0.5 <= py <= 0.5 + head_len:
            t = (py - 0.5) / head_len
            if abs(px - 12.0) <= head_half * t:
                return True
        return 0.5 + head_len <= py <= 23.5 and abs(px - 12.0) <= stem / 2.0
    if kind == "left":
        if 8.8 <= py <= 23.5 and abs(px - 21.0) <= stem / 2.0:
            return True
        if 8.8 - stem / 2.0 <= py <= 8.8 + stem / 2.0 and 9.0 <= px <= 21.0 + stem / 2.0:
            return True
        if 0.5 <= px <= 0.5 + head_len:
            t = (px - 0.5) / head_len
            return abs(py - 8.8) <= head_half * t
        return False
    if kind == "right":
        if 8.8 <= py <= 23.5 and abs(px - 3.0) <= stem / 2.0:
            return True
        if 8.8 - stem / 2.0 <= py <= 8.8 + stem / 2.0 and 3.0 - stem / 2.0 <= px <= 15.0:
            return True
        if 23.5 - head_len <= px <= 23.5:
            t = (23.5 - px) / head_len
            return abs(py - 8.8) <= head_half * t
        return False
    return False


def draw_carwith_arrow(builder, kind, x0, y0, x1, y1, rgb, edge_rgb=(146, 160, 176), supers=3):
    """Draw a CarWith-style arrow: thick 6-7 px stem, wide round head, AA grey edge."""
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)
    for py in range(y0, y1):
        for px in range(x0, x1):
            cnt = 0
            for sy in range(supers):
                for sx in range(supers):
                    u = (px - x0 + (sx + 0.5) / supers) * 24.0 / bw
                    v = (py - y0 + (sy + 0.5) / supers) * 24.0 / bh
                    if _carwith_arrow_inside(kind, u, v):
                        cnt += 1
            cov = cnt / float(supers * supers)
            if cov >= 0.5:
                builder.set_pixel(px, py, rgb)
            elif cov > 0.05:
                builder.set_pixel(px, py, edge_rgb)


def build_carwith_arrow_frame(kinds=("straight", "left", "right"), colors=None, seq=1):
    """CarWith-style lane strip (real-stroke arrows with AA grey edges)."""
    n = len(kinds)
    cols = _cell_colors(n, colors if colors is not None else ["highlight", "optional", "optional"])
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = roi_px("laneFullCard")
    b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
    cell_w = 48
    cell_h = 48
    strip_w = n * cell_w
    sx0 = roi["x"] + (roi["w"] - strip_w) // 2
    sy0 = roi["y"] + (roi["h"] - cell_h) // 2
    sep_color = (95, 104, 116)
    for i in range(n + 1):
        b.fill_vline(sx0 + i * cell_w - 1, sy0 - 6, sy0 + cell_h + 6, 2, sep_color)
    for i, kind in enumerate(kinds):
        cx0 = sx0 + i * cell_w + 7
        cx1 = sx0 + (i + 1) * cell_w - 7
        cy0 = sy0 + 4
        cy1 = sy0 + cell_h - 4
        draw_carwith_arrow(b, kind, cx0, cy0, cx1, cy1, cols[i])
    return b.frame(seq=seq)


def build_road_spray_frame(seq=1):
    # split layout with no lane strip in either split ROI; sprayed arrow outside
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    b.fill_rect(1464, 0, _W, _H, (80, 86, 94))
    b.draw_template("straight", 480, 430, 700, 500, (235, 238, 240))
    return b.frame(seq=seq)


def build_wide_spray_frame(seq=1):
    # split layout; laneSplitTopCenter ROI blank, a wide arrow only inside the
    # right part of the wide ROI (no separators / equal spans) -> must reject
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    b.fill_rect(1464, 0, _W, _H, (80, 86, 94))
    wide = roi_px("laneSplitTopWide")
    b.fill_rect(wide["x"], wide["y"], wide["x"] + wide["w"], wide["y"] + wide["h"], (26, 30, 38))
    b.draw_template("straight", 1150, 50, 1290, 140, (240, 244, 248))
    return b.frame(seq=seq)


def build_cover_menu_frame(seq=1):
    # busy bright "photo/menu" content inside the full lane ROI
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = roi_px("laneFullCard")
    b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (190, 120, 60))
    for i in range(0, roi["w"], 24):
        b.fill_rect(roi["x"] + i, roi["y"] + 8, roi["x"] + i + 12, roi["y"] + roi["h"] - 8,
                    (230, 210, 90) if (i // 24) % 2 == 0 else (40, 90, 170))
    return b.frame(seq=seq)


def build_limit_circle_frame(seq=1):
    # speed-limit circle style white ring inside the full lane ROI (not a lane row)
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = roi_px("laneFullCard")
    b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 30, 38))
    cx = roi["x"] + roi["w"] // 2
    cy = roi["y"] + roi["h"] // 2
    r = 34
    for deg in range(0, 360, 2):
        import math
        x = int(cx + math.cos(math.radians(deg)) * r)
        y = int(cy + math.sin(math.radians(deg)) * r)
        b.fill_rect(x - 4, y - 4, x + 4, y + 4, (240, 240, 240))
    b.fill_rect(cx - 12, cy - 10, cx + 12, cy + 10, (240, 240, 240))
    return b.frame(seq=seq)


def build_light_card_frame(seq=1):
    # light card background: classify as light, but dark arrows are not bright
    return build_lane_frame(layout="full", card_bg=(226, 229, 233), bg=(240, 240, 240),
                            kinds=["straight", "straight"], colors=["blocked", "blocked"], seq=seq)


def build_colored_card_frame(seq=1):
    # blue-ish card background (S4 non-nav colour class branch; not displayed)
    return build_lane_frame(layout="full", card_bg=(55, 105, 160), bg=(20, 24, 30),
                            kinds=["straight", "straight"], colors=["white", "white"], seq=seq)


# ---------- screen-gate fixtures (mock CarWith / wrong screens, no screenshots) ----------

def build_carwith_like_frame(seq=1):
    """Dark-blue mock of a CarWith map screen: bright left dock + colourful map."""
    b = FrameBuilder(_W, _H, "bgra32", (40, 120, 190))
    b.fill_rect(0, 0, 82, _H, (150, 190, 230))
    for y in range(40, _H - 20, 90):
        b.fill_rect(20, y, 62, y + 50, (200, 220, 240))
    for y in range(0, _H, 60):
        for x in range(90, _W, 120):
            mod = (x // 120 + y // 60) % 3
            col = (60, 160, 70) if mod == 0 else ((40, 90, 190) if mod == 1 else (200, 150, 40))
            b.fill_rect(x, y, x + 100, y + 50, col)
    return b.frame(seq=seq)


def build_wrong_applist_frame(seq=1):
    """Near-greyscale app-list UI (wrong screen, like the 041852 calib dump)."""
    b = FrameBuilder(_W, _H, "bgra32", (14, 14, 16))
    b.fill_rect(0, 0, 96, _H, (24, 24, 26))
    for row in range(4):
        for col in range(6):
            x = 220 + col * 250
            y = 140 + row * 140
            b.fill_rect(x, y, x + 120, y + 80, (70, 70, 72))
            b.fill_rect(x + 20, y + 20, x + 80, y + 60, (150, 150, 152))
    return b.frame(seq=seq)


def build_wrong_parking_frame(seq=1):
    """Low-saturation camera / 360 parking UI (wrong screen, like 043940)."""
    b = FrameBuilder(_W, _H, "bgra32", (88, 94, 84))
    b.fill_rect(0, 0, 90, _H, (30, 30, 32))
    for y in range(0, _H, 120):
        b.fill_rect(300, y, 1500, y + 80, (120, 110, 80))
    b.fill_rect(700, 200, 1100, 500, (140, 132, 100))
    return b.frame(seq=seq)


def build_speckle_eta_frame(seq=1):
    """Correct-screen dark frame whose ETA ROI holds speckle noise (not text)."""
    import random
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = eta_roi_px("F-full")
    b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], (26, 28, 34))
    rnd = random.Random(7)
    for y in range(roi["y"], roi["y"] + roi["h"], 2):
        for x in range(roi["x"], roi["x"] + roi["w"], 2):
            v = rnd.choice([30, 40, 230, 250, 20])
            b.fill_rect(x, y, x + 2, y + 2, (v, v, v))
    return b.frame(seq=seq)


# ---------- ETA fixtures (rendered from the bundled templates) ----------

ETA_TEMPLATES_PATH = VISION_DIR / "eta_templates.json"
_ETA_TEMPLATES = None


def eta_templates():
    global _ETA_TEMPLATES
    if _ETA_TEMPLATES is None:
        import base64
        doc = __import__("json").loads(ETA_TEMPLATES_PATH.read_text(encoding="utf-8"))
        _ETA_TEMPLATES = {ch: base64.b64decode(b64) for ch, b64 in doc["templates"].items()}
    return _ETA_TEMPLATES


def eta_roi_px(name, w=_W, h=_H):
    data = vision_rois.load_rois(str(VISION_DIR / "eta_rois.json"), None)
    for r in data["rois"]:
        if r["name"] == name:
            return vision_rois.pct_rect_to_px(r, w, h)
    raise KeyError(name)


def draw_eta_text(builder, x, y, text, fg=(240, 244, 248), bg=(20, 22, 26), scale=1, spacing=5, space=10,
                  prefix=None):
    """Draw template text; returns (end_x, recognized-glyph map)."""
    tpls = eta_templates()
    pen = x
    drawn = []
    for ch in text:
        if ch == " ":
            pen += space
            continue
        data = tpls.get(ch)
        if data is None:
            drawn.append((ch, pen, False))
            pen += 16 * scale + spacing
            continue
        for ty in range(24):
            for tx in range(16):
                a = data[ty * 16 + tx] / 255.0
                if a <= 0.004:
                    continue
                r = int(round(bg[0] * (1 - a) + fg[0] * a))
                g = int(round(bg[1] * (1 - a) + fg[1] * a))
                b = int(round(bg[2] * (1 - a) + fg[2] * a))
                for sy in range(scale):
                    for sx in range(scale):
                        builder.set_pixel(pen + tx * scale + sx, y + ty * scale + sy, (r, g, b))
        drawn.append((ch, pen, True))
        pen += 16 * scale + spacing
    return pen, drawn


def build_eta_full_frame(line1="13分钟 8.6公里", line2="下午1:02到达", seq=1,
                         fg=(240, 244, 248), bg=(20, 22, 26), roi_bg=(26, 28, 34),
                         hide_line2=False, obscure=None, scale=1):
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = eta_roi_px("F-full")
    if roi_bg is not None:
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], roi_bg)
    x0 = roi["x"] + 16
    draw_eta_text(b, x0, roi["y"] + 14, line1, fg=fg, bg=bg, scale=scale)
    if not hide_line2:
        draw_eta_text(b, x0, roi["y"] + 66, line2, fg=fg, bg=bg, scale=scale)
    if obscure is not None:
        ox, oy, ow, oh = obscure
        b.fill_rect(ox, oy, ox + ow, oy + oh, bg)
    return b.frame(seq=seq, capture_ms=120)


def build_eta_split_frame(groups=("8.5公里", "13分钟", "下午1:03到达"), seq=1,
                          fg=(240, 244, 248), bg=(20, 22, 26), roi_bg=(26, 28, 34),
                          group_x=None):
    b = FrameBuilder(_W, _H, "bgra32", (18, 22, 28))
    roi = eta_roi_px("F-split")
    if roi_bg is not None:
        b.fill_rect(roi["x"], roi["y"], roi["x"] + roi["w"], roi["y"] + roi["h"], roi_bg)
    y = roi["y"] + 20
    if group_x is None:
        group_x = [roi["x"] + 40, roi["x"] + 430, roi["x"] + 780]
    for gx, text in zip(group_x, groups):
        draw_eta_text(b, gx, y, text, fg=fg, bg=bg)
    return b.frame(seq=seq, capture_ms=120)

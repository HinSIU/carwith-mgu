'use strict';

/**
 * HUD maneuver icon v5: pure-geometry bold line arrows on a 112x112 baseline.
 *
 * Four colour tokens only (C_WHITE / C_ACCENT / C_BLUE_DIM@65% / C_OUTLINE@94%),
 * no gradients, no shadows, no glow, no backdrop card. Geometry values follow
 * docs/hud-design-v5-icons-simple.svg (centre-line coordinates, origin top-left).
 *
 * Node 8.16.2 / ES2017 only.
 */

const util = require('./hud_util.js');

const BASE = 112;
const W_MAIN_BASE = 8.0;
const W_MAIN_MIN = 3.0;
const W_SEC_BASE = 6.0;
const W_SEC_MIN = 2.6;
const HALO_BASE = 1.8;
const HALO_MIN = 1.3;
const HEAD_D = 15;
const HEAD_HALF = 20;
const HEAD_D_RB = 11;
const HEAD_HALF_RB = 14;
const HUD_ICON_DETAIL_MIN_PX = 48;

const RB_CX = 56;
const RB_CY = 56;
const RB_R = 26;
const RB_ENTRY_FROM = [56, 98];
const RB_ENTRY_TO = [56, 82];
const RB_FONT_BASE = 30;
const RB_FONT_MIN = 12;
const UNKNOWN_FONT_BASE = 64;

const TARGET_POS = [56, 16];
const TARGET_R = 4.2;

const C_WHITE = [242, 246, 251, 255];          // #F2F6FB
const C_ACCENT = [255, 154, 74, 255];          // #FF9A4A
const C_BLUE_DIM = [142, 166, 191, 166];       // #8EA6BF @65%
const C_OUTLINE = [2, 6, 12, 240];             // #02060C @94%

const SOLID_TOKENS = {
    C_WHITE: C_WHITE,
    C_ACCENT: C_ACCENT,
    C_BLUE_DIM: C_BLUE_DIM,
    C_OUTLINE: C_OUTLINE,
};

function getIconMetrics(size) {
    const s = size / BASE;
    return {
        size: size,
        s: s,
        wMain: Math.max(W_MAIN_MIN, W_MAIN_BASE * s),
        wSec: Math.max(W_SEC_MIN, W_SEC_BASE * s),
        halo: Math.max(HALO_MIN, HALO_BASE * s),
        headD: HEAD_D * s,
        headHalf: HEAD_HALF * s,
        headDRb: HEAD_D_RB * s,
        headHalfRb: HEAD_HALF_RB * s,
        detail: size >= HUD_ICON_DETAIL_MIN_PX,
        rbFont: Math.max(RB_FONT_MIN, RB_FONT_BASE * s),
        unknownFont: UNKNOWN_FONT_BASE * s,
        targetR: TARGET_R * s,
        roundaboutR: RB_R * s,
    };
}

/* ---------- geometry specs (base 112 coordinates) ---------- */

function poly(pts) { return { type: 'poly', pts: pts }; }
function arc(cx, cy, r, a0, a1) { return { type: 'arc', cx: cx, cy: cy, r: r, a0: a0, a1: a1 }; }

function makeRawSpecs() {
    const specs = {};
    specs.straight = {
        split: false,
        main: [poly([[56, 94], [56, 28]])],
        head: { P: [56, 28], t: [0, -1], k: 'normal' },
        aux: [],
    };
    specs.slight_left = {
        split: true,
        main: [poly([[56, 94], [56, 64], [38, 38]])],
        head: { P: [38, 38], t: [-0.569, -0.822], k: 'normal' },
        aux: [],
    };
    specs.left = {
        split: true,
        main: [poly([[68, 94], [68, 56], [36, 56]])],
        head: { P: [36, 56], t: [-1, 0], k: 'normal' },
        aux: [],
    };
    specs.sharp_left = {
        split: true,
        main: [poly([[76, 92], [76, 62], [34, 84]])],
        head: { P: [34, 84], t: [-0.886, 0.464], k: 'normal' },
        aux: [],
    };
    specs.uturn_left = {
        split: true,
        main: [
            poly([[72, 90], [72, 46]]),
            arc(56, 46, 16, 0, -Math.PI),
            poly([[40, 46], [40, 74]]),
        ],
        head: { P: [40, 74], t: [0, 1], k: 'normal' },
        aux: [],
    };
    specs.keep_left = {
        split: false,
        main: [poly([[52, 94], [52, 62], [36, 32]])],
        head: { P: [36, 32], t: [-0.471, -0.882], k: 'normal' },
        aux: [poly([[52, 62], [80, 44]])],
    };
    specs.roundabout = {
        split: true,
        roundabout: true,
        main: [],
        head: null,
        aux: [],
    };
    specs.ramp_right = {
        split: true,
        main: [poly([[44, 94], [44, 64], [82, 38]])],
        head: { P: [82, 38], t: [0.825, -0.565], k: 'normal' },
        aux: [poly([[44, 64], [44, 26]])],
    };
    specs.merge = {
        split: true,
        main: [poly([[56, 64], [56, 26]])],
        head: { P: [56, 26], t: [0, -1], k: 'normal' },
        aux: [],
        whiteLines: [poly([[30, 94], [30, 72], [56, 60]]), poly([[82, 94], [82, 72], [56, 60]])],
    };
    specs.fork = {
        split: true,
        main: [poly([[56, 94], [56, 66], [78, 34]])],
        head: { P: [78, 34], t: [0.566, -0.824], k: 'normal' },
        aux: [poly([[56, 66], [34, 34]])],
    };
    specs.destination = {
        split: false,
        main: [destinationPath()],
        head: null,
        aux: [],
        destination: true,
    };
    specs.unknown = {
        split: false,
        unknown: true,
        main: [],
        head: null,
        aux: [],
    };
    return specs;
}

function destinationPath() {
    // Pin: circle centre (56,40) r=20 from 145 deg to 395 deg (step 10 deg),
    // then tip (56,92), closed. Stroke only with W_MAIN, round caps/joins.
    const pts = [];
    for (let deg = 145; deg <= 395; deg += 10) {
        const a = deg * Math.PI / 180;
        pts.push([56 + Math.cos(a) * 20, 40 + Math.sin(a) * 20]);
    }
    pts.push([56, 92]);
    return { type: 'pin', pts: pts };
}

function mirrorPoint(p) {
    return [BASE - p[0], p[1]];
}

function mirrorOp(op) {
    if (op.type === 'arc') {
        return { type: 'arc', cx: BASE - op.cx, cy: op.cy, r: op.r, a0: Math.PI - op.a0, a1: Math.PI - op.a1 };
    }
    return { type: op.type, pts: op.pts.map(mirrorPoint) };
}

function mirrorSpec(src) {
    const out = {
        split: src.split,
        main: src.main.map(mirrorOp),
        head: src.head ? {
            P: mirrorPoint(src.head.P),
            t: [-src.head.t[0], src.head.t[1]],
            k: src.head.k,
        } : null,
        aux: (src.aux || []).map(mirrorOp),
        whiteLines: (src.whiteLines || []).map(mirrorOp),
    };
    if (src.roundabout) out.roundabout = true;
    if (src.destination) out.destination = true;
    if (src.unknown) out.unknown = true;
    return out;
}

function computeShoulders(head, k) {
    const d = k === 'rb' ? HEAD_D_RB : HEAD_D;
    const h = k === 'rb' ? HEAD_HALF_RB : HEAD_HALF;
    const tx = head.t[0], ty = head.t[1];
    const nx = -ty, ny = tx;
    return {
        minus: [head.P[0] - d * tx - h * nx, head.P[1] - d * ty - h * ny],
        plus: [head.P[0] - d * tx + h * nx, head.P[1] - d * ty + h * ny],
    };
}

const MIRROR_PAIRS = {
    slight_left: 'slight_right',
    slight_right: 'slight_left',
    left: 'right',
    right: 'left',
    sharp_left: 'sharp_right',
    sharp_right: 'sharp_left',
    uturn_left: 'uturn_right',
    uturn_right: 'uturn_left',
    keep_left: 'keep_right',
    keep_right: 'keep_left',
    ramp_right: 'ramp_left',
    ramp_left: 'ramp_right',
    fork: 'fork_left',
    fork_left: 'fork',
};

function mirrorKind(kind) {
    return MIRROR_PAIRS[kind] || kind;
}

function buildSpecTable() {
    const raw = makeRawSpecs();
    const table = {};
    const names = Object.keys(raw);
    for (let i = 0; i < names.length; i++) {
        const kind = names[i];
        const spec = raw[kind];
        const resolved = {
            kind: kind,
            split: !!spec.split,
            mirrorOf: null,
            roundabout: !!spec.roundabout,
            destination: !!spec.destination,
            unknown: !!spec.unknown,
            main: spec.main,
            head: spec.head || null,
            aux: spec.aux || [],
            whiteLines: spec.whiteLines || [],
            shoulders: spec.head ? computeShoulders(spec.head, spec.head.k) : null,
        };
        table[kind] = resolved;
    }
    // Mirrored variants are generated from their left/default source.
    const mirrorList = [
        ['slight_right', 'slight_left'], ['right', 'left'], ['sharp_right', 'sharp_left'],
        ['uturn_right', 'uturn_left'], ['keep_right', 'keep_left'],
        ['ramp_left', 'ramp_right'], ['fork_left', 'fork'],
    ];
    for (let i = 0; i < mirrorList.length; i++) {
        const kind = mirrorList[i][0], srcKind = mirrorList[i][1];
        const ms = mirrorSpec(table[srcKind]);
        table[kind] = {
            kind: kind,
            split: ms.split,
            mirrorOf: srcKind,
            roundabout: !!ms.roundabout,
            destination: !!ms.destination,
            unknown: !!ms.unknown,
            main: ms.main,
            head: ms.head,
            aux: ms.aux,
            whiteLines: ms.whiteLines,
            shoulders: ms.head ? computeShoulders(ms.head, ms.head.k) : null,
        };
    }
    return table;
}

const MANEUVER_ICON_SPEC = buildSpecTable();

const ROUNDABOUT_EXITS = {
    1: { e: 1, deg: 90, E: [82, 56], T: [92, 56], t: [1, 0], shoulders: computeShoulders({ P: [92, 56], t: [1, 0] }, 'rb') },
    2: { e: 2, deg: 180, E: [56, 30], T: [56, 20], t: [0, -1], shoulders: computeShoulders({ P: [56, 20], t: [0, -1] }, 'rb') },
    3: { e: 3, deg: 270, E: [30, 56], T: [20, 56], t: [-1, 0], shoulders: computeShoulders({ P: [20, 56], t: [-1, 0] }, 'rb') },
    4: { e: 4, deg: 360, E: null, T: null, t: null, shoulders: null, closed: true },
};

/* ---------- raster helpers using the IconCanvas protocol ---------- */

function mapPoints(pts, ox, oy, s, trim) {
    const out = [];
    const c = 56;
    for (let i = 0; i < pts.length; i++) {
        let bx = pts[i][0], by = pts[i][1];
        if (trim && trim !== 1) {
            bx = c + (bx - c) * trim;
            by = c + (by - c) * trim;
        }
        out.push([ox + bx * s, oy + by * s]);
    }
    return out;
}

function opPoints(op, ox, oy, s, trim, cTrim) {
    if (op.type === 'arc') {
        const cx = cTrim && cTrim !== 1 ? 56 + (op.cx - 56) * cTrim : op.cx;
        const cy = cTrim && cTrim !== 1 ? 56 + (op.cy - 56) * cTrim : op.cy;
        const r = op.r * (cTrim || 1);
        const pts = [];
        const steps = Math.max(6, Math.ceil(Math.abs(op.a1 - op.a0) * r / 2));
        for (let i = 0; i <= steps; i++) {
            const a = op.a0 + (op.a1 - op.a0) * (i / steps);
            pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
        }
        return mapPoints(pts, ox, oy, s, null);
    }
    return mapPoints(op.pts, ox, oy, s, trim);
}

function headPolyline(head, ox, oy, s, trim, kOverride, cTrim) {
    if (!head) return null;
    const k = kOverride || head.k || 'normal';
    const d = k === 'rb' ? HEAD_D_RB : HEAD_D;
    const h = k === 'rb' ? HEAD_HALF_RB : HEAD_HALF;
    const tx = head.t[0], ty = head.t[1];
    const nx = -ty, ny = tx;
    const P = head.P;
    const sm = [P[0] - d * tx - h * nx, P[1] - d * ty - h * ny];
    const sp = [P[0] - d * tx + h * nx, P[1] - d * ty + h * ny];
    return mapPoints([sm, P, sp], ox, oy, s, trim || cTrim);
}

function drawPolylineHaloed(ctx, pts, width, color, halo, closed) {
    if (halo > 0) ctx.polyline(pts, width + 2 * halo, C_OUTLINE, closed);
    ctx.polyline(pts, width, color, closed);
}

function drawStep(ctx, ops, head, ox, oy, s, width, color, halo, trim, opts) {
    const cTrim = opts && opts.closedTrim ? trim : 1;
    const polys = [];
    for (let i = 0; i < ops.length; i++) {
        const op = ops[i];
        if (op.type === 'pin') {
            const pts = mapPoints(op.pts, ox, oy, s, trim || cTrim);
            polys.push({ pts: pts, closed: true, pin: true });
        } else if (op.type === 'arc') {
            polys.push({ pts: opPoints(op, ox, oy, s, trim, cTrim), closed: false, arcSplit: true });
        } else {
            polys.push({ pts: mapPoints(op.pts, ox, oy, s, trim || cTrim), closed: false });
        }
    }
    // For paint-order we must draw halo pass first for every op, then color.
    // Arc endpoints in multi-op shapes (uturn) need round joins, which each
    // polyline already produces with round caps.
    for (let i = 0; i < polys.length; i++) {
        const p = polys[i];
        if (halo > 0) ctx.polyline(p.pts, width + 2 * halo, C_OUTLINE, p.closed);
    }
    if (head) {
        const hp = headPolyline(head, ox, oy, s, trim, opts && opts.headKind, cTrim);
        if (halo > 0) ctx.polyline(hp, width + 2 * halo, C_OUTLINE, false);
    }
    for (let i = 0; i < polys.length; i++) {
        const p = polys[i];
        ctx.polyline(p.pts, width, color, p.closed);
    }
    if (head) {
        const hp = headPolyline(head, ox, oy, s, trim, opts && opts.headKind, cTrim);
        ctx.polyline(hp, width, color, false);
    }
}

function drawTarget(ctx, ox, oy, s, m, color) {
    const cx = ox + TARGET_POS[0] * s;
    const cy = oy + TARGET_POS[1] * s;
    ctx.fillCircle(cx, cy, TARGET_R * s + m.halo, C_OUTLINE);
    ctx.fillCircle(cx, cy, TARGET_R * s, color || C_ACCENT);
}

function drawTextCentered(ctx, font, text, cx, centerY, fontPx, color, halo, bold) {
    if (!font) return;
    const w = util.textWidth(font, text, fontPx);
    const x = cx - w / 2;
    const baseline = centerY + 0.36 * fontPx;
    ctx.drawOutlinedText(font, text, x, baseline, 0, fontPx, color, 'left', bold, C_OUTLINE, Math.max(1, Math.round(halo)));
}

/* ---------- roundabout ---------- */

function rbParamPoints(phiFromDeg, phiToDeg) {
    const pts = [];
    const steps = Math.max(4, Math.ceil(Math.abs(phiToDeg - phiFromDeg) / 5));
    for (let i = 0; i <= steps; i++) {
        const deg = phiFromDeg + (phiToDeg - phiFromDeg) * (i / steps);
        const phi = deg * Math.PI / 180;
        pts.push([RB_CX + RB_R * Math.sin(phi), RB_CY + RB_R * Math.cos(phi)]);
    }
    return pts;
}

function roundaboutExitValue(opts) {
    const raw = opts && opts.roundaboutExit;
    const e = typeof raw === 'number' ? raw : Number(raw);
    if (opts && typeof raw === 'number' && Number.isInteger(raw) && raw >= 1 && raw <= 4) return raw;
    if (typeof raw === 'string' && /^[1-4]$/.test(raw)) return Number(raw);
    return 0;
}

function drawRoundabout(ctx, x, y, size, opts) {
    opts = opts || {};
    const m = getIconMetrics(size);
    const s = m.s;
    const variant = opts.variant || 'action';
    const mainColor = variant === 'preview' ? C_WHITE : C_ACCENT;
    const e = roundaboutExitValue(opts);
    const ox = x, oy = y;

    // ① aux: un-travelled full base ring C_BLUE_DIM, width W_MAIN
    const ring = [];
    const ringSteps = 60;
    for (let i = 0; i <= ringSteps; i++) {
        const phi = (i / ringSteps) * Math.PI * 2;
        ring.push([ox + (RB_CX + RB_R * Math.sin(phi)) * s, oy + (RB_CY + RB_R * Math.cos(phi)) * s]);
    }
    ctx.polyline(ring, m.wMain + 2 * m.halo, C_OUTLINE);
    ctx.polyline(ring, m.wMain, C_BLUE_DIM);

    // ② main: entry line (white) + travelled arc/exit (mainColor)
    const entry = mapPoints([RB_ENTRY_FROM, RB_ENTRY_TO], ox, oy, s, null);
    let travelled = null;
    let exitLine = null;
    let exitHead = null;
    if (e >= 1 && e <= 4) {
        const ex = ROUNDABOUT_EXITS[e];
        travelled = mapPoints(rbParamPoints(0, ex.deg), ox, oy, s, null);
        if (e !== 4) {
            exitLine = mapPoints([ex.E, ex.T], ox, oy, s, null);
            exitHead = headPolyline({ P: ex.T, t: ex.t, k: 'rb' }, ox, oy, s, null, null, 1);
        }
    }
    // Deferred halo-then-color passes for the main step.
    const mainSegs = [{ pts: entry, color: C_WHITE }];
    if (travelled) mainSegs.push({ pts: travelled, color: mainColor });
    if (exitLine) mainSegs.push({ pts: exitLine, color: mainColor });
    for (let i = 0; i < mainSegs.length; i++) ctx.polyline(mainSegs[i].pts, m.wMain + 2 * m.halo, C_OUTLINE);
    if (exitHead) ctx.polyline(exitHead, m.wMain + 2 * m.halo, C_OUTLINE);
    for (let i = 0; i < mainSegs.length; i++) ctx.polyline(mainSegs[i].pts, m.wMain, mainSegs[i].color);
    if (exitHead) ctx.polyline(exitHead, m.wMain, mainColor);

    // ③ digital badge (1..4): white bold max(12, 30*s), always upright.
    if (e >= 1 && e <= 4 && opts.font) {
        drawTextCentered(ctx, opts.font, String(e), ox + RB_CX * s, oy + RB_CY * s, m.rbFont, C_WHITE, m.halo, true);
    }
}

/* ---------- unknown ---------- */

function imageToSilhouette(image, color) {
    const out = Buffer.alloc(image.rgba.length);
    for (let i = 0; i < image.rgba.length; i += 4) {
        const a = image.rgba[i + 3];
        out[i] = color[0]; out[i + 1] = color[1]; out[i + 2] = color[2];
        out[i + 3] = Math.round(a * (color[3] / 255));
    }
    return { w: image.w, h: image.h, rgba: out };
}

function drawUnknown(ctx, x, y, size, opts) {
    opts = opts || {};
    const m = getIconMetrics(size);
    const s = m.s;
    const img = opts.navIcon;
    if (img && img.w > 0 && img.h > 0 && img.rgba && img.rgba.length >= img.w * img.h * 4) {
        // L0: original image, contain fit, 2px dark halo outline (no redraw/colour change).
        const outline = Math.max(2, Math.round(m.halo));
        const box = size - outline * 2;
        const scale = Math.min(box / img.w, box / img.h);
        const dw = Math.max(1, Math.round(img.w * scale));
        const dh = Math.max(1, Math.round(img.h * scale));
        const dx = Math.round(x + (size - dw) / 2);
        const dy = Math.round(y + (size - dh) / 2);
        const sil = imageToSilhouette(img, C_OUTLINE);
        const dirs = [[-1, 0], [1, 0], [0, -1], [0, 1], [-1, -1], [1, -1], [-1, 1], [1, 1]];
        for (let i = 0; i < dirs.length; i++) {
            const ox = dirs[i][0] * outline, oy = dirs[i][1] * outline;
            ctx.drawImage(sil, dx + ox, dy + oy, dw, dh, 1);
        }
        ctx.drawImage(img, dx, dy, dw, dh, 1);
        return { level: 'L0' };
    }
    // L1: single white '?', 64s px, centred at (56,56), baseline 56s+0.36*font.
    if (opts.font) {
        drawTextCentered(ctx, opts.font, '?', x + 56 * s, y + 56 * s, m.unknownFont, C_WHITE, m.halo, true);
    }
    return { level: 'L1' };
}

/* ---------- main entry ---------- */

function drawManeuverIcon(ctx, kind, x, y, size, opts) {
    opts = opts || {};
    if (!MANEUVER_ICON_SPEC[kind]) kind = 'unknown';
    if (kind === 'unknown') {
        drawUnknown(ctx, x, y, size, opts);
        return;
    }
    if (kind === 'roundabout') {
        drawRoundabout(ctx, x, y, size, opts);
        return;
    }
    const variant = opts.variant || 'action';
    const m = getIconMetrics(size);
    const s = m.s;
    const mainColor = opts.mainColor || (variant === 'action' ? C_ACCENT : C_WHITE);
    const headColor = opts.headColor || mainColor;
    const auxColor = opts.auxColor || C_BLUE_DIM;

    if (variant === 'approach') {
        // approach is always the straight recipe, 0.96 inner inset, white,
        // with the orange target dot at (56,16) r=4.2 (size>=48 only).
        const straight = MANEUVER_ICON_SPEC.straight;
        const trim = 0.96;
        const shaft = headPolyline(straight.head, x, y, s, trim, null, 1);
        // For inset straight, the main polyline is the shaft plus the V head.
        const shaftPts = mapPoints(straight.main[0].pts, x, y, s, trim);
        if (m.halo > 0) {
            ctx.polyline(shaftPts, m.wMain + 2 * m.halo, C_OUTLINE);
            ctx.polyline(shaft, m.wMain + 2 * m.halo, C_OUTLINE);
        }
        ctx.polyline(shaftPts, m.wMain, C_WHITE);
        ctx.polyline(shaft, m.wMain, C_WHITE);
        if (m.detail) drawTarget(ctx, x, y, s, m, C_ACCENT);
        return;
    }

    const spec = MANEUVER_ICON_SPEC[kind];
    // ① auxiliary branches (blue-grey, W_SEC); merge inflow lines are white W_MAIN.
    for (let i = 0; i < spec.aux.length; i++) {
        drawStep(ctx, [spec.aux[i]], null, x, y, s, m.wSec, auxColor, m.halo, 1, null);
    }
    for (let i = 0; i < spec.whiteLines.length; i++) {
        drawStep(ctx, [spec.whiteLines[i]], null, x, y, s, m.wMain, C_WHITE, m.halo, 1, null);
    }
    // ② main shape (accent for action, white for preview).
    drawStep(ctx, spec.main, spec.head, x, y, s, m.wMain, mainColor, m.halo, 1, {
        headKind: 'normal',
        mainColor: mainColor,
        headColor: headColor,
    });
    if (spec.head && headColor !== mainColor) {
        // Optional head colour override (used by lane strip: white arrow + orange head).
        const hp = headPolyline(spec.head, x, y, s, 1, 'normal', 1);
        ctx.polyline(hp, m.wMain, headColor);
    }
}

function drawIcon(ctx, kind, x, y, size, opts) {
    return drawManeuverIcon(ctx, kind, x, y, size, opts);
}

module.exports = {
    BASE: BASE,
    HUD_ICON_DETAIL_MIN_PX: HUD_ICON_DETAIL_MIN_PX,
    HEAD_D: HEAD_D,
    HEAD_HALF: HEAD_HALF,
    HEAD_D_RB: HEAD_D_RB,
    HEAD_HALF_RB: HEAD_HALF_RB,
    W_MAIN_MIN: W_MAIN_MIN,
    W_SEC_MIN: W_SEC_MIN,
    HALO_MIN: HALO_MIN,
    TARGET_POS: TARGET_POS,
    TARGET_R: TARGET_R,
    C_WHITE: C_WHITE,
    C_ACCENT: C_ACCENT,
    C_BLUE_DIM: C_BLUE_DIM,
    C_OUTLINE: C_OUTLINE,
    SOLID_TOKENS: SOLID_TOKENS,
    ROUNDABOUT_EXITS: ROUNDABOUT_EXITS,
    MANEUVER_ICON_SPEC: MANEUVER_ICON_SPEC,
    mirrorKind: mirrorKind,
    getIconMetrics: getIconMetrics,
    drawManeuverIcon: drawManeuverIcon,
    drawIcon: drawIcon,
    drawUnknown: drawUnknown,
    drawRoundabout: drawRoundabout,
    computeShoulders: computeShoulders,
};

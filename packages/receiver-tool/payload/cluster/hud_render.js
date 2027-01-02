'use strict';

/**
 * HUD pure renderer: state -> layer RGBA buffers + visual key + dirty rects.
 * Node 8.16.2 / ES2017 only.
 */

const util = require('./hud_util.js');
const layout = require('./hud_layout.js');
const stageMod = require('./hud_stage.js');
const icons = require('./hud_icons_simple.js');

const C_WHITE = [242, 246, 251, 255];
const C_ACCENT = [255, 154, 74, 255];
const C_UNIT = [142, 166, 191, 255];
const C_BLUE_DIM = [142, 166, 191, 166];
const C_BLUE_35 = [142, 166, 191, 89];
const C_OUTLINE = [2, 6, 12, 240];
const C_TRACK = [142, 166, 191, 128];
const C_SEP = [142, 166, 191, 102];
const C_ACCENT_12 = [255, 154, 74, 31];

function lanesSigOf(lanes) {
    if (!Array.isArray(lanes) || lanes.length === 0) return '0';
    const parts = [];
    for (let i = 0; i < lanes.length; i++) {
        const l = lanes[i] || {};
        const follows = Array.isArray(l.follows) ? l.follows.join('+') : '';
        const others = Array.isArray(l.others) ? l.others.join('+') : '';
        parts.push([l.info || 'NONE', follows, others, l.hi === true ? 1 : 0].join(':'));
    }
    return String(lanes.length) + '[' + parts.join('|') + ']';
}

function goalHintSigOf(state) {
    const g = state.goalHint;
    if (!g) return '';
    // Distance is tracked by distanceText/progressQ; excluding it from hintSig
    // keeps distance-only updates on the small dirty-rect path. roadName is
    // part of the 随后 copy (v0.11.4), so a road-name change forces a full redraw.
    return [g.kind || '', g.l0 ? 'L0' : '', g.text || '', g.roadName || ''].join(':');
}

function hintSigOf(state) {
    const src = state.hintSource || '';
    if (src === 'goalHint' && state.goalHint) {
        // The goal-hint copy embeds the road name (or the formatted distance as
        // fallback); keep the distance out of hintSig so distance-only changes
        // stay on the small dirty-rect path.
        return 'goalHint|' + (state.goalHint.kind || '') + '|' + (state.goalHint.l0 ? 'L0' : '') +
            '|' + (state.goalHint.text || '') + '|' + (state.goalHint.roadName || '');
    }
    return src + '|' + (state.hintText || '') + '|' + goalHintSigOf(state);
}

function iconL0SigOf(state) {
    return state.iconL0Sig || '';
}

function buildVisualKey(state) {
    const s = state || {};
    const dist = s.distanceInfo || {};
    return [
        s.profile || 'full',
        s.layout || '',
        s.kind || '',
        s.variant || '',
        dist.number !== undefined && dist.number !== null ? dist.number : '',
        dist.unit || '',
        s.actionText || s.label || '',
        s.roadName || '',
        s.hintSource || '',
        hintSigOf(s),
        String(s.progressQ === undefined ? 0 : s.progressQ),
        lanesSigOf(s.lanes),
        iconL0SigOf(s),
        s.roundaboutExit === undefined || s.roundaboutExit === null ? '' : String(s.roundaboutExit),
    ].join('|');
}

/**
 * Dirty rects for a distance/progress-only change, computed from the layout
 * spec of the current layout (v0.11.4: covers L1/L2 distance at their real
 * baselines + progress bar; when the goalHint road name is invalid the
 * distance is also part of the 随后 sub copy / half header, so that copy
 * region is included too). Action-text changes stay on the full-layer path
 * (sameExceptDistance compares actionText/label).
 */
function partialRects(state) {
    const s = state || {};
    const profile = s.profile === 'half' ? 'half' : 'full';
    const layoutName = s.layout || (profile === 'half' ? 'L1h' : 'L1');
    const spec = layout.specFor(profile, layoutName);
    if (!spec) return [];
    const layerRect = profile === 'half' ? layout.HALF_LAYERS.main_h : layout.FULL_LAYERS.main;
    const layerW = layerRect.w;
    const layerH = layerRect.h;
    const rects = [];
    if (spec.distance) {
        const d = spec.distance;
        const x0 = Math.max(0, Math.round(d.x - 140));
        const x1 = Math.min(layerW, d.x + 4);
        const y0 = Math.max(0, Math.round(d.baseline - d.size - 8));
        const y1 = Math.min(layerH, Math.round(d.baseline + Math.ceil(d.size / 5) + 8));
        if (x1 > x0 && y1 > y0) rects.push({ x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
    }
    if (spec.progress) {
        const p = spec.progress;
        rects.push({ x: p.x - 4, y: p.y - 4, w: p.w + 8, h: p.h + 8 });
    }
    const g = s.goalHint;
    const roadValid = !!(g && stageMod.validRoadName(g.roadName || ''));
    const roadSub = !g && s.hintSource === 'roadName' &&
        !!stageMod.validRoadName(s.hintText || s.roadName || '');
    if ((g && s.hintSource === 'goalHint' && !roadValid) || roadSub) {
        if (spec.subCopy) {
            const sc = spec.subCopy;
            const x0 = Math.max(0, Math.round(sc.x - 8));
            const x1 = Math.min(layerW, Math.round(sc.maxRight + 10));
            const y0 = Math.max(0, Math.round(sc.baseline - 30));
            const y1 = Math.min(layerH, Math.round(sc.baseline + 10));
            if (x1 > x0 && y1 > y0) rects.push({ x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
        }
        if (spec.header) {
            rects.push({ x: 0, y: 0, w: layerW, h: 24 });
        }
    }
    return rects;
}

function diffMode(prev, next) {
    if (!prev) return { mode: 'full', rects: [] };
    if (buildVisualKey(prev) === buildVisualKey(next)) return { mode: 'none', rects: [] };
    const sameExceptDistance =
        (prev.profile || 'full') === (next.profile || 'full') &&
        (prev.layout || '') === (next.layout || '') &&
        (prev.kind || '') === (next.kind || '') &&
        (prev.variant || '') === (next.variant || '') &&
        (prev.actionText || prev.label || '') === (next.actionText || next.label || '') &&
        (prev.roadName || '') === (next.roadName || '') &&
        (prev.hintSource || '') === (next.hintSource || '') &&
        hintSigOf(prev) === hintSigOf(next) &&
        lanesSigOf(prev.lanes) === lanesSigOf(next.lanes) &&
        iconL0SigOf(prev) === iconL0SigOf(next) &&
        (prev.roundaboutExit === undefined ? '' : String(prev.roundaboutExit)) ===
        (next.roundaboutExit === undefined ? '' : String(next.roundaboutExit));
    if (sameExceptDistance) {
        const key = (prev.profile || 'full') + ':' + (prev.layout || '');
        if (key === 'full:L1' || key === 'full:L2' || key === 'half:L1h' || key === 'half:L2h') {
            const rects = partialRects(next);
            if (rects.length) return { mode: 'partial', rects: rects };
        }
    }
    return { mode: 'full', rects: [] };
}

/* ---------- drawing helpers ---------- */

function drawOutlinedText(cv, font, text, x, baseline, maxWidth, size, color, align, bold) {
    return cv.drawOutlinedText(font, text, x, baseline, maxWidth, size, color, align, bold, C_OUTLINE, 1);
}

function drawDistance(cv, font, spec, state) {
    const info = state.distanceInfo;
    if (!info || info.number === null || info.number === undefined) return;
    const d = spec.distance;
    const unitSize = d.unitSize || Math.max(16, Math.round(d.size * 0.38));
    const unitW = util.textWidth(font, info.unit, unitSize);
    const numW = util.textWidth(font, info.number, d.size);
    // Whole group right-aligned at spec.distance.x; unit sits 4px after number.
    const unitX = d.x - unitW;
    const numX = unitX - 4 - numW;
    drawOutlinedText(cv, font, info.number, numX, d.baseline, 0, d.size, C_WHITE, 'left', true);
    drawOutlinedText(cv, font, info.unit, unitX, d.baseline, 0, unitSize, C_UNIT, 'left', false);
}

function drawAction(cv, font, spec, state) {
    if (!spec.action) return;
    const text = state.actionText || state.label || '';
    if (!text) return;
    // v0.11.4: unknown action may show the road name here; clamp to the real
    // layer width (half layer is 208 wide, full layer 268).
    const layerW = spec.profile === 'half' ? 208 : 268;
    const maxWidth = Math.max(40, layerW - spec.action.x - 2);
    drawOutlinedText(cv, font, text, spec.action.x, spec.action.baseline, maxWidth, spec.action.size, C_WHITE, 'left', true);
}

function drawProgress(cv, spec, q) {
    if (!spec.progress) return;
    const p = spec.progress;
    cv.fillRoundRect(p.x, p.y, p.w, p.h, 2, C_TRACK);
    const frac = layout.progressFraction(q);
    if (frac > 0) cv.fillRoundRect(p.x, p.y, Math.max(2, Math.round(p.w * frac)), p.h, 2, C_ACCENT);
}

function goalDistanceInfo(state) {
    const g = state.goalHint;
    if (!g) return null;
    if (g.distanceMeters === null || g.distanceMeters === undefined) return null;
    if (state.distanceInfo && state.distanceInfo.meters === g.distanceMeters) return state.distanceInfo;
    return layout.formatDistance(g.distanceMeters, null);
}

function drawSubCopy(cv, font, spec, state) {
    if (!spec.subCopy) return;
    const x0 = spec.subCopy.x;
    const baseline = spec.subCopy.baseline;
    const maxRight = spec.subCopy.maxRight;
    const g = state.goalHint;
    if (!g || state.hintSource !== 'goalHint') {
        // v0.11.5 scheme B: straight/action without goalHint shows the plain road
        // name in the full L1/L2 subCopy slot (small #8EA6BF, left aligned at
        // subCopy.x, no "随后" prefix, shrink 18 -> 16 px then ellipsis).
        if (state.hintSource !== 'roadName') return;
        const plainRoad = stageMod.validRoadName(state.hintText || state.roadName || '');
        if (!plainRoad) return;
        const avail = maxRight - x0;
        if (avail <= 0) return;
        let roadSize = 18;
        if (util.textWidth(font, plainRoad, roadSize) > avail) roadSize = 16;
        drawOutlinedText(cv, font, plainRoad, x0, baseline, avail, roadSize, C_UNIT, 'left', false);
        return;
    }
    const pre = '随后';
    const action = g.text || '';
    const preSize = 18, actionSize = 22;
    const preW = util.textWidth(font, pre, preSize);
    const avail = maxRight - x0;
    let pen = x0;
    const road = stageMod.validRoadName(g.roadName || '');
    if (road) {
        // v0.11.4: valid road name replaces the distance: 随后 + action + road.
        // Keep 随后 + action first; road name drops 18 -> 16 px, then ellipsis.
        const actionMax = Math.max(10, avail - preW - 6);
        const actionText = util.fitText(font, action, actionMax, actionSize);
        const actionW = util.textWidth(font, actionText, actionSize);
        drawOutlinedText(cv, font, pre, pen, baseline, 0, preSize, C_UNIT, 'left', false);
        pen += preW + 6;
        drawOutlinedText(cv, font, actionText, pen, baseline, actionMax, actionSize, C_WHITE, 'left', true);
        pen += actionW + 6;
        const roadMax = maxRight - pen;
        if (roadMax <= 0) return;
        let roadSize = 18;
        if (util.textWidth(font, road, roadSize) > roadMax) roadSize = 16;
        // drawOutlinedText fits/ellipsizes with '…' when maxWidth is exceeded
        drawOutlinedText(cv, font, road, pen, baseline, roadMax, roadSize, C_UNIT, 'left', false);
        return;
    }
    const distInfo = goalDistanceInfo(state);
    const distSize = 18;
    const actionW = util.textWidth(font, action, actionSize);
    const distW = distInfo ? util.textWidth(font, distInfo.text, distSize) : 0;
    let includeDist = distInfo !== null && (preW + 6 + actionW + 6 + distW) <= avail;
    let actionMax = Math.max(10, avail - preW - 6 - (includeDist ? distW + 6 : 0));
    drawOutlinedText(cv, font, pre, pen, baseline, 0, preSize, C_UNIT, 'left', false);
    pen += preW + 6;
    drawOutlinedText(cv, font, action, pen, baseline, actionMax, actionSize, C_WHITE, 'left', true);
    if (includeDist) {
        pen += util.textWidth(font, util.fitText(font, action, actionMax, actionSize), actionSize) + 6;
        drawOutlinedText(cv, font, distInfo.text, pen, baseline, 0, distSize, C_UNIT, 'left', false);
    }
}

function drawMainIcon(cv, font, spec, state) {
    const kind = state.kind || 'unknown';
    const variant = state.variant || 'action';
    // approach ALWAYS draws the straight recipe (with target dot, size>=48),
    // regardless of kind — including unknown split approach.
    const iconKind = variant === 'approach' ? 'straight' : kind;
    const opts = {
        variant: variant,
        font: font,
        navIcon: (variant !== 'approach' && kind === 'unknown') ? state.navIcon : null,
        roundaboutExit: state.roundaboutExit,
    };
    icons.drawManeuverIcon(cv, iconKind, spec.main.x, spec.main.y, spec.main.size, opts);
}

function drawSubIcon(cv, font, spec, state) {
    if (!spec.sub) return;
    const g = state.goalHint;
    if (!g || !g.kind) return;
    if (g.kind === 'unknown') {
        // unknown sub icon uses the L0 original navIcon (contain + halo);
        // without a usable navIcon the sub icon is omitted (copy still shown).
        if (!state.navIcon) return;
        icons.drawManeuverIcon(cv, 'unknown', spec.sub.x, spec.sub.y, spec.sub.size, {
            variant: 'preview',
            font: font,
            navIcon: state.navIcon,
        });
        return;
    }
    icons.drawManeuverIcon(cv, g.kind, spec.sub.x, spec.sub.y, spec.sub.size, {
        variant: 'preview',
        font: font,
        roundaboutExit: undefined,
    });
}

function drawHeader(cv, font, spec, state) {
    if (!spec.header) return;
    let text = state.hintText || '';
    if (!text) return;
    const maxWidth = 208 - 8;
    const baseSize = spec.header.size;
    let size = baseSize;
    const goalHint = (state.hintSource === 'goalHint' && state.goalHint) ? state.goalHint : null;
    const road = goalHint ? stageMod.validRoadName(goalHint.roadName || '') : '';
    if (goalHint && road) {
        // v0.11.4: valid road name -> 随后 + action + road (no distance);
        // shrink to 14 px first, then ellipsis via drawOutlinedText maxWidth.
        text = '随后 ' + (goalHint.text || '') + ' ' + road;
        if (util.textWidth(font, text, size) > maxWidth) size = 14;
    } else if (goalHint) {
        // invalid road name: keep the distance copy; prefer dropping the
        // distance before shrinking/ellipsis (existing behaviour).
        if (util.textWidth(font, text, size) > maxWidth) {
            const noDist = '随后 ' + (goalHint.text || '');
            if (util.textWidth(font, noDist, size) <= maxWidth) text = noDist;
            else if (util.textWidth(font, noDist, 14) <= maxWidth) { text = noDist; size = 14; }
        }
        if (util.textWidth(font, text, size) > maxWidth && size > 14) {
            size = 14;
        }
    } else if (util.textWidth(font, text, size) > maxWidth && size > 14) {
        size = 14;
    }
    drawOutlinedText(cv, font, text, spec.header.x, spec.header.baseline, maxWidth, size, C_WHITE, 'left', true);
}

const LANE_KIND_MAP = {
    straight: 'straight',
    slight_left: 'slight_left',
    slight_right: 'slight_right',
    left: 'left',
    right: 'right',
    sharp_left: 'sharp_left',
    sharp_right: 'sharp_right',
    uturn_left: 'uturn_left',
    uturn_right: 'uturn_right',
    uturn: 'uturn_left',
    straight_left: 'fork_left',
    straight_right: 'fork',
    fork_left: 'fork_left',
    fork_right: 'fork',
    keep_left: 'keep_left',
    keep_right: 'keep_right',
};

function laneArrowKind(item) {
    const follows = Array.isArray(item.follows) ? item.follows : [];
    for (let i = 0; i < follows.length; i++) {
        if (LANE_KIND_MAP[follows[i]]) return LANE_KIND_MAP[follows[i]];
    }
    return 'straight';
}

function drawLaneStrip(cv, laneSpec, lanes) {
    if (!laneSpec || !Array.isArray(lanes) || lanes.length === 0) return;
    const n = Math.min(lanes.length, laneSpec.maxCells);
    const x0 = laneSpec.x;
    const y0 = laneSpec.y;
    for (let i = 0; i < n; i++) {
        const item = lanes[i] || {};
        const info = item.info || 'NONE';
        const cx = x0 + i * laneSpec.cellW;
        const capsuleX = cx + (laneSpec.cellW - laneSpec.capsuleW) / 2;
        const capsuleY = y0 + (laneSpec.cellH - laneSpec.capsuleH) / 2;
        if (info === 'LABEL' || info === 'ELLIPSIS') {
            // no arrow: optional three dots hint
            const cy = y0 + laneSpec.cellH / 2;
            for (let d = -1; d <= 1; d++) cv.fillCircle(cx + laneSpec.cellW / 2 + d * 7, cy, 2, C_BLUE_DIM);
            continue;
        }
        if (info === 'BLOCKED') {
            cv.dashedRoundRect(capsuleX, capsuleY, laneSpec.capsuleW, laneSpec.capsuleH, laneSpec.capsuleR, 2, C_BLUE_35, 4, 3);
            // diagonal slash
            cv.line(capsuleX + 4, capsuleY + laneSpec.capsuleH - 5, capsuleX + laneSpec.capsuleW - 4, capsuleY + 5, 2, C_BLUE_35);
            continue;
        }
        const hi = item.hi === true;
        const arrowSize = laneSpec.capsuleW - 8;
        const ax = capsuleX + (laneSpec.capsuleW - arrowSize) / 2;
        const ay = capsuleY + (laneSpec.capsuleH - arrowSize) / 2;
        if (hi) {
            cv.fillRoundRect(capsuleX, capsuleY, laneSpec.capsuleW, laneSpec.capsuleH, laneSpec.capsuleR, C_ACCENT_12);
            cv.strokeRoundRect(capsuleX, capsuleY, laneSpec.capsuleW, laneSpec.capsuleH, laneSpec.capsuleR, 3, C_ACCENT);
            drawLaneArrow(cv, item, ax, ay, arrowSize, C_WHITE, C_ACCENT, C_BLUE_DIM);
        } else {
            drawLaneArrow(cv, item, ax, ay, arrowSize, C_BLUE_DIM, C_BLUE_DIM, C_BLUE_35);
        }
    }
    // separators (2px full / 1.5px half) at cell boundaries
    for (let i = 0; i <= n; i++) {
        const sx = x0 + i * laneSpec.cellW;
        const xx = i === n ? sx - laneSpec.sepW : (i === 0 ? sx : sx - laneSpec.sepW / 2);
        cv.fillRect(xx, y0, laneSpec.sepW, laneSpec.cellH, C_SEP);
    }
}

function drawLaneArrow(cv, item, ax, ay, size, mainColor, headColor, auxColor) {
    // Lane arrows use the v5 icon geometry; the renderer draws without font.
    const kind = laneArrowKind(item);
    icons.drawManeuverIcon(cv, kind, ax, ay, size, {
        variant: 'action',
        mainColor: mainColor,
        headColor: headColor,
        auxColor: auxColor,
    });
}

/* ---------- layer renderers ---------- */

function renderMainLayer(state, font, spec, rect) {
    const cv = new util.HudCanvas(rect.w, rect.h);
    const subCopyAllowed = !!(spec.subCopy && state.goalHint && state.hintSource === 'goalHint');
    drawMainIcon(cv, font, spec, state);
    if (subCopyAllowed) drawSubIcon(cv, font, spec, state);
    // drawSubCopy also renders the plain road-name sub copy (hintSource roadName)
    drawDistance(cv, font, spec, state);
    drawAction(cv, font, spec, state);
    drawProgress(cv, spec, state.progressQ);
    drawSubCopy(cv, font, spec, state);
    if (spec.lanes) drawLaneStrip(cv, spec.lanes, state.lanes);
    return cv;
}

function renderHalfLayer(state, font, spec, rect) {
    const cv = new util.HudCanvas(rect.w, rect.h);
    drawHeader(cv, font, spec, state);
    drawMainIcon(cv, font, spec, state);
    drawDistance(cv, font, spec, state);
    drawAction(cv, font, spec, state);
    drawProgress(cv, spec, state.progressQ);
    if (spec.lanes) drawLaneStrip(cv, spec.lanes, state.lanes);
    return cv;
}

function renderState(state, font) {
    const s = state || {};
    const profile = s.profile === 'half' ? 'half' : 'full';
    const layoutName = s.layout || (profile === 'half' ? 'L1h' : 'L1');
    const spec = layout.specFor(profile, layoutName);
    const layers = [];
    if (!spec) {
        return { layers: [], byName: {}, visualKey: buildVisualKey(s) };
    }
    function addLayer(name, rect, cv) {
        const layer = {
            name: name,
            rect: { x: rect.x, y: rect.y, w: rect.w, h: rect.h, z: rect.z },
            canvas: cv,
            buffer: cv.data,
        };
        layers.push(layer);
        return layer;
    }
    if (profile === 'full') {
        addLayer('main', layout.FULL_LAYERS.main, renderMainLayer(s, font, spec, layout.FULL_LAYERS.main));
    } else {
        addLayer('main_h', layout.HALF_LAYERS.main_h, renderHalfLayer(s, font, spec, layout.HALF_LAYERS.main_h));
    }
    const byName = {};
    for (let i = 0; i < layers.length; i++) byName[layers[i].name] = layers[i];
    return { layers: layers, byName: byName, visualKey: buildVisualKey(s), spec: spec };
}

module.exports = {
    C_WHITE: C_WHITE,
    C_ACCENT: C_ACCENT,
    C_UNIT: C_UNIT,
    C_BLUE_DIM: C_BLUE_DIM,
    C_OUTLINE: C_OUTLINE,
    C_TRACK: C_TRACK,
    C_SEP: C_SEP,
    lanesSigOf: lanesSigOf,
    hintSigOf: hintSigOf,
    goalHintSigOf: goalHintSigOf,
    buildVisualKey: buildVisualKey,
    partialRects: partialRects,
    diffMode: diffMode,
    renderState: renderState,
    drawLaneStrip: drawLaneStrip,
    drawLaneArrow: drawLaneArrow,
    laneArrowKind: laneArrowKind,
};

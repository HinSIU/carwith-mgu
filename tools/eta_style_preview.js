'use strict';

/**
 * Preview-only generator for the v6 (xView-aligned) bottom ETA row.
 *
 * READ-ONLY with respect to production code: it only requires the existing
 * cluster modules (hud_util.js, cluster_media.js) and writes PNG review
 * sheets under docs/. It does NOT modify cluster_eta.js, tests, config, units
 * or docs text and it does not touch git.
 *
 * Outputs:
 *   docs/hud-design-v6-eta-preview.png        (1600px wide review sheet)
 *   docs/hud-v0.11.0-cluster-eta-preview.png  (400x40, 1x combo A on #070C12)
 *
 * Note (v0.11.1-dev): the tracked implementation dump is docs/hud-v0.11.1-cluster-eta.png
 * (v6). The comparison row reads that PNG by default; to reproduce the original v4
 * comparison, extract the historical image from the v0.11.0-dev tag and point the
 * ETA_STYLE_PREVIEW_OLD env var at it:
 *   git show v0.11.0-dev:docs/hud-v0.11.0-cluster-eta.png > /tmp/eta-old-v0.11.0.png
 *   ETA_STYLE_PREVIEW_OLD=/tmp/eta-old-v0.11.0.png node tools/eta_style_preview.js
 *
 * Geometry/tokens below mirror the v6 spec:
 *   layer 400x40 transparent, cy=20, baseline=round(20+0.40*28)=31,
 *   x0=round((400-total)/2), value 28px bold #F2F6FB, unit 16px #8EA6BF,
 *   icon stroke #CBD8E6, accent #FF9A4A, hub #F2F6FB, hairline separator
 *   RGB(210,224,240) per-row sine peak alpha 70/255 over y=9..31,
 *   text 1px 8-direction outline #02060C@94% (units too), icons no outline,
 *   ICON_BOX=30, ICON_GAP=8, VALUE_GAP=5, SEP_GAP=14, SEP_W=1 (block 29).
 *   Fallback A (time+km+arrival) -> B (time+km) -> C (time only).
 *   Estimate state: text/icons/accent all C_UNIT, "~" prefix on values.
 *
 * Usage: node tools/eta_style_preview.js
 */

const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const ROOT = path.resolve(__dirname, '..');
const CLUSTER_DIR = path.join(ROOT, 'packages', 'receiver-tool', 'payload', 'cluster');
const DOCS_DIR = path.join(ROOT, 'docs');
const OLD_ETA_FILE = process.env.ETA_STYLE_PREVIEW_OLD || path.join(DOCS_DIR, 'hud-v0.11.1-cluster-eta.png');

const util = require(path.join(CLUSTER_DIR, 'hud_util.js'));
const media = require(path.join(CLUSTER_DIR, 'cluster_media.js'));
const FONT = media.loadFont(CLUSTER_DIR);

/* ---------- design tokens (v6) ---------- */

const C = {
    WHITE: [242, 246, 251, 255],     // #F2F6FB
    UNIT: [142, 166, 191, 255],      // #8EA6BF
    ICON: [203, 216, 230, 255],      // #CBD8E6
    ACCENT: [255, 154, 74, 255],     // #FF9A4A
    HUB: [242, 246, 251, 255],       // #F2F6FB
    OUTLINE: [2, 6, 12, 240],        // #02060C @94% (240/255)
    SEP_RGB: [210, 224, 240],        // separator RGB, alpha applied per row
};

const T = {
    LAYER_W: 400,
    LAYER_H: 40,
    CY: 20,
    VALUE_SIZE: 28,
    UNIT_SIZE: 16,
    BASELINE: 31,                    // round(20 + 0.40 * 28)
    ICON_BOX: 30,
    ICON_GAP: 8,
    VALUE_GAP: 5,
    SEP_GAP: 14,
    SEP_W: 1,
    SEP_BLOCK: 29,                   // 14 + 1 + 14
    SEP_Y0: 9,
    SEP_Y1: 31,
    SEP_PEAK: 70,                    // alpha 70/255
};

/* ---------- review sheet palette (not design tokens) ---------- */

const R = {
    BG: [7, 12, 18, 255],            // #070C12
    PANEL: [10, 16, 24, 255],        // #0A1018
    PANEL2: [13, 21, 31, 255],
    ROWALT: [11, 18, 27, 255],
    LINE: [27, 38, 53, 255],
    GRID: [22, 32, 45, 255],
    TXT: [242, 246, 251, 255],
    MUTED: [142, 166, 191, 255],
    DIM: [94, 113, 134, 255],
    ACC: [255, 154, 74, 255],
    GUIDE: [92, 178, 255, 255],      // review guide lines only
};

function guide(alpha) { return [R.GUIDE[0], R.GUIDE[1], R.GUIDE[2], alpha]; }
function withA(rgb, a) { return [rgb[0], rgb[1], rgb[2], a]; }

/* ---------- tiny PNG decoder (for existing docs images used as context) ---------- */

function paeth(a, b, c) {
    const p = a + b - c;
    const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
    if (pa <= pb && pa <= pc) return a;
    return pb <= pc ? b : c;
}

function decodePng(buf) {
    if (!Buffer.isBuffer(buf) || buf.length < 33 || buf[0] !== 0x89 || buf[1] !== 0x50 ||
        buf[2] !== 0x4e || buf[3] !== 0x47) {
        throw new Error('decodePng: not a PNG');
    }
    let w = 0, h = 0, depth = 0, colorType = 0, interlace = 0;
    const idat = [];
    let off = 8;
    while (off + 8 <= buf.length) {
        const len = buf.readUInt32BE(off);
        const type = buf.toString('ascii', off + 4, off + 8);
        const start = off + 8, end = start + len;
        if (end + 4 > buf.length) break;
        if (type === 'IHDR' && len >= 13) {
            w = buf.readUInt32BE(start); h = buf.readUInt32BE(start + 4);
            depth = buf[start + 8]; colorType = buf[start + 9]; interlace = buf[start + 12];
        } else if (type === 'IDAT') idat.push(buf.slice(start, end));
        else if (type === 'IEND') break;
        off = end + 4;
    }
    if (!w || !h || depth !== 8 || interlace !== 0 || !idat.length) throw new Error('decodePng: unsupported PNG');
    const channels = colorType === 6 ? 4 : (colorType === 2 ? 3 : (colorType === 4 ? 2 : 1));
    const rowBytes = w * channels;
    const raw = zlib.inflateSync(Buffer.concat(idat));
    const recon = Buffer.alloc(h * rowBytes);
    for (let y = 0; y < h; y++) {
        const filter = raw[y * (1 + rowBytes)];
        const src = y * (1 + rowBytes) + 1;
        const dst = y * rowBytes;
        const prev = (y - 1) * rowBytes;
        for (let i = 0; i < rowBytes; i++) {
            const x = raw[src + i];
            const a = i >= channels ? recon[dst + i - channels] : 0;
            const b = y > 0 ? recon[prev + i] : 0;
            const c = (y > 0 && i >= channels) ? recon[prev + i - channels] : 0;
            let v = x;
            if (filter === 1) v = (x + a) & 0xff;
            else if (filter === 2) v = (x + b) & 0xff;
            else if (filter === 3) v = (x + ((a + b) >> 1)) & 0xff;
            else if (filter === 4) v = (x + paeth(a, b, c)) & 0xff;
            recon[dst + i] = v;
        }
    }
    const out = Buffer.alloc(w * h * 4);
    const pixels = w * h;
    if (colorType === 6) recon.copy(out);
    else if (colorType === 2) {
        for (let p = 0; p < pixels; p++) {
            out[p * 4] = recon[p * 3]; out[p * 4 + 1] = recon[p * 3 + 1];
            out[p * 4 + 2] = recon[p * 3 + 2]; out[p * 4 + 3] = 255;
        }
    } else if (colorType === 0) {
        for (let p = 0; p < pixels; p++) {
            out[p * 4] = out[p * 4 + 1] = out[p * 4 + 2] = recon[p]; out[p * 4 + 3] = 255;
        }
    } else if (colorType === 4) {
        for (let p = 0; p < pixels; p++) {
            out[p * 4] = out[p * 4 + 1] = out[p * 4 + 2] = recon[p * 2]; out[p * 4 + 3] = recon[p * 2 + 1];
        }
    }
    return { w: w, h: h, rgba: out };
}

function cropImage(img, x0, y0, w, h) {
    const out = Buffer.alloc(w * h * 4);
    for (let y = 0; y < h; y++) {
        img.rgba.copy(out, y * w * 4, ((y0 + y) * img.w + x0) * 4, ((y0 + y) * img.w + x0 + w) * 4);
    }
    return { w: w, h: h, rgba: out };
}

/* ---------- v6 ETA model + renderer ---------- */

function pad2(n) { return (n < 10 ? '0' : '') + String(n); }

function arrivalHHMM(epochSecond) {
    const d = new Date(Number(epochSecond) * 1000);
    if (isNaN(d.getTime())) return '';
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
}

function formatKmNumber(km) {
    const v = Number(km);
    if (!isFinite(v)) return '';
    if (Math.abs(v - Math.round(v)) < 1e-9) return String(Math.round(v));
    return v.toFixed(1);
}

/**
 * opts: { minutes, km, arrivalText|etaEpochSecond, estimate, showEstimate, forceCombo }
 * Returns the composed row with candidate totals A/B/C and per-part offsets.
 */
function makeModel(opts) {
    const est = !!(opts.estimate && opts.showEstimate);
    const prefix = est ? '~' : '';
    const colors = {
        num: est ? C.UNIT : C.WHITE,
        unit: C.UNIT,
        iconStroke: est ? C.UNIT : C.ICON,
        accent: est ? C.UNIT : C.ACCENT,
        hub: est ? C.UNIT : C.HUB,
        sepRgb: est ? [C.UNIT[0], C.UNIT[1], C.UNIT[2]] : C.SEP_RGB,
    };
    const arrivalText = opts.arrivalText !== undefined ? opts.arrivalText : arrivalHHMM(opts.etaEpochSecond);
    const texts = {
        timeNum: prefix + String(Math.round(Number(opts.minutes))),
        timeUnit: '分钟',
        kmNum: prefix + formatKmNumber(opts.km),
        kmUnit: 'km',
        arrival: prefix + arrivalText,
    };
    function mkIcon(icon) { return { t: 'icon', icon: icon, w: T.ICON_BOX }; }
    function mkGap(w) { return { t: 'gap', w: w }; }
    function mkText(text, size, bold) {
        return { t: 'text', text: text, size: size, bold: !!bold, w: util.textWidth(FONT, text, size) };
    }
    function group(icon, num, unit) {
        const parts = [mkIcon(icon), mkGap(T.ICON_GAP), mkText(num, T.VALUE_SIZE, true)];
        if (unit) parts.push(mkGap(T.VALUE_GAP), mkText(unit, T.UNIT_SIZE, false));
        return parts;
    }
    const G1 = group('clock', texts.timeNum, texts.timeUnit);
    const G2 = group('road', texts.kmNum, texts.kmUnit);
    const G3 = group('flag', texts.arrival, null);
    const SEP = { t: 'sep', w: T.SEP_BLOCK };
    function copy(list) { return list.map(function (p) { return Object.assign({}, p); }); }
    const cands = {
        A: copy(G1).concat([SEP], copy(G2), [SEP], copy(G3)),
        B: copy(G1).concat([SEP], copy(G2)),
        C: copy(G1),
    };
    function prep(list) {
        let off = 0;
        const parts = list.map(function (p) {
            const q = Object.assign({}, p, { off: off });
            off += q.w;
            return q;
        });
        return { parts: parts, total: off };
    }
    const built = { A: prep(cands.A), B: prep(cands.B), C: prep(cands.C) };
    let combo = 'A';
    if (built.A.total > T.LAYER_W) {
        combo = 'B';
        if (built.B.total > T.LAYER_W) combo = 'C';
    }
    if (opts.forceCombo && built[opts.forceCombo]) combo = opts.forceCombo;
    const sel = built[combo];
    return {
        combo: combo,
        est: est,
        prefix: prefix,
        colors: colors,
        texts: texts,
        parts: sel.parts,
        total: sel.total,
        totals: { A: built.A.total, B: built.B.total, C: built.C.total },
        x0: Math.round((T.LAYER_W - sel.total) / 2),
    };
}

/* Icon geometry: 30-unit design box around (cx, cy), scale k = 1 for 1x layer. */

function drawClockIcon(cv, cx, cy, stroke, accent, hub, k) {
    const s = k || 1;
    cv.strokeCircle(cx, cy, 13.2 * s, 1.55 * s, withA(stroke, 220));
    const tickW = 1.5 * s;
    cv.line(cx, cy - 12.3 * s, cx, cy - 9.8 * s, tickW, withA(stroke, 230));
    cv.line(cx + 9.8 * s, cy, cx + 12.3 * s, cy, tickW, withA(stroke, 140));
    cv.line(cx, cy + 9.8 * s, cx, cy + 12.3 * s, tickW, withA(stroke, 140));
    cv.line(cx - 12.3 * s, cy, cx - 9.8 * s, cy, tickW, withA(stroke, 140));
    cv.line(cx, cy, cx, cy - 8.4 * s, 2.3 * s, accent);
    cv.line(cx, cy, cx + 4.8 * s, cy + 2.9 * s, 2.3 * s, accent);
    cv.fillCircle(cx, cy, 2.1 * s, hub);
}

function drawRoadIcon(cv, cx, cy, stroke, accent, k) {
    const s = k || 1;
    cv.line(cx - 9.5 * s, cy + 12.0 * s, cx - 4.8 * s, cy - 11.0 * s, 1.9 * s, stroke);
    cv.line(cx + 9.5 * s, cy + 12.0 * s, cx + 4.8 * s, cy - 11.0 * s, 1.9 * s, stroke);
    cv.line(cx, cy + 10.0 * s, cx, cy + 6.0 * s, 1.5 * s, stroke);
    cv.line(cx, cy + 3.4 * s, cx, cy - 0.6 * s, 1.5 * s, stroke);
    cv.line(cx, cy - 3.8 * s, cx, cy - 8.8 * s, 1.7 * s, accent);
    cv.fillCircle(cx, cy - 11.0 * s, 2.0 * s, accent);
}

function drawFlagIcon(cv, cx, cy, stroke, accent, k) {
    const s = k || 1;
    cv.line(cx - 6.5 * s, cy + 14.0 * s, cx - 6.5 * s, cy - 11.0 * s, 1.9 * s, stroke);
    cv.polyline([
        [cx - 6.5 * s, cy - 10.5 * s],
        [cx + 8.0 * s, cy - 6.0 * s],
        [cx - 6.5 * s, cy - 1.5 * s],
    ], 1.9 * s, stroke, false);
    cv.fillCircle(cx - 6.5 * s, cy + 14.0 * s, 2.2 * s, accent);
}

function drawEtaIcon(cv, name, cx, cy, colors, k) {
    if (name === 'clock') drawClockIcon(cv, cx, cy, colors.iconStroke, colors.accent, colors.hub, k);
    else if (name === 'road') drawRoadIcon(cv, cx, cy, colors.iconStroke, colors.accent, k);
    else if (name === 'flag') drawFlagIcon(cv, cx, cy, colors.iconStroke, colors.accent, k);
}

function drawSepHairline(cv, x, yTop, yBottom, cols, rgb) {
    for (let y = yTop; y <= yBottom; y++) {
        const t = (y - yTop) / Math.max(1, yBottom - yTop);
        const a = Math.sin(Math.PI * t) * T.SEP_PEAK;
        if (a > 1) {
            for (let dx = 0; dx < cols; dx++) {
                cv.blend(x + dx, y, rgb[0], rgb[1], rgb[2], a / 255);
            }
        }
    }
}

/**
 * Render the ETA layer at integer scale S (1 = production 400x40).
 * At S>1 geometry, font sizes, outline width, hairlines and icon line widths
 * are all multiplied, i.e. a native re-render of the same 1x geometry.
 */
function renderEtaLayer(model, S) {
    const s = S || 1;
    const cv = new util.HudCanvas(T.LAYER_W * s, T.LAYER_H * s);
    const x0 = Math.round((T.LAYER_W - model.total) / 2);
    const cy = T.CY * s;
    const baseline = T.BASELINE * s;
    for (let i = 0; i < model.parts.length; i++) {
        const p = model.parts[i];
        if (p.t === 'icon') {
            const cx = (x0 + p.off) * s + (T.ICON_BOX / 2) * s;
            drawEtaIcon(cv, p.icon, cx, cy, model.colors, s);
        } else if (p.t === 'sep') {
            const mid1x = Math.round(x0 + p.off + T.SEP_GAP);
            drawSepHairline(cv, mid1x * s, T.SEP_Y0 * s, T.SEP_Y1 * s, s, model.colors.sepRgb);
        } else if (p.t === 'text') {
            const color = p.size === T.UNIT_SIZE ? model.colors.unit : model.colors.num;
            cv.drawOutlinedText(FONT, p.text, (x0 + p.off) * s, baseline, 0, p.size * s, color, 'left', p.bold, C.OUTLINE, s);
        }
    }
    return cv;
}

function measureLayer(cv) {
    let nonEmpty = 0, orange = 0, white = 0, silver = 0, unitBlue = 0, dark = 0;
    let xMin = 1e9, xMax = -1, yMin = 1e9, yMax = -1;
    for (let y = 0; y < cv.h; y++) {
        for (let x = 0; x < cv.w; x++) {
            const i = (y * cv.w + x) * 4;
            const a = cv.data[i + 3];
            if (a <= 0) continue;
            nonEmpty++;
            if (x < xMin) xMin = x;
            if (x > xMax) xMax = x;
            if (y < yMin) yMin = y;
            if (y > yMax) yMax = y;
            if (a < 24) continue;
            const r = cv.data[i], g = cv.data[i + 1], b = cv.data[i + 2];
            if (r > 215 && g >= 110 && g <= 205 && b < 130 && (r - b) > 100) orange++;
            else if (r > 210 && g > 215 && b > 225) white++;
            else if (r > 180 && b >= r && g >= r && (b - r) >= 12 && (b - r) <= 70) silver++;
            else if (r >= 95 && r <= 185 && b > r && (b - r) >= 20) unitBlue++;
            else if (r < 45 && g < 45 && b < 55) dark++;
        }
    }
    return {
        nonEmpty: nonEmpty, orange: orange, white: white, silver: silver,
        unitBlue: unitBlue, dark: dark,
        bbox: { xMin: xMin, xMax: xMax, yMin: yMin, yMax: yMax, w: xMax - xMin + 1, h: yMax - yMin + 1 },
    };
}

/* ---------- text helpers for the review sheet ---------- */

const M = 48;                 // outer margin
const SHEET_W = 1600;
const CW = SHEET_W - M * 2;   // 1504

function text(cv, s, x, baseline, size, color, bold) {
    cv.drawText(FONT, String(s), x, baseline, 0, size, color || R.TXT, 'left', !!bold);
}

function textC(cv, s, cx, baseline, size, color, bold) {
    const w = util.textWidth(FONT, String(s), size);
    cv.drawText(FONT, String(s), cx - w / 2, baseline, 0, size, color || R.TXT, 'left', !!bold);
}

function textR(cv, s, rx, baseline, size, color, bold) {
    const w = util.textWidth(FONT, String(s), size);
    cv.drawText(FONT, String(s), rx - w, baseline, 0, size, color || R.TXT, 'left', !!bold);
}

function splitTokens(str) {
    const toks = [];
    let buf = '';
    for (const ch of str) {
        const cp = ch.codePointAt(0);
        const isCJK = cp >= 0x2e80;
        if (ch === ' ' || ch === '\t') {
            if (buf) { toks.push(buf); buf = ''; }
            toks.push(' ');
        } else if (isCJK) {
            if (buf) { toks.push(buf); buf = ''; }
            toks.push(ch);
        } else {
            buf += ch;
        }
    }
    if (buf) toks.push(buf);
    return toks;
}

function wrapText(s, maxWidth, size) {
    const out = [];
    const paras = String(s).split('\n');
    for (let pi = 0; pi < paras.length; pi++) {
        const p = paras[pi];
        if (!p) { out.push(''); continue; }
        const toks = splitTokens(p);
        let line = '';
        for (let i = 0; i < toks.length; i++) {
            const tok = toks[i];
            if (tok === ' ') {
                if (line && util.textWidth(FONT, line + ' ', size) <= maxWidth) line += ' ';
                continue;
            }
            if (util.textWidth(FONT, line + tok, size) <= maxWidth) { line += tok; continue; }
            if (line.trim()) { out.push(line.replace(/\s+$/, '')); line = ''; }
            if (util.textWidth(FONT, tok, size) <= maxWidth) { line = tok; continue; }
            const cps = Array.from(tok);
            for (let j = 0; j < cps.length; j++) {
                if (line && util.textWidth(FONT, line + cps[j], size) > maxWidth) {
                    out.push(line); line = '';
                }
                line += cps[j];
            }
        }
        if (line.trim()) out.push(line.replace(/\s+$/, ''));
    }
    return out.length ? out : [''];
}

function paragraph(cv, s, x, baseline, maxWidth, size, color, bold, lh) {
    const lines = wrapText(s, maxWidth, size);
    for (let i = 0; i < lines.length; i++) {
        cv.drawText(FONT, lines[i], x, baseline + i * lh, 0, size, color, 'left', !!bold);
    }
    return { lines: lines, height: lines.length * lh };
}

function panel(cv, x, y, w, h, fill, border, radius) {
    cv.fillRoundRect(x, y, w, h, radius === undefined ? 6 : radius, fill || R.PANEL);
    if (border !== false) cv.strokeRoundRect(x, y, w, h, radius === undefined ? 6 : radius, 1, border || R.LINE);
}

/* Panel with a title + wrapped list; returns total height. */
function listPanel(cv, x, y, w, title, items, opts) {
    opts = opts || {};
    const size = opts.size || 14;
    const lh = opts.lh || 22;
    const padX = 18;
    const padY = 16;
    const titleSize = opts.titleSize || 17;
    const rows = [];
    let curTop = padY;
    rows.push({ title: true, text: title, x: padX, baseline: curTop + titleSize * 0.9, size: titleSize, color: R.TXT, bold: true });
    curTop += titleSize + 14;
    for (let i = 0; i < items.length; i++) {
        const it = items[i];
        const s = it.size || size;
        const ind = it.indent || 0;
        curTop += (it.gapBefore || 0);
        const lines = wrapText(it.t, w - padX * 2 - ind, s);
        for (let j = 0; j < lines.length; j++) {
            const baseline = curTop + s;
            rows.push({ title: false, text: lines[j], x: padX + ind, baseline: baseline, size: s, color: it.color || R.MUTED, bold: !!it.bold });
            curTop += lh;
        }
    }
    const h = curTop + padY;
    panel(cv, x, y, w, h, opts.fill || R.PANEL, opts.border || R.LINE);
    for (let i = 0; i < rows.length; i++) {
        const r = rows[i];
        cv.drawText(FONT, r.text, x + r.x, y + r.baseline, 0, r.size, r.color, 'left', r.bold);
    }
    return h;
}

function heading(cv, y, title, sub) {
    cv.fillRect(M, y + 2, 4, 24, R.ACC);
    text(cv, title, M + 14, y + 23, 23, R.TXT, true);
    let ny = y + 56;
    if (sub) {
        const lines = wrapText(sub, CW - 20, 15);
        for (let i = 0; i < lines.length; i++) {
            text(cv, lines[i], M + 14, ny, 15, R.MUTED, false);
            ny += 23;
        }
    }
    return ny + 4;
}

function swatch(cv, x, y, w, h, rgb, border) {
    cv.fillRoundRect(x, y, w, h, 3, withA(rgb, 255));
    if (border) cv.strokeRoundRect(x, y, w, h, 3, 1, withA(border, 200));
}

function dashedGuideBox(cv, x, y, w, h, color, dash, gap) {
    const d = dash || 5, g = gap || 4;
    for (let i = 0; i < w; i += d + g) {
        const l = Math.min(d, w - i);
        cv.fillRect(x + i, y, l, 1, color);
        cv.fillRect(x + i, y + h - 1, l, 1, color);
    }
    for (let i = 0; i < h; i += d + g) {
        const l = Math.min(d, h - i);
        cv.fillRect(x, y + i, 1, l, color);
        cv.fillRect(x + w - 1, y + i, 1, l, color);
    }
}

/* ---------- section ① : 1x true-size bars ---------- */

function drawEtaCell(cv, x, y, layerCv, captionLines) {
    panel(cv, x, y, 400, 40, R.PANEL, R.LINE, 4);
    cv.drawImage({ w: layerCv.w, h: layerCv.h, rgba: layerCv.data }, x, y, 400, 40);
    cv.strokeRoundRect(x, y, 400, 40, 4, 1, R.LINE);
    let by = y + 40 + 10 + 15;
    for (let i = 0; i < captionLines.length; i++) {
        text(cv, captionLines[i], x, by, i === 0 ? 15 : 14, i === 0 ? R.TXT : R.MUTED, i === 0);
        by += i === 0 ? 21 : 19;
    }
    return 40 + 10 + 15 + 21 + Math.max(0, captionLines.length - 1) * 19 + 6;
}

function buildSection1(cv, yStart, models) {
    const y = heading(cv, yStart,
        '① 1× 真实尺寸 · 400×40 透明层（合成深底展示）',
        '400×40 局部坐标系，透明底合成到 #0A1018 深底；整行 x0 = round((400 - total)/2) 水平居中；无底卡 / 无边框。B、C 两行按基准值强制展示回退形态，估算 B 为真实回退（估算 A = ' +
        models.est.totals.A.toFixed(1) + ' > 400）。');

    const colGap = 40;
    const colX = [M, M + 400 + colGap];
    const cells = [
        models.A, models.Bforce,
        models.Cforce, models.est,
    ];
    const captions = [
        [
            'A · 13 分钟 │ 8.6 km │ 15:06（三组完整 · 自然 A）',
            'total = ' + models.A.total.toFixed(1) + 'px · x0 = ' + models.A.x0 + ' · 右侧余 ' + (400 - models.A.x0 - models.A.total).toFixed(1) + 'px · ≤ 400',
        ],
        [
            'B · 13 分钟 │ 8.6 km（强制展示 2 组形态）',
            'total = ' + models.Bforce.total.toFixed(1) + 'px · x0 = ' + models.Bforce.x0 + ' · 真实触发条件：A 测得 > 400px',
        ],
        [
            'C · 13 分钟（时钟 + 分钟；修正旧 C 旗帜错配）',
            'total = ' + models.Cforce.total.toFixed(1) + 'px · x0 = ' + models.Cforce.x0 + ' · 真实触发条件：B 仍 > 400px',
        ],
        [
            '估算 B · ~13 分钟 │ ~8.6 km（全 C_UNIT 蓝灰）',
            'total = ' + models.est.total.toFixed(1) + 'px · x0 = ' + models.est.x0 + ' · 自然回退：A ' + models.est.totals.A.toFixed(1) + ' > 400 → B',
        ],
    ];

    const layers = cells.map(function (m) { return renderEtaLayer(m, 1); });
    const gridX = colX[0];
    let y1 = y;
    let h1 = 0;
    const pos = [];
    for (let i = 0; i < 4; i++) {
        const col = i % 2;
        const row = i < 2 ? 0 : 1;
        if (row === 0) {
            const h = drawEtaCell(cv, colX[col], y1, layers[i], captions[i]);
            h1 = Math.max(h1, h);
            pos.push({ x: colX[col], y: y1 });
        }
    }
    const row2Y = y1 + h1 + 12;
    let h2 = 0;
    for (let i = 0; i < 4; i++) {
        if (i < 2) continue;
        const col = i % 2;
        const h = drawEtaCell(cv, colX[col], row2Y, layers[i], captions[i]);
        h2 = Math.max(h2, h);
        pos.push({ x: colX[col], y: row2Y });
    }
    const gridH = (row2Y - y1) + h2;

    /* right panel: fallback + measured widths */
    const m = models;
    const items = [
        { t: '回退规则（真实字宽测量；total ≤ 400 才采用）', bold: true, color: R.TXT, size: 15, gapBefore: 4 },
        { t: 'A：时间 13 分钟 + 里程 8.6 km + 到达 15:06（3 组 · 2 分隔）' },
        { t: 'B：时间 + 里程（A 超宽时尝试；2 组 · 1 分隔）' },
        { t: 'C：仅时间（时钟 + 分钟；B 仍超宽时采用；1 组）' },
        { t: '基准 13 / 8.6 / 15:06 实测（1× px）', bold: true, color: R.TXT, gapBefore: 8 },
        { t: 'G1 = 30+8+32.67+5+32.00 = 107.67 ｜ G2 = 30+8+42.00+5+24.44 = 109.44', indent: 10 },
        { t: 'G3 = 30+8+74.67 = 112.67 ｜ 分隔块 = 14+1+14 = 29', indent: 10 },
        { t: 'A = 107.67+29+109.44+29+112.67 = ' + m.A.totals.A.toFixed(2) + ' ≤ 400（余 ' + (400 - m.A.totals.A).toFixed(2) + '）', indent: 10, color: R.TXT },
        { t: 'B = ' + m.A.totals.B.toFixed(2) + ' ｜ C = ' + m.A.totals.C.toFixed(2) + '（强制展示时按各自 total 居中）', indent: 10 },
        { t: '估算态（~ 前缀；文字 / 图标 / 点缀全部 C_UNIT）', bold: true, color: R.TXT, gapBefore: 8 },
        { t: 'G1 = 124.00 ｜ G2 = 125.78 ｜ G3 = 129.00（~ 前缀各 +16.33）', indent: 10 },
        { t: '估算 A = ' + m.est.totals.A.toFixed(2) + ' > 400 → 自然落 B = ' + m.est.totals.B.toFixed(2) + '（G1 + 29 + G2）', indent: 10, color: R.TXT },
        { t: '数值超宽压力示例', bold: true, color: R.TXT, gapBefore: 8 },
        { t: '999 分钟 / 999 km：A = ' + m.s999.totals.A.toFixed(2) + ' > 400 → ' + m.s999.combo + ' = ' + m.s999.total.toFixed(2), indent: 10 },
        { t: '9999 分钟 / 9999 km：A = ' + m.s9999.totals.A.toFixed(2) + ' > 400 → ' + m.s9999.combo + ' = ' + m.s9999.total.toFixed(2) + '（仍为 B）', indent: 10 },
        { t: '9999999 分钟 / 9999999 km：B = ' + m.s7.totals.B.toFixed(2) + ' > 400 → ' + m.s7.combo + ' = ' + m.s7.total.toFixed(2), indent: 10, color: R.ACC },
        { t: '注：C 仅在 B > 400 时出现（单个数值约 ≥ 7 位）；回退只减组，不缩 28/16 字号与 30px 图标槽。', color: R.DIM },
    ];
    const panelX = M + 400 + colGap + 400 + 32;
    const panelW = M + CW - panelX;
    listPanel(cv, panelX, y, panelW, '回退规则与实测宽度', items, { size: 14, lh: 21, titleSize: 17 });

    return y + Math.max(gridH, 400) + 18;
}

/* ---------- section ② : 3x zoom + annotation + icon breakdown + tokens ---------- */

function drawRuler(cv, x0, y, segs) {
    for (let i = 0; i < segs.length; i++) {
        const sg = segs[i];
        const sx = x0 + sg.x;
        const sw = sg.w;
        if (sw < 2.2) continue;
        cv.fillRoundRect(sx + 1, y, sw - 2, 15, 3, sg.fill);
        const label = sg.label;
        if (label) textC(cv, label, sx + sw / 2, y + 11.5, 11, withA(R.TXT, 235), false);
    }
    cv.fillRect(x0, y + 17, 1, 4, withA(R.GUIDE, 120));
}

function buildSection2(cv, yStart, modelA) {
    const y = heading(cv, yStart,
        '② 2× / 3× 放大 · 组合 A 结构与图标几何标注（3× 原生重绘，1200×120）',
        '按 1× 同几何 ×3 原生重绘（非像素放大）；x0 = 6（1×）→ 18（3×）。标注带颜色：银灰=图标槽 30 ｜ 灰=间距（ICON_GAP 8 / VALUE_GAP 5）｜ 白=数值 28px ｜ 蓝灰=单位 16px ｜ 浅蓝=分隔块 29（14+1+14）。');

    const s = 3;
    const barW = 1200, barH = 120;
    const barX = M + Math.round((CW - barW) / 2);
    const barY = y;
    panel(cv, barX, barY, barW, barH, R.PANEL, R.LINE);
    const layer3 = renderEtaLayer(modelA, s);
    cv.drawImage({ w: layer3.w, h: layer3.h, rgba: layer3.data }, barX, barY, barW, barH);
    cv.strokeRoundRect(barX, barY, barW, barH, 6, 1, R.LINE);

    /* dimension band derived from the real 1x part offsets */
    const x0_1 = modelA.x0;
    const segs = [];
    const bandFill = {
        icon: withA([203, 216, 230], 66),
        gap: withA([142, 166, 191], 44),
        textNum: withA([242, 246, 251], 52),
        textUnit: withA([142, 166, 191], 70),
        sep: withA([210, 224, 240], 58),
    };
    for (let i = 0; i < modelA.parts.length; i++) {
        const p = modelA.parts[i];
        let fill, label;
        if (p.t === 'icon') { fill = bandFill.icon; label = '30'; }
        else if (p.t === 'gap') { fill = bandFill.gap; label = String(p.w); }
        else if (p.t === 'sep') { fill = bandFill.sep; label = '29'; }
        else if (p.size === T.UNIT_SIZE) { fill = bandFill.textUnit; label = p.w.toFixed(1); }
        else { fill = bandFill.textNum; label = p.w.toFixed(1); }
        segs.push({ x: (x0_1 + p.off) * s, w: p.w * s, fill: fill, label: label });
    }
    const rulerY = barY + barH + 14;
    drawRuler(cv, barX, rulerY, segs);
    /* mark 1x layer bounds (x=0 and x=400) above the 3x row */
    cv.fillRect(barX, barY - 4, 1, 4, withA(R.GUIDE, 150));
    cv.fillRect(barX + barW - 1, barY - 4, 1, 4, withA(R.GUIDE, 150));
    text(cv, '3× = 1200×120（1× 层 400×40 的 3 倍）· 组合 A', barX, barY - 10, 13, R.DIM, false);

    const gA = modelA.totals.A;
    let ty = rulerY + 15 + 26;
    text(cv, '各段实测宽（1× px，四舍五入到 0.1）：图标槽 30 ｜ ICON_GAP 8 ｜ 数值 32.7 ｜ VALUE_GAP 5 ｜ 单位 32.0 ｜ SEP 29 ｜ 图标槽 30 ｜ ICON_GAP 8 ｜ 数值 42.0 ｜ VALUE_GAP 5 ｜ 单位 24.4 ｜ SEP 29 ｜ 图标槽 30 ｜ ICON_GAP 8 ｜ 数值 74.7', M, ty, 13.5, R.MUTED, false);
    ty += 23;
    text(cv, 'G1 时间 = 30+8+32.67+5+32.00 = 107.67 ｜ G2 里程 = 30+8+42.00+5+24.44 = 109.44 ｜ G3 到达 = 30+8+74.67 = 112.67 ｜ A = 387.78px（≤ 400，x0=6）', M, ty, 13.5, R.MUTED, false);
    ty += 26;

    /* icon breakdown: three panels */
    const gap = 17;
    const pw = Math.floor((CW - gap * 2) / 3); // 490
    const px = [M, M + pw + gap, M + (pw + gap) * 2];
    const icons = [
        {
            title: '时钟 · drawClockIcon(cv, cx, cy, stroke, accent, hub)',
            sub: '30×30 设计框 · 4× 图示（120px）· 中心组 (cx, cy)',
            draw: function (c, cx, cy, k) { drawClockIcon(c, cx, cy, C.ICON, C.ACCENT, C.HUB, k); },
            lines: [
                '外环 strokeCircle r=13.2 · w=1.55 · 银 · α220',
                '四向刻度 r 12.3→9.8 · w=1.5 · 上/右/下 α230，左 α140',
                '分针 橙 w=2.3 · (0,0)→(0,-8.4)',
                '时针 橙 w=2.3 · (0,0)→(+4.8,+2.9)',
                '中心白点 fillCircle r=2.1 · #F2F6FB',
                '估算态：银 / 橙 / 白点 → 全部 C_UNIT #8EA6BF',
            ],
        },
        {
            title: '道路 · drawRoadIcon(cv, cx, cy, stroke, accent)',
            sub: '30×30 设计框 · 4× 图示（120px）· 中心组 (cx, cy)',
            draw: function (c, cx, cy, k) { drawRoadIcon(c, cx, cy, C.ICON, C.ACCENT, k); },
            lines: [
                '左/右路缘 (±9.5,+12.0)→(±4.8,-11.0) · w=1.9 · 银',
                '中线虚线 银 w=1.5 · (0,+10.0)→(0,+6.0)、(0,+3.4)→(0,-0.6)',
                '橙线段 w=1.7 · (0,-3.8)→(0,-8.8)',
                '终点 fillCircle r=2.0 · 橙 · (0,-11.0)',
                '估算态：银 / 橙 → 全部 C_UNIT #8EA6BF',
            ],
        },
        {
            title: '旗帜 · drawFlagIcon(cv, cx, cy, stroke, accent)',
            sub: '30×30 设计框 · 4× 图示（120px）· 中心组 (cx, cy)',
            draw: function (c, cx, cy, k) { drawFlagIcon(c, cx, cy, C.ICON, C.ACCENT, k); },
            lines: [
                '旗杆 (-6.5,+14.0)→(-6.5,-11.0) · w=1.9 · 银',
                '旗面 polyline (-6.5,-10.5)→(+8.0,-6.0)→(-6.5,-1.5) · w=1.9 · 银 · 不填充',
                '旗杆底橙点 fillCircle r=2.2 · (-6.5,+14.0)',
                '注：底点下沿 = cy+14+2.2 = cy+16.2，略超 30 框 1.2 单位，仍在 40px 层内',
                '估算态：银 / 橙 → 全部 C_UNIT #8EA6BF',
            ],
        },
    ];

    /* pre-wrap icon lines and compute common panel height */
    const pTitleSize = 16, pSubSize = 12.5, pBodySize = 13, pLh = 19;
    const diagSide = 120;
    const diagTop = 56;
    const bodyTop = diagTop + diagSide + 26;
    let maxLines = 0;
    for (let i = 0; i < icons.length; i++) {
        const wrapped = wrapText(icons[i].lines.join('\n'), pw - 36, pBodySize);
        icons[i].wrapped = wrapped;
        maxLines = Math.max(maxLines, wrapped.length);
    }
    const iconPanelH = bodyTop + maxLines * pLh + 14;
    for (let i = 0; i < icons.length; i++) {
        const ic = icons[i];
        const x = px[i];
        panel(cv, x, ty, pw, iconPanelH, R.PANEL, R.LINE);
        text(cv, ic.title, x + 18, ty + 26, pTitleSize, R.TXT, true);
        text(cv, ic.sub, x + 18, ty + 44, pSubSize, R.DIM, false);
        const bx = x + Math.round((pw - diagSide) / 2);
        const by = ty + diagTop;
        cv.fillRoundRect(bx, by, diagSide, diagSide, 6, withA(R.PANEL2, 255));
        dashedGuideBox(cv, bx, by, diagSide, diagSide, guide(95), 5, 4);
        /* dashed center crosshair (guide) */
        const ccx = bx + diagSide / 2, ccy = by + diagSide / 2;
        for (let d = 0; d < diagSide; d += 8) {
            cv.fillRect(bx + d + 2, ccy, 3, 1, guide(46));
            cv.fillRect(ccx, by + d + 2, 1, 3, guide(46));
        }
        ic.draw(cv, ccx, ccy, 4); // 30 units * 4 = 120 px
        for (let j = 0; j < ic.wrapped.length; j++) {
            text(cv, ic.wrapped[j], x + 18, ty + bodyTop + j * pLh + 12, pBodySize, j === 0 ? R.MUTED : R.MUTED, false);
        }
    }
    ty += iconPanelH + 18;

    /* tokens + constants strip */
    const stripH = 200;
    const leftW = 742, rightW = 742, stripGap = 20;
    const lx = M, rx = M + leftW + stripGap;
    panel(cv, lx, ty, leftW, stripH, R.PANEL, R.LINE);
    panel(cv, rx, ty, rightW, stripH, R.PANEL, R.LINE);
    text(cv, '颜色与描边令牌', lx + 18, ty + 28, 17, R.TXT, true);
    const tokenRows = [
        { c: [242, 246, 251], b: null, t: '数值 #F2F6FB · 28px 粗体（回退不缩字号）' },
        { c: [142, 166, 191], b: null, t: '单位 #8EA6BF · 16px 非粗体 · VALUE_GAP=5 无空格字符' },
        { c: [203, 216, 230], b: null, t: '图标线 C_ICON #CBD8E6 · 30 单位设计框 · 图标不描边' },
        { c: [255, 154, 74], b: null, t: '橙点缀 C_ACCENT #FF9A4A ｜ 中心白点 #F2F6FB（r=2.1）' },
        { c: [2, 6, 12], b: R.LINE, t: '文字描边 #02060C @94%（α240/255）· 1px 八向 · 数值与单位同' },
    ];
    for (let i = 0; i < tokenRows.length; i++) {
        const by = ty + 62 + i * 26;
        swatch(cv, lx + 20, by - 13, 15, 15, tokenRows[i].c, tokenRows[i].b);
        text(cv, tokenRows[i].t, lx + 46, by, 14, R.MUTED, false);
    }
    text(cv, '关键常量（400×40 局部坐标 · 1×）', rx + 18, ty + 28, 17, R.TXT, true);
    const constLines = [
        'ICON_BOX=30（局部 [x, x+30]，图标中心 x+15，cy=20）',
        'ICON_GAP=8（图标槽→数值）· VALUE_GAP=5（数值→单位）',
        'SEP_GAP=14 · SEP_W=1 · 分隔块宽 29（14+1+14）',
        'CY=20 · baseline=round(20+0.40×28)=31 · 字号 28 / 16',
        'x0=round((400-total)/2) 整行水平居中 · 透明底 · 无底卡 · 无边框',
    ];
    for (let i = 0; i < constLines.length; i++) {
        text(cv, constLines[i], rx + 18, ty + 60 + i * 23, 14, R.MUTED, false);
    }
    /* live hairline sample (1x) at right side of the constants panel */
    const sampleX = rx + 540;
    const sx = sampleX + 108;
    const sy = ty + 78;
    drawSepHairline(cv, sx, sy, sy + 22, 1, C.SEP_RGB);
    cv.fillRect(sx - 7, sy + 10, 7, 1, guide(70));
    cv.fillRect(sx + 1, sy + 10, 7, 1, guide(70));
    text(cv, '渐隐竖线样本（1×）', sampleX, sy - 8, 11.5, R.DIM, false);
    text(cv, 'RGB(210,224,240)', sampleX, sy + 40, 11.5, R.DIM, false);
    text(cv, 'y=9..31 · 峰 α70/255 · 1px', sampleX, sy + 55, 11.5, R.DIM, false);

    return ty + stripH + 18;
}

/* ---------- section ③ : xView comparison + token table ---------- */

function drawTable(cv, x, y, widths, header, rows) {
    const size = 14, lh = 20, padX = 12, padTop = 9, padBottom = 9;
    const totalW = widths.reduce(function (a, b) { return a + b; }, 0);
    function prepRow(cells, isHeader) {
        const cols = [];
        let maxH = 0;
        for (let i = 0; i < cells.length; i++) {
            const s = isHeader ? 14.5 : size;
            const lines = wrapText(cells[i], widths[i] - padX * 2, s);
            maxH = Math.max(maxH, lines.length * lh);
            cols.push({ lines: lines, size: s });
        }
        return { cols: cols, h: padTop + maxH + padBottom };
    }
    const headerRow = prepRow(header, true);
    const bodyRows = rows.map(function (r) { return prepRow(r, false); });
    let ry = y;
    function renderRow(row, isHeader, bg, rowIdx) {
        cv.fillRect(x, ry, totalW, row.h, bg);
        let cx = x;
        for (let i = 0; i < row.cols.length; i++) {
            const col = row.cols[i];
            const color = isHeader ? R.TXT : (i === 0 ? R.TXT : R.MUTED);
            const bold = isHeader || i === 0;
            for (let j = 0; j < col.lines.length; j++) {
                text(cv, col.lines[j], cx + padX, ry + padTop + 14 + j * lh, col.size || size, color, bold);
            }
            if (i > 0) cv.fillRect(cx, ry, 1, row.h, R.GRID);
            cx += widths[i];
        }
        cv.fillRect(x, ry + row.h - 1, totalW, 1, R.LINE);
        ry += row.h;
    }
    renderRow(headerRow, true, R.PANEL2, -1);
    for (let i = 0; i < bodyRows.length; i++) {
        renderRow(bodyRows[i], false, i % 2 === 0 ? R.PANEL : R.ROWALT, i);
    }
    cv.strokeRoundRect(x, y, totalW, ry - y, 6, 1, R.LINE);
    return ry - y;
}

function buildSection3(cv, yStart, opts) {
    const y = heading(cv, yStart,
        '③ 与顶部 xView 风格对照（同令牌 · 同 30 单位图标 / 渐隐竖线语言）',
        '上：顶部 xView 实际输出 cluster_media.renderTopCard(480×78, 海拔 45 m / 航向 184°) ｜ 中：新 ETA v6 组合 A（400×40 · 1×）｜ 下：对照 PNG（旧样式 v0.11.0 历史图见 v0.11.0-dev tag）。全部透明层合成到 #0A1018 深底。');

    /* visuals panel */
    const vpX = M, vpY = y, vpW = CW, vpH = 304;
    panel(cv, vpX, vpY, vpW, vpH, R.PANEL, R.LINE);
    const labelW = 330;
    const visX = vpX + labelW;             // 378
    const visW = vpW - labelW;             // 1174
    const centerX = visX + visW / 2;       // 965

    /* row 1: xView */
    const xv = opts.xview; // {w:480,h:78,rgba}
    const xvY = vpY + 16;
    text(cv, '顶部 xView（参考）', vpX + 20, xvY + 30, 16, R.TXT, true);
    text(cv, 'renderTopCard 实际输出', vpX + 20, xvY + 52, 13, R.MUTED, false);
    text(cv, '480×78 · cy=39 · baseline=52 · 32px/16px', vpX + 20, xvY + 70, 13, R.DIM, false);
    text(cv, '海拔 45 m ｜ 南 184°', vpX + 20, xvY + 88, 13, R.DIM, false);
    cv.drawImage(xv, Math.round(centerX - 240), xvY, 480, 78);
    cv.fillRect(Math.round(centerX - 240), xvY + 78, 480, 1, R.GRID);

    /* row 2: ETA v6 A at 1x */
    const eY = vpY + 124;
    text(cv, '新 ETA v6 · 组合 A', vpX + 20, eY + 20, 16, R.TXT, true);
    text(cv, '1× 真实尺寸 · 400×40 透明层', vpX + 20, eY + 42, 13, R.MUTED, false);
    text(cv, 'cy=20 · baseline=31 · 28px/16px', vpX + 20, eY + 60, 13, R.DIM, false);
    text(cv, '13 分钟 ｜ 8.6 km ｜ 15:06', vpX + 20, eY + 78, 13, R.DIM, false);
    cv.fillRoundRect(Math.round(centerX - 200), eY, 400, 40, 4, withA(R.PANEL2, 255));
    cv.drawImage({ w: opts.layerA.w, h: opts.layerA.h, rgba: opts.layerA.data }, Math.round(centerX - 200), eY, 400, 40);
    cv.strokeRoundRect(Math.round(centerX - 200), eY, 400, 40, 4, 1, R.GRID);

    /* row 3: old style PNG */
    const oY = vpY + 228;
    text(cv, '旧样式 v0.11.0（历史对照）', vpX + 20, oY + 14, 15, R.TXT, true);
    text(cv, 'docs/hud-v0.11.1-cluster-eta.png', vpX + 20, oY + 34, 12.5, R.MUTED, false);
    text(cv, '400×40 · 26px 粗体 + 24px 橙到达', vpX + 20, oY + 52, 12.5, R.DIM, false);
    cv.drawImage(opts.oldEta, Math.round(centerX - 200), oY, 400, 40);
    cv.strokeRoundRect(Math.round(centerX - 200), oY, 400, 40, 4, 1, R.GRID);

    /* guide tick at common center */
    cv.fillRect(Math.round(centerX), vpY + 8, 1, 8, guide(90));
    cv.fillRect(Math.round(centerX) - 3, vpY + 8, 7, 1, guide(90));

    let ty = vpY + vpH + 18;

    /* token comparison table */
    const widths = [178, 430, 474, 422]; // 1504
    const header = ['令牌 / 项目', '顶部 xView（参考）', '新 ETA v6（本预览）', '旧 ETA v0.11.0（现状）'];
    const rows = [
        ['主读数', '32px 粗体 #F2F6FB（超宽时 32→22px 逐级缩字号）', '28px 粗体 #F2F6FB（不缩字号，只回退组）', '26px 粗体 #F2F6FB；到达时间 24px 粗体橙 #FF9A4A'],
        ['单位', '16px 非粗体 #8EA6BF，valueGap 5', '16px 非粗体 #8EA6BF，VALUE_GAP=5，无空格字符（分钟 / km）', '` km` 16px #8EA6BF（带前导空格字符）'],
        ['图标', '海拔 / 指南针：约 30px 设计框，线 1.9 / 1.55，银灰 #CBD8E6 + 橙 #FF9A4A，无描边', '时钟 / 道路 / 旗帜：ICON_BOX=30 设计框，线 1.5–2.3，银灰 #CBD8E6 + 橙 #FF9A4A，无描边', '20px 简化旗帜与时钟（线 1.5，蓝灰），旗帜槽固定在最左'],
        ['点缀与白点', '橙色海拔箭头、指南针橙针；指南针中心白点 r=2.1 #F2F6FB', '橙色时针分针 / 道路中线+终点 / 旗杆底点；时钟中心白点 r=2.1 #F2F6FB；估算态全部改 C_UNIT', '橙色旗点与到达时间；无中心白点'],
        ['分隔', '渐隐竖线 RGB(210,224,240) 逐行正弦峰 α70/255，y=23..55，1px，sepGap 18', '同令牌：y=9..31，1px，峰 α70/255；SEP_GAP 14 + SEP_W 1 + SEP_GAP 14 = 29', '` · ` 文本圆点 24px 蓝灰（非竖线），带描边'],
        ['底卡 / 边框', '无（透明层，480×78）', '无（透明层，400×40，z=22，C1 槽位）', '无（透明层，400×40，z=22）'],
        ['文字描边', '无（drawPlainText，仅字重）', '1px 八向 #02060C@94%（α240/255）；数值与单位均描边；图标不描边', '1px 八向 #02060C@94%（数值、单位、分隔点均描边）'],
        ['间距 / 基线', 'iconGap 9 · valueGap 5 · sepGap 18 · baseline=round(cy+0.40·size)，cy=39', 'ICON_GAP 8 · VALUE_GAP 5 · SEP_GAP 14 · baseline=round(20+0.40×28)=31，cy=20', '图标宽+4px · 以文本 ` · ` 分隔 · baseline=27 固定'],
        ['内容 / 回退', '海拔 + 航向 2 组 1 分隔；超宽缩字号 32→22px', '时间 + 里程 + 到达 3 组 2 分隔；A→B→C 回退（B 时间+里程，C 仅时间，C 用时钟图标）；估算态 ~ 前缀全蓝灰', '时间 + 里程 + 到达 3 组；A→B→C 回退，C 仍带旗帜槽（与时钟槽错配）'],
    ];
    const tableH = drawTable(cv, M, ty, widths, header, rows);
    return ty + tableH + 18;
}

/* ---------- section ④ : cluster context ---------- */

function buildSection4(cv, yStart, opts) {
    const y = heading(cv, yStart,
        '④ 仪表盘底部上下文 · 1920×720 缩略 0.75×（1440×540）',
        '底图 docs/idrive7-cluster-factory.png（原厂风格参考）· ETA 层置于世界坐标 (470, 668, 400, 40) 的 C1 槽位（z=22）· 位于原厂状态行「195 km  23:41」与「COMFORT  D  +7.0°C」之间，不遮挡状态行。蓝色线框为评审标注（非设计层）。');

    const tw = 1440, th = 540;
    const tx = M + Math.round((CW - tw) / 2); // 80
    const ty = y;
    panel(cv, tx, ty, tw, th, R.PANEL, R.LINE, 4);
    cv.drawImage(opts.factory, tx, ty, tw, th);

    const k = 0.75;
    const ex = Math.round(470 * k);          // 353 (relative to tx)
    const ey = Math.round(668 * k);          // 501
    cv.drawImage({ w: opts.layerA.w, h: opts.layerA.h, rgba: opts.layerA.data }, tx + ex, ty + ey, 300, 30);
    /* review guide around the slot (world 470,668,400,40 -> 352.5,501,300,30) */
    cv.strokeRoundRect(tx + 352.5 - 2, ty + 501 - 2, 300 + 4, 30 + 4, 3, 1, guide(190));
    text(cv, 'C1 槽位 · ETA 层 world (470,668,400,40) · z=22 · 0.75× → 300×30', tx + 353, ty + 501 - 9, 12, guide(255), true);
    cv.fillRect(tx + 353, ty + 501 + 30 + 2, 300, 1, guide(110));

    const capY = ty + th + 12;
    const cap = '0.75× 缩略：1920×720 → 1440×540 ｜ 底图 docs/idrive7-cluster-factory.png ｜ ETA 层 1×（组合 A）合成至缩略图 (353, +501)（世界 470,668 ×0.75）。原厂状态行按底图实测位于世界 x=165..1165、y≈667..700：左段「195 km · 23:41」结束于 x≈421，右侧「COMFORT · D · +7.0°C」起于 x≈882；ETA 层世界 x=470..870 → 左右余量约 49px / 12px，同 y 带、不同 x 带，不遮挡任何状态行字符。';
    const capLines = wrapText(cap, tw, 14.5);
    for (let i = 0; i < capLines.length; i++) {
        text(cv, capLines[i], tx, capY + 14 + i * 22, 14.5, R.MUTED, false);
    }
    let cy2 = capY + 14 + (capLines.length - 1) * 22 + 30;

    /* 1:1 crop + old style side by side */
    const cropX = M, cropW = 856, cropH = 72;
    const oldX = cropX + cropW + 28; // 932
    const oldY = cy2 + 24 + Math.round((cropH - 40) / 2); // vertical center vs crop
    const cropTop = cy2 + 24;

    text(cv, '1:1 世界裁剪 · (330,648)–(1186,720) 856×72：原厂底图 + 新 ETA 层（世界 470,668）', cropX, cy2 + 14, 14, R.TXT, true);
    text(cv, '对照 PNG（v6 实现 dump，docs/hud-v0.11.1-cluster-eta.png · 400×40）', oldX, cy2 + 14, 14, R.TXT, true);
    cv.fillRoundRect(cropX, cropTop, cropW, cropH, 4, withA(R.PANEL, 255));
    cv.drawImage(opts.factoryCrop, cropX, cropTop, cropW, cropH);
    cv.drawImage({ w: opts.layerA.w, h: opts.layerA.h, rgba: opts.layerA.data }, cropX + 140, cropTop + 20, 400, 40);
    cv.strokeRoundRect(cropX + 140 - 2, cropTop + 20 - 2, 404, 44, 3, 1, guide(190));
    cv.strokeRoundRect(cropX, cropTop, cropW, cropH, 4, 1, R.LINE);

    cv.drawImage(opts.oldEta, oldX, oldY, 400, 40);
    cv.strokeRoundRect(oldX, oldY, 400, 40, 4, 1, R.LINE);

    const footY = cropTop + cropH + 10;
    const note1 = '裁剪内 ETA 层位于 (140,20)（= 470-330, 668-648），左右状态行文本保持可见：23:41 结束于裁剪 x≈91，COMFORT 起于 x≈552。';
    const note2 = '旧样式：旗帜槽在最左、` · ` 圆点分隔、到达橙字 24px、图标 20px 简化；仅作对照，未改动。';
    text(cv, note1, cropX, footY + 14, 13, R.DIM, false);
    text(cv, note2, oldX, oldY + 40 + 22, 13, R.DIM, false);

    return footY + 34;
}

/* ---------- sheet assembly ---------- */

function cropCanvas(cv, y0, y1) {
    const h = y1 - y0;
    const out = new util.HudCanvas(cv.w, h);
    cv.data.copy(out.data, 0, y0 * cv.w * 4, y1 * cv.w * 4);
    return out;
}

function lastContentRow(cv, bg) {
    for (let y = cv.h - 1; y >= 0; y--) {
        for (let x = 0; x < cv.w; x++) {
            const i = (y * cv.w + x) * 4;
            if (cv.data[i] !== bg[0] || cv.data[i + 1] !== bg[1] || cv.data[i + 2] !== bg[2]) return y;
        }
    }
    return cv.h - 1;
}

function buildMainSheet() {
    const H0 = 4200;
    const cv = new util.HudCanvas(SHEET_W, H0);
    cv.fillRect(0, 0, SHEET_W, H0, R.BG);

    /* data models */
    const m13 = makeModel({ minutes: 13, km: 8.6, arrivalText: '15:06' });
    const models = {
        A: m13,
        Bforce: makeModel({ minutes: 13, km: 8.6, arrivalText: '15:06', forceCombo: 'B' }),
        Cforce: makeModel({ minutes: 13, km: 8.6, arrivalText: '15:06', forceCombo: 'C' }),
        est: makeModel({ minutes: 13, km: 8.6, arrivalText: '15:06', estimate: true, showEstimate: true }),
        s999: makeModel({ minutes: 999, km: 999, arrivalText: '15:06' }),
        s9999: makeModel({ minutes: 9999, km: 9999, arrivalText: '15:06' }),
        s7: makeModel({ minutes: 9999999, km: 9999999, arrivalText: '15:06' }),
    };

    /* header */
    cv.fillRect(M, 36, 5, 36, R.ACC);
    text(cv, 'CarWith 仪表盘底部 ETA · v6 对齐 xView 样式预览', M + 16, 66, 34, R.TXT, true);
    textR(cv, 'v6 preview · 2026-12-31 · 仅预览，未改动生产代码 / 未提交 git', M + CW, 64, 14, R.DIM, false);
    const sub1 = '层 400×40 透明底（合成至 #070C12 / #0A1018 深底展示）· 时间 / 里程 / 到达基准值：13 分钟 / 8.6 km / 15:06 · 估算态：~13 分钟 / ~8.6 km / ~15:06 · 由 tools/eta_style_preview.js 生成';
    const subLines = wrapText(sub1, CW, 16);
    for (let i = 0; i < subLines.length; i++) text(cv, subLines[i], M + 16, 94 + i * 22, 16, R.MUTED, false);
    cv.fillRect(M, 112, CW, 1, R.LINE);

    let y = 136;
    y = buildSection1(cv, y, models);
    y += 30;
    y = buildSection2(cv, y, models.A);
    y += 30;
    y = buildSection3(cv, y, {
        xview: { w: 480, h: 78, rgba: media.renderTopCard(Date.UTC(2026, 11, 31, 7, 6, 0), FONT, 45, 184) },
        layerA: renderEtaLayer(models.A, 1),
        oldEta: decodePng(fs.readFileSync(OLD_ETA_FILE)),
    });
    y += 30;
    y = buildSection4(cv, y, {
        factory: decodePng(fs.readFileSync(path.join(DOCS_DIR, 'idrive7-cluster-factory.png'))),
        factoryCrop: cropImage(decodePng(fs.readFileSync(path.join(DOCS_DIR, 'idrive7-cluster-factory.png'))), 330, 648, 856, 72),
        layerA: renderEtaLayer(models.A, 1),
        oldEta: decodePng(fs.readFileSync(OLD_ETA_FILE)),
    });
    y += 26;
    textC(cv, '评审标注：蓝色引导线 / 线框仅用于本预览说明，不属于设计层。设计层仅含数值 / 单位 / 图标 / 竖线 / 描边令牌。', SHEET_W / 2, y, 13, R.DIM, false);
    y += 24;

    const last = lastContentRow(cv, R.BG);
    const outH = Math.min(H0, last + 40);
    const outCv = cropCanvas(cv, 0, outH);
    return { canvas: outCv, models: models, layerA: renderEtaLayer(models.A, 1) };
}

function buildStripPreview(layerA) {
    const cv = new util.HudCanvas(400, 40);
    cv.fillRect(0, 0, 400, 40, [7, 12, 18, 255]);
    for (let i = 0; i < layerA.data.length; i += 4) {
        if (layerA.data[i + 3] <= 0) continue;
        const x = (i / 4) % 400;
        const y = Math.floor((i / 4) / 400);
        cv.blend(x, y, layerA.data[i], layerA.data[i + 1], layerA.data[i + 2], layerA.data[i + 3] / 255);
    }
    return cv;
}

function main() {
    const out = {};

    const mainRes = buildMainSheet();
    const mainPng = util.encodePng(mainRes.canvas);
    const mainFile = path.join(DOCS_DIR, 'hud-design-v6-eta-preview.png');
    util.writeFileAtomic(mainFile, mainPng);

    const stripCv = buildStripPreview(mainRes.layerA);
    const stripPng = util.encodePng(stripCv);
    const stripFile = path.join(DOCS_DIR, 'hud-v0.11.0-cluster-eta-preview.png');
    util.writeFileAtomic(stripFile, stripPng);

    out.outputs = {
        main: { file: mainFile, w: mainRes.canvas.w, h: mainRes.canvas.h, bytes: mainPng.length },
        strip: { file: stripFile, w: stripCv.w, h: stripCv.h, bytes: stripPng.length },
    };

    const m = mainRes.models;
    const layerStats = {};
    const combos = [
        ['A', m.A], ['B', m.Bforce], ['C', m.Cforce], ['estB', m.est],
        ['stress999', m.s999], ['stress9999', m.s9999], ['stress7digit', m.s7],
    ];
    out.combos = combos.map(function (c) {
        const name = c[0], model = c[1];
        const layer = renderEtaLayer(model, 1);
        const st = measureLayer(layer);
        return {
            name: name, comboShown: model.combo, est: model.est,
            total: Math.round(model.total * 100) / 100,
            x0: model.x0,
            rightGap: Math.round((400 - model.x0 - model.total) * 100) / 100,
            overflow400: model.total > 400,
            totalsAll: { A: Math.round(model.totals.A * 100) / 100, B: Math.round(model.totals.B * 100) / 100, C: Math.round(model.totals.C * 100) / 100 },
            pixelBbox: st.bbox,
            pixels: { nonEmpty: st.nonEmpty, orange: st.orange, white: st.white, silverIcon: st.silver, unitBlue: st.unitBlue, darkOutline: st.dark },
        };
    });

    out.constants = {
        LAYER: '400x40', CY: T.CY, BASELINE: T.BASELINE, VALUE_SIZE: T.VALUE_SIZE, UNIT_SIZE: T.UNIT_SIZE,
        ICON_BOX: T.ICON_BOX, ICON_GAP: T.ICON_GAP, VALUE_GAP: T.VALUE_GAP, SEP_GAP: T.SEP_GAP, SEP_W: T.SEP_W,
        SEP_BLOCK: T.SEP_BLOCK, SEP_Y: '9..31', SEP_PEAK_ALPHA: '70/255', OUTLINE: '#02060C@94% 1px 8-dir (text only)',
        x0: 'round((400-total)/2)',
    };
    console.log(JSON.stringify(out, null, 2));
}

if (require.main === module) main();

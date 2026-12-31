'use strict';

/**
 * Shared small utilities for the HUD / cluster-ETA renderers.
 *
 * Node 8.16.2 / ES2017 only; no native dependencies. Kept separate from
 * cluster_media.js (which is not modified); only its exported loadFont /
 * decodeCover / fitText helpers may be reused by callers.
 */

const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

/* ---------- colors ---------- */

function clamp(value, lo, hi) {
    return value < lo ? lo : (value > hi ? hi : value);
}

function rgba(color) {
    if (Array.isArray(color)) return color;
    if (typeof color === 'string') {
        let s = color.replace('#', '');
        if (s.length === 3) s = s.split('').map(function (c) { return c + c; }).join('');
        return [
            parseInt(s.slice(0, 2), 16),
            parseInt(s.slice(2, 4), 16),
            parseInt(s.slice(4, 6), 16),
            s.length >= 8 ? parseInt(s.slice(6, 8), 16) : 255,
        ];
    }
    if (color && typeof color === 'object' && typeof color.r === 'number') {
        return [color.r, color.g, color.b, color.a === undefined ? 255 : Math.round(color.a * 255)];
    }
    return [255, 255, 255, 255];
}

function withAlpha(color, alpha01) {
    const c = rgba(color);
    return [c[0], c[1], c[2], Math.round(clamp(alpha01, 0, 1) * 255)];
}

/* ---------- font text helpers (same atlas format as cluster_media.js) ---------- */

function glyphFor(font, code) {
    let glyph = font.meta.glyphs[String(code)];
    if (!glyph) {
        if (code === 0xff0c) code = 0x2c;
        else if (code === 0x3002) code = 0x2e;
        else if (code === 0xff01) code = 0x21;
        else if (code === 0xff1f) code = 0x3f;
        else if (code === 0xff1a) code = 0x3a;
        else if (code === 0xff1b) code = 0x3b;
        else if (code === 0xff08) code = 0x28;
        else if (code === 0xff09) code = 0x29;
        else if (code === 0x3000 || code === 0x00a0) code = 0x20;
        else if (code === 0x2018 || code === 0x2019) code = 0x27;
        else if (code === 0x201c || code === 0x201d) code = 0x22;
        else if (code === 0x2013 || code === 0x2014) code = 0x2d;
        glyph = font.meta.glyphs[String(code)];
    }
    return glyph || font.meta.glyphs['63'] || null;
}

function charCodePoints(text) {
    const out = [];
    for (let i = 0; i < text.length; i++) {
        const code = text.charCodeAt(i);
        if (code >= 0xd800 && code <= 0xdbff && i + 1 < text.length) {
            const next = text.charCodeAt(i + 1);
            if (next >= 0xdc00 && next <= 0xdfff) {
                out.push(((code - 0xd800) << 10) + (next - 0xdc00) + 0x10000);
                i++;
                continue;
            }
        }
        out.push(code);
    }
    return out;
}

function textWidth(font, text, size) {
    if (!font || !text) return 0;
    const scale = size / font.meta.size;
    const codes = charCodePoints(String(text));
    let width = 0;
    for (let i = 0; i < codes.length; i++) {
        const glyph = glyphFor(font, codes[i]);
        width += glyph ? glyph[6] * scale : size * 0.5;
    }
    return width;
}

function fitText(font, text, maxWidth, size) {
    let value = String(text === null || text === undefined ? '' : text).replace(/\s+/g, ' ').trim();
    if (!value) return '';
    if (!font) return value;
    if (textWidth(font, value, size) <= maxWidth) return value;
    const codes = charCodePoints(value);
    while (codes.length > 0 && textWidth(font, String.fromCodePoint.apply(null, codes) + '\u2026', size) > maxWidth) {
        codes.pop();
    }
    return codes.length ? String.fromCodePoint.apply(null, codes) + '\u2026' : '';
}

function textTop(baseline, size) {
    return baseline - size * 0.82;
}

/* ---------- RGBA canvas ---------- */

class HudCanvas {
    constructor(w, h) {
        this.w = w;
        this.h = h;
        this.data = Buffer.alloc(w * h * 4);
    }

    clear() {
        this.data.fill(0);
    }

    blend(x, y, r, g, b, a) {
        if (a <= 0 || x < 0 || y < 0 || x >= this.w || y >= this.h) return;
        const i = (y * this.w + x) * 4;
        if (a >= 1) {
            this.data[i] = r;
            this.data[i + 1] = g;
            this.data[i + 2] = b;
            this.data[i + 3] = 255;
            return;
        }
        const dstA = this.data[i + 3] / 255;
        const outA = a + dstA * (1 - a);
        if (outA <= 0) return;
        this.data[i] = Math.round((r * a + this.data[i] * dstA * (1 - a)) / outA);
        this.data[i + 1] = Math.round((g * a + this.data[i + 1] * dstA * (1 - a)) / outA);
        this.data[i + 2] = Math.round((b * a + this.data[i + 2] * dstA * (1 - a)) / outA);
        this.data[i + 3] = Math.round(outA * 255);
    }

    fillRect(x, y, w, h, color) {
        const c = rgba(color);
        if (w <= 0 || h <= 0) return;
        const x0 = Math.max(0, Math.floor(x));
        const y0 = Math.max(0, Math.floor(y));
        const x1 = Math.min(this.w, Math.ceil(x + w));
        const y1 = Math.min(this.h, Math.ceil(y + h));
        for (let py = y0; py < y1; py++) {
            for (let px = x0; px < x1; px++) {
                const cx = clamp(Math.min(px + 1, x + w) - Math.max(px, x), 0, 1);
                const cy = clamp(Math.min(py + 1, y + h) - Math.max(py, y), 0, 1);
                const cov = cx * cy;
                if (cov > 0) this.blend(px, py, c[0], c[1], c[2], (c[3] / 255) * cov);
            }
        }
    }

    fillRoundRect(x, y, w, h, radius, color) {
        const c = rgba(color);
        if (w <= 0 || h <= 0) return;
        const r = Math.max(0, Math.min(radius, w / 2, h / 2));
        for (let py = Math.floor(y); py < Math.ceil(y + h); py++) {
            for (let px = Math.floor(x); px < Math.ceil(x + w); px++) {
                const dx = px + 0.5 - (x + w / 2);
                const dy = py + 0.5 - (y + h / 2);
                const qx = Math.abs(dx) - (w / 2 - r);
                const qy = Math.abs(dy) - (h / 2 - r);
                const outside = Math.sqrt(Math.max(qx, 0) * Math.max(qx, 0) + Math.max(qy, 0) * Math.max(qy, 0));
                const dist = outside + Math.min(Math.max(qx, qy), 0) - r;
                const coverage = clamp(0.5 - dist, 0, 1);
                if (coverage > 0) this.blend(px, py, c[0], c[1], c[2], (c[3] / 255) * coverage);
            }
        }
    }

    strokeRoundRect(x, y, w, h, radius, width, color) {
        const c = rgba(color);
        const r = Math.max(0, Math.min(radius, w / 2, h / 2));
        const half = width / 2;
        for (let py = Math.floor(y - width); py < Math.ceil(y + h + width); py++) {
            for (let px = Math.floor(x - width); px < Math.ceil(x + w + width); px++) {
                const dx = px + 0.5 - (x + w / 2);
                const dy = py + 0.5 - (y + h / 2);
                const qx = Math.abs(dx) - (w / 2 - r);
                const qy = Math.abs(dy) - (h / 2 - r);
                const outside = Math.sqrt(Math.max(qx, 0) * Math.max(qx, 0) + Math.max(qy, 0) * Math.max(qy, 0));
                const dist = outside + Math.min(Math.max(qx, qy), 0) - r;
                const coverage = clamp(half + 0.5 - Math.abs(dist), 0, 1);
                if (coverage > 0) this.blend(px, py, c[0], c[1], c[2], (c[3] / 255) * coverage);
            }
        }
    }

    fillCircle(cx, cy, r, color) {
        const c = rgba(color);
        const x0 = Math.max(0, Math.floor(cx - r - 1));
        const x1 = Math.min(this.w - 1, Math.ceil(cx + r + 1));
        const y0 = Math.max(0, Math.floor(cy - r - 1));
        const y1 = Math.min(this.h - 1, Math.ceil(cy + r + 1));
        for (let py = y0; py <= y1; py++) {
            for (let px = x0; px <= x1; px++) {
                const d = Math.hypot(px + 0.5 - cx, py + 0.5 - cy);
                const cov = clamp(r + 0.5 - d, 0, 1);
                if (cov > 0) this.blend(px, py, c[0], c[1], c[2], (c[3] / 255) * cov);
            }
        }
    }

    strokeCircle(cx, cy, r, width, color) {
        const c = rgba(color);
        const half = width / 2;
        const x0 = Math.max(0, Math.floor(cx - r - half - 1));
        const x1 = Math.min(this.w - 1, Math.ceil(cx + r + half + 1));
        const y0 = Math.max(0, Math.floor(cy - r - half - 1));
        const y1 = Math.min(this.h - 1, Math.ceil(cy + r + half + 1));
        for (let py = y0; py <= y1; py++) {
            for (let px = x0; px <= x1; px++) {
                const d = Math.abs(Math.hypot(px + 0.5 - cx, py + 0.5 - cy) - r);
                const cov = clamp(half + 0.5 - d, 0, 1);
                if (cov > 0) this.blend(px, py, c[0], c[1], c[2], (c[3] / 255) * cov);
            }
        }
    }

    line(x1, y1, x2, y2, width, color) {
        const c = rgba(color);
        if (width <= 0) return;
        const half = width / 2;
        const x0 = Math.max(0, Math.floor(Math.min(x1, x2) - half - 1));
        const x1i = Math.min(this.w - 1, Math.ceil(Math.max(x1, x2) + half + 1));
        const y0 = Math.max(0, Math.floor(Math.min(y1, y2) - half - 1));
        const y1i = Math.min(this.h - 1, Math.ceil(Math.max(y1, y2) + half + 1));
        const dx = x2 - x1, dy = y2 - y1;
        const len2 = dx * dx + dy * dy;
        for (let py = y0; py <= y1i; py++) {
            for (let px = x0; px <= x1i; px++) {
                const qx = px + 0.5 - x1, qy = py + 0.5 - y1;
                let t = len2 > 0 ? (qx * dx + qy * dy) / len2 : 0;
                t = clamp(t, 0, 1);
                const d = Math.hypot(qx - dx * t, qy - dy * t);
                const cov = clamp(half + 0.5 - d, 0, 1);
                if (cov > 0) this.blend(px, py, c[0], c[1], c[2], (c[3] / 255) * cov);
            }
        }
    }

    polyline(points, width, color, closed) {
        if (!points || points.length < 2) return;
        const c = rgba(color);
        const last = closed ? points.length : points.length - 1;
        for (let i = 0; i < last; i++) {
            const a = points[i];
            const b = points[(i + 1) % points.length];
            this.line(a[0], a[1], b[0], b[1], width, c);
        }
        // round joins (and caps are already produced by the round-cap line)
        const startJoint = closed ? 0 : 1;
        const endJoint = closed ? points.length : points.length - 1;
        for (let i = startJoint; i < endJoint; i++) {
            this.fillCircle(points[i][0], points[i][1], width / 2, c);
        }
    }

    strokeCircleCompat(cx, cy, r, width, color) {
        this.strokeCircle(cx, cy, r, width, color);
    }

    arc(cx, cy, r, a0, a1, width, color, steps) {
        const pts = [];
        const count = steps || Math.max(8, Math.ceil(Math.abs(a1 - a0) * r / 2));
        for (let i = 0; i <= count; i++) {
            const a = a0 + (a1 - a0) * (i / count);
            pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
        }
        this.polyline(pts, width, color, false);
    }

    fillPolygon(points, color) {
        if (!points || points.length < 3) return;
        const c = rgba(color);
        let minY = Infinity, maxY = -Infinity;
        for (let i = 0; i < points.length; i++) {
            minY = Math.min(minY, points[i][1]);
            maxY = Math.max(maxY, points[i][1]);
        }
        const y0 = Math.max(0, Math.floor(minY));
        const y1 = Math.min(this.h - 1, Math.ceil(maxY));
        for (let py = y0; py <= y1; py++) {
            const sy = py + 0.5;
            const xs = [];
            for (let i = 0; i < points.length; i++) {
                const a = points[i], b = points[(i + 1) % points.length];
                if ((a[1] <= sy && b[1] > sy) || (b[1] <= sy && a[1] > sy)) {
                    const t = (sy - a[1]) / (b[1] - a[1]);
                    xs.push(a[0] + (b[0] - a[0]) * t);
                }
            }
            xs.sort(function (p, q) { return p - q; });
            for (let i = 0; i + 1 < xs.length; i += 2) {
                const xa = xs[i], xb = xs[i + 1];
                const px0 = Math.max(0, Math.floor(xa));
                const px1 = Math.min(this.w - 1, Math.ceil(xb) - 1);
                for (let px = px0; px <= px1; px++) {
                    const cov = clamp(Math.min(px + 1, xb) - Math.max(px, xa), 0, 1);
                    if (cov > 0) this.blend(px, py, c[0], c[1], c[2], (c[3] / 255) * cov);
                }
            }
        }
    }

    dashedRoundRect(x, y, w, h, radius, width, color, dash, gap) {
        const r = Math.max(0, Math.min(radius, w / 2, h / 2));
        const pts = [];
        const push = function (px, py) { pts.push([px, py]); };
        const addArc = function (cx, cy, a0, a1) {
            const steps = Math.max(2, Math.ceil(Math.abs(a1 - a0) * r / 2));
            for (let i = 0; i <= steps; i++) {
                const a = a0 + (a1 - a0) * (i / steps);
                push(cx + Math.cos(a) * r, cy + Math.sin(a) * r);
            }
        };
        // clockwise from top-left corner
        push(x + r, y); push(x + w - r, y);
        addArc(x + w - r, y + r, -Math.PI / 2, 0);
        push(x + w, y + h - r);
        addArc(x + w - r, y + h - r, 0, Math.PI / 2);
        push(x + r, y + h);
        addArc(x + r, y + h - r, Math.PI / 2, Math.PI);
        push(x, y + r);
        addArc(x + r, y + r, Math.PI, Math.PI * 1.5);
        const period = Math.max(1, (dash || 4) + (gap || 3));
        let dist = 0;
        const c = rgba(color);
        for (let i = 1; i < pts.length; i++) {
            const ax = pts[i - 1][0], ay = pts[i - 1][1];
            const bx = pts[i][0], by = pts[i][1];
            const seg = Math.hypot(bx - ax, by - ay);
            if (seg <= 0) continue;
            let pos = 0;
            while (pos < seg) {
                const mod = (dist + pos) % period;
                const inDash = mod < (dash || 4);
                const remain = inDash ? Math.min(seg - pos, (dash || 4) - mod) : Math.min(seg - pos, period - mod);
                if (inDash) {
                    const t0 = pos / seg, t1 = (pos + remain) / seg;
                    this.line(ax + (bx - ax) * t0, ay + (by - ay) * t0, ax + (bx - ax) * t1, ay + (by - ay) * t1, width, c);
                }
                pos += remain;
            }
            dist += seg;
        }
    }

    /* Draw a decoded RGBA image ({w,h,rgba}) into a destination rect. */
    drawImage(image, dx, dy, dw, dh, opacity) {
        if (!image || !image.rgba || image.w <= 0 || image.h <= 0) return;
        const sw = image.w, sh = image.h;
        const src = image.rgba;
        const op = opacity === undefined ? 1 : opacity;
        for (let py = 0; py < dh; py++) {
            const v = (py + 0.5) / dh;
            const sy = clamp(v * sh - 0.5, 0, sh - 1);
            const y0 = Math.floor(sy);
            const y1 = Math.min(sh - 1, y0 + 1);
            const fy = sy - y0;
            for (let px = 0; px < dw; px++) {
                const u = (px + 0.5) / dw;
                const sx = clamp(u * sw - 0.5, 0, sw - 1);
                const x0 = Math.floor(sx);
                const x1 = Math.min(sw - 1, x0 + 1);
                const fx = sx - x0;
                const i00 = (y0 * sw + x0) * 4, i10 = (y0 * sw + x1) * 4;
                const i01 = (y1 * sw + x0) * 4, i11 = (y1 * sw + x1) * 4;
                const w00 = (1 - fx) * (1 - fy), w10 = fx * (1 - fy), w01 = (1 - fx) * fy, w11 = fx * fy;
                const a = (src[i00 + 3] * w00 + src[i10 + 3] * w10 + src[i01 + 3] * w01 + src[i11 + 3] * w11) / 255;
                if (a <= 0) continue;
                const rr = src[i00] * w00 + src[i10] * w10 + src[i01] * w01 + src[i11] * w11;
                const gg = src[i00 + 1] * w00 + src[i10 + 1] * w10 + src[i01 + 1] * w01 + src[i11 + 1] * w11;
                const bb = src[i00 + 2] * w00 + src[i10 + 2] * w10 + src[i01 + 2] * w01 + src[i11 + 2] * w11;
                this.blend(dx + px, dy + py, Math.round(rr), Math.round(gg), Math.round(bb), a * op);
            }
        }
    }

    /* Low-level text with the top of the line box at y (same convention as cluster_media.Canvas). */
    drawTextTop(font, text, x, y, maxWidth, size, color, align, bold) {
        if (!font) return 0;
        const value = maxWidth ? fitText(font, text, maxWidth, size) : String(text || '');
        if (!value) return 0;
        const c = rgba(color);
        const scale = size / font.meta.size;
        const total = textWidth(font, value, size);
        let pen = x;
        if (align === 'center') pen = x + (maxWidth - total) / 2;
        else if (align === 'right') pen = x + maxWidth - total;
        const codes = charCodePoints(value);
        for (let ci = 0; ci < codes.length; ci++) {
            const glyph = glyphFor(font, codes[ci]);
            if (!glyph) { pen += size * 0.5; continue; }
            const gx = glyph[0], gy = glyph[1], gw = glyph[2], gh = glyph[3];
            const left = glyph[4], top = glyph[5], advance = glyph[6];
            if (gw > 0 && gh > 0) {
                const dw = Math.max(1, Math.round(gw * scale));
                const dh = Math.max(1, Math.round(gh * scale));
                const dx = Math.round(pen + left * scale);
                const dy = Math.round(y + top * scale);
                const passes = bold ? [[0, 0, 1], [1, 0, 0.65]] : [[0, 0, 1]];
                for (let pi = 0; pi < passes.length; pi++) {
                    const ox = passes[pi][0], oy = passes[pi][1], strength = passes[pi][2];
                    for (let py = 0; py < dh; py++) {
                        const sy = clamp(((py + 0.5) / scale) - 0.5, 0, gh - 1);
                        const sy0 = Math.floor(sy);
                        const sy1 = Math.min(gh - 1, sy0 + 1);
                        const fy = sy - sy0;
                        for (let px = 0; px < dw; px++) {
                            const sx = clamp(((px + 0.5) / scale) - 0.5, 0, gw - 1);
                            const sx0 = Math.floor(sx);
                            const sx1 = Math.min(gw - 1, sx0 + 1);
                            const fx = sx - sx0;
                            const a00 = font.atlas[(gy + sy0) * font.meta.width + gx + sx0];
                            const a10 = font.atlas[(gy + sy0) * font.meta.width + gx + sx1];
                            const a01 = font.atlas[(gy + sy1) * font.meta.width + gx + sx0];
                            const a11 = font.atlas[(gy + sy1) * font.meta.width + gx + sx1];
                            const alpha = ((a00 * (1 - fx) + a10 * fx) * (1 - fy) + (a01 * (1 - fx) + a11 * fx) * fy) / 255;
                            if (alpha > 0.01) this.blend(dx + ox + px, dy + oy + py, c[0], c[1], c[2], alpha * (c[3] / 255) * strength);
                        }
                    }
                }
            }
            pen += advance * scale;
        }
        return total;
    }

    /* Text with a baseline; y = baseline. align: left | center | right relative to x / x+maxWidth. */
    drawText(font, text, x, baseline, maxWidth, size, color, align, bold) {
        return this.drawTextTop(font, text, x, textTop(baseline, size), maxWidth, size, color, align, bold);
    }

    drawOutlinedText(font, text, x, baseline, maxWidth, size, color, align, bold, outlineColor, outlineWidth) {
        if (!font) return 0;
        const oc = outlineColor || [2, 6, 12, 240];
        const ow = outlineWidth === undefined ? 1 : outlineWidth;
        const offs = [];
        for (let oy = -ow; oy <= ow; oy++) {
            for (let ox = -ow; ox <= ow; ox++) {
                if (ox === 0 && oy === 0) continue;
                if (ow > 1 && Math.abs(ox) === ow && Math.abs(oy) === ow) continue;
                offs.push([ox, oy]);
            }
        }
        offs.sort(function (a, b) { return (Math.abs(a[0]) + Math.abs(a[1])) - (Math.abs(b[0]) + Math.abs(b[1])); });
        const top = textTop(baseline, size);
        for (let i = 0; i < offs.length; i++) {
            this.drawTextTop(font, text, x + offs[i][0], top + offs[i][1], maxWidth, size, oc, align, bold);
        }
        return this.drawTextTop(font, text, x, top, maxWidth, size, color, align, bold);
    }
}

/* ---------- PNG encode (RGBA 8-bit, filter 0) ---------- */

let crcTable = null;
function crc32(buf) {
    if (!crcTable) {
        crcTable = new Int32Array(256);
        for (let n = 0; n < 256; n++) {
            let c = n;
            for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
            crcTable[n] = c;
        }
    }
    let c = -1;
    for (let i = 0; i < buf.length; i++) c = crcTable[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
    return (c ^ -1) >>> 0;
}

function pngChunk(type, data) {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length, 0);
    const typeBuf = Buffer.from(type, 'ascii');
    const crcBuf = Buffer.alloc(4);
    crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
    return Buffer.concat([len, typeBuf, data, crcBuf]);
}

function encodePng(bufferOrCanvas, w, h) {
    let data, width, height;
    if (bufferOrCanvas && bufferOrCanvas.data) {
        data = bufferOrCanvas.data; width = bufferOrCanvas.w; height = bufferOrCanvas.h;
    } else {
        data = bufferOrCanvas; width = w; height = h;
    }
    if (!Buffer.isBuffer(data) || data.length !== width * height * 4) throw new Error('encodePng: invalid RGBA buffer');
    const sig = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    const ihdr = Buffer.alloc(13);
    ihdr.writeUInt32BE(width, 0);
    ihdr.writeUInt32BE(height, 4);
    ihdr[8] = 8; ihdr[9] = 6; ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;
    const stride = width * 4;
    const raw = Buffer.alloc((stride + 1) * height);
    for (let y = 0; y < height; y++) {
        raw[y * (stride + 1)] = 0;
        data.copy(raw, y * (stride + 1) + 1, y * stride, y * stride + stride);
    }
    const idat = zlib.deflateSync(raw, { level: 6 });
    return Buffer.concat([sig, pngChunk('IHDR', ihdr), pngChunk('IDAT', idat), pngChunk('IEND', Buffer.alloc(0))]);
}

/* ---------- fs helpers ---------- */

function mkdirp(dir) {
    if (!dir || fs.existsSync(dir)) return;
    const parent = path.dirname(dir);
    if (parent && parent !== dir) mkdirp(parent);
    try { fs.mkdirSync(dir); } catch (e) { if (!fs.existsSync(dir)) throw e; }
}

function writeFileAtomic(file, data) {
    mkdirp(path.dirname(file));
    const tmp = file + '.tmp-' + process.pid + '-' + Date.now();
    try {
        fs.writeFileSync(tmp, data);
        fs.renameSync(tmp, file);
    } catch (e) {
        try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch (e2) {}
        throw e;
    }
}

function writeJsonAtomic(file, obj) {
    writeFileAtomic(file, Buffer.from(JSON.stringify(obj, null, 2) + '\n', 'utf8'));
}

module.exports = {
    clamp: clamp,
    rgba: rgba,
    withAlpha: withAlpha,
    textTop: textTop,
    textWidth: textWidth,
    fitText: fitText,
    glyphFor: glyphFor,
    charCodePoints: charCodePoints,
    HudCanvas: HudCanvas,
    encodePng: encodePng,
    crc32: crc32,
    mkdirp: mkdirp,
    writeFileAtomic: writeFileAtomic,
    writeJsonAtomic: writeJsonAtomic,
};

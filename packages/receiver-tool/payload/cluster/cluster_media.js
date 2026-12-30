'use strict';

/**
 * CarWith instrument cluster renderer.
 *
 * Layers:
 *  - map target: immersive central media display (1088x480) + small animated
 *    overlays (equalizer, progress fill/knob/time).
 *  - panel target: top date row (480x78) and the multi-function
 *    right BC widget (392x338, three static cards: BC1 vehicle status / BC2
 *    fuel & mileage / BC3 performance (G-force, power, torque, boost)).
 *
 * Node 8.16.2 / ES2017 only; no native dependencies.
 */

const cp = require('child_process');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const { ClusterRender } = require('./cluster_render_client.js');
const jpegDecode = require('./jpeg_decoder.js');
const unitsMod = require('./units.js');
const carSchematic = require('./car_schematic.js');

const WIDTH = 1088;
const HEIGHT = 480;
const FONT_DIR = __dirname;
const DEFAULT_MEDIA = '/run/carwith/media.json';
const DEFAULT_COVER = '/run/carwith/media-cover.bin';
const DEFAULT_SOCKET = '/dev/shm/cluster-render/render.sock';
const DEFAULT_VEHICLE = '/run/carwith/vehicle.json';
const DEFAULT_NAV = '/run/carwith/nav.json';
const XVIEW_DEFAULT_Y = 600;
const XVIEW_MIN_Y = 520;
const XVIEW_MAX_Y = 642;
const ETA_DEFAULT_Y = 22;
const ETA_MIN_Y = 8;
const ETA_MAX_Y = 120;
// Non-navigation xView returns to the top slot (same 480x78 box as ETA).
const XVIEW_TOP_Y = 22;
// Defensive stale cutoff when nav.json itself stops updating (e.g. navd crash):
// CarWith nav updates arrive ~1 Hz, so a timestamp older than this is stale.
const NAV_FRESH_MS = 7000;

function log(message) {
    process.stderr.write('carwith-cluster: ' + String(message) + '\n');
}

function parseArgs(argv) {
    const out = {
        media: DEFAULT_MEDIA,
        cover: DEFAULT_COVER,
        socket: DEFAULT_SOCKET,
        target: 'map',
        vehicle: DEFAULT_VEHICLE,
        nav: DEFAULT_NAV,
        displaySettings: process.env.CARWITH_DISPLAY_JSON || '/run/carwith/display.json',
        python: process.env.CARWITH_PYTHON || '/var/opt/mgu-python/current/bin/python3',
        noPanel: false,
        dumpDir: '',
    };
    for (let i = 0; i < argv.length; i++) {
        const a = argv[i];
        if (a === '--media' && i + 1 < argv.length) out.media = argv[++i];
        else if (a === '--cover' && i + 1 < argv.length) out.cover = argv[++i];
        else if (a === '--socket' && i + 1 < argv.length) out.socket = argv[++i];
        else if (a === '--target' && i + 1 < argv.length) out.target = argv[++i];
        else if (a === '--vehicle' && i + 1 < argv.length) out.vehicle = argv[++i];
        else if (a === '--nav' && i + 1 < argv.length) out.nav = argv[++i];
        else if (a === '--display-settings' && i + 1 < argv.length) out.displaySettings = argv[++i];
        else if (a === '--python' && i + 1 < argv.length) out.python = argv[++i];
        else if (a === '--no-panel') out.noPanel = true;
        else if (a === '--dump-dir' && i + 1 < argv.length) out.dumpDir = argv[++i];
    }
    return out;
}

/* ---------- font atlas ---------- */

function loadFont(dir) {
    const meta = JSON.parse(fs.readFileSync(path.join(dir, 'font-meta.json'), 'utf8'));
    const atlas = zlib.inflateSync(fs.readFileSync(path.join(dir, 'font-atlas.bin.gz')));
    if (!meta || meta.version !== 1 || !meta.glyphs || atlas.length !== meta.width * meta.height) {
        throw new Error('invalid cluster font atlas');
    }
    return { meta: meta, atlas: atlas };
}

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
    const scale = size / font.meta.size;
    const codes = charCodePoints(text);
    let width = 0;
    for (let i = 0; i < codes.length; i++) {
        const glyph = glyphFor(font, codes[i]);
        width += glyph ? glyph[6] * scale : size * 0.5;
    }
    return width;
}

function fitText(font, text, maxWidth, size) {
    let value = String(text || '').replace(/\s+/g, ' ').trim();
    if (!value) return '';
    if (textWidth(font, value, size) <= maxWidth) return value;
    const codes = charCodePoints(value);
    while (codes.length > 0 && textWidth(font, String.fromCodePoint.apply(null, codes) + '\u2026', size) > maxWidth) {
        codes.pop();
    }
    return codes.length ? String.fromCodePoint.apply(null, codes) + '\u2026' : '';
}

/* ---------- RGBA canvas ---------- */

function clamp(value, lo, hi) {
    return value < lo ? lo : (value > hi ? hi : value);
}

function smoothstep(t) {
    t = clamp(t, 0, 1);
    return t * t * (3 - 2 * t);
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
    return [255, 255, 255, 255];
}

function mixRgb(a, b, t) {
    return [Math.round(a[0] + (b[0] - a[0]) * t), Math.round(a[1] + (b[1] - a[1]) * t), Math.round(a[2] + (b[2] - a[2]) * t)];
}

function eqColor(t) {
    // cyan -> blue/purple -> orange, matching the SVG eqGrad
    if (t < 0.52) return mixRgb([69, 214, 255], [124, 140, 255], t / 0.52);
    return mixRgb([124, 140, 255], [255, 154, 74], (t - 0.52) / 0.48);
}

class Canvas {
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

    fillGradient(top, bottom) {
        const a = rgba(top);
        const b = rgba(bottom);
        for (let y = 0; y < this.h; y++) {
            const t = this.h > 1 ? y / (this.h - 1) : 0;
            const r = Math.round(a[0] + (b[0] - a[0]) * t);
            const g = Math.round(a[1] + (b[1] - a[1]) * t);
            const bl = Math.round(a[2] + (b[2] - a[2]) * t);
            for (let x = 0; x < this.w; x++) {
                const i = (y * this.w + x) * 4;
                this.data[i] = r;
                this.data[i + 1] = g;
                this.data[i + 2] = bl;
                this.data[i + 3] = 255;
            }
        }
    }

    fillRect(x, y, w, h, color) {
        const c = rgba(color);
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
        const r = Math.min(radius, w / 2, h / 2);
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
        const r = Math.min(radius, w / 2, h / 2);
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

    drawLine(x1, y1, x2, y2, width, color) {
        const c = rgba(color);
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

    drawRgba(source, sw, sh, dx, dy, dw, dh, radius) {
        if (!source || sw <= 0 || sh <= 0 || dw <= 0 || dh <= 0) return;
        const r = Math.min(radius || 0, dw / 2, dh / 2);
        for (let py = 0; py < dh; py++) {
            const v = (py + 0.5) / dh;
            const sy = clamp(v * sh - 0.5, 0, sh - 1);
            const y0 = Math.floor(sy);
            const y1 = Math.min(sh - 1, y0 + 1);
            const fy = sy - y0;
            for (let px = 0; px < dw; px++) {
                const u = (px + 0.5) / dw;
                let mask = 1;
                if (r > 0) {
                    const qx = Math.abs(px + 0.5 - dw / 2) - (dw / 2 - r);
                    const qy = Math.abs(py + 0.5 - dh / 2) - (dh / 2 - r);
                    const outside = Math.sqrt(Math.max(qx, 0) * Math.max(qx, 0) + Math.max(qy, 0) * Math.max(qy, 0));
                    const dist = outside + Math.min(Math.max(qx, qy), 0) - r;
                    mask = clamp(0.5 - dist, 0, 1);
                    if (mask <= 0) continue;
                }
                const sx = clamp(u * sw - 0.5, 0, sw - 1);
                const x0 = Math.floor(sx);
                const x1 = Math.min(sw - 1, x0 + 1);
                const fx = sx - x0;
                const i00 = (y0 * sw + x0) * 4;
                const i10 = (y0 * sw + x1) * 4;
                const i01 = (y1 * sw + x0) * 4;
                const i11 = (y1 * sw + x1) * 4;
                const w00 = (1 - fx) * (1 - fy), w10 = fx * (1 - fy), w01 = (1 - fx) * fy, w11 = fx * fy;
                const a = (source[i00 + 3] * w00 + source[i10 + 3] * w10 + source[i01 + 3] * w01 + source[i11 + 3] * w11) / 255;
                if (a <= 0) continue;
                const rr = (source[i00] * w00 + source[i10] * w10 + source[i01] * w01 + source[i11] * w11);
                const gg = (source[i00 + 1] * w00 + source[i10 + 1] * w10 + source[i01 + 1] * w01 + source[i11 + 1] * w11);
                const bb = (source[i00 + 2] * w00 + source[i10 + 2] * w10 + source[i01 + 2] * w01 + source[i11 + 2] * w11);
                this.blend(dx + px, dy + py, Math.round(rr), Math.round(gg), Math.round(bb), a * mask);
            }
        }
    }

    drawText(font, text, x, y, maxWidth, size, color, align, bold) {
        const value = fitText(font, text, maxWidth, size);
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
}

/* ---------- cover decode ---------- */

function paeth(a, b, c) {
    const p = a + b - c;
    const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
    if (pa <= pb && pa <= pc) return a;
    return pb <= pc ? b : c;
}

function decodePng(buf) {
    if (!Buffer.isBuffer(buf) || buf.length < 33 || buf[0] !== 0x89 || buf[1] !== 0x50 || buf[2] !== 0x4e || buf[3] !== 0x47) return null;
    let w = 0, h = 0, depth = 0, colorType = 0, interlace = 0, palette = null;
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
        } else if (type === 'PLTE') palette = buf.slice(start, end);
        else if (type === 'IDAT') idat.push(buf.slice(start, end));
        else if (type === 'IEND') break;
        off = end + 4;
    }
    if (!w || !h || w > 1600 || h > 1600 || depth !== 8 || interlace !== 0 || !idat.length) return null;
    const channels = colorType === 6 ? 4 : (colorType === 2 ? 3 : (colorType === 4 ? 2 : (colorType === 0 || colorType === 3 ? 1 : 0)));
    if (!channels || (colorType === 3 && !palette)) return null;
    const rowBytes = w * channels;
    const expected = h * (1 + rowBytes);
    if (expected > 12 * 1024 * 1024) return null;
    let raw;
    try { raw = zlib.inflateSync(Buffer.concat(idat), { maxOutputLength: expected }); }
    catch (e) { try { raw = zlib.inflateSync(Buffer.concat(idat)); } catch (e2) { return null; } }
    if (!raw || raw.length < expected) return null;
    const recon = Buffer.alloc(h * rowBytes);
    for (let y = 0; y < h; y++) {
        const filter = raw[y * (1 + rowBytes)];
        if (filter > 4) return null;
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
            out[p * 4] = recon[p * 3]; out[p * 4 + 1] = recon[p * 3 + 1]; out[p * 4 + 2] = recon[p * 3 + 2]; out[p * 4 + 3] = 255;
        }
    } else if (colorType === 0) {
        for (let p = 0; p < pixels; p++) { out[p * 4] = out[p * 4 + 1] = out[p * 4 + 2] = recon[p]; out[p * 4 + 3] = 255; }
    } else if (colorType === 4) {
        for (let p = 0; p < pixels; p++) { out[p * 4] = out[p * 4 + 1] = out[p * 4 + 2] = recon[p * 2]; out[p * 4 + 3] = recon[p * 2 + 1]; }
    } else if (colorType === 3) {
        for (let p = 0; p < pixels; p++) {
            const idx = recon[p] * 3;
            out[p * 4] = palette[idx] || 0; out[p * 4 + 1] = palette[idx + 1] || 0; out[p * 4 + 2] = palette[idx + 2] || 0; out[p * 4 + 3] = 255;
        }
    }
    return { w: w, h: h, rgba: out };
}

function decodeCover(buf) {
    if (!Buffer.isBuffer(buf) || !buf.length) return null;
    try {
        if (buf[0] === 0xff && buf[1] === 0xd8) {
            const out = jpegDecode(buf, { thumbEdge: 240, useTArray: false, formatAsRGBA: true, tolerantDecoding: true, maxMemoryUsageInMB: 64 });
            if (out && out.width && out.height && out.data) {
                return { w: out.width, h: out.height, rgba: Buffer.isBuffer(out.data) ? out.data : Buffer.from(out.data) };
            }
        } else if (buf[0] === 0x89 && buf[1] === 0x50) {
            return decodePng(buf);
        }
    } catch (e) { log('cover decode failed: ' + (e && e.message || e)); }
    return null;
}

function squareCrop(image, side) {
    const srcSide = Math.min(image.w, image.h);
    const sx = Math.floor((image.w - srcSide) / 2);
    const sy = Math.floor((image.h - srcSide) / 2);
    const out = Buffer.alloc(side * side * 4);
    for (let y = 0; y < side; y++) {
        const syf = sy + ((y + 0.5) * srcSide / side - 0.5);
        const y0 = clamp(Math.floor(syf), sy, sy + srcSide - 1);
        const y1 = Math.min(sy + srcSide - 1, y0 + 1);
        const fy = clamp(syf - Math.floor(syf), 0, 1);
        for (let x = 0; x < side; x++) {
            const sxf = sx + ((x + 0.5) * srcSide / side - 0.5);
            const x0 = clamp(Math.floor(sxf), sx, sx + srcSide - 1);
            const x1 = Math.min(sx + srcSide - 1, x0 + 1);
            const fx = clamp(sxf - Math.floor(sxf), 0, 1);
            const i00 = (y0 * image.w + x0) * 4, i10 = (y0 * image.w + x1) * 4, i01 = (y1 * image.w + x0) * 4, i11 = (y1 * image.w + x1) * 4;
            const w00 = (1 - fx) * (1 - fy), w10 = fx * (1 - fy), w01 = (1 - fx) * fy, w11 = fx * fy;
            const di = (y * side + x) * 4;
            out[di] = Math.round(image.rgba[i00] * w00 + image.rgba[i10] * w10 + image.rgba[i01] * w01 + image.rgba[i11] * w11);
            out[di + 1] = Math.round(image.rgba[i00 + 1] * w00 + image.rgba[i10 + 1] * w10 + image.rgba[i01 + 1] * w01 + image.rgba[i11 + 1] * w11);
            out[di + 2] = Math.round(image.rgba[i00 + 2] * w00 + image.rgba[i10 + 2] * w10 + image.rgba[i01 + 2] * w01 + image.rgba[i11 + 2] * w11);
            out[di + 3] = Math.round(image.rgba[i00 + 3] * w00 + image.rgba[i10 + 3] * w10 + image.rgba[i01 + 3] * w01 + image.rgba[i11 + 3] * w11);
        }
    }
    return out;
}

/* ---------- drawing helpers ---------- */

function textTop(baseline, size) {
    return baseline - size * 0.82;
}

function drawOutlinedText(cv, font, text, x, baseline, maxWidth, size, color, align, bold, outline) {
    const top = textTop(baseline, size);
    const oc = outline || [4, 7, 12, 230];
    const offs = [[-2, 0], [2, 0], [0, -2], [0, 2], [-1, -1], [1, -1], [-1, 1], [1, 1]];
    for (let i = 0; i < offs.length; i++) {
        cv.drawText(font, text, x + offs[i][0], top + offs[i][1], maxWidth, size, oc, align, bold);
    }
    return cv.drawText(font, text, x, top, maxWidth, size, color, align, bold);
}

function drawPlainText(cv, font, text, x, baseline, maxWidth, size, color, align, bold) {
    return cv.drawText(font, text, x, textTop(baseline, size), maxWidth, size, color, align, bold);
}

function drawEllipseArc(cv, cx, cy, rx, ry, a0, a1, width, color) {
    const steps = 36;
    let px = cx + Math.cos(a0) * rx;
    let py = cy + Math.sin(a0) * ry;
    for (let i = 1; i <= steps; i++) {
        const a = a0 + (a1 - a0) * (i / steps);
        const nx = cx + Math.cos(a) * rx;
        const ny = cy + Math.sin(a) * ry;
        cv.drawLine(px, py, nx, ny, width, color);
        px = nx;
        py = ny;
    }
}

function fillRoundRectGradient(cv, x, y, w, h, radius, colorFn) {
    // Single continuous anti-aliased capsule with a per-pixel horizontal
    // gradient: avoids the blocky/scalloped segments of per-segment fills.
    const r = Math.min(radius, w / 2, h / 2);
    const x0 = Math.max(0, Math.floor(x));
    const y0 = Math.max(0, Math.floor(y));
    const x1 = Math.min(cv.w, Math.ceil(x + w));
    const y1 = Math.min(cv.h, Math.ceil(y + h));
    for (let py = y0; py < y1; py++) {
        for (let px = x0; px < x1; px++) {
            const dx = px + 0.5 - (x + w / 2);
            const dy = py + 0.5 - (y + h / 2);
            const qx = Math.abs(dx) - (w / 2 - r);
            const qy = Math.abs(dy) - (h / 2 - r);
            const outside = Math.sqrt(Math.max(qx, 0) * Math.max(qx, 0) + Math.max(qy, 0) * Math.max(qy, 0));
            const dist = outside + Math.min(Math.max(qx, qy), 0) - r;
            const coverage = clamp(0.5 - dist, 0, 1);
            if (coverage <= 0) continue;
            const t = clamp((px + 0.5 - x) / Math.max(1, w), 0, 1);
            const col = colorFn(t);
            const color = [col[0], col[1], col[2], col.length > 3 ? col[3] : 255];
            cv.blend(px, py, color[0], color[1], color[2], (color[3] / 255) * coverage);
        }
    }
}

function drawGradientBar(cv, x, y, w, h, radius, colorFn) {
    fillRoundRectGradient(cv, x, y, w, h, radius, colorFn);
}

function fmtTime(ms) {
    const total = Math.max(0, Math.round((Number(ms) || 0) / 1000));
    const m = Math.floor(total / 60);
    const s = total % 60;
    return (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
}

function fmtPressure(v) {
    return (typeof v === 'number' && isFinite(v)) ? v.toFixed(1) : '--';
}

function fmtTempC(v) {
    return (typeof v === 'number' && isFinite(v)) ? (Math.round(v) + '\u00b0C') : '--';
}

/* ---------- media base ---------- */

function boxBlurCanvas(cv, passes) {
    const w = cv.w, h = cv.h;
    let src = cv.data;
    for (let pass = 0; pass < passes; pass++) {
        const dst = Buffer.alloc(src.length);
        for (let y = 0; y < h; y++) {
            for (let x = 0; x < w; x++) {
                let r = 0, g = 0, b = 0, a = 0, n = 0;
                for (let dy = -1; dy <= 1; dy++) {
                    const yy = y + dy;
                    if (yy < 0 || yy >= h) continue;
                    for (let dx = -1; dx <= 1; dx++) {
                        const xx = x + dx;
                        if (xx < 0 || xx >= w) continue;
                        const i = (yy * w + xx) * 4;
                        r += src[i]; g += src[i + 1]; b += src[i + 2]; a += src[i + 3]; n++;
                    }
                }
                const o = (y * w + x) * 4;
                dst[o] = Math.round(r / n); dst[o + 1] = Math.round(g / n); dst[o + 2] = Math.round(b / n); dst[o + 3] = Math.round(a / n);
            }
        }
        src = dst;
    }
    src.copy(cv.data);
}

function drawCoverFill(cv, cover, dx, dy, dw, dh, brightness) {
    // Aspect-fill the cover sharply (no blur): the factory central media panel
    // keeps the artwork legible in the middle and feathers all four edges to
    // dark.  Sampling is bilinear to avoid nearest-neighbour jaggies.
    const srcAspect = cover.w / cover.h;
    const dstAspect = dw / dh;
    let cropW = cover.w, cropH = cover.h;
    if (srcAspect > dstAspect) cropW = cover.h * dstAspect;
    else cropH = cover.w / dstAspect;
    const cropX = (cover.w - cropW) / 2;
    const cropY = (cover.h - cropH) / 2;
    const bright = brightness === undefined ? 1 : brightness;
    for (let py = 0; py < dh; py++) {
        const syf = cropY + ((py + 0.5) / dh) * cropH - 0.5;
        const y0 = clamp(Math.floor(syf), 0, cover.h - 1);
        const y1 = Math.min(cover.h - 1, y0 + 1);
        const fy = clamp(syf - Math.floor(syf), 0, 1);
        for (let px = 0; px < dw; px++) {
            const sxf = cropX + ((px + 0.5) / dw) * cropW - 0.5;
            const x0 = clamp(Math.floor(sxf), 0, cover.w - 1);
            const x1 = Math.min(cover.w - 1, x0 + 1);
            const fx = clamp(sxf - Math.floor(sxf), 0, 1);
            const i00 = (y0 * cover.w + x0) * 4;
            const i10 = (y0 * cover.w + x1) * 4;
            const i01 = (y1 * cover.w + x0) * 4;
            const i11 = (y1 * cover.w + x1) * 4;
            const w00 = (1 - fx) * (1 - fy), w10 = fx * (1 - fy), w01 = (1 - fx) * fy, w11 = fx * fy;
            const o = ((dy + py) * cv.w + dx + px) * 4;
            cv.data[o] = clamp(Math.round((cover.rgba[i00] * w00 + cover.rgba[i10] * w10 +
                cover.rgba[i01] * w01 + cover.rgba[i11] * w11) * bright), 0, 255);
            cv.data[o + 1] = clamp(Math.round((cover.rgba[i00 + 1] * w00 + cover.rgba[i10 + 1] * w10 +
                cover.rgba[i01 + 1] * w01 + cover.rgba[i11 + 1] * w11) * bright), 0, 255);
            cv.data[o + 2] = clamp(Math.round((cover.rgba[i00 + 2] * w00 + cover.rgba[i10 + 2] * w10 +
                cover.rgba[i01 + 2] * w01 + cover.rgba[i11 + 2] * w11) * bright), 0, 255);
            cv.data[o + 3] = 255;
        }
    }
}

function cubicPoint(p0, p1, p2, p3, t) {
    const u = 1 - t;
    const a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, d = t * t * t;
    return [a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
        a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]];
}

/* Left boundary of the factory centre "lens / curly-bracket" mask:
 *   top:    (230,8) -> (88,240)
 *   bottom: (88,240) -> (230,472)
 * The right side is mirrored around the 1088-wide slot. */
const BRACKET_TOP = [[230, 8], [146, 70], [88, 146], [88, 240]];
const BRACKET_BOTTOM = [[88, 240], [88, 334], [146, 410], [230, 472]];
function bracketLeftX(y) {
    const curve = y <= 240 ? BRACKET_TOP : BRACKET_BOTTOM;
    let lo = 0, hi = 1;
    for (let i = 0; i < 22; i++) {
        const mid = (lo + hi) / 2;
        const py = cubicPoint(curve[0], curve[1], curve[2], curve[3], mid)[1];
        if (py < y) lo = mid; else hi = mid;
    }
    return cubicPoint(curve[0], curve[1], curve[2], curve[3], (lo + hi) / 2)[0];
}

function renderBackground(cover) {
    const cv = new Canvas(WIDTH, HEIGHT);
    cv.fillGradient('#05080f', '#080d15');
    if (!cover) return cv;

    // Factory-style central media bracket: cover stays sharp (not blurred)
    // and is clipped to the same lens/bracket contour as the native central
    // map, with all four sides feathered and darkened into the black surround.
    const fill = new Canvas(WIDTH, HEIGHT);
    drawCoverFill(fill, cover, 0, 0, WIDTH, HEIGHT, 1);
    const yMin = 8, yMax = 472;
    const feather = 46;
    const cx = 544, cy = 240;
    const leftX = new Array(HEIGHT);
    for (let y = 0; y < HEIGHT; y++) leftX[y] = y < yMin || y > yMax ? null : bracketLeftX(y + 0.5);
    for (let y = yMin; y <= yMax; y++) {
        const xl = leftX[y];
        if (xl === null) continue;
        const xr = WIDTH - xl;
        const depthY = Math.min(y - yMin, yMax - y);
        const fy = smoothstep(depthY / feather);
        if (fy <= 0) continue;
        for (let x = Math.floor(xl); x <= Math.ceil(xr); x++) {
            const depthX = Math.min(x + 0.5 - xl, xr - (x + 0.5));
            if (depthX <= 0) continue;
            const featherMask = smoothstep(depthX / feather) * fy;
            if (featherMask <= 0.001) continue;
            const deep = smoothstep(Math.min(depthX, depthY) / 170);
            // Darken strongly; centre keeps more colour than the feathered rim.
            const lum = 0.28 + 0.16 * deep;
            const ci = (y * WIDTH + x) * 4;
            const sr = fill.data[ci], sg = fill.data[ci + 1], sb = fill.data[ci + 2];
            const dr = cv.data[ci], dg = cv.data[ci + 1], db = cv.data[ci + 2];
            const nx = Math.abs((x + 0.5 - cx) / 500);
            const ny = Math.abs((y + 0.5 - cy) / 232);
            const vignette = smoothstep(clamp((Math.max(nx, ny) - 0.42) / 0.58, 0, 1));
            const a = featherMask * (0.94 - 0.30 * vignette);
            let r = sr * lum + 5 * (1 - lum);
            let g = sg * lum + 8 * (1 - lum);
            let b = sb * lum + 14 * (1 - lum);
            // subtle warm left / cool right glow inside the bracket
            const wdx = (x - 420) / 240, wdy = (y - 180) / 170;
            const wg = Math.exp(-(wdx * wdx + wdy * wdy)) * 16 * featherMask;
            const cdx = (x - 760) / 240, cdy = (y - 340) / 170;
            const cg = Math.exp(-(cdx * cdx + cdy * cdy)) * 14 * featherMask;
            r += wg + cg * 0.12;
            g += wg * 0.42 + cg * 0.36;
            b += wg * 0.10 + cg * 0.78;
            cv.data[ci] = clamp(Math.round(dr * (1 - a) + r * a), 0, 255);
            cv.data[ci + 1] = clamp(Math.round(dg * (1 - a) + g * a), 0, 255);
            cv.data[ci + 2] = clamp(Math.round(db * (1 - a) + b * a), 0, 255);
            cv.data[ci + 3] = 255;
        }
    }
    return cv;
}

function wrapLyricLines(font, text, maxWidth, size) {
    const value = String(text || '').replace(/\s+/g, ' ').trim();
    if (!value) return [];
    if (textWidth(font, value, size) <= maxWidth) return [value];
    const codes = charCodePoints(value);
    let best = null;
    let bestDiff = Infinity;
    for (let i = 1; i < codes.length; i++) {
        const a = String.fromCodePoint.apply(null, codes.slice(0, i));
        const b = String.fromCodePoint.apply(null, codes.slice(i));
        const wa = textWidth(font, a, size);
        const wb = textWidth(font, b, size);
        if (wa <= maxWidth && wb <= maxWidth) {
            const diff = Math.abs(wa - wb);
            if (diff < bestDiff) {
                bestDiff = diff;
                best = [a, b];
            }
        }
    }
    if (best) return best;
    let cut = 0;
    for (let i = 1; i < codes.length; i++) {
        const a = String.fromCodePoint.apply(null, codes.slice(0, i));
        if (textWidth(font, a, size) <= maxWidth) cut = i;
        else break;
    }
    if (cut > 0) {
        const first = String.fromCodePoint.apply(null, codes.slice(0, cut));
        const rest = String.fromCodePoint.apply(null, codes.slice(cut));
        return [fitText(font, first, maxWidth, size), fitText(font, rest, maxWidth, size)];
    }
    return [fitText(font, value, maxWidth, size)];
}

function blurAlphaCanvas(cv, radius, passes) {
    const w = cv.w, h = cv.h;
    const r = Math.max(1, radius);
    let src = cv.data;
    for (let pass = 0; pass < passes; pass++) {
        const tmp = Buffer.alloc(src.length);
        for (let y = 0; y < h; y++) {
            for (let x = 0; x < w; x++) {
                let sum = 0, n = 0;
                const x0 = Math.max(0, x - r);
                const x1 = Math.min(w - 1, x + r);
                for (let xx = x0; xx <= x1; xx++) {
                    sum += src[(y * w + xx) * 4 + 3];
                    n++;
                }
                tmp[(y * w + x) * 4 + 3] = Math.round(sum / n);
            }
        }
        const dst = Buffer.alloc(src.length);
        for (let y = 0; y < h; y++) {
            for (let x = 0; x < w; x++) {
                let sum = 0, n = 0;
                const y0 = Math.max(0, y - r);
                const y1 = Math.min(h - 1, y + r);
                for (let yy = y0; yy <= y1; yy++) {
                    sum += tmp[(yy * w + x) * 4 + 3];
                    n++;
                }
                dst[(y * w + x) * 4 + 3] = Math.round(sum / n);
            }
        }
        src = dst;
    }
    cv.data.fill(0);
    for (let i = 3; i < src.length; i += 4) cv.data[i] = src[i];
}

function drawCoverShadow(cv) {
    const x = 316, y = 82, w = 184, h = 184, radius = 20;
    // Adapt the shadow strength to the local background brightness: bright
    // cover backgrounds need a much lighter shadow to avoid a dirty dark halo.
    let lumaSum = 0, lumaCount = 0;
    for (let py = 52; py < 316; py += 4) {
        for (let px = 288; px < 536; px += 4) {
            const i = (py * WIDTH + px) * 4;
            lumaSum += cv.data[i] * 0.2126 + cv.data[i + 1] * 0.7152 + cv.data[i + 2] * 0.0722;
            lumaCount++;
        }
    }
    const light = smoothstep((lumaSum / Math.max(1, lumaCount) - 70) / 130);
    const strength = 1 - 0.58 * light;

    const ox = 288, oy = 54, sw = 248, sh = 260;
    const lx = x - ox, ly = y - oy;
    const ambient = new Canvas(sw, sh);
    ambient.fillRoundRect(lx, ly + 9, w, h, radius + 2, [0, 0, 0, 255]);
    blurAlphaCanvas(ambient, 6, 2);
    const contact = new Canvas(sw, sh);
    contact.fillRoundRect(lx + 4, ly + 7, w - 8, h - 2, radius - 2, [0, 0, 0, 255]);
    blurAlphaCanvas(contact, 2, 1);

    for (let py = 0; py < sh; py++) {
        const wy = oy + py;
        if (wy < 0 || wy >= HEIGHT) continue;
        for (let px = 0; px < sw; px++) {
            const wx = ox + px;
            if (wx < 0 || wx >= WIDTH) continue;
            const si = (py * sw + px) * 4 + 3;
            const a1 = ambient.data[si] / 255 * 0.22 * strength;
            const a2 = contact.data[si] / 255 * 0.10 * strength;
            const alpha = 1 - (1 - a1) * (1 - a2);
            if (alpha > 0.003) cv.blend(wx, wy, 4, 10, 20, alpha);
        }
    }
}

function renderMediaBase(media, cover, font, background) {
    const cv = new Canvas(WIDTH, HEIGHT);
    if (background && background.length === WIDTH * HEIGHT * 4) {
        Buffer.from(background).copy(cv.data);
    } else {
        renderBackground(cover).data.copy(cv.data);
    }
    // Cover artwork: no frame/border or highlight arc; a soft, low-opacity
    // cool shadow (adapted to the background brightness) gives gentle depth.
    drawCoverShadow(cv);
    if (cover) {
        const thumb = squareCrop(cover, 184);
        cv.drawRgba(thumb, 184, 184, 316, 82, 184, 184, 20);
    } else {
        // No music-note glyph placeholder; keep a plain dark rounded tile.
        cv.fillRoundRect(316, 82, 184, 184, 20, [20, 32, 48, 255]);
    }
    // title / artist / album with more generous line spacing
    const title = String(media.title || media.artist || '');
    drawOutlinedText(cv, font, title, 524, 120, 290, 42, [255, 255, 255, 255], 'left', true);
    if (media.artist && media.artist !== title) drawOutlinedText(cv, font, media.artist, 524, 172, 290, 24, [216, 228, 242, 255], 'left', false);
    if (media.album) drawOutlinedText(cv, font, media.album, 524, 206, 290, 18, [148, 168, 191, 255], 'left', false);
    cv.fillRect(524, 226, 286, 1, [255, 255, 255, 26]);

    // CarLife pushes only the current line; long lines are split into two
    // centered rows (no online LRC lookup and no previous/next line, and no
    // underline beam under the lyric).
    const lyrics = Array.isArray(media.lyrics) ? media.lyrics : [];
    const current = lyrics.length ? String(lyrics[lyrics.length - 1] || '') : '';
    const lyricMax = 500;
    if (current) {
        const needsWrap = textWidth(font, current, 34) > lyricMax;
        const lyricSize = needsWrap ? 28 : 34;
        const lines = wrapLyricLines(font, current, lyricMax, lyricSize).slice(0, 2);
        const baselines = lines.length > 1 ? [340, 386] : [356];
        for (let i = 0; i < lines.length; i++) {
            const line = lines[i];
            cv.drawText(font, line, 316, textTop(baselines[i], lyricSize) + 2, lyricMax, lyricSize, [69, 214, 255, 80], 'center', true);
            drawOutlinedText(cv, font, line, 316, baselines[i], lyricMax, lyricSize, [255, 255, 255, 255], 'center', true);
        }
    } else {
        drawOutlinedText(cv, font, '\u6682\u65e0\u6b4c\u8bcd', 316, 368, lyricMax, 26, [140, 156, 174, 220], 'center', false);
    }

    // Thin dark glass progress track; the glowing fill and larger time labels
    // live in the small renderKnob overlay so progress updates stay cheap.
    cv.fillRoundRect(316, 434, 494, 6, 3, [4, 8, 14, 145]);
    cv.strokeRoundRect(316, 434, 494, 6, 3, 0.7, [255, 255, 255, 34]);
    return cv.data;
}

const EQ_HEIGHTS = [6, 12, 18, 9, 24, 14, 8, 20, 12, 26, 10, 16, 22, 8, 14, 20, 11, 28, 16, 8, 22, 13, 18, 9];
const EQ_W = 288;
const EQ_H = 56;

function renderEq(phase) {
    // Taller equalizer bars, positioned close to the divider line under the
    // title/artist/album block (layer moved up to y=232).
    const cv = new Canvas(EQ_W, EQ_H);
    const bottom = EQ_H - 6;
    for (let i = 0; i < EQ_HEIGHTS.length; i++) {
        const base = EQ_HEIGHTS[i] * 1.65;
        const osc = 0.62 + 0.38 * (0.5 + 0.5 * Math.sin(phase * (4.2 + (i % 5) * 0.45) + i * 0.9));
        const h = Math.max(7, Math.round(base * osc));
        const x = 4 + i * 12;
        const col = eqColor(i / (EQ_HEIGHTS.length - 1));
        cv.fillRoundRect(x, bottom - h, 4.5, h, 2.2, [col[0], col[1], col[2], 235]);
    }
    return cv.data;
}

function renderKnob(phase, frac, positionMs, durationMs, font) {
    // Glowing thin progress bar (no thumb/dot); bright core + soft bloom, with
    // larger time labels. Kept in the small overlay so updates stay cheap.
    const cv = new Canvas(502, 44);
    const f = clamp(frac, 0, 1);
    if (f > 0.0005) {
        const fillW = Math.max(6, 494 * f);
        // soft outer bloom + brighter inner glow behind the core line
        cv.fillRoundRect(2, 12, Math.min(498, fillW + 4), 16, 8, [176, 218, 255, 26]);
        cv.fillRoundRect(3, 14, Math.min(497, fillW + 2), 11, 5.5, [206, 234, 255, 46]);
        drawGradientBar(cv, 4, 16, fillW, 6, 3, function (t) {
            const c = mixRgb([255, 255, 255], [206, 232, 255], t);
            return [c[0], c[1], c[2], 242];
        });
    }
    if (font) {
        const position = Number(positionMs) || 0;
        const duration = Number(durationMs) || 0;
        drawPlainText(cv, font, fmtTime(position), 4, 39, 140, 16, [224, 235, 247, 228], 'left', false);
        drawPlainText(cv, font, '-' + fmtTime(Math.max(0, duration - position)), 362, 39, 136, 16, [168, 182, 202, 210], 'right', false);
    }
    return cv.data;
}

/* ---------- top date card (weather display removed) ---------- */

const WEEKDAYS = ['\u5468\u65e5', '\u5468\u4e00', '\u5468\u4e8c', '\u5468\u4e09', '\u5468\u56db', '\u5468\u4e94', '\u5468\u516d'];

function dateLabel(now) {
    const d = now || new Date();
    return (d.getMonth() + 1) + '\u6708' + d.getDate() + '\u65e5 ' + WEEKDAYS[d.getDay()];
}

function altitudeLabel(altitudeM) {
    return (typeof altitudeM === 'number' && isFinite(altitudeM))
        ? (Math.round(altitudeM) + 'm')
        : '--';
}

const COMPASS_DIRS = ['\u5317', '\u4e1c\u5317', '\u4e1c', '\u4e1c\u5357',
    '\u5357', '\u897f\u5357', '\u897f', '\u897f\u5317'];

function compassLabel(headingDeg) {
    if (typeof headingDeg !== 'number' || !isFinite(headingDeg)) return '\u65b9\u5411 --';
    const deg = ((headingDeg % 360) + 360) % 360;
    const dir = COMPASS_DIRS[Math.round(deg / 45) % 8];
    return dir + Math.round(deg) + '\u00b0';
}

/* How far the lowest visible glyph of a text sits below the drawText
 * baseline parameter (font atlas top offsets included), in pixels. Used to
 * bottom-align text segments and icons on one horizontal line. */
function textBottomOffset(font, text, size) {
    const scale = size / font.meta.size;
    const codes = charCodePoints(String(text || ''));
    let lowest = 0;
    for (let i = 0; i < codes.length; i++) {
        const glyph = glyphFor(font, codes[i]);
        if (!glyph) continue;
        const bottom = (glyph[5] + glyph[3]) * scale;
        if (bottom > lowest) lowest = bottom;
    }
    return lowest - size * 0.82;
}

/* Thin-line mountain + amber elevation arrow (Option B), 30px design box. */
function drawAltitudeIcon(cv, cx, cy, size, color) {
    const s = size / 30;
    const pt = function (x, y) { return [cx + x * s, cy + y * s]; };
    const line = function (x1, y1, x2, y2, width, c) {
        const a = pt(x1, y1), b = pt(x2, y2);
        cv.drawLine(a[0], a[1], b[0], b[1], Math.max(1.2, width * s), c);
    };
    const ridge = [[-14, 12], [-4.5, -7], [0.5, 1], [6, -5], [14, 12]];
    for (let i = 0; i < ridge.length - 1; i++) {
        line(ridge[i][0], ridge[i][1], ridge[i + 1][0], ridge[i + 1][1], 1.9, color);
    }
    line(-7.5, 1.5, -4.5, 4.5, 1.4, color);
    line(-4.5, 4.5, -1, 0, 1.4, color);
    const amber = [255, 154, 74, 255];
    line(11, -10, 11, -4, 1.9, amber);
    line(8, -7, 11, -10, 1.9, amber);
    line(11, -10, 14, -7, 1.9, amber);
}

/* Thin-line compass ring + cardinal ticks + amber diamond needle. */
function drawCompassIcon(cv, cx, cy, radius, color, headingDeg) {
    const r = radius;
    cv.strokeCircle(cx, cy, r, 1.55, [color[0], color[1], color[2], 220]);
    cv.strokeCircle(cx, cy, r * 0.62, 1.0, [color[0], color[1], color[2], 42]);
    for (let k = 0; k < 4; k++) {
        const a = k * Math.PI / 2;
        const r1 = r - 3.4;
        const r2 = r - 0.9;
        cv.drawLine(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1,
            cx + Math.cos(a) * r2, cy + Math.sin(a) * r2, 1.5,
            [color[0], color[1], color[2], k === 0 ? 230 : 140]);
    }
    const heading = (typeof headingDeg === 'number' && isFinite(headingDeg)) ? headingDeg : 0;
    const rad = heading * Math.PI / 180;
    const nx = Math.sin(rad), ny = -Math.cos(rad);
    const amber = [255, 154, 74, 255];
    cv.drawLine(cx, cy, cx + nx * r * 0.72, cy + ny * r * 0.72, Math.max(2.6, r * 0.14), amber);
    cv.drawLine(cx, cy, cx - nx * r * 0.34, cy - ny * r * 0.34, Math.max(1.8, r * 0.09),
        [255, 154, 74, 110]);
    cv.fillCircle(cx, cy, 2.1, [242, 246, 251, 255]);
}

function drawTopSeparator(cv, x, y0, y1) {
    const mid = Math.round(x);
    for (let y = y0; y <= y1; y++) {
        const t = (y - y0) / Math.max(1, y1 - y0);
        const a = Math.sin(Math.PI * t) * 70;
        if (a > 1) cv.blend(mid, y, 210, 224, 240, a / 255);
    }
}

function renderTopCard(now, font, altitudeM, headingDeg) {
    // Option B: refined single-line xView — thin-line icons, 28px values,
    // fading hairline divider and Comfort-amber needle accents.
    const cv = new Canvas(480, 78);
    const f = font || fontForTop;
    const hasAlt = typeof altitudeM === 'number' && isFinite(altitudeM);
    const altNum = hasAlt ? String(Math.round(altitudeM)) : '--';
    const altUnit = hasAlt ? 'm' : '';
    let compDir, compDeg;
    if (typeof headingDeg === 'number' && isFinite(headingDeg)) {
        const deg = ((headingDeg % 360) + 360) % 360;
        compDir = COMPASS_DIRS[Math.round(deg / 45) % 8];
        compDeg = Math.round(deg) + '\u00b0';
    } else {
        compDir = '\u65b9\u5411';
        compDeg = '--';
    }
    const white = [242, 246, 251, 255];
    const silver = [203, 216, 230, 255];
    const muted = [142, 166, 191, 255];
    const iconGap = 9;
    const sepGap = 18;
    const sepW = 1;
    const valueGap = 5;
    const unitSize = 16;
    let size = 32;
    let iconSize, dirSize, compassR, wAlt, wDir, wDeg, altBlock, headingBlock, compassD, total;
    for (;;) {
        iconSize = Math.round(size * 0.96);
        dirSize = Math.round(size * 0.86);
        compassR = size * 0.54;
        wAlt = textWidth(f, altNum, size) + (altUnit ? valueGap + textWidth(f, altUnit, unitSize) : 0);
        altBlock = wAlt;
        wDir = textWidth(f, compDir, dirSize);
        wDeg = textWidth(f, compDeg, size);
        headingBlock = wDir + valueGap + wDeg;
        compassD = compassR * 2;
        total = iconSize + iconGap + altBlock + sepGap + sepW + sepGap + compassD + iconGap + headingBlock;
        if (total <= 456 || size <= 22) break;
        size -= 1;
    }
    let x = (480 - total) / 2;
    const baseline = Math.round(39 + size * 0.40);
    const cy = 39;

    drawAltitudeIcon(cv, x + iconSize / 2, cy, iconSize, silver);
    x += iconSize + iconGap;
    drawPlainText(cv, f, altNum, x, baseline, Math.ceil(textWidth(f, altNum, size)) + 4, size, white, 'left', true);
    if (altUnit) {
        drawPlainText(cv, f, altUnit, x + textWidth(f, altNum, size) + valueGap, baseline,
            Math.ceil(textWidth(f, altUnit, unitSize)) + 4, unitSize, muted, 'left', false);
    }
    x += altBlock + sepGap;
    drawTopSeparator(cv, x, 23, 55);
    x += sepW + sepGap;
    drawCompassIcon(cv, x + compassR, cy, compassR, silver, headingDeg);
    x += compassD + iconGap;
    drawPlainText(cv, f, compDir, x, baseline, Math.ceil(wDir) + 4, dirSize, silver, 'left', false);
    drawPlainText(cv, f, compDeg, x + wDir + valueGap, baseline, Math.ceil(wDeg) + 4, size, white, 'left', true);
    return cv.data;
}

/* ---------- top navigation ETA (same visual family as bottom xView) ---------- */

function drawEtaFlag(cv, cx, cy, size, color) {
    const s = size / 30;
    const pt = function (x, y) { return [cx + x * s, cy + y * s]; };
    const line = function (x1, y1, x2, y2, width, c) {
        const a = pt(x1, y1), b = pt(x2, y2);
        cv.drawLine(a[0], a[1], b[0], b[1], Math.max(1.2, width * s), c);
    };
    line(-6, 13, -6, -12, 1.8, color);
    const flag = [[-6, -10], [9, -10], [5, -5], [9, 0], [-6, 0]];
    for (let i = 0; i < flag.length - 1; i++) {
        line(flag[i][0], flag[i][1], flag[i + 1][0], flag[i + 1][1], 1.8, color);
    }
    const top = pt(-6, -12);
    cv.fillCircle(top[0], top[1], Math.max(1.4, 1.7 * s), [255, 154, 74, 255]);
}

function drawEtaClock(cv, cx, cy, color) {
    cv.strokeCircle(cx, cy, 9.8, 1.6, [color[0], color[1], color[2], 220]);
    cv.drawLine(cx, cy - 5.4, cx, cy, 1.6, [color[0], color[1], color[2], 230]);
    cv.drawLine(cx, cy, cx + 4.2, cy + 2.4, 1.6, [color[0], color[1], color[2], 230]);
    cv.fillCircle(cx, cy, 1.7, [242, 246, 251, 255]);
}

function formatEtaData(nav, nowMs, speedKmh) {
    if (!nav || typeof nav !== 'object' || nav.active !== true || nav.stale === true) return null;
    // CarWith 0x10030 only supplies the current segment's remainDistance and
    // totalDistance, not the whole-route remaining distance/time.  Prefer the
    // full-route fields when present, then fall back to the next-turn distance
    // and estimate arrival/minutes from the live vehicle speed.
    let dist = finiteOrNull(nav.remainingDistanceMeters);
    let estimated = false;
    if (dist === null || dist < 0) {
        dist = finiteOrNull(nav.distanceToManeuverMeters);
        estimated = true;
    }
    if (dist === null || dist < 0) return null;
    let remSec = finiteOrNull(nav.remainingTimeSeconds);
    const etaSec = finiteOrNull(nav.etaEpochSeconds);
    let etaMs = null;
    if (etaSec !== null && etaSec > 0) etaMs = etaSec * 1000;
    else if (remSec !== null && remSec >= 0) {
        const base = finiteOrNull(nav.timestamp) && nav.timestamp > 0 ? nav.timestamp : nowMs;
        etaMs = base + remSec * 1000;
    } else {
        const liveSpeed = finiteOrNull(speedKmh);
        const kph = liveSpeed !== null && liveSpeed > 0 ? clamp(liveSpeed, 8, 160) : 30;
        remSec = Math.max(1, dist / (kph / 3.6));
        etaMs = nowMs + remSec * 1000;
        estimated = true;
    }
    if (etaMs === null) return null;
    const remainingSec = (remSec !== null && remSec >= 0) ? remSec : Math.max(0, (etaMs - nowMs) / 1000);
    const minutes = Math.max(0, Math.round(remainingSec / 60));
    const dt = new Date(etaMs);
    const etaText = (dt.getHours() < 10 ? '0' : '') + dt.getHours() + ':' +
        (dt.getMinutes() < 10 ? '0' : '') + dt.getMinutes();
    let distanceText, unit;
    if (dist >= 1000) {
        distanceText = (dist / 1000).toFixed(1);
        unit = 'km';
    } else {
        distanceText = String(Math.round(dist));
        unit = 'm';
    }
    return {
        distanceText: distanceText,
        unit: unit,
        etaText: etaText,
        remainingText: minutes + ' min',
        estimated: estimated,
        visualKey: [distanceText, unit, etaText, minutes].join('|'),
    };
}

function renderEtaCard(data, font) {
    const cv = new Canvas(480, 78);
    const f = font || fontForTop;
    const white = [242, 246, 251, 255];
    const silver = [203, 216, 230, 255];
    const muted = [142, 166, 191, 255];
    const iconSize = 30;
    const clockD = 22;
    const valueSize = 26;
    const unitSize = 16;
    const gapIcon = 8;
    const gapGroup = 18;
    const gapClock = 8;
    const gapRem = 16;
    const gapUnit = 5;
    const wDistNum = textWidth(f, data.distanceText, valueSize);
    const wDistUnit = textWidth(f, data.unit, unitSize);
    const wEta = textWidth(f, data.etaText, valueSize);
    const wRem = textWidth(f, data.remainingText, unitSize);
    const total = iconSize + gapIcon + wDistNum + gapUnit + wDistUnit + gapGroup +
        clockD + gapClock + wEta + gapRem + wRem;
    let x = (480 - total) / 2;
    const cy = 39;
    const baseline = 50;

    drawEtaFlag(cv, x + iconSize / 2, cy, iconSize, silver);
    x += iconSize + gapIcon;
    drawPlainText(cv, f, data.distanceText, x, baseline, Math.ceil(wDistNum) + 4, valueSize, white, 'left', true);
    x += wDistNum + gapUnit;
    drawPlainText(cv, f, data.unit, x, baseline, Math.ceil(wDistUnit) + 4, unitSize, muted, 'left', false);
    x += wDistUnit + gapGroup;
    drawEtaClock(cv, x + clockD / 2, cy, silver);
    x += clockD + gapClock;
    drawPlainText(cv, f, data.etaText, x, baseline, Math.ceil(wEta) + 4, valueSize, white, 'left', true);
    x += wEta + gapRem;
    drawPlainText(cv, f, data.remainingText, x, baseline, Math.ceil(wRem) + 4, unitSize, muted, 'left', false);
    return cv.data;
}
let fontForTop = null;

/* ---------- drawing helpers for widgets ---------- */

function drawRadialGlow(cv, cx, cy, rx, ry, color, maxAlpha) {
    if (!(maxAlpha > 0)) return;
    const x0 = Math.max(0, Math.floor(cx - rx));
    const x1 = Math.min(cv.w - 1, Math.ceil(cx + rx));
    const y0 = Math.max(0, Math.floor(cy - ry));
    const y1 = Math.min(cv.h - 1, Math.ceil(cy + ry));
    for (let py = y0; py <= y1; py++) {
        const dy = (py + 0.5 - cy) / ry;
        for (let px = x0; px <= x1; px++) {
            const dx = (px + 0.5 - cx) / rx;
            const d = Math.sqrt(dx * dx + dy * dy);
            if (d >= 1) continue;
            const f = 1 - d;
            cv.blend(px, py, color[0], color[1], color[2], maxAlpha * f * f);
        }
    }
}

function finiteOrNull(v) {
    return typeof v === 'number' && isFinite(v) ? v : null;
}

/* ---------- multi-function BC widget (3 cards) ---------- */

const BC_WHITE = [242, 246, 251, 255];
const BC_LABEL = [142, 176, 212, 255];
const BC_UNIT = [138, 163, 190, 255];
const BC_CYAN = [69, 214, 255, 255];
const BC_LIGHT_CYAN = [166, 236, 255, 255];
const BC_ORANGE = [255, 180, 92, 255];
const BC_BLUE = [132, 169, 206, 255];
const BC_VIOLET = [124, 140, 255, 255];
const BC_TEMP = [132, 169, 206, 255];

let carSpriteCache = null;
function getCarSprite() {
    if (carSpriteCache) return carSpriteCache;
    try {
        const s = carSchematic.getCarTopSchematic();
        carSpriteCache = { data: s.d, w: s.w, h: s.h, frontAxleY: s.frontAxleY, rearAxleY: s.rearAxleY };
    } catch (e) {
        carSpriteCache = null;
    }
    return carSpriteCache;
}

function vehicleUnits(vehicle) {
    return unitsMod.normalizeUnits(vehicle && vehicle.units);
}

function tpmsValue(vehicle, corner, key) {
    if (!vehicle || !vehicle.tpms || !vehicle.tpms[corner]) return null;
    const v = vehicle.tpms[corner][key];
    return typeof v === 'number' && isFinite(v) ? v : null;
}

function drawCenteredText(cv, font, text, cx, baseline, maxWidth, size, color, bold, outlined) {
    const x = cx - maxWidth / 2;
    if (outlined) drawOutlinedText(cv, font, text, x, baseline, maxWidth, size, color, 'center', bold);
    else drawPlainText(cv, font, text, x, baseline, maxWidth, size, color, 'center', bold);
}

function drawRightOutlined(cv, font, text, rightX, baseline, size, color, bold) {
    const w = textWidth(font, text, size) + 8;
    drawOutlinedText(cv, font, text, rightX - w, baseline, w, size, color, 'right', bold);
}

function drawLeftOutlined(cv, font, text, x, baseline, size, color, bold) {
    const w = textWidth(font, text, size) + 8;
    drawOutlinedText(cv, font, text, x, baseline, w, size, color, 'left', bold);
}

function drawValueUnitLeft(cv, font, x, baseline, number, unit, numSize, unitSize, numColor, unitColor, boldNum) {
    const nw = textWidth(font, number, numSize);
    drawLeftOutlined(cv, font, number, x, baseline, numSize, numColor, boldNum !== false);
    if (unit) drawPlainText(cv, font, unit, x + nw + 5, baseline, textWidth(font, unit, unitSize) + 6, unitSize, unitColor, 'left', false);
}

function drawValueUnitCentered(cv, font, cx, baseline, number, unit, numSize, unitSize, numColor, unitColor, boldNum, outlineNum) {
    const nw = textWidth(font, number, numSize);
    const uw = unit ? textWidth(font, unit, unitSize) : 0;
    const gap = unit ? 4 : 0;
    const total = nw + gap + uw;
    let x = cx - total / 2;
    if (outlineNum === false) drawPlainText(cv, font, number, x, baseline, nw + 8, numSize, numColor, 'left', !!boldNum);
    else drawOutlinedText(cv, font, number, x, baseline, nw + 8, numSize, numColor, 'left', boldNum !== false);
    x += nw + gap;
    if (unit) drawPlainText(cv, font, unit, x, baseline, uw + 8, unitSize, unitColor, 'left', false);
}

function drawPageDots(cv, activeIndex) {
    const xs = [182, 196, 210];
    for (let i = 0; i < xs.length; i++) {
        cv.fillCircle(xs[i], 320, 3.2, i === activeIndex ? BC_CYAN : [255, 255, 255, 64]);
    }
}

function drawBcProgress(cv, x, y, w, fraction, color) {
    cv.fillRoundRect(x, y, w, 5, 2.5, [255, 255, 255, 31]);
    const f = clamp(Number(fraction) || 0, 0, 1);
    const fw = w * f;
    if (fw > 0.8) cv.fillRoundRect(x, y, fw, 5, 2.5, color);
    const px = x + fw, py = y + 2.5;
    cv.fillCircle(px, py, 6, [color[0], color[1], color[2], 70]);
    cv.fillCircle(px, py, 2.8, [255, 255, 255, 235]);
}

/* BC1: vehicle status - TPMS around the cockpit car sprite + 12V / temps. */
function renderBC1(vehicle, font) {
    const cv = new Canvas(392, 338);
    drawRadialGlow(cv, 196, 116, 132, 118, [42, 110, 168], 0.18);

    // Larger top-view car/TPMS area: near native sprite size (108x216 -> 112x224).
    const carX = 140, carY = 8, carW = 112, carH = 224;
    const sprite = getCarSprite();
    if (sprite) {
        cv.drawRgba(sprite.data, sprite.w, sprite.h, carX, carY, carW, carH, 0);
    }
    const scale = carH / 216;
    const frontCy = carY + 47 * scale;
    const rearCy = carY + 167 * scale;
    const barW = 10, barH = 32;
    const leftX = carX + 4;
    const rightX = carX + carW - 4 - barW;
    const bars = [[leftX, frontCy], [rightX, frontCy], [leftX, rearCy], [rightX, rearCy]];
    for (let i = 0; i < bars.length; i++) {
        const bx = bars[i][0], bcy = bars[i][1];
        const by = bcy - barH / 2;
        cv.fillRoundRect(bx - 2, by - 2, barW + 4, barH + 4, 6, [196, 210, 226, 34]);
        cv.fillRoundRect(bx, by, barW, barH, 4, [30, 39, 52, 250]);
        cv.strokeRoundRect(bx, by, barW, barH, 4, 1.4, [205, 220, 236, 225]);
        cv.fillRoundRect(bx + 3, by + 7, 3.4, barH - 14, 1.7, [116, 150, 184, 130]);
    }
    const axleYs = [frontCy, rearCy];
    for (let i = 0; i < axleYs.length; i++) {
        const cy = axleYs[i];
        cv.drawLine(leftX - 12, cy, leftX - 3, cy, 1.5, [142, 160, 182, 115]);
        cv.drawLine(rightX + barW + 3, cy, rightX + barW + 12, cy, 1.5, [142, 160, 182, 115]);
    }

    const units = vehicleUnits(vehicle);
    const labels = ['FL', 'FR', 'RL', 'RR'];
    for (let i = 0; i < labels.length; i++) {
        const left = (i % 2) === 0;
        const axleCy = i < 2 ? frontCy : rearCy;
        const corner = labels[i];
        const pf = unitsMod.formatPressure(tpmsValue(vehicle, corner, 'pressureBar'), units, 1);
        const tf = unitsMod.formatTemp(tpmsValue(vehicle, corner, 'tempC'), units);
        const pBase = axleCy - 9 + 35 * 0.41;
        const tBase = axleCy + 20 + 18 * 0.41;
        const tx = left ? 126 : 264;
        if (left) {
            drawRightOutlined(cv, font, pf.unit, tx, pBase, 13, BC_UNIT, false);
            const uw = textWidth(font, pf.unit, 13);
            drawRightOutlined(cv, font, pf.number, tx - uw - 5, pBase, 35, BC_WHITE, true);
            drawRightOutlined(cv, font, tf.text, tx, tBase, 18, BC_TEMP, false);
        } else {
            const nw = textWidth(font, pf.number, 35);
            drawLeftOutlined(cv, font, pf.number, tx, pBase, 35, BC_WHITE, true);
            drawPlainText(cv, font, pf.unit, tx + nw + 5, pBase, 44, 13, BC_UNIT, 'left', false);
            drawPlainText(cv, font, tf.text, tx, tBase, 90, 18, BC_TEMP, 'left', false);
        }
    }

    // Compact bottom vitals strip: tighter label/value spacing frees height
    // for the larger TPMS/car area above.
    cv.fillRect(12, 250, 368, 1, [255, 255, 255, 32]);
    const dividers = [124, 209, 295];
    for (let i = 0; i < dividers.length; i++) cv.fillRect(dividers[i], 256, 1, 64, [255, 255, 255, 30]);
    const cols = [
        [69, '\u84c4\u7535\u6c60'],
        [167, '\u6c34\u6e29'],
        [252, '\u673a\u6cb9'],
        [337, '\u53d8\u901f\u7bb1'],
    ];
    for (let i = 0; i < cols.length; i++) {
        drawPlainText(cv, font, cols[i][1], cols[i][0] - 50, 268, 100, 17, BC_LABEL, 'center', false);
    }
    const v12 = finiteOrNull(vehicle && vehicle.v12);
    const soc = finiteOrNull(vehicle && vehicle.soc12);
    const vNum = v12 !== null ? v12.toFixed(1) : '--';
    const pNum = soc !== null ? String(Math.round(soc)) : '--';
    // Battery voltage/state-of-charge stacked vertically with V and % as
    // separate units, styled like the other readings: large white bold number
    // plus smaller blue-gray unit; the two-line block's center aligns with the
    // adjacent temperature value centers.
    const battNumSize = 18;
    const battUnitSize = 10;
    drawValueUnitCentered(cv, font, 69, 292, vNum, 'V', battNumSize, battUnitSize,
        BC_WHITE, BC_UNIT, true, true);
    drawValueUnitCentered(cv, font, 69, 311, pNum, '%', battNumSize, battUnitSize,
        BC_WHITE, BC_UNIT, true, true);
    const temps = [
        [167, vehicle && vehicle.coolantTempC],
        [252, vehicle && vehicle.oilTempC],
        [337, vehicle && vehicle.gearboxOilC],
    ];
    for (let i = 0; i < temps.length; i++) {
        const tf = unitsMod.formatTemp(temps[i][1], units);
        drawValueUnitCentered(cv, font, temps[i][0], 304, tf.number, tf.unit, 34, 15, BC_WHITE, BC_UNIT, true, true);
    }
    return cv.data;
}

/* BC2: fuel & mileage - odometer / trip / instant fuel / trip average fuel. */
function renderBC2(vehicle, font) {
    const cv = new Canvas(392, 338);
    drawRadialGlow(cv, 86, 84, 108, 100, [255, 154, 74], 0.09);
    drawRadialGlow(cv, 312, 244, 108, 100, [69, 166, 255], 0.10);
    const units = vehicleUnits(vehicle);

    // top row: trip mileage / total mileage (positions swapped)
    cv.fillRoundRect(20, 28, 3.5, 18, 1.75, [69, 214, 255, 235]);
    drawPlainText(cv, font, '\u884c\u7a0b\u91cc\u7a0b', 36, 43, 150, 19, BC_LABEL, 'left', false);
    const trip = unitsMod.formatDistance(vehicle && vehicle.tripKm, units);
    drawValueUnitLeft(cv, font, 20, 122, trip.number, trip.unit, 46, 18, BC_WHITE, BC_UNIT, true);
    cv.fillRect(198, 26, 1, 132, [255, 255, 255, 28]);

    cv.fillRoundRect(212, 28, 3.5, 18, 1.75, [132, 169, 206, 235]);
    drawPlainText(cv, font, '\u603b\u91cc\u7a0b', 228, 43, 150, 19, BC_LABEL, 'left', false);
    const odo = unitsMod.formatDistance(vehicle && vehicle.odoKm, units);
    drawValueUnitLeft(cv, font, 212, 122, odo.number, odo.unit, 46, 18, BC_WHITE, BC_UNIT, true);
    cv.fillRect(20, 174, 352, 1, [255, 255, 255, 28]);

    // bottom row: instant fuel / trip average fuel
    cv.fillRoundRect(20, 192, 3.5, 18, 1.75, [255, 180, 92, 235]);
    drawPlainText(cv, font, '\u77ac\u65f6\u6cb9\u8017', 36, 207, 150, 19, BC_LABEL, 'left', false);
    const inst = unitsMod.formatFuel(vehicle && vehicle.instFuelL100, units);
    drawValueUnitLeft(cv, font, 20, 274, inst.number, inst.unit, 46, 17, BC_WHITE, BC_UNIT, true);
    drawBcProgress(cv, 20, 298, 162, inst.fraction, BC_ORANGE);
    cv.fillRect(198, 190, 1, 132, [255, 255, 255, 28]);

    cv.fillRoundRect(212, 192, 3.5, 18, 1.75, [166, 236, 255, 235]);
    drawPlainText(cv, font, '\u884c\u7a0b\u5e73\u5747\u6cb9\u8017', 228, 207, 160, 19, BC_LABEL, 'left', false);
    const avg = unitsMod.formatFuel(vehicle && vehicle.avgFuelL100, units);
    drawValueUnitLeft(cv, font, 212, 274, avg.number, avg.unit, 46, 17, BC_WHITE, BC_UNIT, true);
    drawBcProgress(cv, 212, 298, 162, avg.fraction, BC_LIGHT_CYAN);
    return cv.data;
}

/* BC3: performance - G-force meter + Max G record + power / torque / boost. */
function renderBC3(vehicle, font) {
    const cv = new Canvas(392, 338);
    drawRadialGlow(cv, 96, 120, 100, 100, [255, 154, 74], 0.09);
    drawRadialGlow(cv, 300, 122, 100, 100, [69, 166, 255], 0.10);
    const units = vehicleUnits(vehicle);

    const cx = 196, cy = 122, R = 78;
    cv.fillCircle(cx, cy, R, [8, 14, 24, 195]);
    cv.strokeCircle(cx, cy, R, 1.8, [143, 166, 191, 140]);
    cv.strokeCircle(cx, cy, R * 0.66, 1, [255, 255, 255, 42]);
    cv.strokeCircle(cx, cy, R * 0.33, 1, [255, 255, 255, 32]);
    cv.drawLine(cx - R, cy, cx + R, cy, 1, [255, 255, 255, 26]);
    cv.drawLine(cx, cy - R, cx, cy + R, 1, [255, 255, 255, 26]);
    for (let k = 0; k < 24; k++) {
        const ang = k * Math.PI / 12;
        const r1 = R - 2;
        const r2 = R - (k % 6 === 0 ? 9 : 5);
        cv.drawLine(cx + Math.cos(ang) * r1, cy + Math.sin(ang) * r1,
            cx + Math.cos(ang) * r2, cy + Math.sin(ang) * r2,
            k % 6 === 0 ? 1.6 : 1.1, k % 6 === 0 ? [196, 214, 232, 120] : [196, 214, 232, 66]);
    }
    const gLong = finiteOrNull(vehicle && vehicle.gLong);
    const gLat = finiteOrNull(vehicle && vehicle.gLat);
    if (gLong !== null || gLat !== null) {
        let vx = gLat || 0;
        let vy = -(gLong || 0);
        const mag = Math.sqrt(vx * vx + vy * vy);
        if (mag > 1) { vx /= mag; vy /= mag; }
        const gx = cx + vx * R;
        const gy = cy + vy * R;
        const fracs = [0.28, 0.52, 0.76];
        for (let i = 0; i < fracs.length; i++) {
            cv.fillCircle(cx + (gx - cx) * fracs[i], cy + (gy - cy) * fracs[i], 4, [69, 214, 255, 40 + i * 30]);
        }
        cv.fillCircle(gx, gy, 14, [69, 214, 255, 58]);
        cv.fillCircle(gx, gy, 8, [69, 214, 255, 120]);
        cv.fillCircle(gx, gy, 5.4, [255, 255, 255, 255]);
        cv.strokeCircle(gx, gy, 5.4, 2.2, [69, 214, 255, 255]);
    }
    cv.fillCircle(cx, cy, 2.4, [255, 255, 255, 135]);

    // longitudinal / lateral G values (no unit), moved outward to clear the
    // enlarged gauge
    const gLeftCx = 58, gRightCx = 334;
    drawPlainText(cv, font, '\u7eb5\u5411 G', gLeftCx - 52, 104, 104, 17, BC_LABEL, 'center', false);
    drawCenteredText(cv, font, unitsMod.formatG(gLong, true), gLeftCx, 148, 104, 32, BC_ORANGE, true, true);
    drawPlainText(cv, font, '\u6a2a\u5411 G', gRightCx - 52, 104, 104, 17, BC_LABEL, 'center', false);
    drawCenteredText(cv, font, unitsMod.formatG(gLat, true), gRightCx, 148, 104, 32, BC_CYAN, true, true);

    // Max G pill moved above the enlarged gauge with a visible gap between
    // pill bottom (y=30) and gauge top (y=cy-R=44).
    const maxLabel = 'Max G';
    const maxValue = unitsMod.formatMaxG(vehicle && vehicle.maxG);
    const lw = textWidth(font, maxLabel, 15);
    const vw = textWidth(font, maxValue, 20);
    const totalRw = lw + 8 + vw;
    const pillW = totalRw + 30;
    const pillX = cx - pillW / 2;
    cv.fillRoundRect(pillX, 2, pillW, 28, 14, [8, 14, 24, 165]);
    cv.strokeRoundRect(pillX, 2, pillW, 28, 14, 1, [255, 255, 255, 38]);
    drawPlainText(cv, font, maxLabel, pillX + 15, 21.5, lw + 10, 15, BC_LABEL, 'left', false);
    drawPlainText(cv, font, maxValue, pillX + 15 + lw + 8, 22, vw + 10, 20, BC_WHITE, 'left', true);

    cv.fillRect(20, 220, 352, 1, [255, 255, 255, 28]);
    const dividers = [136, 256];
    for (let i = 0; i < dividers.length; i++) cv.fillRect(dividers[i], 226, 1, 104, [255, 255, 255, 30]);
    const cols = [
        { cx: 78, label: '\u529f\u7387', fmt: unitsMod.formatPower(vehicle && vehicle.powerKw, units), color: BC_CYAN, frac: null },
        { cx: 196, label: '\u626d\u77e9', fmt: unitsMod.formatTorque(vehicle && vehicle.torqueNm, units), color: BC_VIOLET, frac: null },
        { cx: 314, label: '\u6da1\u8f6e\u538b\u529b', fmt: unitsMod.formatPressure(vehicle && vehicle.boostBar, units, 2), color: BC_ORANGE, frac: null },
    ];
    const boostBar = finiteOrNull(vehicle && vehicle.boostBar);
    cols[2].frac = boostBar !== null ? clamp(boostBar / 1.6, 0, 1) : 0;
    for (let i = 0; i < cols.length; i++) {
        const c = cols[i];
        drawPlainText(cv, font, c.label, c.cx - 56, 247, 112, 17, BC_LABEL, 'center', false);
        drawValueUnitCentered(cv, font, c.cx, 300, c.fmt.number, c.fmt.unit, 35, 16, BC_WHITE, BC_UNIT, true, true);
        drawBcProgress(cv, c.cx - 38, 314, 76, c.frac !== null ? c.frac : c.fmt.fraction, c.color);
    }
    return cv.data;
}

/* ---------- service ---------- */

function fileKey(file) {
    try {
        const st = fs.statSync(file);
        return st.size + ':' + st.mtime.getTime();
    } catch (e) { return ''; }
}

function readJson(file) {
    try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch (e) { return null; }
}

function readDisplaySettings(file) {
    const raw = readJson(file);
    const d = raw && typeof raw === 'object'
        ? (raw.display && typeof raw.display === 'object' ? raw.display : raw)
        : {};
    let panel;
    if (typeof d.panel === 'boolean') panel = d.panel;
    else if ('top' in d || 'bc' in d) panel = d.top !== false && d.bc !== false;
    else panel = true;
    let xviewY = XVIEW_DEFAULT_Y;
    if (typeof d.xviewY === 'number' && isFinite(d.xviewY)) {
        xviewY = Math.round(d.xviewY);
    }
    xviewY = Math.max(XVIEW_MIN_Y, Math.min(XVIEW_MAX_Y, xviewY));
    let etaY = ETA_DEFAULT_Y;
    if (typeof d.etaY === 'number' && isFinite(d.etaY)) {
        etaY = Math.round(d.etaY);
    }
    etaY = Math.max(ETA_MIN_Y, Math.min(ETA_MAX_Y, etaY));
    return { media: d.media !== false, panel: panel, xviewY: xviewY, etaY: etaY };
}

const PAUSE_HOLD_MS = 2200;

// Equalizer/animation state follows CarLife progress updates: while position
// keeps advancing the bars animate; once progress stops (paused) they freeze.
function playbackActive(media, lastPositionChangeAt, now) {
    if (!media || !media.active) return false;
    if (media.paused === true || media.playing === false) return false;
    const changedAt = Number(lastPositionChangeAt) || 0;
    return (Number(now) || 0) - changedAt <= PAUSE_HOLD_MS;
}

function writeRaw(file, buf) {
    fs.writeFileSync(file, buf);
}

function mkdirp(dir) {
    if (!dir || fs.existsSync(dir)) return;
    mkdirp(path.dirname(dir));
    try { fs.mkdirSync(dir); } catch (e) { if (!fs.existsSync(dir)) throw e; }
}

function dumpFrames(args, font) {
    const dir = args.dumpDir;
    mkdirp(dir);
    let media = readJson(args.media) || { active: false };
    if (media.state && typeof media.state === 'object') media = media.state;
    let cover = null;
    try { cover = decodeCover(fs.readFileSync(args.cover)); } catch (e) {}
    const vehicle = readJson(args.vehicle) || {};
    const base = renderMediaBase(media, cover, font, null);
    writeRaw(path.join(dir, 'media-base.rgba'), base);
    writeRaw(path.join(dir, 'eq.rgba'), renderEq(1.2));
    writeRaw(path.join(dir, 'knob.rgba'), renderKnob(1.2, media.durationMs > 0 ? clamp((media.positionMs || 0) / media.durationMs, 0, 1) : 0,
        media.positionMs || 0, media.durationMs || 0, font));
    fontForTop = font;
    writeRaw(path.join(dir, 'top.rgba'), renderTopCard(new Date(), font,
        finiteOrNull(vehicle.altitudeM), finiteOrNull(vehicle.headingDeg)));
    writeRaw(path.join(dir, 'bc1.rgba'), renderBC1(vehicle, font));
    writeRaw(path.join(dir, 'bc2.rgba'), renderBC2(vehicle, font));
    writeRaw(path.join(dir, 'bc3.rgba'), renderBC3(vehicle, font));
    console.log('dumped frames to ' + dir);
}

function main() {
    const args = parseArgs(process.argv.slice(2));
    const font = loadFont(FONT_DIR);
    fontForTop = font;
    if (args.dumpDir) { dumpFrames(args, font); return; }

    const state = {
        media: null, cover: null, coverSha: '', coverToken: '', coverFailToken: '',
        bgData: null, bgSha: '', mediaKey: '', mediaVisualKey: '', mediaVisible: false,
        positionFrac: 0, positionMs: 0, durationMs: 0,
        lastPositionMs: null, lastPositionChangeAt: Date.now(), playing: false,
        eqPhase: 0, eqPausedDrawn: true,
        topVehicleKey: '', topAltitudeM: null, topHeadingDeg: null,
        topDrawnAltitude: undefined, topDrawnHeading: undefined,
        vehicle: null, vehicleKey: '', bcPage: 1, bcClicks: 0, bcInit: false, bcVisualKey: '',
        etaKey: '', etaNav: null, etaVisualKey: '', etaVisible: false,
        navActive: false, topVisible: false, topLayerY: null, etaLayerY: null,
        display: readDisplaySettings(args.displaySettings), displayApplied: '',
    };
    state.displayApplied = [state.display.media, state.display.panel,
        state.display.xviewY, state.display.etaY].join('|');
    let layer = { base: 0, eq: 0, knob: 0, top: 0, bc: 0, eta: 0 };
    let crReady = false;
    const cr = new ClusterRender('carwith_media', args.socket);

    function sendLayer(ref, frame) {
        if (!ref || !frame) return;
        cr.pixels(ref, null, frame);
    }
    function setVisible(ref, visible) {
        if (ref) cr.set(ref, { visible: !!visible });
    }

    function createLayers() {
        layer.base = cr.image({ target: args.target, klass: 'content', z: 0, x: 0, y: 0, w: WIDTH, h: HEIGHT, iw: WIDTH, ih: HEIGHT, visible: false, contend: true });
        layer.eq = cr.image({ target: args.target, klass: 'overlay', z: 2, x: 520, y: 232, w: EQ_W, h: EQ_H, iw: EQ_W, ih: EQ_H, visible: false, contend: false });
        layer.knob = cr.image({ target: args.target, klass: 'overlay', z: 3, x: 312, y: 418, w: 502, h: 44, iw: 502, ih: 44, visible: false, contend: false });
        if (!args.noPanel) {
            layer.top = cr.image({ target: 'panel', klass: 'overlay', z: 20, x: 720, y: state.display.xviewY, w: 480, h: 78, iw: 480, ih: 78, visible: false, contend: false });
            layer.bc = cr.image({ target: 'panel', klass: 'overlay', z: 21, x: 1268, y: 186, w: 392, h: 338, iw: 392, ih: 338, visible: false, contend: false });
            layer.eta = cr.image({ target: 'panel', klass: 'overlay', z: 22, x: 720, y: state.display.etaY, w: 480, h: 78, iw: 480, ih: 78, visible: false, contend: false });
        }
    }

    function mediaBaseFrame(media) {
        if (!state.bgData || state.bgSha !== state.coverToken) {
            state.bgData = renderBackground(state.cover).data;
            state.bgSha = state.coverToken;
        }
        return renderMediaBase(media, state.cover, font, state.bgData);
    }

    function hideMediaLayers() {
        [layer.base, layer.eq, layer.knob].forEach(function (r) { setVisible(r, false); });
    }

    function showMedia() {
        if (!crReady || !state.mediaVisible || !state.media) return;
        sendLayer(layer.base, mediaBaseFrame(state.media));
        setVisible(layer.base, true);
        sendLayer(layer.eq, renderEq(state.eqPhase || 0));
        setVisible(layer.eq, true);
        sendLayer(layer.knob, renderKnob(state.eqPhase || 0, state.positionFrac, state.positionMs, state.durationMs, font));
        setVisible(layer.knob, true);
        state.eqPausedDrawn = !state.playing;
    }

    function showTop() {
        if (!crReady || !layer.top) return;
        sendLayer(layer.top, renderTopCard(new Date(), font, state.topAltitudeM, state.topHeadingDeg));
        setVisible(layer.top, true);
        state.topVisible = true;
        state.topDrawnAltitude = state.topAltitudeM;
        state.topDrawnHeading = state.topHeadingDeg;
    }

    function showBc() {
        if (!crReady || !layer.bc) return;
        const page = state.bcPage;
        const vehicle = state.vehicle || {};
        sendLayer(layer.bc, page === 3 ? renderBC3(vehicle, font) : (page === 2 ? renderBC2(vehicle, font) : renderBC1(vehicle, font)));
        setVisible(layer.bc, true);
        state.bcVisualKey = page + '|' + bcDataKey(vehicle);
    }

    function applyDisplay(force) {
        const next = readDisplaySettings(args.displaySettings);
        const key = [next.media, next.panel, next.xviewY, next.etaY].join('|');
        if (!force && key === state.displayApplied) return;
        const prev = state.displayApplied;
        state.display = next;
        state.displayApplied = key;
        if (prev && prev !== key) {
            log('display toggles media=' + next.media + ' panel=' + next.panel +
                ' xviewY=' + next.xviewY + ' etaY=' + next.etaY);
        }
        if (!crReady) return;
        if (!next.media) hideMediaLayers();
        else if (state.mediaVisible && state.media) showMedia();
        if (layer.top) {
            if (next.panel) showTop();
            else {
                setVisible(layer.top, false);
                state.topVisible = false;
            }
        }
        if (layer.bc) {
            if (next.panel) showBc();
            else setVisible(layer.bc, false);
        }
        // Navigation state drives the xView/ETA positions and visibility.
        refreshEta(true);
    }

    cr.on('ready', function () {
        crReady = true;
        log('cluster-render ready; target=' + args.target + ' panel=' + (!args.noPanel));
        if (!layer.base) createLayers();
        applyDisplay(true);
    });
    cr.on('refused', function (op, ref, reason) { log('cluster-render refused ' + op + ' ref=' + ref + ': ' + reason); });
    cr.on('layer', function (ref, st, reason) { if (st === 'error') log('layer error: ' + reason); });
    cr.on('target', function (target, st, holder, reason) {
        if (target === args.target || target === 'panel') log('target ' + target + ' state=' + st + ' holder=' + (holder || '') + (reason ? ' reason=' + reason : ''));
    });
    cr.connect();

    function refreshMedia(force) {
        const key = fileKey(args.media) + '|' + fileKey(args.cover);
        if (!force && key === state.mediaKey) return;
        state.mediaKey = key;
        let media = readJson(args.media);
        if (media && media.state && typeof media.state === 'object') media = media.state;
        const coverInfo = media && media.cover ? media.cover : {};
        const sha = coverInfo.present ? String(coverInfo.sha256 || '') : '';
        const coverKey = fileKey(args.cover);
        const token = [sha, coverKey, media && media.title || '', media && media.artist || ''].join('|');
        if (force || token !== state.coverToken) {
            let decoded = null;
            if (sha) {
                try {
                    decoded = decodeCover(fs.readFileSync(args.cover));
                    if (!decoded) log('cover decode returned no image');
                } catch (e) {
                    decoded = null;
                    log('cover decode failed: ' + (e && e.message || e));
                }
            }
            if (sha && !decoded && state.coverFailToken !== token) {
                // Retry once on the next poll before accepting a missing cover.
                state.coverFailToken = token;
                state.mediaKey = '';
                return;
            }
            state.coverFailToken = '';
            state.coverToken = token;
            state.coverSha = sha;
            state.cover = decoded;
            state.bgData = null;
            state.bgSha = '';
        }
        const lyrics = media && Array.isArray(media.lyrics) ? media.lyrics : [];
        const active = !!(media && media.active && (media.title || media.artist));
        const wasVisible = state.mediaVisible;
        const now = Date.now();
        const pos = Number(media && media.positionMs) || 0;
        state.media = media;
        state.mediaVisible = active;
        state.positionMs = pos;
        state.durationMs = Number(media && media.durationMs) || 0;
        state.positionFrac = state.durationMs > 0 ? clamp(pos / state.durationMs, 0, 1) : 0;
        if (!active) {
            state.playing = false;
            state.lastPositionMs = null;
            if (wasVisible) {
                hideMediaLayers();
                log('media hidden');
            }
            state.mediaKey = key;
            return;
        }
        if (force || !wasVisible || state.lastPositionMs === null || pos !== state.lastPositionMs) {
            state.lastPositionChangeAt = now;
        }
        state.lastPositionMs = pos;
        state.playing = playbackActive(media, state.lastPositionChangeAt, now);
        // Progress/time updates are drawn only in the small renderKnob overlay;
        // the expensive 1088x480 base frame changes only with track/cover/lyrics.
        const visualKey = [
            media && media.active ? 1 : 0, media && media.title || '', media && media.artist || '', media && media.album || '',
            lyrics.join('\n'), sha, token,
        ].join('|');
        if (force || visualKey !== state.mediaVisualKey) {
            state.mediaVisualKey = visualKey;
            if (crReady && state.display.media) showMedia();
            log('media shown title=' + (media.title || '') + ' cover=' + sha.slice(0, 12));
        } else if (!wasVisible && crReady && state.display.media) {
            showMedia();
        }
    }

    function refreshEta(force) {
        if (!crReady) return;
        if (!state.display.panel) {
            if (layer.top && state.topVisible) { setVisible(layer.top, false); state.topVisible = false; }
            if (layer.eta && state.etaVisible) {
                setVisible(layer.eta, false);
                state.etaVisible = false;
            }
            state.etaVisualKey = '';
            return;
        }
        const nkey = fileKey(args.nav);
        if (force || nkey !== state.etaKey) {
            state.etaKey = nkey;
            state.etaNav = nkey ? readJson(args.nav) : null;
        }
        const navTs = finiteOrNull(state.etaNav && state.etaNav.timestamp);
        const navFresh = navTs === null || navTs <= 0 || (Date.now() - navTs) <= NAV_FRESH_MS;
        const active = !!(state.etaNav && state.etaNav.active === true && state.etaNav.stale !== true && navFresh);
        if (active !== state.navActive) {
            state.navActive = active;
            log('layout nav=' + (active ? 'active' : 'inactive') +
                ' xviewY=' + (active ? state.display.xviewY : XVIEW_TOP_Y));
        }
        if (layer.top) {
            // Non-navigation: xView sits at the top and ETA is hidden.
            // Navigation: xView returns to its bottom slot and ETA takes the top.
            const targetY = active ? state.display.xviewY : XVIEW_TOP_Y;
            if (state.topLayerY !== targetY) {
                cr.set(layer.top, { y: targetY });
                state.topLayerY = targetY;
            }
            if (!state.topVisible) { setVisible(layer.top, true); state.topVisible = true; }
        }
        if (!layer.eta) return;
        if (state.etaLayerY !== state.display.etaY) {
            cr.set(layer.eta, { y: state.display.etaY });
            state.etaLayerY = state.display.etaY;
        }
        const speed = finiteOrNull(state.vehicle && state.vehicle.speedKmh);
        const data = active ? formatEtaData(state.etaNav, Date.now(), speed) : null;
        if (!data) {
            if (state.etaVisible) {
                setVisible(layer.eta, false);
                state.etaVisible = false;
            }
            state.etaVisualKey = '';
            return;
        }
        if (!force && data.visualKey === state.etaVisualKey && state.etaVisible) return;
        state.etaVisualKey = data.visualKey;
        sendLayer(layer.eta, renderEtaCard(data, font));
        if (!state.etaVisible) { setVisible(layer.eta, true); state.etaVisible = true; }
    }

    function refreshTop(force) {
        const vkey = fileKey(args.vehicle);
        if (force || vkey !== state.topVehicleKey) {
            state.topVehicleKey = vkey;
            let alt = null, heading = null;
            if (vkey) {
                const vehicle = readJson(args.vehicle);
                if (vehicle) {
                    if (finiteOrNull(vehicle.altitudeM) !== null) alt = Math.round(vehicle.altitudeM);
                    if (finiteOrNull(vehicle.headingDeg) !== null) heading = Math.round(vehicle.headingDeg);
                }
            }
            state.topAltitudeM = alt;
            state.topHeadingDeg = heading;
        }
        if (!force &&
            state.topAltitudeM === state.topDrawnAltitude &&
            state.topHeadingDeg === state.topDrawnHeading) return;
        if (crReady && layer.top && state.display.panel) showTop();
    }

    function bcDataKey(v) {
        return JSON.stringify([
            v.tpms || null, v.v12, v.soc12, v.coolantTempC, v.oilTempC, v.gearboxOilC,
            v.odoKm, v.tripKm, v.instFuelL100, v.avgFuelL100,
            v.powerKw, v.torqueNm, v.boostBar, v.gLong, v.gLat, v.maxG,
            v.units || null,
        ]);
    }

    function refreshBC(force) {
        const key = fileKey(args.vehicle);
        if (!force && key === state.vehicleKey) return;
        state.vehicleKey = key;
        const vehicle = readJson(args.vehicle) || {};
        const clicks = Number(vehicle.bcClicks) || 0;
        const oldPage = state.bcPage;
        let page = oldPage;
        if (state.bcInit) {
            if (clicks > state.bcClicks) {
                const delta = clicks - state.bcClicks;
                page = ((page - 1 + delta) % 3) + 1;
                log('BC button click x' + delta + ' -> page ' + page);
            }
        } else {
            state.bcInit = true;
        }
        state.bcClicks = clicks;
        state.bcPage = page;
        state.vehicle = vehicle;
        const visualKey = page + '|' + bcDataKey(vehicle);
        if (!force && page === oldPage && visualKey === state.bcVisualKey) return;
        if (crReady && layer.bc && state.display.panel) showBc();
    }

    refreshMedia(true);
    refreshTop(true);
    refreshBC(true);

    const poll = setInterval(function () {
        try { applyDisplay(false); } catch (e) { log('display refresh: ' + (e && e.message || e)); }
        try { refreshMedia(false); } catch (e) { log('media refresh: ' + (e && e.message || e)); }
        try { refreshTop(false); } catch (e) { log('top refresh: ' + (e && e.message || e)); }
        try { refreshBC(false); } catch (e) { log('bc refresh: ' + (e && e.message || e)); }
        try { refreshEta(false); } catch (e) { log('eta refresh: ' + (e && e.message || e)); }
    }, 120);

    const anim = setInterval(function () {
        if (!crReady) return;
        if (!state.display.media || !state.mediaVisible || !state.media) return;
        try {
            if (state.playing) {
                state.eqPhase = (state.eqPhase || 0) + 0.125;
                state.eqPausedDrawn = false;
                sendLayer(layer.eq, renderEq(state.eqPhase));
                if (layer.eq) setVisible(layer.eq, true);
                sendLayer(layer.knob, renderKnob(state.eqPhase, state.positionFrac, state.positionMs, state.durationMs, font));
                if (layer.knob) setVisible(layer.knob, true);
            } else if (!state.eqPausedDrawn) {
                // Paused: draw one frozen equalizer frame, then stop updating.
                sendLayer(layer.eq, renderEq(state.eqPhase || 0));
                if (layer.eq) setVisible(layer.eq, true);
                sendLayer(layer.knob, renderKnob(state.eqPhase || 0, state.positionFrac, state.positionMs, state.durationMs, font));
                if (layer.knob) setVisible(layer.knob, true);
                state.eqPausedDrawn = true;
            }
        } catch (e) { log('animation: ' + (e && e.message || e)); }
    }, 125);

    function stop() {
        clearInterval(poll);
        clearInterval(anim);
        cr.close();
        process.exit(0);
    }
    process.once('SIGTERM', stop);
    process.once('SIGINT', stop);
}

if (require.main === module) main();

module.exports = {
    Canvas: Canvas,
    loadFont: loadFont,
    renderMediaBase: renderMediaBase,
    renderBackground: renderBackground,
    renderEq: renderEq,
    renderKnob: renderKnob,
    renderTopCard: renderTopCard,
    renderEtaCard: renderEtaCard,
    formatEtaData: formatEtaData,
    compassLabel: compassLabel,
    altitudeLabel: altitudeLabel,
    wrapLyricLines: wrapLyricLines,
    playbackActive: playbackActive,
    PAUSE_HOLD_MS: PAUSE_HOLD_MS,
    renderBC1: renderBC1,
    renderBC2: renderBC2,
    renderBC3: renderBC3,
    decodeCover: decodeCover,
    fitText: fitText,
    textWidth: textWidth,
    WIDTH: WIDTH,
    HEIGHT: HEIGHT,
};

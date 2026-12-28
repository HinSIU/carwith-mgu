'use strict';

/**
 * CarWith instrument cluster renderer.
 *
 * Layers:
 *  - map target: immersive central media display (1088x480) + small animated
 *    overlays (equalizer, progress fill/knob/time).
 *  - panel target: top date/weather text row (480x78) and the multi-function
 *    right BC widget (392x338, page 1 TPMS / page 2 fuel-power-torque).
 *
 * Node 8.16.2 / ES2017 only; no native dependencies.
 */

const cp = require('child_process');
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const { ClusterRender } = require('./cluster_render_client.js');
const jpegDecode = require('./jpeg_decoder.js');

const WIDTH = 1088;
const HEIGHT = 480;
const FONT_DIR = __dirname;
const DEFAULT_MEDIA = '/run/carwith/media.json';
const DEFAULT_COVER = '/run/carwith/media-cover.bin';
const DEFAULT_SOCKET = '/dev/shm/cluster-render/render.sock';
const DEFAULT_WEATHER = '/run/carwith/weather.json';
const DEFAULT_VEHICLE = '/run/carwith/vehicle.json';
const DEFAULT_WEATHER_CONFIG = '/var/opt/carwith/weather.json';
const WEATHER_INTERVAL_MS = 30 * 60 * 1000;
const WEATHER_RETRY_MS = 60 * 1000;

function log(message) {
    process.stderr.write('carwith-cluster: ' + String(message) + '\n');
}

function parseArgs(argv) {
    const out = {
        media: DEFAULT_MEDIA,
        cover: DEFAULT_COVER,
        socket: DEFAULT_SOCKET,
        target: 'map',
        weather: DEFAULT_WEATHER,
        vehicle: DEFAULT_VEHICLE,
        weatherConfig: DEFAULT_WEATHER_CONFIG,
        lyrics: '',
        python: process.env.CARWITH_PYTHON || '/var/opt/mgu-python/current/bin/python3',
        noPanel: false,
        noWeatherFetch: false,
        noLyricsFetch: false,
        dumpDir: '',
    };
    for (let i = 0; i < argv.length; i++) {
        const a = argv[i];
        if (a === '--media' && i + 1 < argv.length) out.media = argv[++i];
        else if (a === '--cover' && i + 1 < argv.length) out.cover = argv[++i];
        else if (a === '--socket' && i + 1 < argv.length) out.socket = argv[++i];
        else if (a === '--target' && i + 1 < argv.length) out.target = argv[++i];
        else if (a === '--weather' && i + 1 < argv.length) out.weather = argv[++i];
        else if (a === '--vehicle' && i + 1 < argv.length) out.vehicle = argv[++i];
        else if (a === '--weather-config' && i + 1 < argv.length) out.weatherConfig = argv[++i];
        else if (a === '--lyrics' && i + 1 < argv.length) out.lyrics = argv[++i];
        else if (a === '--python' && i + 1 < argv.length) out.python = argv[++i];
        else if (a === '--no-panel') out.noPanel = true;
        else if (a === '--no-weather-fetch') out.noWeatherFetch = true;
        else if (a === '--no-lyrics-fetch') out.noLyricsFetch = true;
        else if (a === '--dump-dir' && i + 1 < argv.length) out.dumpDir = argv[++i];
    }
    if (!out.lyrics) out.lyrics = path.join(path.dirname(out.media), 'lyrics-lrc.json');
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

function drawGradientBar(cv, x, y, w, h, radius, colorFn) {
    // horizontal gradient in small segments, respecting rounded ends by clipping via rounded rect per segment
    const seg = 4;
    for (let dx = 0; dx < w; dx += seg) {
        const ww = Math.min(seg, w - dx);
        const col = colorFn((dx + ww / 2) / Math.max(1, w));
        const color = [col[0], col[1], col[2], col.length > 3 ? col[3] : 255];
        cv.fillRoundRect(x + dx, y, ww + (dx + ww >= w ? 0 : 0.6), h, radius, color);
    }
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

function renderBackground(cover) {
    const cv = new Canvas(WIDTH, HEIGHT);
    if (cover) {
        const small = new Canvas(68, 30);
        small.drawRgba(cover.rgba, cover.w, cover.h, 0, 0, 68, 30, 0);
        boxBlurCanvas(small, 2);
        cv.drawRgba(small.data, 68, 30, 0, 0, WIDTH, HEIGHT, 0);
    } else {
        cv.fillGradient('#05080f', '#080d15');
    }
    // Wide lens mask: the blurred cover fills almost the whole media area with
    // a soft edge, slightly wider in the middle, plus warm/cool glow.
    for (let y = 0; y < HEIGHT; y++) {
        const t = clamp((y - 8) / (472 - 8), 0, 1);
        const bulge = Math.sin(Math.PI * t);
        const xL = 84 - 58 * bulge;
        const xR = WIDTH - 84 + 58 * bulge;
        const fy = smoothstep(y / 20) * smoothstep((HEIGHT - y) / 20);
        for (let x = 0; x < WIDTH; x++) {
            const a = smoothstep((x - xL) / 26) * smoothstep((xR - x) / 26) * fy;
            const i = (y * WIDTH + x) * 4;
            const bgR = cv.data[i], bgG = cv.data[i + 1], bgB = cv.data[i + 2];
            // darken cover, then blend with dark background by the soft mask
            let r = bgR * 0.66 + 4 * 0.34;
            let g = bgG * 0.66 + 7 * 0.34;
            let b = bgB * 0.66 + 12 * 0.34;
            // warm glow left, cool glow right
            const wdx = (x - 410) / 230, wdy = (y - 170) / 160;
            const wg = Math.exp(-(wdx * wdx + wdy * wdy)) * 30 * a;
            const cdx = (x - 760) / 230, cdy = (y - 340) / 160;
            const cg = Math.exp(-(cdx * cdx + cdy * cdy)) * 24 * a;
            r = r * a + 4 * (1 - a) + wg + cg * 0.15;
            g = g * a + 7 * (1 - a) + wg * 0.42 + cg * 0.35;
            b = b * a + 12 * (1 - a) + wg * 0.10 + cg * 0.75;
            cv.data[i] = clamp(Math.round(r), 0, 255);
            cv.data[i + 1] = clamp(Math.round(g), 0, 255);
            cv.data[i + 2] = clamp(Math.round(b), 0, 255);
            cv.data[i + 3] = 255;
        }
    }
    // soft center scrim (cached together with the cover background)
    for (let sy = 0; sy < HEIGHT; sy++) {
        for (let sx = 0; sx < WIDTH; sx++) {
            const dx = (sx - 544) / 330, dy = (sy - 240) / 250;
            const d = Math.sqrt(dx * dx + dy * dy);
            const a = Math.max(0, 1 - d) * 0.34;
            if (a > 0.005) cv.blend(sx, sy, 4, 8, 14, a);
        }
    }
    return cv;
}

function normalizeLyricText(value) {
    return String(value || '').toLowerCase().replace(/\s+/g, '').trim();
}

function suffixAfterPrefix(text, prefixNorm) {
    const raw = String(text || '');
    let acc = '', index = -1;
    for (let i = 0; i < raw.length; i++) {
        const ch = raw[i];
        if (/\s/.test(ch)) continue;
        acc += ch.toLowerCase();
        if (acc === prefixNorm) { index = i + 1; break; }
        if (prefixNorm.indexOf(acc) !== 0) return '';
    }
    if (index < 0) return '';
    return raw.slice(index).replace(/^[\s\-—:：,，、]+/, '').trim();
}

/* Next line preview.  CarLife only sends the line that just started; the full
 * timestamped lyric (if the online lookup succeeded) gives the upcoming phrase
 * or line.  If the current CarLife chunk is a prefix of an LRC line (CarLife
 * splits long lines into phrases), the remaining suffix is the next text. */
function nextLyricFrom(lrc, current, positionMs) {
    const curRaw = String(current || '').trim();
    const cur = normalizeLyricText(curRaw);
    if (!cur || !lrc || !Array.isArray(lrc.lines) || !lrc.lines.length) return '';
    const lines = lrc.lines.filter(function (line) {
        return line && typeof line.text === 'string' && line.text.trim() && typeof line.t === 'number' && isFinite(line.t);
    }).sort(function (a, b) { return a.t - b.t; });
    if (!lines.length) return '';
    const pos = Math.max(0, Number(positionMs) || 0);
    let best = -1, bestScore = -1e9;
    for (let i = 0; i < lines.length; i++) {
        const text = normalizeLyricText(lines[i].text);
        if (!text) continue;
        let score;
        if (text === cur) score = 100;
        else if (text.indexOf(cur) === 0) score = 90;
        else if (cur.indexOf(text) === 0) score = 80;
        else continue;
        const dtSec = Math.abs(lines[i].t - pos) / 1000;
        score -= Math.min(dtSec, 120) * 0.25;
        if (lines[i].t > pos + 3000) score -= 8;
        if (score > bestScore) { bestScore = score; best = i; }
    }
    if (best < 0) return '';
    const matchedText = String(lines[best].text).trim();
    if (normalizeLyricText(matchedText) !== cur && normalizeLyricText(matchedText).indexOf(cur) === 0) {
        const suffix = suffixAfterPrefix(matchedText, cur);
        if (suffix) return suffix.slice(0, 64);
    }
    for (let j = best + 1; j < lines.length; j++) {
        const text = String(lines[j].text || '').trim();
        if (text && normalizeLyricText(text) !== cur) return text.slice(0, 64);
    }
    return '';
}

function renderMediaBase(media, cover, font, background, nextLine) {
    const cv = new Canvas(WIDTH, HEIGHT);
    if (background && background.length === WIDTH * HEIGHT * 4) {
        Buffer.from(background).copy(cv.data);
    } else {
        renderBackground(cover).data.copy(cv.data);
    }
    // cover shadow / frame / art
    cv.fillRoundRect(310, 76, 196, 196, 28, [0, 0, 0, 120]);
    cv.fillRoundRect(312, 78, 192, 192, 24, [255, 255, 255, 20]);
    cv.strokeRoundRect(312, 78, 192, 192, 24, 1.5, [255, 255, 255, 56]);
    if (cover) {
        const thumb = squareCrop(cover, 184);
        cv.drawRgba(thumb, 184, 184, 316, 82, 184, 184, 20);
    } else {
        cv.fillRoundRect(316, 82, 184, 184, 20, [20, 32, 48, 255]);
        drawPlainText(cv, font, '\u266a', 316, 186, 184, 72, [130, 160, 190, 230], 'center', false);
    }
    // title / artist / album
    const title = String(media.title || media.artist || '');
    drawOutlinedText(cv, font, title, 524, 128, 290, 42, [255, 255, 255, 255], 'left', true);
    if (media.artist && media.artist !== title) drawOutlinedText(cv, font, media.artist, 524, 164, 290, 22, [216, 228, 242, 255], 'left', false);
    if (media.album) drawOutlinedText(cv, font, media.album, 524, 190, 290, 17, [148, 168, 191, 255], 'left', false);
    cv.fillRect(524, 210, 286, 1, [255, 255, 255, 26]);

    // Lyrics are pushed by CarLife as each line starts: the newest line is the
    // one being sung now.  The second row previews the next line (from the
    // online LRC lookahead when available), never the previous line.
    const lyrics = Array.isArray(media.lyrics) ? media.lyrics : [];
    const current = lyrics.length ? String(lyrics[lyrics.length - 1] || '') : '';
    let upcoming = '';
    if (typeof nextLine === 'string') upcoming = nextLine.trim();
    else if (media && media.nextLine) upcoming = String(media.nextLine).trim();
    if (upcoming === current) upcoming = '';
    if (current) {
        // soft glow duplicate + dark outline
        cv.drawText(font, current, 316, textTop(340, 34), 500, 34, [69, 214, 255, 90], 'left', true);
        drawOutlinedText(cv, font, current, 316, 340, 500, 34, [255, 255, 255, 255], 'left', true);
        // underline beam gradient
        const beamW = 340;
        for (let dx = 0; dx < beamW; dx += 4) {
            const t = dx / beamW;
            const a = Math.round(150 * (1 - t));
            cv.fillRect(316 + dx, 354, 4, 2, [69, 214, 255, a]);
        }
        if (upcoming) drawOutlinedText(cv, font, upcoming, 316, 380, 500, 26, [166, 183, 202, 235], 'left', false);
    } else {
        drawOutlinedText(cv, font, '\u6682\u65e0\u6b4c\u8bcd', 316, 368, 500, 26, [140, 156, 174, 220], 'left', false);
    }

    // Progress track is dark; the bright fill, time labels and knob live in the
    // small renderKnob overlay so progress updates never re-render this frame.
    cv.fillRoundRect(316, 436, 494, 6, 3, [0, 0, 0, 170]);
    cv.strokeRoundRect(316, 436, 494, 6, 3, 1, [255, 255, 255, 36]);

    // floating notes (static)
    drawPlainText(cv, font, '\u266a', 760, 94, 40, 17, [143, 228, 255, 128], 'left', false);
    drawPlainText(cv, font, '\u266b', 790, 330, 40, 15, [255, 179, 107, 115], 'left', false);
    return cv.data;
}

const EQ_HEIGHTS = [6, 12, 18, 9, 24, 14, 8, 20, 12, 26, 10, 16, 22, 8, 14, 20, 11, 28, 16, 8, 22, 13, 18, 9];

function renderEq(phase) {
    const cv = new Canvas(288, 40);
    const bottom = 34;
    for (let i = 0; i < EQ_HEIGHTS.length; i++) {
        const base = EQ_HEIGHTS[i];
        const osc = 0.62 + 0.38 * (0.5 + 0.5 * Math.sin(phase * (4.2 + (i % 5) * 0.45) + i * 0.9));
        const h = Math.max(4, Math.round(base * osc));
        const x = 4 + i * 12;
        const col = eqColor(i / (EQ_HEIGHTS.length - 1));
        cv.fillRoundRect(x, bottom - h, 4.5, h, 2.2, [col[0], col[1], col[2], 235]);
    }
    return cv.data;
}

function renderKnob(phase, frac, positionMs, durationMs, font) {
    const cv = new Canvas(502, 44);
    const f = clamp(frac, 0, 1);
    // Bright progress fill above the dark track drawn in the base layer.
    if (f > 0.0005) {
        const fillW = Math.max(4, 494 * f);
        drawGradientBar(cv, 4, 18, fillW, 6, 3, function (t) {
            return mixRgb([69, 214, 255], [166, 236, 255], t);
        });
    }
    if (font) {
        const position = Number(positionMs) || 0;
        const duration = Number(durationMs) || 0;
        drawPlainText(cv, font, fmtTime(position), 4, 40, 120, 14, [159, 178, 200, 255], 'left', false);
        drawPlainText(cv, font, '-' + fmtTime(Math.max(0, duration - position)), 378, 40, 120, 14, [159, 178, 200, 255], 'right', false);
    }
    const cx = 4 + 494 * f;
    const cy = 21;
    const p = 0.5 + 0.5 * Math.sin(phase * 3.2);
    cv.fillCircle(cx, cy, 10 + p * 2, [69, 214, 255, Math.round(45 + 30 * p)]);
    cv.fillCircle(cx, cy, 5.5, [255, 255, 255, 255]);
    cv.strokeCircle(cx, cy, 5.5, 2.5, [69, 214, 255, 255]);
    return cv.data;
}

/* ---------- top date / weather card ---------- */

const WEEKDAYS = ['\u5468\u65e5', '\u5468\u4e00', '\u5468\u4e8c', '\u5468\u4e09', '\u5468\u56db', '\u5468\u4e94', '\u5468\u516d'];

function dateLabel(now) {
    const d = now || new Date();
    return (d.getMonth() + 1) + '\u6708' + d.getDate() + '\u65e5 ' + WEEKDAYS[d.getDay()];
}

function drawWeatherIcon(cv, kind, cx, cy) {
    const sun = [255, 180, 92, 255];
    const cloud = [232, 238, 246, 245];
    const rain = [120, 200, 255, 235];
    const cloudBody = function (ox, oy) {
        cv.fillCircle(ox - 14, oy + 2, 9.5, cloud);
        cv.fillCircle(ox - 1, oy - 2, 12.5, cloud);
        cv.fillCircle(ox + 12, oy + 3, 9, cloud);
        cv.fillRoundRect(ox - 22, oy + 2, 43, 10, 5, cloud);
    };
    if (kind === 'sunny') {
        cv.fillCircle(cx, cy, 13, sun);
        for (let i = 0; i < 8; i++) {
            const a = i * Math.PI / 4;
            cv.drawLine(cx + 17 * Math.cos(a), cy + 17 * Math.sin(a), cx + 22 * Math.cos(a), cy + 22 * Math.sin(a), 2, sun);
        }
        return;
    }
    // partly cloudy: sun peeking behind the cloud, matching the confirmed design
    if (kind === 'partly' || !kind) {
        const sx = cx, sy = cy - 14;
        cv.fillCircle(sx, sy, 10.5, sun);
        const rays = [[0, -17, 0, -12.5], [16, -7.5, 13.2, -4.7], [20, 5, 15.8, 5], [-15, -9, -12.2, -6.2]];
        for (let i = 0; i < rays.length; i++) {
            cv.drawLine(sx + rays[i][0], sy + rays[i][1], sx + rays[i][2], sy + rays[i][3], 2.2, sun);
        }
    }
    cloudBody(cx - 2, cy);
    if (kind === 'rain') {
        for (let i = 0; i < 3; i++) cv.drawLine(cx - 12 + i * 10, cy + 16, cx - 16 + i * 10, cy + 24, 2.2, rain);
    } else if (kind === 'snow') {
        for (let i = 0; i < 3; i++) cv.fillCircle(cx - 12 + i * 10, cy + 20, 2.2, cloud);
    } else if (kind === 'fog') {
        for (let i = 0; i < 3; i++) cv.drawLine(cx - 18 + (i % 2) * 4, cy + 16 + i * 5, cx + 12 - (i % 2) * 4, cy + 16 + i * 5, 2, [200, 212, 226, 200]);
    } else if (kind === 'thunder') {
        cv.drawLine(cx, cy + 13, cx - 5, cy + 21, 2.4, sun);
        cv.drawLine(cx - 5, cy + 21, cx + 2, cy + 21, 2.4, sun);
        cv.drawLine(cx + 2, cy + 21, cx - 2, cy + 28, 2.4, sun);
    }
}

function renderTopCard(weather, now, font) {
    const cv = new Canvas(480, 78);
    const f = font || fontForTop;
    const w = weather && weather.enabled !== false ? weather : {};
    const hasWeather = !!(w.text && w.text !== '--');
    if (hasWeather) {
        drawWeatherIcon(cv, w.icon || 'partly', 86, 48);
    }
    const date = dateLabel(now);
    drawOutlinedText(cv, f, date, 126, 49, 220, 30, [242, 246, 251, 255], 'left', false);
    drawOutlinedText(cv, f, hasWeather ? String(w.text) : '--', 365, 47, 115, 28, [212, 222, 234, 255], 'left', false);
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

/* ---------- multi-function BC widget ---------- */

function tpmsValue(vehicle, corner, key) {
    if (!vehicle || !vehicle.tpms || !vehicle.tpms[corner]) return null;
    const v = vehicle.tpms[corner][key];
    return typeof v === 'number' && isFinite(v) ? v : null;
}

function renderBC1(vehicle, font) {
    const cv = new Canvas(392, 338);
    // soft blue glow behind car
    drawRadialGlow(cv, 196, 104, 100, 105, [42, 110, 168], 0.18);
    // car schematic
    cv.fillRoundRect(160, 20, 72, 168, 24, [12, 20, 31, 255]);
    cv.strokeRoundRect(160, 20, 72, 168, 24, 1.8, [143, 166, 191, 150]);
    cv.fillRoundRect(171, 44, 50, 30, 10, [34, 52, 74, 235]);
    cv.fillRoundRect(173, 76, 46, 44, 9, [16, 26, 39, 255]);
    cv.strokeRoundRect(173, 76, 46, 44, 9, 1, [95, 122, 150, 90]);
    cv.fillRoundRect(174, 120, 46, 42, 10, [26, 42, 61, 235]);
    cv.fillRoundRect(154, 58, 7, 12, 2.5, [27, 39, 54, 255]);
    cv.fillRoundRect(231, 58, 7, 12, 2.5, [27, 39, 54, 255]);
    cv.fillRect(160, 58, 72, 1, [95, 122, 150, 64]);
    cv.fillRect(160, 150, 72, 1, [95, 122, 150, 64]);
    // tire bars
    const bars = [[132, 43], [250, 43], [132, 143], [250, 143]];
    for (let i = 0; i < bars.length; i++) {
        cv.fillRoundRect(bars[i][0], bars[i][1], 10, 30, 3.5, [27, 36, 48, 255]);
        cv.strokeRoundRect(bars[i][0], bars[i][1], 10, 30, 3.5, 1.3, [196, 210, 226, 210]);
    }
    cv.drawLine(142, 58, 160, 58, 1.3, [143, 166, 191, 128]);
    cv.drawLine(232, 58, 250, 58, 1.3, [143, 166, 191, 128]);
    cv.drawLine(142, 158, 160, 158, 1.3, [143, 166, 191, 128]);
    cv.drawLine(232, 158, 250, 158, 1.3, [143, 166, 191, 128]);
    // tire text
    const white = [242, 246, 251, 255], unit = [138, 163, 190, 255], temp = [132, 169, 206, 255];
    const corners = ['FL', 'FR', 'RL', 'RR'];
    for (let i = 0; i < corners.length; i++) {
        const left = (i % 2) === 0;
        const front = i < 2;
        const p = tpmsValue(vehicle, corners[i], 'pressureBar');
        const t = tpmsValue(vehicle, corners[i], 'tempC');
        const baseP = front ? 66 : 166;
        const baseT = front ? 88 : 188;
        if (left) {
            drawOutlinedText(cv, font, fmtPressure(p), 16, baseP, 80, 32, white, 'right', false);
            drawOutlinedText(cv, font, 'bar', 62, baseP - 3, 60, 11, unit, 'right', false);
            drawOutlinedText(cv, font, fmtTempC(t), 52, baseT, 70, 15, temp, 'right', false);
        } else {
            drawOutlinedText(cv, font, fmtPressure(p), 274, baseP, 80, 32, white, 'left', false);
            drawOutlinedText(cv, font, 'bar', 334, baseP - 3, 40, 11, unit, 'left', false);
            drawOutlinedText(cv, font, fmtTempC(t), 274, baseT, 70, 15, temp, 'left', false);
        }
    }
    // bottom vitals
    cv.fillRect(22, 206, 348, 1, [255, 255, 255, 26]);
    cv.fillRect(108, 216, 1, 76, [255, 255, 255, 26]);
    cv.fillRect(244, 216, 1, 76, [255, 255, 255, 26]);
    const lbl = [142, 176, 212, 255];
    drawOutlinedText(cv, font, '12V', 38, 228, 60, 13, lbl, 'center', false);
    drawOutlinedText(cv, font, '\u673a\u6cb9', 166, 228, 60, 13, lbl, 'center', false);
    drawOutlinedText(cv, font, '\u53d8\u901f\u7bb1', 294, 228, 60, 13, lbl, 'center', false);
    const v12 = vehicle && typeof vehicle.v12 === 'number' && isFinite(vehicle.v12) ? vehicle.v12.toFixed(1) + 'V' : '--V';
    const soc = vehicle && typeof vehicle.soc12 === 'number' && isFinite(vehicle.soc12) ? Math.round(vehicle.soc12) + '%' : '';
    const oil = vehicle && typeof vehicle.oilTempC === 'number' && isFinite(vehicle.oilTempC) ? Math.round(vehicle.oilTempC) + '\u00b0C' : '--';
    const gbx = vehicle && typeof vehicle.gearboxOilC === 'number' && isFinite(vehicle.gearboxOilC) ? Math.round(vehicle.gearboxOilC) + '\u00b0C' : '--';
    drawOutlinedText(cv, font, v12, 23, 262, 90, 26, white, 'center', false);
    drawOutlinedText(cv, font, oil, 151, 262, 90, 28, white, 'center', false);
    drawOutlinedText(cv, font, gbx, 279, 262, 90, 28, white, 'center', false);
    const sub = [136, 172, 201, 255];
    drawOutlinedText(cv, font, soc, 38, 282, 60, 12, sub, 'center', false);
    if (oil !== '--') drawOutlinedText(cv, font, '\u6b63\u5e38', 166, 282, 60, 12, sub, 'center', false);
    if (gbx !== '--') drawOutlinedText(cv, font, '\u6b63\u5e38', 294, 282, 60, 12, sub, 'center', false);
    // page dots
    cv.fillCircle(190, 320, 3.2, [69, 214, 255, 255]);
    cv.fillCircle(202, 320, 3.2, [255, 255, 255, 64]);
    return cv.data;
}

function renderBC2(vehicle, font) {
    const cv = new Canvas(392, 338);
    // Static soft glows only: page 2 has no animated light effects, it is
    // redrawn only when the vehicle data or the BC page changes.
    drawRadialGlow(cv, 104, 104, 100, 100, [255, 154, 74], 0.16);
    drawRadialGlow(cv, 288, 124, 100, 100, [69, 166, 255], 0.16);
    cv.fillRect(196, 18, 1, 228, [255, 255, 255, 26]);

    const white = [242, 246, 251, 255], unit = [138, 163, 190, 255], lbl = [142, 176, 212, 255];
    const nonneg = function (v) { return v !== null && v < 0 ? 0 : v; };
    const rawInst = nonneg(finiteOrNull(vehicle && vehicle.instFuelL100));
    const rawAvg = nonneg(finiteOrNull(vehicle && vehicle.avgFuelL100));
    const rawPower = nonneg(finiteOrNull(vehicle && vehicle.powerKw));
    const rawTorque = nonneg(finiteOrNull(vehicle && vehicle.torqueNm));
    const inst = rawInst !== null ? rawInst.toFixed(1) : '--';
    const avg = rawAvg !== null ? rawAvg.toFixed(1) : '--';
    const power = rawPower !== null ? String(Math.round(rawPower)) : '--';
    const torque = rawTorque !== null ? String(Math.round(rawTorque)) : '--';

    const labelBar = function (x, y, color) {
        cv.fillRoundRect(x, y, 3, 13, 1.5, [color[0], color[1], color[2], 235]);
    };
    const progress = function (x, y, raw, max, color) {
        cv.fillRoundRect(x, y, 160, 5, 2.5, [255, 255, 255, 31]);
        if (raw === null) return;
        const fw = 160 * clamp(raw / max, 0, 1);
        if (fw > 0.5) cv.fillRoundRect(x, y, fw, 5, 2.5, color);
        const px = x + fw, py = y + 2.5;
        cv.fillCircle(px, py, 5.5, [color[0], color[1], color[2], 70]);
        cv.fillCircle(px, py, 2.8, [255, 255, 255, 235]);
    };

    // left top: instant fuel
    labelBar(46, 26, [255, 180, 92]);
    drawOutlinedText(cv, font, '\u77ac\u65f6\u6cb9\u8017', 56, 39, 140, 14, lbl, 'left', false);
    drawOutlinedText(cv, font, inst, 24, 90, 70, 42, white, 'right', false);
    drawOutlinedText(cv, font, 'L/100km', 102, 87, 100, 14, unit, 'left', false);
    progress(24, 108, rawInst, 20, [255, 180, 92, 255]);
    // left bottom: average fuel
    labelBar(46, 148, [132, 169, 206]);
    drawOutlinedText(cv, font, '\u5e73\u5747\u6cb9\u8017', 56, 161, 140, 14, lbl, 'left', false);
    drawOutlinedText(cv, font, avg, 24, 212, 70, 38, white, 'right', false);
    drawOutlinedText(cv, font, 'L/100km', 102, 209, 100, 14, unit, 'left', false);
    progress(24, 230, rawAvg, 20, [132, 169, 206, 255]);
    // right top: power
    labelBar(230, 26, [69, 214, 255]);
    drawOutlinedText(cv, font, '\u529f\u7387', 240, 39, 140, 14, lbl, 'left', false);
    drawOutlinedText(cv, font, power, 200, 90, 80, 42, white, 'right', false);
    drawOutlinedText(cv, font, 'kW', 288, 87, 60, 14, unit, 'left', false);
    progress(208, 108, rawPower, 200, [69, 214, 255, 255]);
    // right bottom: torque
    labelBar(230, 148, [124, 140, 255]);
    drawOutlinedText(cv, font, '\u626d\u77e9', 240, 161, 140, 14, lbl, 'left', false);
    drawOutlinedText(cv, font, torque, 200, 212, 80, 38, white, 'right', false);
    drawOutlinedText(cv, font, 'N\u00b7m', 288, 209, 60, 14, unit, 'left', false);
    progress(208, 230, rawTorque, 450, [124, 140, 255, 255]);

    // page dots: page 2 active
    cv.fillCircle(190, 320, 3.2, [255, 255, 255, 64]);
    cv.fillCircle(202, 320, 3.2, [69, 214, 255, 255]);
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
    const weather = readJson(args.weather) || {};
    const vehicle = readJson(args.vehicle) || {};
    const lrc = readJson(args.lyrics);
    const lyrics = media && Array.isArray(media.lyrics) ? media.lyrics : [];
    const nextLine = nextLyricFrom(lrc, lyrics.length ? lyrics[lyrics.length - 1] : '', Number(media.positionMs) || 0);
    const base = renderMediaBase(media, cover, font, null, nextLine);
    writeRaw(path.join(dir, 'media-base.rgba'), base);
    writeRaw(path.join(dir, 'eq.rgba'), renderEq(1.2));
    writeRaw(path.join(dir, 'knob.rgba'), renderKnob(1.2, media.durationMs > 0 ? clamp((media.positionMs || 0) / media.durationMs, 0, 1) : 0,
        media.positionMs || 0, media.durationMs || 0, font));
    fontForTop = font;
    writeRaw(path.join(dir, 'top.rgba'), renderTopCard(weather, new Date(), font));
    writeRaw(path.join(dir, 'bc1.rgba'), renderBC1(vehicle, font));
    writeRaw(path.join(dir, 'bc2.rgba'), renderBC2(vehicle, font));
    console.log('dumped frames to ' + dir);
}

function main() {
    const args = parseArgs(process.argv.slice(2));
    const font = loadFont(FONT_DIR);
    fontForTop = font;
    if (args.dumpDir) { dumpFrames(args, font); return; }

    const state = {
        media: null, cover: null, coverSha: '', bgData: null, bgSha: '', mediaKey: '', mediaVisible: false,
        positionFrac: 0, positionMs: 0, durationMs: 0,
        weather: null, weatherKey: '', dateKey: '',
        vehicle: null, vehicleKey: '', bcPage: 1, bcClicks: 0, bcInit: false, bcVisualKey: '',
        lastWeatherFetch: 0,
        lrc: null, lrcKey: '', lrcTrackKey: '', nextLyric: '',
    };
    let layer = { base: 0, eq: 0, knob: 0, top: 0, bc: 0 };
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
        layer.eq = cr.image({ target: args.target, klass: 'overlay', z: 2, x: 520, y: 252, w: 288, h: 40, iw: 288, ih: 40, visible: false, contend: false });
        layer.knob = cr.image({ target: args.target, klass: 'overlay', z: 3, x: 312, y: 418, w: 502, h: 44, iw: 502, ih: 44, visible: false, contend: false });
        if (!args.noPanel) {
            layer.top = cr.image({ target: 'panel', klass: 'overlay', z: 20, x: 720, y: 22, w: 480, h: 78, iw: 480, ih: 78, visible: true, contend: false });
            layer.bc = cr.image({ target: 'panel', klass: 'overlay', z: 21, x: 1268, y: 186, w: 392, h: 338, iw: 392, ih: 338, visible: true, contend: false });
        }
    }

    function mediaBaseFrame(media) {
        const sha = state.coverSha || '';
        if (!state.bgData || state.bgSha !== sha) {
            state.bgData = renderBackground(state.cover).data;
            state.bgSha = sha;
        }
        return renderMediaBase(media, state.cover, font, state.bgData, state.nextLyric);
    }

    function sendAll() {
        if (!crReady) return;
        if (state.mediaVisible && state.media) {
            const phase = Date.now() / 1000;
            sendLayer(layer.base, mediaBaseFrame(state.media));
            setVisible(layer.base, true);
            sendLayer(layer.eq, renderEq(phase));
            setVisible(layer.eq, true);
            sendLayer(layer.knob, renderKnob(phase, state.positionFrac, state.positionMs, state.durationMs, font));
            setVisible(layer.knob, true);
        } else {
            [layer.base, layer.eq, layer.knob].forEach(function (r) { setVisible(r, false); });
        }
        if (layer.top) {
            sendLayer(layer.top, renderTopCard(state.weather, new Date(), font));
            setVisible(layer.top, true);
        }
        if (layer.bc) {
            sendLayer(layer.bc, state.bcPage === 2 ? renderBC2(state.vehicle, font) : renderBC1(state.vehicle, font));
            setVisible(layer.bc, true);
        }
    }

    cr.on('ready', function () {
        crReady = true;
        log('cluster-render ready; target=' + args.target + ' panel=' + (!args.noPanel));
        if (!layer.base) createLayers();
        sendAll();
    });
    cr.on('refused', function (op, ref, reason) { log('cluster-render refused ' + op + ' ref=' + ref + ': ' + reason); });
    cr.on('layer', function (ref, st, reason) { if (st === 'error') log('layer error: ' + reason); });
    cr.on('target', function (target, st, holder, reason) {
        if (target === args.target || target === 'panel') log('target ' + target + ' state=' + st + ' holder=' + (holder || '') + (reason ? ' reason=' + reason : ''));
    });
    cr.connect();

    function weatherRetrySoon() {
        // Try again in a minute instead of waiting 30 min; the first fetch at
        // boot often runs before the phone hotspot/uplink is online.
        state.lastWeatherFetch = Date.now() - WEATHER_INTERVAL_MS + WEATHER_RETRY_MS;
    }

    function fetchWeather(force) {
        if (args.noWeatherFetch) return;
        const now = Date.now();
        if (!force && now - state.lastWeatherFetch < WEATHER_INTERVAL_MS) return;
        state.lastWeatherFetch = now;
        try {
            const py = fs.existsSync(args.python) ? args.python : 'python3';
            const opts = { timeout: 20000, maxBuffer: 64 * 1024 };
            // mgu-uplink only routes allowed UIDs (the component declares 61010).
            // Fetch under 61010, return the snapshot on stdout, and let this root
            // service write /run/carwith/weather.json atomically.
            if (process.platform !== 'win32' && typeof process.getuid === 'function' && process.getuid() === 0) {
                opts.uid = 61010;
            }
            const child = cp.execFile(py, [path.join(__dirname, 'weather_fetch.py'), '--config', args.weatherConfig, '--stdout'],
                opts, function (err, stdout, stderr) {
                    if (err) {
                        const detail = stderr ? ' ' + String(stderr).trim().slice(0, 200) : '';
                        log('weather fetch failed: ' + (err.message || err) + detail);
                        weatherRetrySoon();
                        return;
                    }
                    let snapshot;
                    try { snapshot = JSON.parse(String(stdout || '').trim()); } catch (e) {
                        log('weather parse failed: ' + (e && e.message || e));
                        weatherRetrySoon();
                        return;
                    }
                    if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot)) {
                        log('weather parse failed: invalid snapshot');
                        weatherRetrySoon();
                        return;
                    }
                    const tmp = args.weather + '.' + process.pid + '.tmp';
                    try {
                        mkdirp(path.dirname(args.weather));
                        fs.writeFileSync(tmp, JSON.stringify(snapshot) + '\n');
                        fs.renameSync(tmp, args.weather);
                    } catch (e) {
                        log('weather write failed: ' + (e && e.message || e));
                        try { fs.unlinkSync(tmp); } catch (_) {}
                        weatherRetrySoon();
                    }
                });
            if (child && child.on) child.on('error', function (err) { log('weather exec failed: ' + err.message); weatherRetrySoon(); });
        } catch (e) { log('weather spawn failed: ' + e.message); weatherRetrySoon(); }
    }

    function fetchLyrics(media) {
        const title = String(media && media.title || '').trim();
        const artist = String(media && media.artist || '').trim();
        try {
            const py = fs.existsSync(args.python) ? args.python : 'python3';
            const opts = { timeout: 15000, maxBuffer: 512 * 1024 };
            if (process.platform !== 'win32' && typeof process.getuid === 'function' && process.getuid() === 0) {
                opts.uid = 61010;
            }
            const child = cp.execFile(py, [
                path.join(__dirname, 'lyrics_fetch.py'),
                '--title', title.slice(0, 128), '--artist', artist.slice(0, 128),
                '--duration-ms', String(Math.round(Number(media && media.durationMs) || 0)), '--stdout',
            ], opts, function (err, stdout, stderr) {
                if (err) {
                    const detail = stderr ? ' ' + String(stderr).trim().slice(0, 160) : '';
                    log('lyrics fetch failed: ' + (err.message || err) + detail);
                    return;
                }
                let snapshot;
                try { snapshot = JSON.parse(String(stdout || '').trim()); } catch (e) {
                    log('lyrics parse failed: ' + (e && e.message || e));
                    return;
                }
                if (!snapshot || typeof snapshot !== 'object' || Array.isArray(snapshot)) return;
                if (snapshot.error) log('lyrics lookup: ' + String(snapshot.error).slice(0, 120));
                else log('lyrics loaded: ' + (Array.isArray(snapshot.lines) ? snapshot.lines.length : 0) + ' lines');
                const tmp = args.lyrics + '.' + process.pid + '.tmp';
                try {
                    mkdirp(path.dirname(args.lyrics));
                    fs.writeFileSync(tmp, JSON.stringify(snapshot) + '\n');
                    fs.renameSync(tmp, args.lyrics);
                } catch (e) {
                    log('lyrics write failed: ' + (e && e.message || e));
                    try { fs.unlinkSync(tmp); } catch (_) {}
                }
            });
            if (child && child.on) child.on('error', function (err) { log('lyrics exec failed: ' + err.message); });
        } catch (e) { log('lyrics spawn failed: ' + e.message); }
    }

    function maybeFetchLyrics(media) {
        if (args.noLyricsFetch) return;
        const title = String(media && media.title || '').trim();
        const artist = String(media && media.artist || '').trim();
        if (!title) return;
        const trackKey = title + '\n' + artist;
        if (trackKey === state.lrcTrackKey) return;
        state.lrcTrackKey = trackKey;
        state.lrc = null;
        state.lrcKey = '';
        state.nextLyric = '';
        try { if (fs.existsSync(args.lyrics)) fs.unlinkSync(args.lyrics); } catch (_) {}
        fetchLyrics(media);
    }

    function refreshMedia(force) {
        const key = fileKey(args.media);
        const lrcKey = fileKey(args.lyrics);
        let lrcChanged = false;
        if (lrcKey !== state.lrcKey) {
            state.lrcKey = lrcKey;
            state.lrc = lrcKey ? readJson(args.lyrics) : null;
            lrcChanged = true;
        }
        if (!force && key === state.mediaKey && !lrcChanged) return;
        state.mediaKey = key;
        let media = readJson(args.media);
        if (media && media.state && typeof media.state === 'object') media = media.state;
        const coverInfo = media && media.cover ? media.cover : {};
        const sha = coverInfo.present ? String(coverInfo.sha256 || '') : '';
        if (sha !== state.coverSha || force) {
            state.coverSha = sha;
            state.bgData = null;
            state.bgSha = '';
            state.cover = null;
            if (sha) {
                try { state.cover = decodeCover(fs.readFileSync(args.cover)); if (!state.cover) log('cover decode returned no image'); } catch (e) { state.cover = null; }
            }
        }
        const lyrics = media && Array.isArray(media.lyrics) ? media.lyrics : [];
        const active = !!(media && media.active && (media.title || media.artist));
        const wasVisible = state.mediaVisible;
        state.media = media;
        state.mediaVisible = active;
        state.positionMs = Number(media && media.positionMs) || 0;
        state.durationMs = Number(media && media.durationMs) || 0;
        state.positionFrac = state.durationMs > 0 ? clamp(state.positionMs / state.durationMs, 0, 1) : 0;
        if (!active) {
            state.nextLyric = '';
            state.lrcTrackKey = '';
            if (wasVisible) {
                [layer.base, layer.eq, layer.knob].forEach(function (r) { setVisible(r, false); });
                log('media hidden');
            }
            state.mediaKey = key;
            return;
        }
        maybeFetchLyrics(media);
        const currentLyric = lyrics.length ? String(lyrics[lyrics.length - 1] || '') : '';
        const next = nextLyricFrom(state.lrc, currentLyric, state.positionMs);
        state.nextLyric = next;
        // Progress/time updates are drawn only in the small renderKnob overlay;
        // the expensive 1088x480 base frame changes only with track/cover/lyrics
        // or when the upcoming lyric line changes.
        const visualKey = [
            media && media.active ? 1 : 0, media && media.title || '', media && media.artist || '', media && media.album || '',
            lyrics.join('\n'), 'next:' + next, sha,
        ].join('|');
        if (force || visualKey !== state.mediaVisualKey) {
            state.mediaVisualKey = visualKey;
            if (crReady) {
                const phase = Date.now() / 1000;
                sendLayer(layer.base, mediaBaseFrame(state.media));
                setVisible(layer.base, true);
                sendLayer(layer.eq, renderEq(phase));
                setVisible(layer.eq, true);
                sendLayer(layer.knob, renderKnob(phase, state.positionFrac, state.positionMs, state.durationMs, font));
                setVisible(layer.knob, true);
            }
            log('media shown title=' + (media.title || ''));
        } else if (!wasVisible && crReady) {
            sendAll();
        }
    }

    function refreshTop(force) {
        const key = fileKey(args.weather);
        const date = dateLabel(new Date());
        if (!force && key === state.weatherKey && date === state.dateKey) return;
        state.weatherKey = key;
        state.dateKey = date;
        state.weather = readJson(args.weather) || {};
        if (crReady && layer.top) {
            sendLayer(layer.top, renderTopCard(state.weather, new Date(), font));
            setVisible(layer.top, true);
        }
    }

    function bcDataKey(v) {
        return JSON.stringify([
            v.tpms || null, v.v12, v.soc12, v.oilTempC, v.gearboxOilC,
            v.instFuelL100, v.avgFuelL100, v.powerKw, v.torqueNm,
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
                page = ((page - 1 + delta) % 2) + 1;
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
        state.bcVisualKey = visualKey;
        if (crReady && layer.bc) {
            sendLayer(layer.bc, page === 2 ? renderBC2(vehicle, font) : renderBC1(vehicle, font));
            setVisible(layer.bc, true);
        }
    }

    fetchWeather(true);
    refreshMedia(true);
    refreshTop(true);
    refreshBC(true);

    const poll = setInterval(function () {
        try { refreshMedia(false); } catch (e) { log('media refresh: ' + (e && e.message || e)); }
        try { refreshTop(false); } catch (e) { log('top refresh: ' + (e && e.message || e)); }
        try { refreshBC(false); } catch (e) { log('bc refresh: ' + (e && e.message || e)); }
        try { fetchWeather(false); } catch (e) { log('weather: ' + (e && e.message || e)); }
    }, 250);

    const anim = setInterval(function () {
        if (!crReady) return;
        const phase = Date.now() / 1000;
        if (state.mediaVisible) {
            try {
                sendLayer(layer.eq, renderEq(phase));
                if (layer.eq) setVisible(layer.eq, true);
                sendLayer(layer.knob, renderKnob(phase, state.positionFrac, state.positionMs, state.durationMs, font));
                if (layer.knob) setVisible(layer.knob, true);
            } catch (e) { log('animation: ' + (e && e.message || e)); }
        }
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
    renderBC1: renderBC1,
    renderBC2: renderBC2,
    nextLyricFrom: nextLyricFrom,
    decodeCover: decodeCover,
    fitText: fitText,
    textWidth: textWidth,
    WIDTH: WIDTH,
    HEIGHT: HEIGHT,
};

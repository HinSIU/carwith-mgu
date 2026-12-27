'use strict';

/**
 * CarWith cluster media card.
 *
 * Reads /run/carwith/media.json (written by carwith-transport from CarWith
 * 0x10035/0x10036) and draws album art, title, artist and two lyric lines in
 * the centre of the iDrive 7 instrument cluster through cluster-render.
 * Node 8.16.2 / ES2017 only; no native dependencies.
 */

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

function log(message) {
    process.stderr.write('carwith-cluster: ' + String(message) + '\n');
}

function parseArgs(argv) {
    const out = {
        media: DEFAULT_MEDIA,
        cover: DEFAULT_COVER,
        socket: DEFAULT_SOCKET,
        target: 'map',
    };
    for (let i = 0; i < argv.length; i++) {
        const arg = argv[i];
        if (arg === '--media' && i + 1 < argv.length) out.media = argv[++i];
        else if (arg === '--cover' && i + 1 < argv.length) out.cover = argv[++i];
        else if (arg === '--socket' && i + 1 < argv.length) out.socket = argv[++i];
        else if (arg === '--target' && i + 1 < argv.length) out.target = argv[++i];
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
        // Normalize common full-width punctuation to ASCII when missing.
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

class Canvas {
    constructor(w, h) {
        this.w = w;
        this.h = h;
        this.data = Buffer.alloc(w * h * 4);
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
            const t = y / (this.h - 1);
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
                const w00 = (1 - fx) * (1 - fy);
                const w10 = fx * (1 - fy);
                const w01 = (1 - fx) * fy;
                const w11 = fx * fy;
                const a = (source[i00 + 3] * w00 + source[i10 + 3] * w10 +
                    source[i01 + 3] * w01 + source[i11 + 3] * w11) / 255;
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
            if (!glyph) {
                pen += size * 0.5;
                continue;
            }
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
                            const alpha = ((a00 * (1 - fx) + a10 * fx) * (1 - fy) +
                                (a01 * (1 - fx) + a11 * fx) * fy) / 255;
                            if (alpha > 0.01) {
                                this.blend(dx + ox + px, dy + oy + py, c[0], c[1], c[2], alpha * (c[3] / 255) * strength);
                            }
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
    const pa = Math.abs(p - a);
    const pb = Math.abs(p - b);
    const pc = Math.abs(p - c);
    if (pa <= pb && pa <= pc) return a;
    return pb <= pc ? b : c;
}

function decodePng(buf) {
    if (!Buffer.isBuffer(buf) || buf.length < 33 ||
        buf[0] !== 0x89 || buf[1] !== 0x50 || buf[2] !== 0x4e || buf[3] !== 0x47) return null;
    let w = 0, h = 0, depth = 0, colorType = 0, interlace = 0, palette = null;
    const idat = [];
    let off = 8;
    while (off + 8 <= buf.length) {
        const len = buf.readUInt32BE(off);
        const type = buf.toString('ascii', off + 4, off + 8);
        const start = off + 8, end = start + len;
        if (end + 4 > buf.length) break;
        if (type === 'IHDR' && len >= 13) {
            w = buf.readUInt32BE(start);
            h = buf.readUInt32BE(start + 4);
            depth = buf[start + 8];
            colorType = buf[start + 9];
            interlace = buf[start + 12];
        } else if (type === 'PLTE') {
            palette = buf.slice(start, end);
        } else if (type === 'IDAT') {
            idat.push(buf.slice(start, end));
        } else if (type === 'IEND') break;
        off = end + 4;
    }
    if (!w || !h || w > 1600 || h > 1600 || depth !== 8 || interlace !== 0 || !idat.length) return null;
    const channels = colorType === 6 ? 4 : (colorType === 2 ? 3 : (colorType === 4 ? 2 : (colorType === 0 || colorType === 3 ? 1 : 0)));
    if (!channels || (colorType === 3 && !palette)) return null;
    const rowBytes = w * channels;
    const expected = h * (1 + rowBytes);
    if (expected > 12 * 1024 * 1024) return null;
    let raw;
    try {
        raw = zlib.inflateSync(Buffer.concat(idat), { maxOutputLength: expected });
    } catch (e) {
        try {
            raw = zlib.inflateSync(Buffer.concat(idat));
        } catch (e2) {
            return null;
        }
    }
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
    if (colorType === 6) {
        recon.copy(out);
    } else if (colorType === 2) {
        for (let p = 0; p < pixels; p++) {
            out[p * 4] = recon[p * 3];
            out[p * 4 + 1] = recon[p * 3 + 1];
            out[p * 4 + 2] = recon[p * 3 + 2];
            out[p * 4 + 3] = 255;
        }
    } else if (colorType === 0) {
        for (let p = 0; p < pixels; p++) {
            out[p * 4] = out[p * 4 + 1] = out[p * 4 + 2] = recon[p];
            out[p * 4 + 3] = 255;
        }
    } else if (colorType === 4) {
        for (let p = 0; p < pixels; p++) {
            out[p * 4] = out[p * 4 + 1] = out[p * 4 + 2] = recon[p * 2];
            out[p * 4 + 3] = recon[p * 2 + 1];
        }
    } else if (colorType === 3) {
        for (let p = 0; p < pixels; p++) {
            const idx = recon[p] * 3;
            out[p * 4] = palette[idx] || 0;
            out[p * 4 + 1] = palette[idx + 1] || 0;
            out[p * 4 + 2] = palette[idx + 2] || 0;
            out[p * 4 + 3] = 255;
        }
    }
    return { w: w, h: h, rgba: out };
}

function decodeCover(buf) {
    if (!Buffer.isBuffer(buf) || !buf.length) return null;
    try {
        if (buf[0] === 0xff && buf[1] === 0xd8) {
            const out = jpegDecode(buf, {
                thumbEdge: 220,
                useTArray: false,
                formatAsRGBA: true,
                tolerantDecoding: true,
                maxMemoryUsageInMB: 64,
            });
            if (out && out.width && out.height && out.data) {
                const rgba = Buffer.isBuffer(out.data) ? out.data : Buffer.from(out.data);
                return { w: out.width, h: out.height, rgba: rgba };
            }
        } else if (buf[0] === 0x89 && buf[1] === 0x50) {
            return decodePng(buf);
        }
    } catch (e) {
        log('cover decode failed: ' + (e && e.message || e));
    }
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
            const i00 = (y0 * image.w + x0) * 4;
            const i10 = (y0 * image.w + x1) * 4;
            const i01 = (y1 * image.w + x0) * 4;
            const i11 = (y1 * image.w + x1) * 4;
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

/* ---------- media card ---------- */

function visualKey(media, coverSha) {
    if (!media || !media.active || !(media.title || media.artist)) return 'hidden';
    const lyrics = Array.isArray(media.lyrics) ? media.lyrics : [];
    return [
        media.title || '', media.artist || '', media.album || '', lyrics.join('\n'), coverSha || '',
        Math.round((Number(media.durationMs) || 0) / 1000),
        Math.floor((Number(media.positionMs) || 0) / 5000),
    ].join('|');
}

function renderCard(media, cover, font) {
    if (!media || !media.active || !(media.title || media.artist)) return null;
    const canvas = new Canvas(WIDTH, HEIGHT);
    canvas.fillGradient('#070b11', '#111b27');
    // subtle top highlight
    canvas.fillRoundRect(0, 0, WIDTH, 3, 0, [69, 214, 255, 90]);

    const coverSide = 212;
    const coverX = 64;
    const coverY = Math.round((HEIGHT - coverSide) / 2);
    canvas.fillRoundRect(coverX - 6, coverY - 6, coverSide + 12, coverSide + 12, 24, [255, 255, 255, 24]);
    if (cover) {
        const thumb = squareCrop(cover, coverSide);
        canvas.drawRgba(thumb, coverSide, coverSide, coverX, coverY, coverSide, coverSide, 20);
    } else {
        canvas.fillRoundRect(coverX, coverY, coverSide, coverSide, 20, [30, 45, 62, 255]);
        canvas.drawText(font, '\u266a', coverX, coverY + 56, coverSide, 96, [130, 160, 190, 230], 'center', false);
    }

    const textX = 326;
    const textW = WIDTH - textX - 56;
    const title = String(media.title || media.artist || '');
    const subtitleParts = [];
    if (media.artist && media.artist !== title) subtitleParts.push(media.artist);
    if (media.album) subtitleParts.push(media.album);
    const subtitle = subtitleParts.join('  \u00b7  ');

    canvas.drawText(font, title, textX, 96, textW, 36, [245, 248, 252, 255], 'left', true);
    if (subtitle) canvas.drawText(font, subtitle, textX, 150, textW, 21, [154, 170, 188, 255], 'left', false);
    canvas.fillRoundRect(textX, 198, textW, 1, 0, [255, 255, 255, 28]);

    const lyrics = Array.isArray(media.lyrics) ? media.lyrics : [];
    if (lyrics.length >= 2) {
        canvas.drawText(font, lyrics[lyrics.length - 2], textX, 238, textW, 26, [160, 176, 196, 215], 'left', false);
        canvas.drawText(font, lyrics[lyrics.length - 1], textX, 298, textW, 30, [255, 255, 255, 255], 'left', true);
    } else if (lyrics.length === 1) {
        canvas.drawText(font, lyrics[0], textX, 278, textW, 30, [255, 255, 255, 255], 'left', true);
    } else {
        canvas.drawText(font, '\u6682\u65e0\u6b4c\u8bcd', textX, 282, textW, 24, [120, 136, 154, 200], 'left', false);
    }

    const barX = textX, barY = 418, barW = textW, barH = 6;
    canvas.fillRoundRect(barX, barY, barW, barH, 3, [255, 255, 255, 30]);
    const duration = Number(media.durationMs) || 0;
    const position = Number(media.positionMs) || 0;
    const frac = duration > 0 ? clamp(position / duration, 0, 1) : 0;
    if (frac > 0.002) {
        canvas.fillRoundRect(barX, barY, Math.max(barH, Math.round(barW * frac)), barH, 3, [69, 214, 255, 230]);
    }
    return canvas.data;
}

/* ---------- main service ---------- */

function fileKey(file) {
    try {
        const st = fs.statSync(file);
        return st.size + ':' + st.mtime.getTime();
    } catch (e) {
        return '';
    }
}

function main() {
    const args = parseArgs(process.argv.slice(2));
    const font = loadFont(FONT_DIR);
    let lastMediaKey = '';
    let lastCoverKey = '';
    let lastCoverSha = '';
    let lastVisualKey = '';
    let cover = null;
    let frame = null;
    let visible = false;
    let layer = 0;
    let crReady = false;

    const cr = new ClusterRender('carwith_media', args.socket);
    function sendFrame() {
        if (!layer) return;
        if (frame && visible) {
            cr.pixels(layer, null, frame);
            cr.set(layer, { visible: true });
        } else {
            cr.set(layer, { visible: false });
        }
    }
    cr.on('ready', function () {
        crReady = true;
        log('cluster-render ready; target=' + args.target);
        if (!layer) {
            layer = cr.image({
                target: args.target,
                klass: 'content',
                z: 0,
                x: 0,
                y: 0,
                w: WIDTH,
                h: HEIGHT,
                iw: WIDTH,
                ih: HEIGHT,
                sampling: 'nearest',
                visible: false,
                contend: true,
            });
            if (!layer) {
                log('cluster-render refused image layer');
                return;
            }
        }
        if (frame && visible) sendFrame();
    });
    cr.on('refused', function (op, ref, reason) {
        log('cluster-render refused ' + op + ' ref=' + ref + ': ' + reason);
    });
    cr.on('layer', function (ref, state, reason) {
        if (ref === layer && state === 'error') log('layer error: ' + reason);
    });
    cr.on('target', function (target, state, holder, reason) {
        if (target === args.target) log('target ' + target + ' state=' + state + ' holder=' + (holder || '') + (reason ? ' reason=' + reason : ''));
    });
    cr.connect();

    function refresh(force) {
        const mediaKey = fileKey(args.media);
        if (!force && mediaKey === lastMediaKey) return;
        lastMediaKey = mediaKey;
        let media = null;
        try {
            media = JSON.parse(fs.readFileSync(args.media, 'utf8'));
        } catch (e) {
            media = null;
        }
        const coverInfo = media && media.cover ? media.cover : {};
        const sha = coverInfo.present ? String(coverInfo.sha256 || '') : '';
        if (sha !== lastCoverSha || force) {
            lastCoverSha = sha;
            cover = null;
            lastCoverKey = '';
            if (sha) {
                try {
                    const data = fs.readFileSync(args.cover);
                    lastCoverKey = fileKey(args.cover);
                    cover = decodeCover(data);
                    if (!cover) log('cover decode returned no image');
                } catch (e) {
                    cover = null;
                }
            }
        }
        const key = visualKey(media, sha);
        if (!force && key === lastVisualKey) return;
        lastVisualKey = key;
        const nextFrame = renderCard(media, cover, font);
        const nextVisible = Boolean(nextFrame);
        if (nextFrame) frame = nextFrame;
        visible = nextVisible;
        if (crReady && layer) sendFrame();
        log('media ' + (nextVisible ? 'shown' : 'hidden') +
            (media && media.title ? ' title=' + media.title : ''));
    }

    refresh(true);
    const timer = setInterval(function () {
        try {
            refresh(false);
        } catch (e) {
            log('refresh failed: ' + (e && e.message || e));
        }
    }, 250);

    function stop() {
        clearInterval(timer);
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
    renderCard: renderCard,
    decodeCover: decodeCover,
    fitText: fitText,
    textWidth: textWidth,
    WIDTH: WIDTH,
    HEIGHT: HEIGHT,
};

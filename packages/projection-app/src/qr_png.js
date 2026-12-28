'use strict';

// Render a QR code URL as a PNG for the ID7 picture component.
// QR encoding by Project Nayuki's qrcodegen (MIT License, see qrcodegen.js);
// this thin PNG wrapper is GPL-3.0-only like the rest of CarWith MGU Bridge.

const zlib = require('zlib');

let qrcodegen = null;
const QUIET = 4;
const DEFAULT_MAX_PX = 240;

const CRC_TABLE = (function () {
    const table = [];
    for (let n = 0; n < 256; n += 1) {
        let c = n;
        for (let k = 0; k < 8; k += 1) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
        table.push(c >>> 0);
    }
    return table;
})();

function crc32(buf) {
    let c = 0xffffffff;
    for (let i = 0; i < buf.length; i += 1) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length, 0);
    const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(body), 0);
    return Buffer.concat([len, body, crc]);
}

function qrPng(text, maxPx) {
    qrcodegen = qrcodegen || require('./qrcodegen.js');
    const code = qrcodegen.QrCode.encodeText(String(text || ''), qrcodegen.QrCode.Ecc.MEDIUM);
    const modules = code.size + 2 * QUIET;
    const scale = Math.max(1, Math.floor((maxPx || DEFAULT_MAX_PX) / modules));
    const side = modules * scale;
    const stride = side * 4 + 1;
    const raw = Buffer.alloc(stride * side, 255);
    for (let y = 0; y < side; y += 1) {
        raw[y * stride] = 0;
        const my = Math.floor(y / scale) - QUIET;
        if (my < 0 || my >= code.size) continue;
        for (let mx = 0; mx < code.size; mx += 1) {
            if (!code.getModule(mx, my)) continue;
            const x0 = (mx + QUIET) * scale;
            for (let x = x0; x < x0 + scale; x += 1) {
                const p = y * stride + 1 + x * 4;
                raw[p] = 0;
                raw[p + 1] = 0;
                raw[p + 2] = 0;
            }
        }
    }
    const ihdr = Buffer.alloc(13);
    ihdr.writeUInt32BE(side, 0);
    ihdr.writeUInt32BE(side, 4);
    ihdr[8] = 8;
    ihdr[9] = 6;
    const png = Buffer.concat([
        Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
        chunk('IHDR', ihdr),
        chunk('IDAT', zlib.deflateSync(raw, { level: 9 })),
        chunk('IEND', Buffer.alloc(0)),
    ]);
    return { png: png, width: side, height: side, modules: modules, scale: scale };
}

module.exports = { qrPng: qrPng };

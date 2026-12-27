'use strict';

const assert = require('assert');
const path = require('path');
const media = require(path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster', 'cluster_media.js'));

const font = media.loadFont(path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster'));
assert.strictEqual(font.meta.width * font.meta.height, font.atlas.length);
assert.ok(Object.keys(font.meta.glyphs).length > 6000);

const active = {
    active: true,
    title: '\u6674\u5929',
    artist: '\u5468\u6770\u4f26',
    album: '\u53f6\u60e0\u7f8e',
    lyrics: ['\u4e58\u7740\u98ce\u4e00\u76f4\u5f80\u524d', '\u770b\u5230\u4e86\u592a\u9633\u7684\u65b9\u5411'],
    durationMs: 240000,
    positionMs: 60000,
};
const frame = media.renderCard(active, null, font);
assert.ok(Buffer.isBuffer(frame));
assert.strictEqual(frame.length, media.WIDTH * media.HEIGHT * 4);
let colored = 0;
for (let i = 0; i < frame.length; i += 4) {
    if (frame[i] > 30 || frame[i + 1] > 30 || frame[i + 2] > 30) colored++;
}
assert.ok(colored > 1000, 'card should contain rendered text and artwork');
assert.strictEqual(media.renderCard({ active: false, title: 'x' }, null, font), null);
assert.strictEqual(media.renderCard({ active: true }, null, font), null);
assert.ok(media.fitText(font, '\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341', 60, 24).endsWith('\u2026'));
assert.strictEqual(media.decodeCover(Buffer.from('not an image')), null);
console.log('PASS: cluster media card rendering');

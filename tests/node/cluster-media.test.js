'use strict';

const assert = require('assert');
const path = require('path');
const dir = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const media = require(path.join(dir, 'cluster_media.js'));

const font = media.loadFont(dir);
assert.strictEqual(font.meta.width * font.meta.height, font.atlas.length);
assert.ok(Object.keys(font.meta.glyphs).length > 6000);
assert.ok(font.meta.size >= 30, 'font atlas should be large enough for 42px cluster text');

function countAlpha(buf, threshold) {
    let n = 0;
    for (let i = 3; i < buf.length; i += 4) if (buf[i] > (threshold || 0)) n++;
    return n;
}

function changedPixels(a, b) {
    let n = 0;
    for (let i = 0; i < a.length; i += 4) {
        if (a[i] !== b[i] || a[i + 1] !== b[i + 1] || a[i + 2] !== b[i + 2] || a[i + 3] !== b[i + 3]) n++;
    }
    return n;
}

const active = {
    active: true,
    title: '\u6674\u5929',
    artist: '\u5468\u6770\u4f26',
    album: '\u53f6\u60e0\u7f8e',
    lyrics: ['\u770b\u5230\u4e86\u592a\u9633\u7684\u65b9\u5411', '\u4e58\u7740\u98ce\u4e00\u76f4\u5f80\u524d'],
    durationMs: 240000,
    positionMs: 96000,
};
const base = media.renderMediaBase(active, null, font);
assert.ok(Buffer.isBuffer(base));
assert.strictEqual(base.length, media.WIDTH * media.HEIGHT * 4);
let colored = 0;
for (let i = 0; i < base.length; i += 4) {
    if (base[i] > 30 || base[i + 1] > 30 || base[i + 2] > 30) colored++;
}
assert.ok(colored > 1000, 'media base should contain rendered text and artwork');
// Different progress fraction and lyrics should produce a different frame.
const active2 = Object.assign({}, active, { lyrics: ['\u4e58\u7740\u98ce\u4e00\u76f4\u5f80\u524d', '\u770b\u5230\u4e86\u592a\u9633\u7684\u65b9\u5411'], positionMs: 180000 });
assert.ok(changedPixels(base, media.renderMediaBase(active2, null, font)) > 1000);

const eq = media.renderEq(1.2);
assert.strictEqual(eq.length, 288 * 40 * 4);
assert.ok(countAlpha(eq) > 100, 'equalizer overlay should contain bars');
assert.ok(changedPixels(eq, media.renderEq(1.5)) > 100, 'equalizer should animate');

const halo = media.renderHalo(1.2);
assert.strictEqual(halo.length, 224 * 224 * 4);
assert.ok(countAlpha(halo) > 100, 'halo overlay should contain rings');
assert.ok(changedPixels(halo, media.renderHalo(2.0)) > 100, 'halo and dashed ring should animate');

const knob = media.renderKnob(1.2, 0.4);
assert.strictEqual(knob.length, 502 * 44 * 4);
assert.ok(changedPixels(knob, media.renderKnob(1.9, 0.4)) > 10, 'progress knob should pulse');
assert.ok(changedPixels(knob, media.renderKnob(1.2, 0.6)) > 10, 'progress knob should follow progress');

const top = media.renderTopCard({ enabled: true, text: '\u591a\u4e91', icon: 'partly' }, new Date(2026, 11, 28), font);
assert.strictEqual(top.length, 480 * 78 * 4);
assert.ok(countAlpha(top, 20) > 500, 'top card should draw icon and text');
const topMissing = media.renderTopCard({}, new Date(2026, 11, 28), font);
assert.strictEqual(topMissing.length, 480 * 78 * 4);
assert.ok(countAlpha(topMissing, 20) > 300, 'top card should still draw date and -- when weather is missing');
for (const icon of ['sunny', 'partly', 'cloudy', 'rain', 'snow', 'fog', 'thunder']) {
    const frame = media.renderTopCard({ enabled: true, text: '\u591a\u4e91', icon: icon }, new Date(2026, 11, 28), font);
    assert.ok(countAlpha(frame, 20) > 500, 'weather icon should render: ' + icon);
}

const vehicle = {
    tpms: {
        FL: { pressureBar: 2.4, tempC: 32 }, FR: { pressureBar: 2.4, tempC: 33 },
        RL: { pressureBar: 2.5, tempC: 31 }, RR: { pressureBar: 2.5, tempC: 32 },
    },
    v12: 12.4, soc12: 64, oilTempC: 92, gearboxOilC: 78,
    instFuelL100: 7.8, avgFuelL100: 8.6, powerKw: 135, torqueNm: 320,
};
const bc1 = media.renderBC1(vehicle, font);
const bc2 = media.renderBC2(vehicle, font, 0);
assert.strictEqual(bc1.length, 392 * 338 * 4);
assert.strictEqual(bc2.length, 392 * 338 * 4);
assert.ok(countAlpha(bc1) > 1000, 'TPMS page should contain car and values');
assert.ok(countAlpha(bc2) > 1000, 'fuel/power page should contain values');

// Missing vehicle data must degrade to "--" without throwing.
const bc1Empty = media.renderBC1({}, font);
const bc2Empty = media.renderBC2({}, font, 0.4);
assert.ok(countAlpha(bc1Empty) > 500, 'TPMS page should render placeholders');
assert.ok(countAlpha(bc2Empty) > 500, 'fuel/power page should render placeholders');
assert.ok(changedPixels(bc1, bc1Empty) > 100, 'missing TPMS values should change the frame');

// Page 2 effects: glow breathing, label pulses, endpoint pulses, sheen movement.
const bc2Later = media.renderBC2(vehicle, font, 0.8);
const bc2Sheen = media.renderBC2(vehicle, font, 1.3);
assert.ok(changedPixels(bc2, bc2Later) > 100, 'BC page 2 should animate pulses and glow');
assert.ok(changedPixels(bc2, bc2Sheen) > 50, 'BC page 2 sheen should move');

assert.ok(media.fitText(font, '\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341', 60, 24).endsWith('\u2026'));
assert.strictEqual(media.decodeCover(Buffer.from('not an image')), null);
console.log('PASS: cluster media display rendering');

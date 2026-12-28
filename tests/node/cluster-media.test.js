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
// The expensive base frame no longer depends on playback position; progress
// fill/time/knob live in the small overlay. Lyrics changes still redraw it.
const activePos = Object.assign({}, active, { positionMs: 180000 });
assert.strictEqual(changedPixels(base, media.renderMediaBase(activePos, null, font)), 0, 'base frame must not re-render for position only');
// Newest lyric line is the current one; reordering the two lines changes the frame.
const activeLyrics = Object.assign({}, active, { lyrics: ['\u4e58\u7740\u98ce\u4e00\u76f4\u5f80\u524d', '\u770b\u5230\u4e86\u592a\u9633\u7684\u65b9\u5411'] });
assert.ok(changedPixels(base, media.renderMediaBase(activeLyrics, null, font)) > 1000);
// Base progress track is dark (bright fill is in the overlay).
const trackIdx = (439 * media.WIDTH + 800) * 4;
assert.ok(base[trackIdx] < 80 && base[trackIdx + 1] < 80 && base[trackIdx + 2] < 80, 'progress track should be dark');
// Cover background cache can be passed in to skip rebuilding it.
const bg = media.renderBackground(null).data;
assert.strictEqual(bg.length, media.WIDTH * media.HEIGHT * 4);
assert.ok(changedPixels(base, media.renderMediaBase(active, null, font, bg)) === 0, 'cached background matches');

const eq = media.renderEq(1.2);
assert.strictEqual(eq.length, 288 * 40 * 4);
assert.ok(countAlpha(eq) > 100, 'equalizer overlay should contain bars');
assert.ok(changedPixels(eq, media.renderEq(1.5)) > 100, 'equalizer should animate');

// Progress overlay: bright fill, time labels and pulsing knob.
const knob = media.renderKnob(1.2, 0.4, 96000, 240000, font);
assert.strictEqual(knob.length, 502 * 44 * 4);
assert.ok(changedPixels(knob, media.renderKnob(1.9, 0.4, 96000, 240000, font)) > 10, 'progress knob should pulse');
assert.ok(changedPixels(knob, media.renderKnob(1.2, 0.6, 144000, 240000, font)) > 100, 'progress fill/knob/time should follow progress');
const knobFill = knob[((18 + 3) * 502 + 40) * 4 + 3];
assert.ok(knobFill > 200, 'progress fill should be bright/opaque');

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

const metricUnits = { tempUnit: 'C', pressUnit: 'bar', distUnit: 'km', fuelUnit: 'l_100km', powerUnit: 'kw', torqueUnit: 'nm' };
const vehicle = {
    tpms: {
        FL: { pressureBar: 2.4, tempC: 32 }, FR: { pressureBar: 2.4, tempC: 33 },
        RL: { pressureBar: 2.5, tempC: 31 }, RR: { pressureBar: 2.5, tempC: 32 },
    },
    v12: 12.4, soc12: 64, coolantTempC: 88, oilTempC: 92, gearboxOilC: 78,
    odoKm: 58326, tripKm: 126, instFuelL100: 7.8, avgFuelL100: 8.6,
    powerKw: 135, torqueNm: 320, boostBar: 0.58,
    gLong: 0.15, gLat: 0.39, maxG: 0.62, units: metricUnits,
};
const bc1 = media.renderBC1(vehicle, font);
const bc2 = media.renderBC2(vehicle, font);
const bc3 = media.renderBC3(vehicle, font);
assert.strictEqual(bc1.length, 392 * 338 * 4);
assert.strictEqual(bc2.length, 392 * 338 * 4);
assert.strictEqual(bc3.length, 392 * 338 * 4);
assert.ok(countAlpha(bc1) > 1000, 'BC1 vehicle status card should contain car and values');
assert.ok(countAlpha(bc2) > 1000, 'BC2 fuel/mileage card should contain values');
assert.ok(countAlpha(bc3) > 1000, 'BC3 performance card should contain G meter and values');

// Missing vehicle data must degrade to "--" without throwing.
const bc1Empty = media.renderBC1({}, font);
const bc2Empty = media.renderBC2({}, font);
const bc3Empty = media.renderBC3({}, font);
assert.ok(countAlpha(bc1Empty) > 500, 'BC1 should render placeholders');
assert.ok(countAlpha(bc2Empty) > 500, 'BC2 should render placeholders');
assert.ok(countAlpha(bc3Empty) > 500, 'BC3 should render placeholders');
assert.ok(changedPixels(bc1, bc1Empty) > 100, 'missing BC1 values should change the frame');
assert.ok(changedPixels(bc2, bc2Empty) > 100, 'missing BC2 values should change the frame');
assert.ok(changedPixels(bc3, bc3Empty) > 100, 'missing BC3 values should change the frame');

// All three BC cards are fully static: no pulse, breathe, sheen or other animated light.
assert.strictEqual(changedPixels(bc1, media.renderBC1(vehicle, font)), 0, 'BC1 must be static');
assert.strictEqual(changedPixels(bc2, media.renderBC2(vehicle, font)), 0, 'BC2 must be static');
assert.strictEqual(changedPixels(bc3, media.renderBC3(vehicle, font)), 0, 'BC3 must be static');
// Negative power/torque are clamped to 0 on BC3 (signed drag values are diagnostics only).
const bc3Neg = media.renderBC3(Object.assign({}, vehicle, { powerKw: -20, torqueNm: -50 }), font);
const bc3Zero = media.renderBC3(Object.assign({}, vehicle, { powerKw: 0, torqueNm: 0 }), font);
assert.strictEqual(changedPixels(bc3Neg, bc3Zero), 0, 'negative power/torque must render as zero');
assert.ok(changedPixels(bc3, bc3Neg) > 100, 'clamped values differ from positive values');
// Max G record changes the BC3 frame.
const bc3Max = media.renderBC3(Object.assign({}, vehicle, { maxG: 0.91 }), font);
assert.ok(changedPixels(bc3, bc3Max) > 100, 'Max G value should render');
// Unit settings change every BC frame (F/psi/mi/MPG/PS/lb-ft).
const usVehicle = Object.assign({}, vehicle, {
    units: { tempUnit: 'F', pressUnit: 'psi', distUnit: 'mi', fuelUnit: 'mpg_us', powerUnit: 'ps', torqueUnit: 'lbft' },
});
assert.ok(changedPixels(bc1, media.renderBC1(usVehicle, font)) > 100, 'BC1 follows unit settings');
assert.ok(changedPixels(bc2, media.renderBC2(usVehicle, font)) > 100, 'BC2 follows unit settings');
assert.ok(changedPixels(bc3, media.renderBC3(usVehicle, font)) > 100, 'BC3 follows unit settings');

// Next-line lyric lookahead from the online LRC.
const lrc = { lines: [
    { t: 83000, text: '\u539f\u6765\u662f\u90a3\u4e48\u6df1\u7231\u4f60' },
    { t: 89300, text: '\u6b64\u9645\u4f34\u7740\u6211\u8ffd\u5fc6\u7684\u5fc3\u75db' },
    { t: 116000, text: '\u72ec\u8fc7\u8ffd\u5fc6\u5c81\u6708' },
] };
assert.strictEqual(media.nextLyricFrom(lrc, '\u6b64\u9645\u4f34\u7740\u6211', 92000), '\u8ffd\u5fc6\u7684\u5fc3\u75db');
assert.strictEqual(media.nextLyricFrom(lrc, '\u539f\u6765\u662f\u90a3\u4e48\u6df1\u7231\u4f60', 84000), '\u6b64\u9645\u4f34\u7740\u6211\u8ffd\u5fc6\u7684\u5fc3\u75db');
assert.strictEqual(media.nextLyricFrom(lrc, '\u6b64\u9645\u4f34\u7740\u6211\u8ffd\u5fc6\u7684\u5fc3\u75db', 90000), '\u72ec\u8fc7\u8ffd\u5fc6\u5c81\u6708');
assert.strictEqual(media.nextLyricFrom(lrc, 'unknown line', 90000), '');
assert.strictEqual(media.nextLyricFrom(null, '\u6b64\u9645\u4f34\u7740\u6211', 90000), '');
// The second row draws the next line (not the previous line).
const baseNext = media.renderMediaBase(active, null, font, null, '\u8ffd\u5fc6\u7684\u5fc3\u75db');
assert.ok(changedPixels(base, baseNext) > 1000, 'next lyric line changes the base frame');
const baseNoNext = media.renderMediaBase(active, null, font, null, '');
assert.ok(changedPixels(baseNext, baseNoNext) > 1000, 'empty next line hides the second row');

assert.ok(media.fitText(font, '\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341', 60, 24).endsWith('\u2026'));
assert.strictEqual(media.decodeCover(Buffer.from('not an image')), null);
console.log('PASS: cluster media display rendering');

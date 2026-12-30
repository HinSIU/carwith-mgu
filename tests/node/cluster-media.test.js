'use strict';

const assert = require('assert');
const path = require('path');
const dir = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const media = require(path.join(dir, 'cluster_media.js'));

const font = media.loadFont(dir);
assert.strictEqual(font.meta.width * font.meta.height, font.atlas.length);
assert.ok(Object.keys(font.meta.glyphs).length > 20000);
assert.ok(font.meta.size >= 30, 'font atlas should be large enough for 42px cluster text');
assert.ok(font.meta.weight >= 500, 'font atlas must be Medium or heavier (not Thin)');
const sampleGlyph = font.meta.glyphs[String(0x6570)];
let sampleInk = 0;
for (let y = 0; y < sampleGlyph[3]; y++) {
    for (let x = 0; x < sampleGlyph[2]; x++) {
        sampleInk += font.atlas[(sampleGlyph[1] + y) * font.meta.width + sampleGlyph[0] + x];
    }
}
assert.ok(sampleInk / (sampleGlyph[2] * sampleGlyph[3]) > 65, 'glyph strokes should be readable weight');
// Previously missing traditional / Cantonese / rare-name glyphs must have real masks.
for (const code of [0x5F35, 0x5B78, 0x5605, 0x55BA, 0x35CE, 0x5586]) {
    const glyph = font.meta.glyphs[String(code)];
    assert.ok(glyph && glyph[2] > 0 && glyph[3] > 0, 'font atlas covers U+' + code.toString(16));
}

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
// Cover background keeps the artwork sharp in the centre and feathers all
// four sides to dark instead of blurring the whole screen.
const checksSide = 64;
const checks = Buffer.alloc(checksSide * checksSide * 4);
for (let y = 0; y < checksSide; y++) {
    for (let x = 0; x < checksSide; x++) {
        const i = (y * checksSide + x) * 4;
        const v = x < checksSide / 2 ? 230 : 20;
        checks[i] = v; checks[i + 1] = v; checks[i + 2] = v; checks[i + 3] = 255;
    }
}
const coverBg = media.renderBackground({ w: checksSide, h: checksSide, rgba: checks });
const corner = coverBg.data[(20 * media.WIDTH + 20) * 4];
const centre = coverBg.data[(240 * media.WIDTH + 540) * 4];
assert.ok(corner < 24 && coverBg.data[(20 * media.WIDTH + 20) * 4 + 1] < 24, 'background corners feather to dark');
assert.ok(centre > corner + 25, 'central cover panel stays visible');
const leftEdge = coverBg.data[(240 * media.WIDTH + 534) * 4];
const rightEdge = coverBg.data[(240 * media.WIDTH + 554) * 4];
assert.ok(Math.abs(leftEdge - rightEdge) > 40, 'central background keeps a sharp cover edge (not fully blurred)');
// Cover shadow stays soft on bright backgrounds instead of forming a dark halo.
const brightBg = Buffer.alloc(media.WIDTH * media.HEIGHT * 4);
for (let i = 0; i < brightBg.length; i += 4) {
    brightBg[i] = 224; brightBg[i + 1] = 224; brightBg[i + 2] = 218; brightBg[i + 3] = 255;
}
const brightBase = media.renderMediaBase(active, null, font, brightBg);
const shadowEdge = brightBase[(268 * media.WIDTH + 408) * 4];
const shadowFade = brightBase[(300 * media.WIDTH + 408) * 4];
assert.ok(shadowEdge >= 185 && shadowEdge <= 210, 'bright-background cover shadow is subtle (' + shadowEdge + ')');
assert.ok(shadowFade >= 220, 'cover shadow fades softly into bright background (' + shadowFade + ')');

const eq = media.renderEq(1.2);
assert.strictEqual(eq.length, 288 * 56 * 4);
assert.ok(countAlpha(eq) > 100, 'equalizer overlay should contain bars');
assert.ok(changedPixels(eq, media.renderEq(1.5)) > 100, 'equalizer should animate');

// Option C progress overlay: 4px pure white fill, time labels, no thumb/pulse.
const knob = media.renderKnob(1.2, 0.4, 96000, 240000, font);
assert.strictEqual(knob.length, 502 * 44 * 4);
assert.strictEqual(changedPixels(knob, media.renderKnob(1.9, 0.4, 96000, 240000, font)), 0, 'progress overlay is static (no pulsing thumb)');
assert.ok(changedPixels(knob, media.renderKnob(1.2, 0.6, 144000, 240000, font)) > 100, 'progress fill/time should follow progress');
assert.strictEqual(changedPixels(knob, media.renderKnob(1.2, 0.4, 96000, 240000, font)), 0, 'progress overlay is deterministic');
const knobFill = knob[((18 + 2) * 502 + 40) * 4 + 3];
assert.ok(knobFill > 200, 'progress fill should be bright/opaque');
// Light-effect progress bar: soft bloom above the core, no thumb/dot.
const aboveFillAlpha = knob[((16 - 2) * 502 + 40) * 4 + 3];
assert.ok(aboveFillAlpha > 0 && aboveFillAlpha <= 120, 'soft glow bloom should appear above the progress core');

// Top card: xView-style altitude icon/value + text compass + compass icon.
assert.strictEqual(media.compassLabel(293), '\u897f\u5317293\u00b0');
assert.strictEqual(media.compassLabel(0), '\u53170\u00b0');
assert.strictEqual(media.compassLabel(360), '\u53170\u00b0');
assert.strictEqual(media.compassLabel(45), '\u4e1c\u531745\u00b0');
assert.strictEqual(media.compassLabel(180), '\u5357180\u00b0');
assert.strictEqual(media.compassLabel(225), '\u897f\u5357225\u00b0');
assert.strictEqual(media.compassLabel(null), '\u65b9\u5411 --');
assert.strictEqual(media.altitudeLabel(45), '45m');
assert.strictEqual(media.altitudeLabel(-12), '-12m');
assert.strictEqual(media.altitudeLabel(null), '--');
const top = media.renderTopCard(new Date(2026, 11, 28), font);
assert.strictEqual(top.length, 480 * 78 * 4);
assert.ok(countAlpha(top, 20) > 300, 'top card should draw altitude/compass icons and placeholders');
assert.strictEqual(changedPixels(top, media.renderTopCard(new Date(2026, 11, 29), font)), 0, 'date is no longer displayed on the top card');
const topAlt = media.renderTopCard(new Date(2026, 11, 28), font, 45, 293);
assert.ok(changedPixels(top, topAlt) > 100, 'altitude and compass values should redraw the top card');
assert.ok(changedPixels(topAlt, media.renderTopCard(new Date(2026, 11, 28), font, -12, 293)) > 50, 'negative altitude should render');
assert.ok(changedPixels(topAlt, media.renderTopCard(new Date(2026, 11, 28), font, 45, 10)) > 50, 'heading change should redraw the top card');
assert.strictEqual(changedPixels(topAlt, media.renderTopCard(new Date(2026, 11, 28), font, 45, 293)), 0, 'altitude/compass card is deterministic');

// Top navigation ETA card: same visual family as xView; hidden when data is absent.
const etaNow = new Date(2026, 11, 29, 14, 0, 0).getTime();
const etaData = media.formatEtaData({
    active: true, stale: false, timestamp: etaNow,
    remainingDistanceMeters: 12400, remainingTimeSeconds: 4800,
}, etaNow);
assert.ok(etaData, 'active navigation with remaining distance/time yields ETA data');
assert.strictEqual(etaData.distanceText, '12.4');
assert.strictEqual(etaData.unit, 'km');
assert.strictEqual(etaData.remainingText, '80 min');
assert.ok(/^\d\d:\d\d$/.test(etaData.etaText), 'ETA is formatted as HH:MM');
assert.strictEqual(media.formatEtaData({ active: false }, etaNow), null, 'inactive navigation hides ETA');
const etaNoTime = media.formatEtaData({
    active: true, stale: false, remainingDistanceMeters: 12400, remainingTimeSeconds: null,
}, etaNow);
assert.ok(etaNoTime && etaNoTime.estimated === true, 'remaining distance without time/speed uses a safe speed estimate');
assert.strictEqual(media.formatEtaData({
    active: true, stale: false, remainingDistanceMeters: null, remainingTimeSeconds: null,
}, etaNow), null, 'missing all distance data hides ETA');
// Real CarWith 0x10030 only provides next-turn distance; estimate ETA from
// vehicle speed instead of hiding the whole layer.
const etaFallback = media.formatEtaData({
    active: true, stale: false, timestamp: etaNow,
    distanceToManeuverMeters: 482, remainingDistanceMeters: null,
    remainingTimeSeconds: null, etaEpochSeconds: null,
}, etaNow, 42.5);
assert.ok(etaFallback, 'next-turn distance + speed yields an ETA fallback');
assert.strictEqual(etaFallback.distanceText, '482');
assert.strictEqual(etaFallback.unit, 'm');
assert.strictEqual(etaFallback.remainingText, '1 min');
assert.strictEqual(etaFallback.estimated, true);
const etaCard = media.renderEtaCard(etaData, font);
assert.strictEqual(etaCard.length, 480 * 78 * 4);
assert.ok(countAlpha(etaCard, 20) > 300, 'ETA card draws flag/clock icons and values');
assert.ok(changedPixels(etaCard, media.renderEtaCard(Object.assign({}, etaData, { remainingText: '79 min' }), font)) > 50);
const etaMeters = media.formatEtaData({
    active: true, stale: false, remainingDistanceMeters: 850, remainingTimeSeconds: 120,
}, etaNow);
assert.strictEqual(etaMeters.distanceText, '850');
assert.strictEqual(etaMeters.unit, 'm');
assert.strictEqual(etaMeters.remainingText, '2 min');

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

// Single-line lyric only: no online LRC lookahead. Long lines wrap into two
// centered rows instead of being truncated or running off the media area.
const singleLyrics = Object.assign({}, active, { lyrics: ['\u6b64\u9645\u4f34\u7740\u6211'] });
const baseSingle = media.renderMediaBase(singleLyrics, null, font);
assert.ok(changedPixels(baseSingle, base) > 1000, 'changing the current lyric line changes the frame');
const longLyric = '\u8fd9\u662f\u4e00\u6761\u975e\u5e38\u975e\u5e38\u957f\u7684\u6d4b\u8bd5\u6b4c\u8bcd\u7528\u4e8e\u9a8c\u8bc1\u4e24\u884c\u663e\u793a\u6548\u679c';
const wrapped = media.wrapLyricLines(font, longLyric, 500, 28);
assert.strictEqual(wrapped.length, 2, 'long lyric splits into two lines');
assert.ok(wrapped.every((line) => media.textWidth(font, line, 28) <= 500), 'wrapped lyric lines fit width');
assert.ok(changedPixels(media.renderMediaBase(Object.assign({}, active, { lyrics: [longLyric] }), null, font),
    media.renderMediaBase(Object.assign({}, active, { lyrics: ['short'] }), null, font)) > 1000, 'wrapped lyric changes frame');
// Equalizer animation follows playback state (advancing progress => playing).
const t0 = 10000;
assert.strictEqual(media.playbackActive({ active: true }, t0, t0 + media.PAUSE_HOLD_MS), true);
assert.strictEqual(media.playbackActive({ active: true }, t0, t0 + media.PAUSE_HOLD_MS + 1), false);
assert.strictEqual(media.playbackActive({ active: true, paused: true }, t0, t0), false);
assert.strictEqual(media.playbackActive({ active: false }, t0, t0), false);
// The static media frame is deterministic and contains no floating music notes.
assert.ok(changedPixels(base, media.renderMediaBase(active, null, font)) === 0, 'media base is deterministic');
assert.strictEqual(changedPixels(top, media.renderTopCard(new Date(2026, 11, 28), font)), 0, 'top card is deterministic without altitude');

assert.ok(media.fitText(font, '\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341', 60, 24).endsWith('\u2026'));
assert.strictEqual(media.decodeCover(Buffer.from('not an image')), null);
console.log('PASS: cluster media display rendering');

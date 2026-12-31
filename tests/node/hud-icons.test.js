'use strict';

// Phase 1: v5 simple HUD icon module. Gold values are cross-checked against
// docs/hud-design-v5-icons-simple.svg (re-stated here as numbers), rendering
// tokens/variants/mirror/compact/roundabout/unknown are verified on an RGBA
// canvas, and size snapshots are pinned with in-code SHA-256 constants.

const assert = require('assert');
const crypto = require('crypto');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const util = require(path.join(CLUSTER, 'hud_util.js'));
const icons = require(path.join(CLUSTER, 'hud_icons_simple.js'));
const media = require(path.join(CLUSTER, 'cluster_media.js'));

const font = media.loadFont(CLUSTER);

function render(kind, size, opts) {
    const cv = new util.HudCanvas(size, size);
    icons.drawManeuverIcon(cv, kind, 0, 0, size, Object.assign({ font: font }, opts || {}));
    return cv;
}

function countColor(cv, test) {
    let n = 0;
    for (let i = 0; i < cv.data.length; i += 4) {
        if (cv.data[i + 3] > 0 && test(cv.data[i], cv.data[i + 1], cv.data[i + 2], cv.data[i + 3])) n++;
    }
    return n;
}

function isBlue(r, g, b, a) {
    // C_BLUE_DIM @65% is painted over its dark outline pass (like SVG paint-order).
    return a > 140 && r < 170 && b > 90 && (g - r) >= 12 && (b - g) >= 12;
}

function px(cv, x, y) {
    const i = (y * cv.w + x) * 4;
    return [cv.data[i], cv.data[i + 1], cv.data[i + 2], cv.data[i + 3]];
}

function near(a, b, tol) { return Math.abs(a - b) <= (tol === undefined ? 0.35 : tol); }
function nearPt(p, q, tol) {
    assert.ok(near(p[0], q[0], tol) && near(p[1], q[1], tol),
        'point ' + JSON.stringify(p) + ' != ' + JSON.stringify(q));
}

function hash(cv) {
    return crypto.createHash('sha256').update(cv.data).digest('hex');
}

function alphaMask(cv, thr) {
    const out = new Uint8Array(cv.w * cv.h);
    for (let i = 0; i < cv.w * cv.h; i++) out[i] = cv.data[i * 4 + 3] > thr ? 1 : 0;
    return out;
}

/* ---------- 1. gold geometry ---------- */

// P, t, two shoulders and main path for each canonical (unmirrored) kind.
const GOLD = {
    straight: { P: [56, 28], t: [0, -1], shoulders: [[36, 43], [76, 43]], path: [[56, 94], [56, 28]] },
    slight_left: { P: [38, 38], t: [-0.569, -0.822], shoulders: [[30.1, 61.7], [63.0, 39.0]], path: [[56, 94], [56, 64], [38, 38]] },
    left: { P: [36, 56], t: [-1, 0], shoulders: [[51, 36], [51, 76]], path: [[68, 94], [68, 56], [36, 56]] },
    sharp_left: { P: [34, 84], t: [-0.886, 0.464], shoulders: [[38.0, 59.3], [56.6, 94.8]], path: [[76, 92], [76, 62], [34, 84]] },
    uturn_left: { P: [40, 74], t: [0, 1], shoulders: [[20, 59], [60, 59]], pathEnd: [40, 74] },
    keep_left: { P: [36, 32], t: [-0.471, -0.882], shoulders: [[25.4, 54.7], [60.7, 35.8]], path: [[52, 94], [52, 62], [36, 32]] },
    ramp_right: { P: [82, 38], t: [0.825, -0.565], shoulders: [[58.3, 30.0], [80.9, 63.0]], path: [[44, 94], [44, 64], [82, 38]] },
    merge: { P: [56, 26], t: [0, -1], shoulders: [[36, 41], [76, 41]], path: [[56, 64], [56, 26]] },
    fork: { P: [78, 34], t: [0.566, -0.824], shoulders: [[53.0, 35.0], [86.0, 57.7]], path: [[56, 94], [56, 66], [78, 34]] },
};

for (const kind of Object.keys(GOLD)) {
    const gold = GOLD[kind];
    const spec = icons.MANEUVER_ICON_SPEC[kind];
    assert.ok(spec, 'spec for ' + kind);
    assert.strictEqual(spec.mirrorOf, null);
    nearPt(spec.head.P, gold.P);
    nearPt(spec.head.t, gold.t, 0.002);
    // shoulders unordered pair comparison
    const got = [spec.shoulders.minus, spec.shoulders.plus];
    const pairOk = (nearPt2(got[0], gold.shoulders[0]) && nearPt2(got[1], gold.shoulders[1])) ||
        (nearPt2(got[0], gold.shoulders[1]) && nearPt2(got[1], gold.shoulders[0]));
    assert.ok(pairOk, kind + ' shoulders ' + JSON.stringify(got));
    if (gold.path) {
        const pts = spec.main[0].pts;
        assert.strictEqual(pts.length, gold.path.length);
        for (let i = 0; i < pts.length; i++) nearPt(pts[i], gold.path[i]);
    }
    if (gold.pathEnd) nearPt(spec.main[spec.main.length - 1].pts[1], gold.pathEnd);
}
function nearPt2(p, q) { return near(p[0], q[0]) && near(p[1], q[1]); }

// aux / white lines gold values
assert.deepStrictEqual(icons.MANEUVER_ICON_SPEC.keep_left.aux[0].pts, [[52, 62], [80, 44]]);
assert.deepStrictEqual(icons.MANEUVER_ICON_SPEC.ramp_right.aux[0].pts, [[44, 64], [44, 26]]);
assert.deepStrictEqual(icons.MANEUVER_ICON_SPEC.fork.aux[0].pts, [[56, 66], [34, 34]]);
assert.deepStrictEqual(icons.MANEUVER_ICON_SPEC.merge.whiteLines[0].pts, [[30, 94], [30, 72], [56, 60]]);
assert.deepStrictEqual(icons.MANEUVER_ICON_SPEC.merge.whiteLines[1].pts, [[82, 94], [82, 72], [56, 60]]);

// destination pin: circle (56,40) r20, 145..395 deg, tip (56,92), closed
const dest = icons.MANEUVER_ICON_SPEC.destination.main[0];
assert.strictEqual(dest.type, 'pin');
assert.strictEqual(dest.pts.length, 27); // 26 arc points + tip
nearPt(dest.pts[0], [56 + Math.cos(145 * Math.PI / 180) * 20, 40 + Math.sin(145 * Math.PI / 180) * 20]);
nearPt(dest.pts[dest.pts.length - 1], [56, 92]);
assert.strictEqual(icons.MANEUVER_ICON_SPEC.destination.head, null);
assert.strictEqual(icons.MANEUVER_ICON_SPEC.destination.aux.length, 0);

// mirror pairs and derivation
const PAIRS = [['slight_left', 'slight_right'], ['left', 'right'], ['sharp_left', 'sharp_right'],
    ['uturn_left', 'uturn_right'], ['keep_left', 'keep_right'], ['ramp_right', 'ramp_left'], ['fork', 'fork_left']];
for (const pair of PAIRS) {
    const a = pair[0], b = pair[1];
    assert.strictEqual(icons.mirrorKind(a), b);
    assert.strictEqual(icons.mirrorKind(b), a);
    const sa = icons.MANEUVER_ICON_SPEC[a], sb = icons.MANEUVER_ICON_SPEC[b];
    nearPt(sb.head.P, [112 - sa.head.P[0], sa.head.P[1]]);
    nearPt(sb.head.t, [-sa.head.t[0], sa.head.t[1]], 0.002);
    // shoulders re-derived from mirrored t (not just flipped labels)
    const exp = icons.computeShoulders(sb.head, 'normal');
    nearPt(sb.shoulders.minus, exp.minus, 0.001);
    nearPt(sb.shoulders.plus, exp.plus, 0.001);
    assert.strictEqual(sb.mirrorOf, a);
}
for (const k of ['straight', 'roundabout', 'merge', 'destination', 'unknown']) {
    assert.strictEqual(icons.mirrorKind(k), k);
    assert.ok(!icons.MANEUVER_ICON_SPEC[k].mirrorOf);
}
// right-specific gold values
nearPt(icons.MANEUVER_ICON_SPEC.slight_right.shoulders.minus, [49.0, 39.0]);
nearPt(icons.MANEUVER_ICON_SPEC.slight_right.shoulders.plus, [81.9, 61.7]);
nearPt(icons.MANEUVER_ICON_SPEC.right.head.P, [76, 56]);
nearPt(icons.MANEUVER_ICON_SPEC.sharp_right.head.P, [78, 84]);
nearPt(icons.MANEUVER_ICON_SPEC.uturn_right.head.P, [72, 74]);
nearPt(icons.MANEUVER_ICON_SPEC.keep_right.head.P, [76, 32]);
nearPt(icons.MANEUVER_ICON_SPEC.ramp_left.head.P, [30, 38]);
nearPt(icons.MANEUVER_ICON_SPEC.fork_left.head.P, [34, 34]);

// roundabout gold: centre (56,56) r=26, entry (56,98)->(56,82), exits
assert.deepStrictEqual(icons.ROUNDABOUT_EXITS[1].E, [82, 56]);
assert.deepStrictEqual(icons.ROUNDABOUT_EXITS[1].T, [92, 56]);
assert.deepStrictEqual(icons.ROUNDABOUT_EXITS[2].E, [56, 30]);
assert.deepStrictEqual(icons.ROUNDABOUT_EXITS[2].T, [56, 20]);
assert.deepStrictEqual(icons.ROUNDABOUT_EXITS[3].E, [30, 56]);
assert.deepStrictEqual(icons.ROUNDABOUT_EXITS[3].T, [20, 56]);
assert.strictEqual(icons.ROUNDABOUT_EXITS[4].closed, true);
nearPt(icons.ROUNDABOUT_EXITS[1].shoulders.minus, [81, 42]);
nearPt(icons.ROUNDABOUT_EXITS[1].shoulders.plus, [81, 70]);
nearPt(icons.ROUNDABOUT_EXITS[2].shoulders.minus, [42, 31]);
nearPt(icons.ROUNDABOUT_EXITS[2].shoulders.plus, [70, 31]);
nearPt(icons.ROUNDABOUT_EXITS[3].shoulders.minus, [31, 70]);
nearPt(icons.ROUNDABOUT_EXITS[3].shoulders.plus, [31, 42]);
for (let e = 1; e <= 4; e++) {
    const pen = [56 + 26 * Math.sin(e * Math.PI / 2), 56 + 26 * Math.cos(e * Math.PI / 2)];
    nearPt([pen[0], pen[1]], e === 4 ? [56, 82] : icons.ROUNDABOUT_EXITS[e].E);
}

// split flags
const SPLIT_TRUE = ['slight_left', 'slight_right', 'left', 'right', 'sharp_left', 'sharp_right',
    'uturn_left', 'uturn_right', 'roundabout', 'ramp_left', 'ramp_right', 'merge', 'fork', 'fork_left'];
const SPLIT_FALSE = ['straight', 'keep_left', 'keep_right', 'destination', 'unknown'];
for (const k of SPLIT_TRUE) assert.strictEqual(icons.MANEUVER_ICON_SPEC[k].split, true, k + ' split');
for (const k of SPLIT_FALSE) assert.strictEqual(icons.MANEUVER_ICON_SPEC[k].split, false, k + ' no split');

// metrics / constants
const m112 = icons.getIconMetrics(112);
assert.ok(near(m112.wMain, 8.0, 1e-9) && near(m112.wSec, 6.0, 1e-9) && near(m112.halo, 1.8, 1e-9));
const m96 = icons.getIconMetrics(96);
assert.ok(near(m96.wMain, 8 * 96 / 112, 1e-9) && near(m96.halo, 1.8 * 96 / 112, 1e-9));
assert.strictEqual(icons.getIconMetrics(48).detail, true);
const m36 = icons.getIconMetrics(36);
assert.strictEqual(m36.detail, false);
assert.strictEqual(m36.wMain, 3.0);
assert.strictEqual(m36.wSec, 2.6);
assert.strictEqual(m36.halo, 1.3);
assert.strictEqual(m36.rbFont, 12);
assert.strictEqual(m36.unknownFont, 64 * 36 / 112);
assert.strictEqual(icons.HUD_ICON_DETAIL_MIN_PX, 48);
// retired v2/v4 constants are not defined anywhere in the module
assert.strictEqual(icons.HUD_ICON_GRID_MIN_PX, undefined);
assert.strictEqual(icons.HUD_ICON_RAIL_MIN_PX, undefined);
assert.strictEqual(icons.HUD_ICON_UNSELECTED_BAND_K, undefined);

/* ---------- 2. tokens ---------- */

assert.deepStrictEqual(icons.C_WHITE, [242, 246, 251, 255]);
assert.deepStrictEqual(icons.C_ACCENT, [255, 154, 74, 255]);
assert.deepStrictEqual(icons.C_BLUE_DIM, [142, 166, 191, 166]);
assert.deepStrictEqual(icons.C_OUTLINE, [2, 6, 12, 240]);

const keepCv = render('keep_left', 112, { variant: 'action' });
assert.ok(countColor(keepCv, (r, g, b) => r === 255 && g === 154 && b === 74) > 200, 'accent main');
assert.ok(countColor(keepCv, isBlue) > 50, 'blue dim aux @65%');
assert.ok(countColor(keepCv, (r, g, b) => r === 2 && g === 6 && b === 12) > 50, 'outline halo');
const whiteCv = render('destination', 112, { variant: 'preview' });
assert.ok(countColor(whiteCv, (r, g, b) => r === 242 && g === 246 && b === 251) > 100, 'white preview main');
assert.ok(countColor(whiteCv, (r, g, b) => r === 2 && g === 6 && b === 12) > 20, 'destination halo');

/* ---------- 3. all 17 cards / 19 names render non-empty ---------- */

const ALL = ['straight', 'slight_left', 'slight_right', 'left', 'right', 'sharp_left', 'sharp_right',
    'uturn_left', 'uturn_right', 'keep_left', 'keep_right', 'roundabout', 'ramp_right', 'ramp_left',
    'merge', 'fork', 'fork_left', 'destination', 'unknown'];
for (const kind of ALL) {
    for (const variant of ['action', 'preview']) {
        const cv = render(kind, 112, { variant: variant, roundaboutExit: 2 });
        let nonEmpty = 0;
        for (let i = 3; i < cv.data.length; i += 4) if (cv.data[i] > 0) nonEmpty++;
        assert.ok(nonEmpty > 100, kind + '/' + variant + ' must draw pixels, got ' + nonEmpty);
    }
}

/* ---------- 4. variants ---------- */

// approach = fixed straight white, 0.96 inset, target dot accent only size>=48
const ap112 = render('left', 112, { variant: 'approach' });
let accentBelowTarget = 0;
for (let y = 24; y < 112; y++) {
    for (let x = 0; x < 112; x++) {
        const p = px(ap112, x, y);
        if (p[0] === 255 && p[1] === 154 && p[2] === 74 && p[3] > 0) accentBelowTarget++;
    }
}
assert.strictEqual(accentBelowTarget, 0, 'approach has no accent main (only target dot)');
assert.ok(countColor(ap112, (r, g, b, a) => r === 255 && g === 154 && b === 74 && a === 255) > 30, 'target dot accent');
assert.strictEqual(countColor(ap112, isBlue), 0, 'approach no aux');
assert.ok(countColor(ap112, (r, g, b) => r === 242 && g === 246 && b === 251) > 100, 'approach white main');
// target dot at (56,16) r=4.2 (centre pixel accent)
const tp = px(ap112, 56, 16);
assert.ok(tp[0] === 255 && tp[1] === 154 && tp[2] === 74 && tp[3] === 255, 'target centre pixel ' + tp);
// inset: white main starts lower than full straight (0.96 about 56)
const stPreview = render('straight', 112, { variant: 'preview' });
function whiteBbox(cv, skipTop) {
    let minX = 999, maxX = -1, minY = 999, maxY = -1;
    for (let y = skipTop; y < cv.h; y++) {
        for (let x = 0; x < cv.w; x++) {
            const p = px(cv, x, y);
            if (p[3] > 200 && p[0] === 242 && p[1] === 246 && p[2] === 251) {
                minX = Math.min(minX, x); maxX = Math.max(maxX, x);
                minY = Math.min(minY, y); maxY = Math.max(maxY, y);
            }
        }
    }
    return { minX: minX, maxX: maxX, minY: minY, maxY: maxY };
}
const apBox = whiteBbox(ap112, 24);
const stBox = whiteBbox(stPreview, 0);
assert.ok(apBox.maxY < stBox.maxY, 'approach shaft is inset (bottom ' + apBox.maxY + ' vs ' + stBox.maxY + ')');
assert.ok(apBox.minY > stBox.minY, 'approach inset top ' + apBox.minY + ' vs ' + stBox.minY);
// target only size >= 48
const ap48 = render('straight', 48, { variant: 'approach' });
assert.ok(countColor(ap48, (r, g, b) => r === 255 && g === 154 && b === 74) > 0, '48px target present');
const ap36 = render('straight', 36, { variant: 'approach' });
assert.strictEqual(countColor(ap36, (r, g, b) => r === 255 && g === 154 && b === 74), 0, '36px target omitted');
// preview: white main, blue aux, no accent, no target
const prevKeep = render('keep_left', 112, { variant: 'preview' });
assert.strictEqual(countColor(prevKeep, (r, g, b) => r === 255 && g === 154 && b === 74), 0, 'preview no orange');
assert.ok(countColor(prevKeep, (r, g, b) => r === 242 && g === 246 && b === 251) > 100, 'preview white main');
assert.ok(countColor(prevKeep, isBlue) > 50, 'preview blue aux');
// action: accent main, blue aux
const actKeep = render('keep_left', 112, { variant: 'action' });
assert.strictEqual(countColor(actKeep, (r, g, b) => r === 242 && g === 246 && b === 251), 0, 'action no white');
assert.ok(countColor(actKeep, (r, g, b) => r === 255 && g === 154 && b === 74) > 100, 'action orange main');
// merge: inflow lines white in every variant, only stem follows variant
for (const variant of ['action', 'preview']) {
    const mergeCv = render('merge', 112, { variant: variant });
    assert.ok(countColor(mergeCv, (r, g, b) => r === 242 && g === 246 && b === 251) > 100, 'merge inflow white ' + variant);
}
const mergeAct = render('merge', 112, { variant: 'action' });
const mergePrev = render('merge', 112, { variant: 'preview' });
assert.ok(countColor(mergeAct, (r, g, b) => r === 255 && g === 154 && b === 74) > 100, 'merge action stem accent');
assert.strictEqual(countColor(mergePrev, (r, g, b) => r === 255 && g === 154 && b === 74), 0, 'merge preview no accent');

/* ---------- 5. mirror rendering (text-free kinds are true pixel mirrors) ---------- */

for (const pair of [['left', 'right'], ['slight_left', 'slight_right'], ['sharp_left', 'sharp_right'],
    ['uturn_left', 'uturn_right'], ['keep_left', 'keep_right'], ['ramp_right', 'ramp_left'], ['fork', 'fork_left']]) {
    const a = render(pair[0], 112, { variant: 'action' });
    const b = render(pair[1], 112, { variant: 'action' });
    const ma = alphaMask(a, 96), mb = alphaMask(b, 96);
    let diff = 0, total = 0;
    for (let y = 0; y < 112; y++) {
        for (let x = 0; x < 112; x++) {
            const ia = y * 112 + x, ib = y * 112 + (111 - x);
            if (ma[ia] || mb[ib]) total++;
            if (ma[ia] !== mb[ib]) diff++;
        }
    }
    assert.ok(total > 300 && diff / total < 0.02, pair[0] + ' vs ' + pair[1] + ' mirror mismatch ' + diff + '/' + total);
}
// non-mirrored kinds are not symmetric with their mirror
const asym = render('left', 112, { variant: 'action' });
const same = alphaMask(asym, 96);
let asymDiff = 0;
for (let y = 0; y < 112; y++) for (let x = 0; x < 112; x++) if (same[y * 112 + x] !== same[y * 112 + (111 - x)]) asymDiff++;
assert.ok(asymDiff > 100, 'left is not left-right symmetric');

/* ---------- 6. compact (size < 48) ---------- */

const k36 = render('keep_left', 36, { variant: 'action' });
assert.ok(countColor(k36, isBlue) > 0, 'compact keeps semantic aux');
assert.ok(countColor(k36, (r, g, b) => r === 255 && g === 154 && b === 74) > 0, 'compact main still drawn');
// widths fall to lower bounds at 36
const m = icons.getIconMetrics(36);
assert.ok(near(m.wMain, 3.0, 1e-9) && near(m.halo, 1.3, 1e-9));

/* ---------- 7. roundabout e=1..4 / invalid ---------- */

for (let e = 1; e <= 4; e++) {
    const cv = render('roundabout', 112, { variant: 'action', roundaboutExit: e });
    assert.ok(countColor(cv, (r, g, b) => r === 255 && g === 154 && b === 74) > 50, 'e=' + e + ' accent traveled/exit');
    if (e < 4) assert.ok(countColor(cv, isBlue) > 50, 'e=' + e + ' blue base ring');
    else assert.strictEqual(countColor(cv, isBlue), 0, 'e=4 full travelled circle covers the base ring');
    assert.ok(countColor(cv, (r, g, b) => r === 242 && g === 246 && b === 251) > 20, 'e=' + e + ' white entry/digit');
    // digit in the centre box (x 40..72, y 40..72)
    let digitPx = 0;
    for (let y = 40; y < 72; y++) for (let x = 40; x < 72; x++) {
        const p = px(cv, x, y);
        if (p[3] > 100 && p[0] > 180 && p[1] > 180 && p[2] > 180) digitPx++;
    }
    assert.ok(digitPx > 5, 'e=' + e + ' digit in centre box, got ' + digitPx);
}
function cpv(p) { return p.join(','); }
for (const bad of [0, 5, -1, 2.5, null, undefined, 'x']) {
    const cv = render('roundabout', 112, { variant: 'action', roundaboutExit: bad });
    assert.strictEqual(countColor(cv, (r, g, b) => r === 255 && g === 154 && b === 74), 0, 'invalid ' + bad + ' has no accent');
    const cp = px(cv, 56, 56);
    assert.strictEqual(cp[3], 0, 'invalid ' + bad + ' has no digit/? at centre');
    assert.ok(countColor(cv, isBlue) > 50, 'invalid ' + bad + ' blue ring');
    assert.ok(countColor(cv, (r, g, b) => r === 242 && g === 246 && b === 251) > 5, 'invalid ' + bad + ' white entry');
}
// preview roundabout: white traveled/exit, no accent
const rbPrev = render('roundabout', 112, { variant: 'preview', roundaboutExit: 2 });
assert.strictEqual(countColor(rbPrev, (r, g, b) => r === 255 && g === 154 && b === 74), 0, 'preview roundabout no accent');
// compact roundabout keeps digit and exit at 36
const rb36 = render('roundabout', 36, { variant: 'action', roundaboutExit: 3 });
assert.ok(countColor(rb36, (r, g, b) => r === 242 && g === 246 && b === 251) > 5, 'compact roundabout digit/entry');

/* ---------- 8. unknown L0 / L1 ---------- */

// Synthetic 64x64 arrow PNG fixture generated in code (no screenshots).
const fixture = new util.HudCanvas(64, 64);
fixture.fillRect(18, 8, 28, 48, [0, 200, 60, 255]);
fixture.fillRect(4, 36, 56, 16, [0, 200, 60, 255]);
const pngBuf = util.encodePng(fixture);
const decoded = media.decodeCover(pngBuf);
assert.ok(decoded && decoded.w === 64 && decoded.h === 64, 'PNG fixture decodes');

const l0 = render('unknown', 112, { variant: 'action', navIcon: decoded });
assert.ok(countColor(l0, (r, g, b) => r === 0 && g === 200 && b === 60) > 1000, 'L0 keeps original image colours');
assert.ok(countColor(l0, (r, g, b) => r === 2 && g === 6 && b === 12) > 20, 'L0 dark halo outline');
assert.strictEqual(countColor(l0, (r, g, b) => r === 255 && g === 154 && b === 74), 0, 'L0 no accent');
// contain centred: centre pixel is source green; far corners remain transparent (no image overflow)
const lc = px(l0, 56, 56);
assert.ok(lc[1] > 180 && lc[0] < 60, 'L0 centre pixel comes from source ' + lc);
assert.strictEqual(px(l0, 1, 1)[3], 0, 'L0 contains image inside halo margin');

const l1 = render('unknown', 112, { variant: 'action' });
assert.strictEqual(countColor(l1, (r, g, b) => r === 255 && g === 154 && b === 74), 0, 'L1 no orange');
assert.strictEqual(countColor(l1, isBlue), 0, 'L1 no blue ring');
assert.ok(countColor(l1, (r, g, b) => r === 242 && g === 246 && b === 251) > 40, 'L1 white ?');
assert.ok(countColor(l1, (r, g, b) => r === 2 && g === 6 && b === 12) > 20, 'L1 dark outline');
// L1 '?' centred at (56,56): white ink exists in the centre box
let l1Ink = 0;
for (let y = 36; y < 76; y++) for (let x = 36; x < 76; x++) {
    const p = px(l1, x, y);
    if (p[3] > 100 && p[0] > 180 && p[1] > 180 && p[2] > 180) l1Ink++;
}
assert.ok(l1Ink > 20, 'L1 ? ink near centre, got ' + l1Ink);
// L1 for unknown ignores variant (still white)
const l1prev = render('unknown', 112, { variant: 'preview' });
assert.ok(countColor(l1prev, (r, g, b) => r === 242 && g === 246 && b === 251) > 40, 'unknown preview still white ?');
// direct exports drawUnknown / drawRoundabout / drawIcon alias
const cvAlias = new util.HudCanvas(112, 112);
icons.drawIcon(cvAlias, 'straight', 0, 0, 112, { variant: 'action' });
assert.ok(countColor(cvAlias, (r, g, b) => r === 255 && g === 154 && b === 74) > 100, 'drawIcon alias');
const cvRb = new util.HudCanvas(112, 112);
icons.drawRoundabout(cvRb, 0, 0, 112, { variant: 'action', roundaboutExit: 1, font: font });
assert.ok(countColor(cvRb, (r, g, b) => r === 255 && g === 154 && b === 74) > 50, 'drawRoundabout export');
const cvUnk = new util.HudCanvas(112, 112);
const lvl = icons.drawUnknown(cvUnk, 0, 0, 112, { font: font });
assert.strictEqual(lvl.level, 'L1');

/* ---------- 9. size snapshots (code-internal hashes) ---------- */

const SNAP_LEFT = {
    112: '595fdc1c62abc7520cdd7976545fcd49321eb54e6ab83ead736926014085e46b',
    96: '3a991290f7c5f8a5c2207d8a3368b4a1234cfc449e66ca02340abd2bf110c5e1',
    84: 'a2e4efc65407412bfab62eec0ec9771498b3e19f4cd0089a80dd4fe9a8402fd7',
    48: 'b03938c71b8ecb1a1849dfa36f9966b2fc7e4346a4b6c9fba0139c2ad06d72a9',
    36: '7c4efd801e088478c9188b8d19282919a380887ae7d7abf8b89ce4e72c78bb00',
};
const SNAP_STRAIGHT = {
    112: 'c0241d2848e0078358530929f887ad258b6c951cefa290711a05f2513a7b5ff3',
    96: 'a649b26cbad5c47afc734d48b95423d10f386ebe4d9732650fd0c9dec9050579',
    84: '2cb32e9aa6f4687aff1d63ef77649c98fd354f366f2d8204529840e8e90ea26c',
    48: 'c4dd8ee1d50ff3736c03cf28ada36bd33b7f28e50c8bddaefb98fd734b5cb53a',
    36: '6717fe123d950fbf130c103f1d2627488ede8058e3d75ebaae4574c541a4d48b',
};
for (const size of [112, 96, 84, 48, 36]) {
    assert.strictEqual(hash(render('left', size, { variant: 'action' })), SNAP_LEFT[size], 'left snapshot ' + size);
    assert.strictEqual(hash(render('straight', size, { variant: 'action' })), SNAP_STRAIGHT[size], 'straight snapshot ' + size);
}

console.log('PASS: hud-icons (gold geometry, tokens, 17 cards, variants, mirror, compact, roundabout, unknown L0/L1, size snapshots)');

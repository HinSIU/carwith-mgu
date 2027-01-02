'use strict';

// Phase 2: HUD layout constants (world 800x480, full/half specs), layout
// selection, distance formatting with 999<->1000 hysteresis and 1/64 progress.

const assert = require('assert');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const layout = require(path.join(CLUSTER, 'hud_layout.js'));

// world / layers
assert.strictEqual(layout.WORLD_W, 800);
assert.strictEqual(layout.WORLD_H, 480);
assert.deepStrictEqual(layout.SAFE_BOX, { x: 132, y: 100, w: 544, h: 280 });
// v0.11.4: banner layer removed; main/then/half rects unchanged
assert.strictEqual(layout.FULL_LAYERS.banner, undefined, 'banner layer removed');
assert.deepStrictEqual(Object.keys(layout.FULL_LAYERS).sort(), ['main', 'then']);
assert.deepStrictEqual(layout.FULL_LAYERS.main, { x: 408, y: 140, w: 268, h: 240, z: 21 });
assert.deepStrictEqual(layout.FULL_LAYERS.then, { x: 132, y: 140, w: 272, h: 60, z: 22 });
assert.deepStrictEqual(layout.HALF_LAYERS.main_h, { x: 440, y: 212, w: 208, h: 170, z: 21 });

// profile
assert.strictEqual(layout.resolveProfile('auto'), 'full');
assert.strictEqual(layout.resolveProfile('full'), 'full');
assert.strictEqual(layout.resolveProfile('half'), 'half');
assert.strictEqual(layout.resolveProfile('bogus'), 'full');
assert.strictEqual(layout.resolveProfile(undefined), 'full');
assert.strictEqual(layout.profileSource('auto'), 'auto-full');
assert.strictEqual(layout.profileSource('full'), 'manual-full');
assert.strictEqual(layout.profileSource('half'), 'manual-half');

// layout selection: lanes -> L1/L1h, no lanes + road/hint -> L2/L2h, else L3/L3h
assert.strictEqual(layout.selectLayout('full', true, false), 'L1');
assert.strictEqual(layout.selectLayout('full', false, true), 'L2');
assert.strictEqual(layout.selectLayout('full', false, false), 'L3');
assert.strictEqual(layout.selectLayout('half', true, false), 'L1h');
assert.strictEqual(layout.selectLayout('half', false, true), 'L2h');
assert.strictEqual(layout.selectLayout('half', false, false), 'L3h');

// F-C (full L1) local coordinates
const L1 = layout.specFor('full', 'L1');
assert.strictEqual(L1.layer, 'main');
assert.strictEqual(L1.banner, undefined, 'no banner spec');
assert.ok(L1.lanes);
assert.deepStrictEqual(L1.main, { x: 4, y: 4, size: 96 });
assert.deepStrictEqual(L1.sub, { x: 4, y: 102, size: 48 });
assert.strictEqual(L1.distance.x, 260);
assert.strictEqual(L1.distance.baseline, 72);
assert.strictEqual(L1.distance.size, 52);
assert.strictEqual(L1.distance.unitSize, 20);
assert.strictEqual(L1.action.x, 134);
assert.strictEqual(L1.action.baseline, 104);
assert.strictEqual(L1.action.size, 22);
assert.deepStrictEqual(L1.progress, { x: 134, y: 114, w: 120, h: 4 });
assert.strictEqual(L1.subCopy.x, 60);
assert.strictEqual(L1.subCopy.baseline, 146);
assert.strictEqual(L1.subCopy.maxRight, 228);
assert.deepStrictEqual(L1.lanes, {
    x: 14, y: 160, w: 240, h: 50, cellW: 40, cellH: 50, maxCells: 6, sepW: 2,
    capsuleW: 36, capsuleH: 48, capsuleR: 10,
});

// L2: content shifted +38, no lanes
const L2 = layout.specFor('full', 'L2');
assert.deepStrictEqual(L2.main, { x: 4, y: 42, size: 104 });
assert.deepStrictEqual(L2.sub, { x: 4, y: 150, size: 52 });
assert.strictEqual(L2.distance.x, 260);
assert.strictEqual(L2.distance.baseline, 122);
assert.strictEqual(L2.distance.size, 60);
assert.strictEqual(L2.action.x, 134);
assert.strictEqual(L2.action.baseline, 158);
assert.strictEqual(L2.action.size, 24);
assert.deepStrictEqual(L2.progress, { x: 134, y: 170, w: 126, h: 4 });
assert.strictEqual(L2.subCopy.baseline, 218);
assert.strictEqual(L2.lanes, null);
assert.strictEqual(L2.banner, undefined);
assert.ok(L2.then);

// L3: icon 128@(4,52), distance 64 right 260 baseline 118; nothing else
const L3 = layout.specFor('full', 'L3');
assert.deepStrictEqual(L3.main, { x: 4, y: 52, size: 128 });
assert.strictEqual(L3.distance.x, 260);
assert.strictEqual(L3.distance.baseline, 118);
assert.strictEqual(L3.distance.size, 64);
assert.strictEqual(L3.sub, null);
assert.strictEqual(L3.action, null);
assert.strictEqual(L3.progress, null);
assert.strictEqual(L3.subCopy, null);
assert.strictEqual(L3.lanes, null);
assert.strictEqual(L3.banner, undefined);
assert.strictEqual(L3.then, false);

// S-B (half L1h)
const L1h = layout.specFor('half', 'L1h');
assert.strictEqual(L1h.layer, 'main_h');
assert.deepStrictEqual(L1h.header, { x: 4, baseline: 16, size: 16 });
assert.deepStrictEqual(L1h.main, { x: 4, y: 20, size: 84 });
assert.strictEqual(L1h.distance.x, 204);
assert.strictEqual(L1h.distance.baseline, 62);
assert.strictEqual(L1h.distance.size, 44);
assert.strictEqual(L1h.distance.unitSize, 18);
assert.strictEqual(L1h.action.x, 96);
assert.strictEqual(L1h.action.baseline, 88);
assert.strictEqual(L1h.action.size, 20);
assert.deepStrictEqual(L1h.progress, { x: 96, y: 96, w: 100, h: 4 });
assert.deepStrictEqual(L1h.lanes, {
    x: 19, y: 112, w: 170, h: 50, cellW: 34, cellH: 50, maxCells: 5, sepW: 1.5,
    capsuleW: 30, capsuleH: 46, capsuleR: 8,
});
assert.strictEqual(L1h.sub, null);
assert.strictEqual(L1h.subCopy, null);
assert.strictEqual(L1h.banner, undefined);

// L2h / L3h
const L2h = layout.specFor('half', 'L2h');
assert.deepStrictEqual(L2h.main, { x: 8, y: 34, size: 92 });
assert.strictEqual(L2h.distance.x, 204);
assert.strictEqual(L2h.distance.baseline, 76);
assert.strictEqual(L2h.distance.size, 48);
assert.strictEqual(L2h.action.x, 104);
assert.strictEqual(L2h.action.baseline, 104);
assert.strictEqual(L2h.action.size, 22);
assert.deepStrictEqual(L2h.progress, { x: 104, y: 112, w: 100, h: 4 });
assert.ok(L2h.header);
assert.strictEqual(L2h.lanes, null);
const L3h = layout.specFor('half', 'L3h');
assert.deepStrictEqual(L3h.main, { x: 8, y: 40, size: 96 });
assert.strictEqual(L3h.distance.x, 196);
assert.strictEqual(L3h.distance.baseline, 76);
assert.strictEqual(L3h.distance.size, 48);
assert.strictEqual(L3h.header, null);
assert.strictEqual(L3h.action, null);
assert.strictEqual(L3h.progress, null);
assert.strictEqual(L3h.lanes, null);

// layerRect helper
assert.deepStrictEqual(layout.layerRect('full', 'main'), layout.FULL_LAYERS.main);
assert.deepStrictEqual(layout.layerRect('half', 'main_h'), layout.HALF_LAYERS.main_h);
assert.strictEqual(layout.layerRect('full', 'main_h'), null);

/* ---------- distance formatting ---------- */
assert.strictEqual(layout.formatDistance(null), null);
assert.strictEqual(layout.formatDistance(undefined), null);
assert.strictEqual(layout.formatDistance(NaN), null);
assert.strictEqual(layout.formatDistance(-1), null);
assert.strictEqual(layout.formatDistance(0).text, '0 m');
assert.strictEqual(layout.formatDistance(1).text, '1 m');
assert.strictEqual(layout.formatDistance(42.6).text, '43 m');
assert.strictEqual(layout.formatDistance(99).text, '99 m');
assert.strictEqual(layout.formatDistance(100).text, '100 m');
assert.strictEqual(layout.formatDistance(123).text, '120 m');
assert.strictEqual(layout.formatDistance(126).text, '130 m');
assert.strictEqual(layout.formatDistance(999).text, '990 m');
assert.strictEqual(layout.formatDistance(1000).text, '1.0 km');
assert.strictEqual(layout.formatDistance(2000).text, '2.0 km');
assert.strictEqual(layout.formatDistance(3790).text, '3.8 km');
assert.strictEqual(layout.formatDistance(9990).text, '10.0 km');
assert.strictEqual(layout.formatDistance(10000).text, '10 km');
assert.strictEqual(layout.formatDistance(12345).text, '12 km');
assert.strictEqual(layout.formatDistance(1000).unit, 'km');
assert.strictEqual(layout.formatDistance(999).unit, 'm');
// 999<->1000 hysteresis: once km, stays km until < 990
const kmState = layout.formatDistance(1000);
assert.strictEqual(layout.formatDistance(999, kmState).text, '1.0 km');
assert.strictEqual(layout.formatDistance(995, kmState).text, '1.0 km');
assert.strictEqual(layout.formatDistance(990, kmState).text, '1.0 km');
assert.strictEqual(layout.formatDistance(989, kmState).text, '990 m');
const mState = layout.formatDistance(989, kmState);
assert.strictEqual(layout.formatDistance(1000, mState).text, '1.0 km');
assert.strictEqual(layout.formatDistance(1000, mState).km, true);

/* ---------- progress 1/64 ---------- */
assert.strictEqual(layout.progressQ(null, 1000), 0);
assert.strictEqual(layout.progressQ(500, 1000), 32);
assert.strictEqual(layout.progressQ(0, 1000), 0);
assert.strictEqual(layout.progressQ(1000, 1000), 64);
assert.strictEqual(layout.progressQ(2000, 1000), 64);
assert.strictEqual(layout.progressQ(100, 0), 0);
assert.strictEqual(layout.progressQ(16, 1000), 1); // 0.016*64 = 1.024 -> 1
assert.strictEqual(layout.progressQ(31, 1000), 2); // 1.984 -> 2
assert.strictEqual(layout.progressFraction(32), 0.5);
assert.strictEqual(layout.progressFraction(64), 1);

console.log('PASS: hud-layout (layers, L1-L3/S-B/L2h/L3h specs, selection, distance hysteresis, progress)');

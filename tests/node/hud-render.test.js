'use strict';

// Phase 2: pure renderer tests (layers, F-C/S-B pixel content, lanes cells,
// visualKey/diffMode, PNG encode roundtrip).

const assert = require('assert');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const util = require(path.join(CLUSTER, 'hud_util.js'));
const layout = require(path.join(CLUSTER, 'hud_layout.js'));
const render = require(path.join(CLUSTER, 'hud_render.js'));
const media = require(path.join(CLUSTER, 'cluster_media.js'));
const font = media.loadFont(CLUSTER);

function baseState(over) {
    return Object.assign({
        profile: 'full',
        layout: 'L1',
        kind: 'left',
        variant: 'approach',
        actionText: '直行',
        label: '左转',
        distanceInfo: layout.formatDistance(2000),
        progressQ: 35,
        lanes: [
            { info: 'NONE', follows: ['uturn_left'], others: [], hi: false },
            { info: 'NONE', follows: ['left'], others: [], hi: false },
            { info: 'NONE', follows: ['straight'], others: [], hi: true },
            { info: 'NONE', follows: ['straight'], others: [], hi: false },
            { info: 'NONE', follows: ['straight'], others: [], hi: false },
            { info: 'NONE', follows: ['right'], others: [], hi: false },
        ],
        goalHint: { kind: 'left', actionCode: 2, modifierCode: 5, text: '左转', distanceMeters: 2000, roadName: '东平大道' },
        hintSource: 'goalHint',
        hintText: '随后 左转 东平大道',
        roadName: '东平大道',
        roundaboutExit: 0,
        navIcon: null,
        iconL0Sig: '',
    }, over || {});
}

function count(cv, x0, y0, x1, y1, fn) {
    let n = 0;
    for (let y = Math.max(0, y0); y < Math.min(cv.h, y1); y++) {
        for (let x = Math.max(0, x0); x < Math.min(cv.w, x1); x++) {
            const i = (y * cv.w + x) * 4;
            if (cv.data[i + 3] > 0 && fn(cv.data[i], cv.data[i + 1], cv.data[i + 2], cv.data[i + 3])) n++;
        }
    }
    return n;
}
const isWhite = function (r, g, b, a) { return a > 150 && r > 180 && g > 180 && b > 170; };
const isOrange = function (r, g, b, a) { return a > 120 && r > 180 && g > 90 && g < 200 && b < 150 && r - b > 80; };
const isBlue = function (r, g, b, a) { return a > 100 && r < 180 && b > 80 && (g - r) >= 8 && (b - g) >= 8; };
const isDark = function (r, g, b, a) { return a > 100 && r < 60 && g < 60 && b < 60; };

/* ---------- full F-C (L1) ---------- */
{
    const st = baseState();
    const out = render.renderState(st, font);
    // v0.11.4: no banner layer; only main
    assert.deepStrictEqual(out.layers.map(function (l) { return l.name; }), ['main']);
    assert.strictEqual(out.byName.banner, undefined, 'banner layer removed');
    const main = out.byName.main;
    assert.deepStrictEqual({ x: main.rect.x, y: main.rect.y, w: main.rect.w, h: main.rect.h, z: main.rect.z },
        { x: 408, y: 140, w: 268, h: 240, z: 21 });
    assert.strictEqual(main.buffer.length, 268 * 240 * 4);
    // primary approach straight + orange target around local (4+48, 4+13.7)
    assert.ok(count(main.canvas, 20, 20, 100, 100, isWhite) > 100, 'main icon white');
    assert.ok(count(main.canvas, 35, 4, 80, 30, isOrange) > 10, 'approach target dot orange');
    // secondary preview icon (48) blue+white, no orange, in (4,102)-(52,150)
    assert.ok(count(main.canvas, 4, 102, 52, 150, isWhite) > 50, 'sub icon white');
    assert.strictEqual(count(main.canvas, 4, 102, 52, 150, isOrange), 0, 'preview sub icon has no orange');
    // preview sub icon with an auxiliary branch keeps C_BLUE_DIM
    const keepSub = render.renderState(baseState({ goalHint: { kind: 'keep_left', actionCode: 2, modifierCode: 10, text: '靠左', distanceMeters: 2000 } }), font);
    assert.ok(count(keepSub.byName.main.canvas, 4, 102, 52, 150, isBlue) > 10, 'sub icon blue aux');
    // distance number + unit, right edge <= 260
    assert.ok(count(main.canvas, 120, 20, 260, 85, isWhite) > 80, 'distance number white');
    assert.ok(count(main.canvas, 180, 20, 260, 85, isBlue) > 5, 'distance unit blue');
    assert.strictEqual(count(main.canvas, 262, 15, 268, 95, isWhite) + count(main.canvas, 262, 15, 268, 95, isBlue), 0,
        'distance group stays within right edge 260 (no clipping)');
    // action text at x=134 baseline 104 (22px)
    assert.ok(count(main.canvas, 132, 84, 200, 108, isWhite) > 30, 'action text 直行');
    // progress bar: track blue at (134,114,120,4), accent fill ~35/64
    assert.ok(count(main.canvas, 134, 114, 254, 118, isBlue) > 20, 'progress track');
    assert.ok(count(main.canvas, 134, 114, 134 + 65, 118, isOrange) > 20, 'progress fill accent');
    assert.strictEqual(count(main.canvas, 134 + 70, 114, 254, 118, isOrange), 0, 'progress fill ends near 35/64');
    // sub copy at x=60 baseline 146: 随后 blue + 左转 white + 东平大道 blue (no distance)
    assert.ok(count(main.canvas, 58, 130, 120, 150, isBlue) > 10, 'sub copy 随后 blue');
    assert.ok(count(main.canvas, 110, 124, 190, 150, isWhite) > 30, 'sub copy action white');
    assert.ok(count(main.canvas, 145, 130, 232, 150, isBlue) > 30, 'sub copy road name blue');
    // lanes strip x14..254 y160..210: hi capsule orange, optional arrows blue
    assert.ok(count(main.canvas, 14, 160, 254, 210, isOrange) > 100, 'lane hi capsule + head orange');
    assert.ok(count(main.canvas, 14, 160, 254, 210, isBlue) > 100, 'optional lane arrows blue');
    assert.ok(count(main.canvas, 14, 160, 254, 210, isDark) > 50, 'icon outlines in lanes');
    // lane separators at x=54 (after first cell) vertical
    let sepPx = 0;
    for (let y = 162; y < 208; y++) {
        const i = (y * 268 + 53) * 4;
        if (main.canvas.data[i + 3] > 20 && main.canvas.data[i + 3] < 200) sepPx++;
        const j = (y * 268 + 54) * 4;
        if (main.canvas.data[j + 3] > 20 && main.canvas.data[j + 3] < 200) sepPx++;
    }
    assert.ok(sepPx > 10, 'lane separators present near cell boundary x=54');
}

/* ---------- L2 (no lanes) ---------- */
{
    const st = baseState({ layout: 'L2', progressQ: 35 });
    const out = render.renderState(st, font);
    assert.deepStrictEqual(out.layers.map(function (l) { return l.name; }), ['main']);
    const cv = out.byName.main.canvas;
    // icon 104 at (4,42)
    assert.ok(count(cv, 4, 42, 108, 146, isWhite) > 100, 'L2 main icon');
    // no lanes content in the lane zone (y 160..210 only progress at 170..174)
    assert.ok(count(cv, 14, 180, 260, 240, isOrange) === 0, 'L2 has no lanes below progress');
    // distance baseline 122, size 60
    assert.ok(count(cv, 120, 66, 260, 132, isWhite) > 100, 'L2 distance');
    // action text baseline 158
    assert.ok(count(cv, 132, 136, 200, 162, isWhite) > 30, 'L2 action text');
    // progress at (134,170,126,4)
    assert.ok(count(cv, 134, 170, 260, 174, isOrange) > 20, 'L2 progress fill');
    // sub copy baseline 218: 随后 blue + 左转 white + 东平大道 blue
    assert.ok(count(cv, 62, 204, 124, 222, isBlue) > 10, 'L2 sub copy');
    assert.ok(count(cv, 150, 204, 244, 222, isBlue) > 30, 'L2 sub copy road name');
}

/* ---------- L3 (icon+distance only, no banner layer) ---------- */
{
    const st = baseState({ layout: 'L3', lanes: null, goalHint: null, hintSource: 'roadName', hintText: '东平大道' });
    const out = render.renderState(st, font);
    assert.deepStrictEqual(out.layers.map(function (l) { return l.name; }), ['main']);
    const cv = out.byName.main.canvas;
    // 128 icon at (4,52)
    assert.ok(count(cv, 4, 52, 132, 180, isWhite) > 150, 'L3 large icon');
    // distance 64 baseline 118 right 260
    assert.ok(count(cv, 130, 55, 260, 128, isWhite) > 100, 'L3 distance');
    // no action text (x>=134, y around 136..162 should have no text besides distance tail)
    assert.strictEqual(count(cv, 134, 135, 260, 165, isWhite), 0, 'L3 has no action text');
    // no progress / lanes
    assert.strictEqual(count(cv, 0, 170, 268, 240, isWhite) + count(cv, 0, 170, 268, 240, isOrange), 0, 'L3 no progress/lanes');
}

/* ---------- half S-B (L1h) ---------- */
{
    const st = baseState({ profile: 'half', layout: 'L1h' });
    const out = render.renderState(st, font);
    assert.deepStrictEqual(out.layers.map(function (l) { return l.name; }), ['main_h']);
    const layer = out.byName.main_h;
    assert.deepStrictEqual({ x: layer.rect.x, y: layer.rect.y, w: layer.rect.w, h: layer.rect.h }, { x: 440, y: 212, w: 208, h: 170 });
    const cv = layer.canvas;
    // header at (4,4) baseline 16: 随后 左转 2.0 km
    assert.ok(count(cv, 0, 0, 208, 20, isWhite) > 20, 'half header');
    // main 84 at (4,20)
    assert.ok(count(cv, 4, 20, 88, 104, isWhite) > 100, 'half main icon');
    // distance 44 right 204, baseline 62
    assert.ok(count(cv, 100, 20, 204, 70, isWhite) > 60, 'half distance');
    assert.ok(count(cv, 140, 20, 204, 70, isBlue) > 5, 'half distance unit');
    assert.strictEqual(count(cv, 206, 15, 208, 85, isWhite) + count(cv, 206, 15, 208, 85, isBlue), 0, 'half distance <= 204');
    // action 20 at x=96 baseline 88
    assert.ok(count(cv, 94, 70, 130, 92, isWhite) > 15, 'half action text');
    // progress (96,96,100,4)
    assert.ok(count(cv, 96, 96, 196, 100, isOrange) > 10, 'half progress fill');
    // lanes x19..189 y112..162, 5 cells
    assert.ok(count(cv, 19, 112, 189, 162, isOrange) > 50, 'half lanes orange hi');
    assert.ok(count(cv, 19, 112, 189, 162, isBlue) > 50, 'half lanes blue');
    // 6th lane clipped: cell 6 would start at 19+5*34=189
    assert.strictEqual(count(cv, 19 + 5 * 34 + 2, 112, 208, 162, isWhite), 0, 'half lanes max 5 cells');
}

/* ---------- half L2h / L3h ---------- */
{
    const st = baseState({ profile: 'half', layout: 'L2h', lanes: null });
    const out = render.renderState(st, font);
    assert.deepStrictEqual(out.layers.map(function (l) { return l.name; }), ['main_h']);
    const cv = out.byName.main_h.canvas;
    assert.ok(count(cv, 0, 0, 208, 20, isWhite) > 20, 'L2h header retained');
    assert.ok(count(cv, 8, 34, 100, 126, isWhite) > 80, 'L2h main 92');
    assert.ok(count(cv, 104, 112, 204, 116, isOrange) > 10, 'L2h progress');
    assert.strictEqual(count(cv, 0, 130, 208, 170, isWhite) + count(cv, 0, 130, 208, 170, isOrange), 0, 'L2h no lanes');

    const st3 = baseState({ profile: 'half', layout: 'L3h', lanes: null, goalHint: null, hintSource: 'roadName', hintText: '东平大道' });
    const out3 = render.renderState(st3, font);
    const cv3 = out3.byName.main_h.canvas;
    assert.strictEqual(count(cv3, 0, 0, 208, 20, isWhite), 0, 'L3h no header');
    assert.ok(count(cv3, 8, 40, 104, 136, isWhite) > 80, 'L3h main 96');
    assert.strictEqual(count(cv3, 0, 130, 208, 170, isWhite) + count(cv3, 0, 130, 208, 170, isOrange), 0, 'L3h no progress/lanes/action');
    assert.ok(count(cv3, 100, 30, 196, 84, isWhite) > 50, 'L3h distance');
}

/* ---------- lane cell styles: LABEL / ELLIPSIS / BLOCKED ---------- */
{
    const cv = new util.HudCanvas(268, 240);
    render.drawLaneStrip(cv, layout.LANE_FULL, [
        { info: 'LABEL', follows: [], others: [], hi: false },
        { info: 'BLOCKED', follows: ['straight'], others: [], hi: false },
        { info: 'ELLIPSIS', follows: [], others: [], hi: false },
        { info: 'NONE', follows: ['sharp_left'], others: [], hi: false },
    ]);
    // LABEL: only three dots around cell centre (x 14+20=34, y 185), no arrow pixels near cell corners
    assert.ok(count(cv, 14, 160, 54, 210, isBlue) > 5, 'LABEL dots');
    assert.strictEqual(count(cv, 14, 164, 54, 176, isDark), 0, 'LABEL has no arrow outline');
    // BLOCKED: dashed capsule + slash (blue 35%) no dark icon outline
    assert.ok(count(cv, 54, 160, 94, 210, isBlue) > 5, 'BLOCKED dashed/slash');
    assert.strictEqual(count(cv, 54, 160, 94, 210, isDark), 0, 'BLOCKED no arrow');
    assert.ok(count(cv, 94, 160, 134, 210, isBlue) > 5, 'ELLIPSIS dots');
    // optional arrow: blue arrow with dark halo, no orange
    assert.ok(count(cv, 134, 160, 174, 210, isBlue) > 20, 'optional arrow blue');
    assert.ok(count(cv, 134, 160, 174, 210, isDark) > 10, 'optional arrow dark outline');
    assert.strictEqual(count(cv, 134, 160, 174, 210, isOrange), 0, 'optional arrow has no orange');
}

/* ---------- action variant primary is accent; preview is white + blue ---------- */
{
    const act = render.renderState(baseState({ layout: 'L3', variant: 'action', kind: 'left', lanes: null, goalHint: null, hintSource: '' }), font);
    const acv = act.byName.main.canvas;
    assert.ok(count(acv, 4, 52, 132, 180, isOrange) > 150, 'action icon orange');
    const prev = render.renderState(baseState({ layout: 'L3', variant: 'preview', kind: 'keep_left', lanes: null, goalHint: null, hintSource: '' }), font);
    const pcv = prev.byName.main.canvas;
    assert.strictEqual(count(pcv, 4, 52, 132, 180, isOrange), 0, 'preview icon no orange');
    assert.ok(count(pcv, 4, 52, 132, 180, isWhite) > 100, 'preview icon white');
    assert.ok(count(pcv, 4, 52, 132, 180, isBlue) > 50, 'preview icon blue aux');
}

/* ---------- unknown: L1 '?' white; L0 nav icon keeps source colour ---------- */
{
    const l1 = render.renderState(baseState({ layout: 'L3', kind: 'unknown', variant: 'action', lanes: null, goalHint: null, hintSource: 'roadName' }), font);
    const cv1 = l1.byName.main.canvas;
    assert.strictEqual(count(cv1, 4, 52, 132, 180, isOrange), 0, 'unknown L1 no orange');
    assert.ok(count(cv1, 4, 52, 132, 180, isWhite) > 100, 'unknown L1 white ?');
    const img = new util.HudCanvas(64, 64);
    img.fillRect(8, 8, 48, 48, [0, 200, 60, 255]);
    const l0 = render.renderState(baseState({
        layout: 'L3', kind: 'unknown', variant: 'action', lanes: null, goalHint: null, hintSource: 'roadName',
        navIcon: { w: 64, h: 64, rgba: img.data }, iconL0Sig: 'L0:64x64',
    }), font);
    const cv0 = l0.byName.main.canvas;
    assert.ok(count(cv0, 4, 52, 132, 180, function (r, g, b) { return g > 150 && r < 80 && b < 120; }) > 500, 'unknown L0 draws source image');
    assert.ok(l0.visualKey.indexOf('L0:64x64') >= 0, 'visualKey carries iconL0Sig');
    assert.ok(l0.visualKey !== l1.visualKey);
}

/* ---------- visualKey / diffMode ---------- */
{
    const a = baseState();
    const b = baseState();
    assert.strictEqual(render.buildVisualKey(a), render.buildVisualKey(b));
    assert.strictEqual(render.diffMode(a, b).mode, 'none');
    assert.strictEqual(render.diffMode(null, a).mode, 'full');

    // distance only -> partial with dirty rects computed from the layout spec
    // (v0.11.4: real L1/L2 baselines; road name valid -> no sub-copy rect)
    const dist = baseState({ distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    const d1 = render.diffMode(a, dist);
    assert.strictEqual(d1.mode, 'partial');
    assert.deepStrictEqual(d1.rects, [{ x: 120, y: 12, w: 144, h: 79 }, { x: 130, y: 110, w: 128, h: 12 }]);
    // L1 dirty rects really cover the drawn distance (baseline 72 size 52) and progress (114..118)
    const r0 = d1.rects[0], r1 = d1.rects[1];
    assert.ok(r0.x <= 120 && r0.x + r0.w >= 262 && r0.y <= 20 && r0.y + r0.h >= 80, 'L1 distance rect covers glyphs');
    assert.ok(r1.x <= 134 && r1.x + r1.w >= 254 && r1.y <= 114 && r1.y + r1.h >= 118, 'L1 progress rect covers bar');
    // L2 distance only -> L2-specific rects (baseline 122, size 60, progress y=170)
    const l2a = baseState({ layout: 'L2', lanes: null });
    const l2b = baseState({ layout: 'L2', lanes: null, distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    const d2 = render.diffMode(l2a, l2b);
    assert.strictEqual(d2.mode, 'partial');
    assert.deepStrictEqual(d2.rects, [{ x: 120, y: 54, w: 144, h: 88 }, { x: 130, y: 166, w: 134, h: 12 }]);
    assert.ok(d2.rects[0].y + d2.rects[0].h >= 130, 'L2 distance rect covers baseline 122 glyphs');
    assert.ok(d2.rects[1].y <= 170 && d2.rects[1].y + d2.rects[1].h >= 174, 'L2 progress rect covers y=170 bar');
    // half distance only -> half rects
    const ha = baseState({ profile: 'half', layout: 'L1h' });
    const hb = baseState({ profile: 'half', layout: 'L1h', distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    const d3 = render.diffMode(ha, hb);
    assert.strictEqual(d3.mode, 'partial');
    assert.deepStrictEqual(d3.rects, [{ x: 64, y: 10, w: 144, h: 69 }, { x: 92, y: 92, w: 108, h: 12 }]);
    const h2a = baseState({ profile: 'half', layout: 'L2h', lanes: null });
    const h2b = baseState({ profile: 'half', layout: 'L2h', lanes: null, distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    assert.deepStrictEqual(render.diffMode(h2a, h2b).rects, [{ x: 64, y: 20, w: 144, h: 74 }, { x: 100, y: 108, w: 108, h: 12 }]);
    // road name invalid -> distance is part of the 随后 copy: sub-copy rect included
    const nrGoal = { kind: 'left', actionCode: 2, modifierCode: 5, text: '左转', distanceMeters: 2000, roadName: '' };
    const nra = baseState({ goalHint: nrGoal, hintText: '随后 左转 2.0 km' });
    const nrb = baseState({ goalHint: nrGoal, hintText: '随后 左转 1.5 km', distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    const dnr = render.diffMode(nra, nrb);
    assert.strictEqual(dnr.mode, 'partial', 'distance-only with invalid road name still partial');
    assert.strictEqual(dnr.rects.length, 3, 'sub-copy rect added');
    const subRect = dnr.rects[2];
    assert.ok(subRect.x <= 60 && subRect.x + subRect.w >= 228 && subRect.y <= 146 && subRect.y + subRect.h >= 146,
        'sub-copy rect covers 随后 左转 2.0 km area');
    // half invalid road name -> header rect included
    const hGoal = { kind: 'left', actionCode: 2, modifierCode: 5, text: '左转', distanceMeters: 2000, roadName: '无名道路' };
    const hna = baseState({ profile: 'half', layout: 'L1h', goalHint: hGoal, hintText: '随后 左转 2.0 km' });
    const hnb = baseState({ profile: 'half', layout: 'L1h', goalHint: hGoal, hintText: '随后 左转 1.5 km', distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    const dhn = render.diffMode(hna, hnb);
    assert.strictEqual(dhn.mode, 'partial');
    assert.strictEqual(dhn.rects.length, 3, 'header rect added for invalid road name');
    assert.deepStrictEqual(dhn.rects[2], { x: 0, y: 0, w: 208, h: 24 });
    // distance change with valid road name never changes hintSig
    assert.strictEqual(render.hintSigOf(a), render.hintSigOf(dist));
    assert.strictEqual(render.goalHintSigOf(a), render.goalHintSigOf(dist));
    // road-name change changes hintSig -> full redraw
    const renamed = baseState({ goalHint: Object.assign({}, a.goalHint, { roadName: '湖畔北路' }) });
    assert.notStrictEqual(render.hintSigOf(a), render.hintSigOf(renamed));
    assert.ok(render.hintSigOf(a).indexOf('东平大道') >= 0, 'hintSigOf carries goalHint.roadName');
    assert.strictEqual(render.diffMode(a, renamed).mode, 'full', 'road-name change -> full');
    // L3 / L3h distance only -> full layer
    const l3a = baseState({ layout: 'L3', lanes: null });
    const l3b = baseState({ layout: 'L3', lanes: null, distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    assert.strictEqual(render.diffMode(l3a, l3b).mode, 'full');
    const l3ha = baseState({ profile: 'half', layout: 'L3h', lanes: null });
    const l3hb = baseState({ profile: 'half', layout: 'L3h', lanes: null, distanceInfo: layout.formatDistance(1500), progressQ: 26 });
    assert.strictEqual(render.diffMode(l3ha, l3hb).mode, 'full');

    // other changes -> full
    assert.strictEqual(render.diffMode(a, baseState({ variant: 'action' })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ kind: 'right' })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ actionText: '左转' })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ roadName: '新路' })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ hintSource: 'roadName', hintText: '东平大道', goalHint: null })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ lanes: a.lanes.slice(0, 3) })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ lanes: [{ info: 'NONE', follows: ['straight'], others: [], hi: false }] })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ iconL0Sig: 'L0:x' })).mode, 'full');
    assert.strictEqual(render.diffMode(a, baseState({ layout: 'L2', lanes: null })).mode, 'full');
    assert.strictEqual(render.diffMode(ha, baseState({ profile: 'full', layout: 'L1' })).mode, 'full');
    // lane count change only in hi flag? signature includes hi
    const lanesHi = baseState();
    lanesHi.lanes = lanesHi.lanes.map(function (l, i) { return Object.assign({}, l, { hi: i === 1 }); });
    assert.strictEqual(render.diffMode(a, lanesHi).mode, 'full');
    assert.ok(render.buildVisualKey(a).split('|').length >= 13, 'visualKey has profile|layout|kind|variant|distance|unit|text|roadName|hintSource|hintSig|progressQ|lanesSig|iconL0Sig');
}

/* ---------- unknown split: approach = straight recipe + L0 sub icon; action = L0 main ---------- */
{
    const img = new util.HudCanvas(64, 64);
    img.fillRect(8, 8, 48, 48, [0, 200, 60, 255]);
    const navIcon = { w: 64, h: 64, rgba: img.data };
    const isGreen = function (r, g, b, a) { return g > 150 && r < 80 && b < 120; };
    // splitUnknown approach: kind unknown, variant approach, goalHint l0 + '前往'
    const app = render.renderState(baseState({
        layout: 'L1',
        kind: 'unknown',
        variant: 'approach',
        actionText: '直行',
        label: '前方路口',
        goalHint: { kind: 'unknown', l0: true, actionCode: 2, modifierCode: 7, text: '前往', distanceMeters: 2000 },
        hintSource: 'goalHint',
        hintText: '随后 前往 2.0 km',
        navIcon: navIcon,
        iconL0Sig: 'L0:64x64',
    }), font);
    const mcv = app.byName.main.canvas;
    // main icon MUST be the straight recipe (white + orange target), never the L0 image
    assert.ok(count(mcv, 20, 20, 100, 100, isWhite) > 100, 'unknown approach main icon is straight recipe');
    assert.ok(count(mcv, 35, 4, 80, 30, isOrange) > 10, 'unknown approach keeps target dot');
    assert.strictEqual(count(mcv, 4, 4, 100, 100, isGreen), 0, 'main icon does not use L0 in approach');
    // sub icon at (4,102)-(52,150) uses L0 original image (contain + halo)
    assert.ok(count(mcv, 4, 102, 52, 150, isGreen) > 100, 'unknown approach sub icon is L0 image');
    assert.ok(app.visualKey.indexOf('L0:64x64') >= 0);
    // without navIcon the sub icon is omitted (no '?' fallback) while copy remains
    const appNoIcon = render.renderState(baseState({
        layout: 'L1', kind: 'unknown', variant: 'approach', actionText: '直行', label: '前方路口',
        goalHint: { kind: 'unknown', l0: true, actionCode: 2, modifierCode: 7, text: '前往', distanceMeters: 2000 },
        hintSource: 'goalHint', hintText: '随后 前往 2.0 km', navIcon: null, iconL0Sig: '',
    }), font);
    const mcv2 = appNoIcon.byName.main.canvas;
    assert.strictEqual(count(mcv2, 4, 102, 52, 150, isWhite), 0, 'no sub icon without navIcon');
    assert.strictEqual(count(mcv2, 4, 102, 52, 150, isGreen), 0);
    // sub copy 随后 前往 2.0 km drawn (text area starts after sub icon)
    assert.ok(count(mcv2, 56, 132, 250, 162, isWhite) > 30, 'sub copy 随后 前往 2.0 km drawn');
    // iconL0Sig change changes visualKey (repaint on L0 icon change)
    const appIcon2 = Object.assign({}, app, { iconL0Sig: 'L0:other' });
    assert.notStrictEqual(render.buildVisualKey(app), render.buildVisualKey(appIcon2));
    // action unknown: main icon is L0 original image; no goalHint/sub icon
    const act = render.renderState(baseState({
        layout: 'L1', kind: 'unknown', variant: 'action', actionText: '前方路口', label: '前方路口',
        goalHint: null, hintSource: 'roadName', hintText: '竹园路',
        navIcon: navIcon, iconL0Sig: 'L0:64x64',
    }), font);
    const acv = act.byName.main.canvas;
    assert.ok(count(acv, 4, 20, 100, 100, isGreen) > 500, 'unknown action main icon L0');
    assert.strictEqual(count(acv, 4, 102, 52, 150, isGreen) + count(acv, 4, 102, 52, 150, isWhite), 0, 'no sub icon in action');
    // 0x330-like real modifier 7 unmapped: action copy 前方路口 (hintText roadName)
    // sub copy fits narrow width: drop distance / shrink handled by drawSubCopy & drawHeader
    const narrow = render.renderState(baseState({
        layout: 'L1', kind: 'unknown', variant: 'approach', actionText: '直行', label: '前方路口',
        goalHint: { kind: 'unknown', l0: true, actionCode: 2, modifierCode: 7, text: '前往', distanceMeters: 2000 },
        hintSource: 'goalHint', hintText: '随后 前往 2.0 km', navIcon: navIcon, iconL0Sig: 'L0:64x64',
        lanes: Array.from({ length: 8 }).map(function () { return { info: 'NONE', follows: ['straight'], others: [], hi: false }; }),
    }), font);
    assert.ok(narrow.byName.main, '8 lanes still renders');
}

/* ---------- v0.11.4 sub copy / header road-name copy ---------- */
{
    // invalid road name ('' / 无名道路 / 目的地) -> distance fallback kept
    for (const bad of ['', '无名道路', '目的地']) {
        const st = baseState({ goalHint: { kind: 'left', text: '左转', distanceMeters: 2000, roadName: bad }, hintText: '随后 左转 2.0 km' });
        const cv = render.renderState(st, font).byName.main.canvas;
        // 随后 blue, 左转 white, 2.0 km blue on the right of 左转
        assert.ok(count(cv, 58, 130, 120, 150, isBlue) > 10, 'fallback 随后 blue ' + bad);
        assert.ok(count(cv, 110, 124, 165, 150, isWhite) > 30, 'fallback action white ' + bad);
        assert.ok(count(cv, 170, 130, 236, 150, isBlue) > 20, 'fallback distance blue ' + bad);
        assert.ok(st.hintText.indexOf('2.0 km') >= 0, 'fallback hintText keeps distance');
    }
    // valid 4/5/6-char road names: 随后 + action + road, all fit within maxRight 228
    for (const road of ['竹园路', '东平大道', '湖畔北路了']) {
        const st = baseState({ goalHint: { kind: 'left', text: '左转', distanceMeters: 2000, roadName: road }, hintText: '随后 左转 ' + road });
        const cv = render.renderState(st, font).byName.main.canvas;
        assert.ok(count(cv, 58, 130, 120, 150, isBlue) > 10, '随后 blue ' + road);
        assert.ok(count(cv, 110, 124, 150, 150, isWhite) > 20, 'action white ' + road);
        assert.ok(count(cv, 150, 130, 232, 150, isBlue) > 20, 'road name blue ' + road);
        // nothing drawn in the sub-copy row beyond maxRight 228 (to layer edge 268)
        assert.strictEqual(count(cv, 232, 128, 268, 152, isBlue) + count(cv, 232, 128, 268, 152, isWhite), 0,
            'sub copy stays inside maxRight ' + road);
        // distance text is not shown when road name is valid
        assert.strictEqual(st.hintText, '随后 左转 ' + road);
    }
    // long road name: 18px -> 16px, then ellipsis; 随后 + action kept first
    const longRoad = '湖畔北路东路南路西路北路东路';
    const lst = baseState({ goalHint: { kind: 'left', text: '左转', distanceMeters: 2000, roadName: longRoad }, hintText: '随后 左转 ' + longRoad });
    const lcv = render.renderState(lst, font).byName.main.canvas;
    assert.ok(count(lcv, 58, 130, 120, 150, isBlue) > 10, 'long road: 随后 kept');
    assert.ok(count(lcv, 110, 124, 150, 150, isWhite) > 20, 'long road: action kept');
    assert.ok(count(lcv, 150, 130, 232, 150, isBlue) > 40, 'long road: ellipsized road drawn');
    assert.strictEqual(count(lcv, 232, 128, 268, 152, isBlue) + count(lcv, 232, 128, 268, 152, isWhite), 0,
        'long road stays inside maxRight 228');
    // 16-char road name truncation helper (stage) is covered in hud-stage.test.js
}

{
    // half header: valid road -> 随后 + action + road (no distance)
    const st = baseState({ profile: 'half', layout: 'L1h' });
    const out = render.renderState(st, font);
    assert.strictEqual(out.byName.main_h, out.layers[0]);
    // header row text drawn white inside 0..200
    assert.ok(count(out.byName.main_h.canvas, 0, 0, 204, 20, isWhite) > 20, 'half header with road name');
    // invalid road -> distance fallback, then dropped when too wide (existing logic)
    const bad = baseState({ profile: 'half', layout: 'L1h', goalHint: { kind: 'left', text: '左转', distanceMeters: 2000, roadName: '无名道路' }, hintText: '随后 左转 2.0 km' });
    const bcv = render.renderState(bad, font).byName.main_h.canvas;
    assert.ok(count(bcv, 0, 0, 204, 20, isWhite) > 20, 'half header distance fallback');
    // very long valid road name -> shrink to 14px then ellipsis within maxWidth 200
    const longRoad = '湖畔北路东路南路西路北路东路';
    const long = baseState({ profile: 'half', layout: 'L1h', goalHint: { kind: 'left', text: '左转', distanceMeters: 2000, roadName: longRoad }, hintText: '随后 左转 ' + longRoad });
    const lcv = render.renderState(long, font).byName.main_h.canvas;
    assert.ok(count(lcv, 0, 0, 204, 22, isWhite) > 20, 'half header long road ellipsized');
    assert.strictEqual(count(lcv, 204, 0, 208, 22, isWhite), 0, 'header maxWidth 200 + x=4 keeps text inside 204');
}

{
    // unknown action + valid road name -> 前方路口 replaced by road name in main copy
    const st = baseState({
        layout: 'L2', kind: 'unknown', variant: 'action', lanes: null,
        actionText: '湖畔北路', label: '前方路口',
        goalHint: null, hintSource: 'roadName', hintText: '湖畔北路',
    });
    const cv = render.renderState(st, font).byName.main.canvas;
    // L2 action text region (x 134.., baseline 158, size 24): road name is 4 CJK chars = 96px -> fits
    assert.ok(count(cv, 132, 134, 236, 164, isWhite) > 50, 'unknown action shows road name');
    // half unknown action: maxWidth clamped to half layer width (208 - 96 - 2 = 110)
    const hst = baseState({
        profile: 'half', layout: 'L2h', kind: 'unknown', variant: 'action', lanes: null,
        actionText: '湖畔北路东路南路', label: '湖畔北路东路南路',
        goalHint: null, hintSource: 'roadName', hintText: '湖畔北路东路南路',
        distanceInfo: null, distanceMeters: null,
    });
    const hcv = render.renderState(hst, font).byName.main_h.canvas;
    assert.ok(count(hcv, 94, 84, 208, 108, isWhite) > 30, 'half action shows clipped road name');
    assert.strictEqual(count(hcv, 205, 84, 208, 108, isWhite), 0, 'half action clamped to layer width 208');
}

/* ---------- v0.11.5 straight (modifier 1) + scheme B road-name sub copy ---------- */
{
    // L2 straight action: orange straight icon + distance + 直行 + plain road sub copy
    const straightState = function (over) {
        return baseState(Object.assign({
            profile: 'full', layout: 'L2', lanes: null,
            kind: 'straight', variant: 'action', actionText: '直行', label: '直行',
            goalHint: null, hintSource: 'roadName', hintText: '环城西路', roadName: '环城西路',
            distanceInfo: layout.formatDistance(19000), progressQ: Math.round(19000 / 24600 * 64),
        }, over || {}));
    };
    const st = straightState();
    const out = render.renderState(st, font);
    assert.deepStrictEqual(out.layers.map(function (l) { return l.name; }), ['main']);
    const cv = out.byName.main.canvas;
    // straight action icon at (4,42) size 104 is the ORANGE action recipe (L0 not used)
    assert.ok(count(cv, 4, 42, 108, 146, isOrange) > 100, 'straight action main icon orange');
    assert.ok(count(cv, 4, 42, 108, 146, isDark) > 50, 'straight action icon outline');
    // no L0 icon even when navIcon is available (kind straight is not unknown)
    assert.strictEqual(count(cv, 4, 42, 108, 146, function (r, g, b, a) { return g > 150 && r < 80 && b < 120 && a > 150; }), 0);
    // distance 19 km (L2 baseline 122 size 60)
    assert.ok(count(cv, 120, 66, 260, 132, isWhite) > 100, 'L2 distance 19');
    assert.ok(count(cv, 190, 90, 260, 132, isBlue) > 5, 'distance unit km blue');
    // action text 直行 at x=134 baseline 158 size 24 white
    assert.ok(count(cv, 132, 136, 190, 164, isWhite) > 30, 'action 直行 white');
    // scheme B: plain road name at subCopy (x=64, baseline=218) small blue #8EA6BF,
    // left aligned, NO "随后" prefix and NO white action copy in the sub row
    assert.ok(count(cv, 64, 202, 140, 224, isBlue) > 40, 'plain road name sub copy blue');
    assert.strictEqual(count(cv, 60, 200, 244, 224, isWhite), 0, 'no white 随后/action in plain road sub copy');
    // 4 CJK chars at 18px = 72px wide starting at x=64: nothing to the right of x=150
    assert.strictEqual(count(cv, 150, 200, 244, 224, isBlue), 0, 'plain road text starts at subCopy.x (left aligned)');
    assert.strictEqual(count(cv, 54, 200, 63, 224, isBlue), 0, 'nothing drawn left of subCopy.x');
    // sub copy content is exactly the road name (hintText) and hintSig tracks it
    assert.ok(render.hintSigOf(st).indexOf('roadName') >= 0);
    assert.ok(render.hintSigOf(st).indexOf('环城西路') >= 0);
    // distance change with straight + road name -> partial upload with subCopy rect
    const st2 = straightState({ distanceInfo: layout.formatDistance(15000), progressQ: Math.round(15000 / 24600 * 64) });
    const dm = render.diffMode(st, st2);
    assert.strictEqual(dm.mode, 'partial');
    assert.strictEqual(dm.rects.length, 3, 'distance + progress + road subCopy rects');
    const subRect = dm.rects[2];
    assert.ok(subRect.x <= 64 && subRect.x + subRect.w >= 240 && subRect.y <= 218 && subRect.y + subRect.h >= 218,
        'subCopy rect covers the plain road name area');
    const prect = render.partialRects(st2);
    assert.strictEqual(prect.length, 3);
    // road name change -> full redraw
    const renamed = straightState({ hintText: '新路', roadName: '新路' });
    assert.strictEqual(render.diffMode(st, renamed).mode, 'full', 'straight road name change -> full');
    // long road name: 18 -> 16 px then ellipsis, stays inside subCopy.maxRight 240
    const longRoad = '环城西路东段南段西段北段东段南段';
    const lst = straightState({ hintText: longRoad, roadName: longRoad });
    const lcv = render.renderState(lst, font).byName.main.canvas;
    assert.ok(count(lcv, 62, 202, 244, 224, isBlue) > 40, 'long plain road drawn with ellipsis');
    assert.strictEqual(count(lcv, 242, 198, 268, 226, isBlue) + count(lcv, 242, 198, 268, 226, isWhite), 0,
        'long plain road stays inside subCopy.maxRight 240');
    // L1 straight (lanes valid) also shows the plain road sub copy at subCopy.x=60 baseline 146
    const l1 = straightState({ layout: 'L1', lanes: baseState().lanes });
    const l1cv = render.renderState(l1, font).byName.main.canvas;
    assert.ok(count(l1cv, 60, 130, 140, 152, isBlue) > 30, 'L1 plain road sub copy');
    assert.strictEqual(count(l1cv, 56, 128, 228, 152, isWhite), 0, 'L1 plain road sub copy has no white text');
    // L3 has no subCopy: plain road only drives the action/label, no sub copy row drawn
    const l3 = straightState({ layout: 'L3' });
    const l3cv = render.renderState(l3, font).byName.main.canvas;
    assert.strictEqual(count(l3cv, 0, 190, 268, 240, isBlue), 0, 'L3 draws no plain road sub copy');
    // half L2h keeps existing header logic (随后 + action + road) for goalHint, roadName-only
    // header shows the road name text via hintText
    const hst = baseState({
        profile: 'half', layout: 'L2h', lanes: null, kind: 'straight', variant: 'action',
        actionText: '直行', label: '直行', goalHint: null, hintSource: 'roadName',
        hintText: '环城西路', roadName: '环城西路',
        distanceInfo: layout.formatDistance(19000), progressQ: 49,
    });
    const hcv = render.renderState(hst, font).byName.main_h.canvas;
    assert.ok(count(hcv, 0, 0, 204, 22, isWhite) > 20, 'half header shows road name');
}

/* ---------- PNG encode roundtrip ---------- */
{
    const cv = render.renderState(baseState(), font).byName.main.canvas;
    const png = util.encodePng(cv);
    assert.strictEqual(png[0], 0x89);
    assert.strictEqual(png[1], 0x50);
    const decoded = media.decodeCover(png);
    assert.ok(decoded && decoded.w === 268 && decoded.h === 240);
    assert.ok(decoded.rgba.equals(cv.data), 'PNG roundtrip preserves RGBA bytes');
}

console.log('PASS: hud-render (F-C/L2/L3/S-B/L2h/L3h layers, lanes cells, variants, unknown L0/L1, visualKey/diffMode, PNG roundtrip)');

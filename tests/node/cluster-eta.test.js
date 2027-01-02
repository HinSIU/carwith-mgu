'use strict';

// Phase 5: cluster_eta controller tests with injectable clock and a fake
// cluster-render client.

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const clusterEta = require(path.join(CLUSTER, 'cluster_eta.js'));
const media = require(path.join(CLUSTER, 'cluster_media.js'));
const font = media.loadFont(CLUSTER);

function makeFakeCr() {
    const layers = new Map();
    const pxCalls = [];
    const sets = [];
    const drops = [];
    const handlers = {};
    let next = 1;
    const cr = {
        layers: layers, pxCalls: pxCalls, sets: sets, drops: drops, handlers: handlers,
        ready: false,
        on: function (ev, cb) { (handlers[ev] = handlers[ev] || []).push(cb); },
        emit: function (ev) {
            const args = Array.prototype.slice.call(arguments, 1);
            const list = handlers[ev] || [];
            for (const fn of list) fn.apply(null, args);
        },
        image: function (o) {
            const ref = next++;
            layers.set(ref, Object.assign({ ref: ref, visible: false }, o));
            return ref;
        },
        pixels: function (ref, rects, buf) {
            pxCalls.push({ ref: ref, rects: rects ? rects.map(function (r) { return Object.assign({}, r); }) : null, bytes: buf.length, buf: Buffer.from(buf) });
            return true;
        },
        set: function (ref, o) {
            sets.push({ ref: ref, opts: o });
            const l = layers.get(ref);
            if (l) {
                if (o.visible !== undefined) l.visible = o.visible;
                if (o.y !== undefined) l.y = o.y;
            }
        },
        drop: function (ref) { drops.push(ref); layers.delete(ref); },
        close: function () {},
    };
    return cr;
}

let mtimeCounter = 2000000;
function writeJson(file, obj) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(obj) + '\n');
    mtimeCounter += 7;
    const t = new Date(mtimeCounter * 1000);
    fs.utimesSync(file, t, t);
}

function validEta(now, over) {
    return Object.assign({
        version: 1, source: 'vision-ocr', timestamp: now - 100, updatedAt: now - 100,
        active: true, stale: false, ageMs: 100, layout: 'full', state: 'S1',
        roi: { name: 'F-full', x: 6.8, y: 78.5, w: 35.9, h: 18.8 },
        remainingMinutes: 13, remainingKm: 8.6, etaEpochSecond: 1798700780,
        etaText: '13分钟 · 8.6公里 · 15:06到达', estimate: false, confidence: 0.9,
        checks: { present: true, format: true, range: true, continuity: true, cross: true },
        rejectReason: '',
        frame: { w: 1920, h: 720, seq: 1, captureMs: 120 },
    }, over || {});
}

function validNav(now, over) {
    return Object.assign({
        version: 1, active: true, stale: false, timestamp: now - 100,
        maneuver: { actionCode: 2, modifierCode: 5, roundaboutExit: 0 },
        distanceToManeuverMeters: 300, segmentTotalMeters: 1000, roadName: '东平大道',
    }, over || {});
}

function pixelStats(buf) {
    let nonEmpty = 0, orange = 0, white = 0, silver = 0, blue = 0, dark = 0;
    for (let i = 0; i < buf.length; i += 4) {
        const a = buf[i + 3];
        if (a <= 0) continue;
        nonEmpty++;
        if (a < 24) continue;
        const r = buf[i], g = buf[i + 1], b = buf[i + 2];
        if (r > 215 && g >= 110 && g <= 205 && b < 130 && (r - b) > 100) orange++;
        else if (r > 210 && g > 215 && b > 225) white++;
        else if (r > 180 && b >= r && g >= r && (b - r) >= 12 && (b - r) <= 70) silver++;
        else if (r >= 95 && r <= 185 && b > r && (b - r) >= 20) blue++;
        else if (r < 45 && g < 45 && b < 55) dark++;
    }
    return { nonEmpty: nonEmpty, orange: orange, white: white, silver: silver, blue: blue, dark: dark };
}

function sepStats(buf) {
    let count = 0, maxAlpha = 0;
    const cols = {};
    for (let y = 0; y < 40; y++) {
        for (let x = 0; x < 400; x++) {
            const i = (y * 400 + x) * 4;
            if (buf[i] === 210 && buf[i + 1] === 224 && buf[i + 2] === 240 && buf[i + 3] > 0) {
                count++;
                if (buf[i + 3] > maxAlpha) maxAlpha = buf[i + 3];
                cols[x] = (cols[x] || 0) + 1;
            }
        }
    }
    return { count: count, maxAlpha: maxAlpha, cols: Object.keys(cols).map(Number).sort(function (a, b) { return a - b; }) };
}

function setup() {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-eta-'));
    const runtime = path.join(tmp, 'run');
    fs.mkdirSync(runtime);
    const files = {
        eta: path.join(runtime, 'eta.json'),
        nav: path.join(runtime, 'nav.json'),
        display: path.join(runtime, 'display.json'),
        diag: path.join(runtime, 'cluster-eta.json'),
    };
    const clock = { now: 1798700000000 };
    const args = {
        eta: files.eta, nav: files.nav, displaySettings: files.display,
        socket: '', runtimeDir: runtime, target: 'panel', etaY: 668,
        dumpDir: '', fixture: '', noEta: false,
    };
    function writeDisplay(over) {
        writeJson(files.display, Object.assign({
            version: 1, media: true, panel: true, xviewY: 22, hud: false, hudProfile: 'auto',
            hudShowLanes: true, hudGoalHint: true,
            etaOnCluster: true, etaShowEstimate: false, etaClusterY: 668,
        }, over || {}));
    }
    function writeNav(over) { writeJson(files.nav, validNav(clock.now, over)); }
    function writeEta(over) { writeJson(files.eta, validEta(clock.now, over)); }
    writeDisplay();
    writeNav();
    writeEta();
    const cr = makeFakeCr();
    const controller = clusterEta.createEtaController({
        args: args, cr: cr, clock: function () { return clock.now; }, font: font,
    });
    cr.emit('ready');
    function diag() { return JSON.parse(fs.readFileSync(files.diag, 'utf8')); }
    return { tmp: tmp, runtime: runtime, files: files, clock: clock, args: args, cr: cr, controller: controller, diag: diag, writeDisplay: writeDisplay, writeNav: writeNav, writeEta: writeEta };
}

function main() {
    const ctx = setup();
    try {
        const { clock, cr, controller, diag, files, writeDisplay, writeNav, writeEta } = ctx;
        let now = clock.now;
        function advance(ms) { now += ms; clock.now = now; }

        // A. disabled by default config (etaOnCluster=false)
        writeDisplay({ etaOnCluster: false });
        writeNav(); writeEta();
        controller.step(now);
        let d = diag();
        assert.strictEqual(d.version, 1);
        assert.strictEqual(d.enabled, true);
        assert.strictEqual(d.configEnabled, false);
        assert.strictEqual(d.visible, false);
        assert.strictEqual(d.reason, 'disabled');
        assert.strictEqual(d.layer.created, false);
        assert.strictEqual(cr.layers.size, 0, 'no layer built while disabled');
        assert.strictEqual(cr.pxCalls.length, 0, 'no upload while disabled');

        // B. valid -> layer created (exact opts), full 64KB upload, visible, transparent row
        writeDisplay({ etaOnCluster: true });
        writeNav(); writeEta();
        advance(120);
        controller.step(now);
        d = diag();
        assert.strictEqual(d.visible, true);
        assert.strictEqual(d.reason, '');
        assert.strictEqual(d.configEnabled, true);
        assert.strictEqual(cr.layers.size, 1);
        const layer = Array.from(cr.layers.values())[0];
        assert.strictEqual(layer.target, 'panel');
        assert.strictEqual(layer.klass, 'overlay');
        assert.strictEqual(layer.z, 22);
        assert.strictEqual(layer.x, 470);
        assert.strictEqual(layer.y, 668);
        assert.strictEqual(layer.w, 400);
        assert.strictEqual(layer.h, 40);
        assert.strictEqual(layer.iw, 400);
        assert.strictEqual(layer.ih, 40);
        assert.strictEqual(layer.contend, false);
        assert.strictEqual(layer.exclusive, undefined);
        assert.strictEqual(layer.prewarm, undefined);
        assert.strictEqual(layer.yield, undefined);
        assert.strictEqual(layer.visible, true, 'visible after ready + eligible');
        assert.strictEqual(cr.pxCalls.length, 1);
        const px = cr.pxCalls[0];
        assert.strictEqual(px.rects, null, 'full frame upload');
        assert.strictEqual(px.bytes, 400 * 40 * 4, '400x40 RGBA = 64 KB');
        // transparent layer: no card/backplate; corners are transparent
        const buf = px.buf;
        assert.strictEqual(buf[3], 0, 'top-left transparent (no backdrop)');
        assert.strictEqual(buf[(39 * 400 + 399) * 4 + 3], 0, 'bottom-right transparent');
        // v6 measured baseline for 13 分钟 | 8.6 km | 15:06:
        // nonEmpty 4069, orange 98, white 845, silver 545, blue 241, dark 1377
        const st = pixelStats(buf);
        assert.ok(st.nonEmpty > 2500, 'row has text/icon pixels: ' + JSON.stringify(st));
        assert.ok(st.orange > 60, 'accent #FF9A4A (clock hands / road end / flag dot): ' + JSON.stringify(st));
        assert.ok(st.white > 600, 'value/hub #F2F6FB: ' + JSON.stringify(st));
        assert.ok(st.silver > 350, 'icon stroke #CBD8E6: ' + JSON.stringify(st));
        assert.ok(st.blue > 150, 'unit #8EA6BF: ' + JSON.stringify(st));
        assert.ok(st.dark > 900, 'text has 1px dark outline: ' + JSON.stringify(st));
        // hairline separators: two 1px columns, RGB(210,224,240), peak alpha <= 70/255
        const sep = sepStats(buf);
        assert.strictEqual(sep.cols.length, 2, 'two 1px separators: ' + JSON.stringify(sep));
        assert.strictEqual(sep.cols[0], 128, 'first separator column');
        assert.strictEqual(sep.cols[1], 266, 'second separator column');
        assert.ok(sep.maxAlpha <= 70 && sep.maxAlpha >= 65, 'separator peak alpha <= 70: ' + sep.maxAlpha);
        assert.strictEqual(d.layer.created, true);
        assert.strictEqual(d.layer.visible, true);
        assert.strictEqual(d.layer.x, 470);
        assert.strictEqual(d.layer.y, 668);
        assert.strictEqual(d.layer.w, 400);
        assert.strictEqual(d.layer.h, 40);
        assert.strictEqual(d.layer.z, 22);
        assert.strictEqual(d.upload.frames, 1);
        assert.strictEqual(d.upload.lastFrameBytes, 64000);
        assert.strictEqual(d.upload.bytesTotal, 64000);
        assert.ok(/^2\|A\|13分钟8\.6km\d{2}:\d{2}\|0\|\|31\|xview-v1\|y=668$/.test(d.renderedKey), 'renderedKey=' + d.renderedKey);
        assert.strictEqual(d.style, 'xview-v1');
        assert.strictEqual(d.combo, 'A');
        assert.ok(typeof d.width === 'number' && Math.abs(d.width - 387.7777777777777) < 0.01, 'diag width=' + d.width);
        assert.ok(!/--/.test(JSON.stringify(d)), 'no "--" in diagnostics');
        assert.ok(!/lane/i.test(JSON.stringify(d)), 'cluster-eta.json has no lanes fields');
        assert.ok(!/mapContext/.test(JSON.stringify(d)));
        assert.deepStrictEqual(d.errors, []);
        assert.strictEqual(d.target.name, 'panel');

        // C. unchanged -> no redraw
        advance(120);
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, 1, 'renderedKey unchanged -> no upload');
        assert.strictEqual(diag().upload.frames, 1);

        // D. nav inactive -> hidden immediately (<=125ms poll), no upload, then recover
        writeNav({ active: false });
        advance(120);
        controller.step(now);
        d = diag();
        assert.strictEqual(d.visible, false);
        assert.strictEqual(d.reason, 'nav_inactive');
        assert.strictEqual(layer.visible, false, 'layer hidden');
        assert.strictEqual(cr.pxCalls.length, 1, 'no redraw when hidden');
        assert.strictEqual(d.style, 'xview-v1');
        assert.strictEqual(d.combo, 'A', 'hidden diagnostics still report combo when computable');
        assert.ok(typeof d.width === 'number' && Math.abs(d.width - 387.7777777777777) < 0.01, 'hidden diag width=' + d.width);
        assert.ok(!/--/.test(JSON.stringify(d)));
        // actionCode=3 / stale / expired timestamp
        for (const over of [{ maneuver: { actionCode: 3, modifierCode: 5 } }, { stale: true },
            { timestamp: now - 8000 }]) {
            writeNav(over);
            advance(120);
            controller.step(now);
            assert.strictEqual(diag().reason, 'nav_inactive', JSON.stringify(over));
            assert.strictEqual(layer.visible, false);
        }
        // recover -> full upload again
        writeNav(); writeEta();
        advance(120);
        controller.step(now);
        d = diag();
        assert.strictEqual(d.visible, true);
        assert.strictEqual(layer.visible, true);
        assert.strictEqual(cr.pxCalls.length, 2, 're-show uploads a full frame');
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].bytes, 64000);

        // E. eta gating conditions
        const hiddenCases = [
            [{ stale: true }, 'eta_stale'],
            [{ timestamp: now - 20001 }, 'eta_stale'],
            [{ active: false }, 'eta_inactive'],
            [{ rejectReason: 'cross' }, 'eta_reject'],
            [{ version: 0 }, 'eta_missing'],
            [{ checks: { present: true, format: true, range: false, continuity: true, cross: true } }, 'checks'],
            [{ checks: { present: false, format: true, range: true, continuity: true, cross: true } }, 'checks'],
            [{ remainingMinutes: null }, 'fields_missing'],
            [{ remainingKm: null }, 'fields_missing'],
            [{ etaEpochSecond: null }, 'fields_missing'],
        ];
        let framesBefore = cr.pxCalls.length;
        for (const [over, reason] of hiddenCases) {
            writeNav();
            writeEta(over);
            advance(120);
            controller.step(now);
            d = diag();
            assert.strictEqual(d.visible, false, JSON.stringify(over));
            assert.strictEqual(d.reason, reason, JSON.stringify(over));
            assert.strictEqual(layer.visible, false, JSON.stringify(over));
            assert.strictEqual(cr.pxCalls.length, framesBefore, 'hidden never uploads placeholder');
            assert.ok(!/--/.test(JSON.stringify(d)));
        }
        // v0.11.5: ETA stale threshold 20000; 15 s old was stale before, now fresh
        advance(120);
        writeNav();
        writeEta({ timestamp: now - 15000 });
        controller.step(now);
        assert.strictEqual(diag().visible, true, 'age 15000 within 20000 still visible');
        assert.strictEqual(diag().reason, '');
        // timestamp exactly at 20000ms is still fresh
        advance(120);
        writeNav();
        writeEta({ timestamp: now - 20000 });
        controller.step(now);
        assert.strictEqual(diag().visible, true, 'age <= 20000 still visible');
        assert.strictEqual(diag().reason, '');
        // 20001 ms -> stale
        advance(120);
        writeNav();
        writeEta({ timestamp: now - 20001 });
        controller.step(now);
        assert.strictEqual(diag().visible, false);
        assert.strictEqual(diag().reason, 'eta_stale');
        // missing eta file
        fs.unlinkSync(files.eta);
        advance(120);
        controller.step(now);
        assert.strictEqual(diag().visible, false);
        assert.strictEqual(diag().reason, 'eta_missing');
        assert.strictEqual(diag().style, 'xview-v1');
        assert.strictEqual(diag().combo, '', 'missing eta -> combo not computable');
        assert.strictEqual(diag().width, null, 'missing eta -> width null');
        // corrupt eta file
        fs.writeFileSync(files.eta, '{bad');
        advance(120);
        controller.step(now);
        assert.strictEqual(diag().reason, 'eta_missing');
        assert.strictEqual(diag().style, 'xview-v1');
        assert.strictEqual(diag().combo, '');
        assert.strictEqual(diag().width, null);
        // restore valid
        writeNav(); writeEta();
        advance(120);
        controller.step(now);
        assert.strictEqual(diag().visible, true);

        // F. width fallback A -> B -> C and estimate style (pure compose, v6 xview tokens)
        {
            const disp = { etaOnCluster: true, etaShowEstimate: false, etaClusterY: 668 };
            const base = { remainingMinutes: 13, remainingKm: 8.6, etaEpochSecond: 1798700780, estimate: false };
            // exported style v6 tokens/constants
            assert.strictEqual(clusterEta.S_VALUE, 28);
            assert.strictEqual(clusterEta.S_UNIT, 16);
            assert.strictEqual(clusterEta.ICON_BOX, 30);
            assert.strictEqual(clusterEta.ICON_GAP, 8);
            assert.strictEqual(clusterEta.VALUE_GAP, 5);
            assert.strictEqual(clusterEta.SEP_GAP, 14);
            assert.strictEqual(clusterEta.SEP_W, 1);
            assert.strictEqual(clusterEta.CY, 20);
            assert.strictEqual(clusterEta.BASELINE, 31);
            assert.strictEqual(clusterEta.SEP_Y0, 9);
            assert.strictEqual(clusterEta.SEP_Y1, 31);
            assert.strictEqual(clusterEta.SEP_ALPHA_PEAK, 70);
            assert.strictEqual(clusterEta.STYLE_REV, 'xview-v1');
            assert.strictEqual(clusterEta.KEY_VERSION, 2);
            assert.deepStrictEqual(clusterEta.C_ICON, [203, 216, 230, 255]);
            assert.deepStrictEqual(clusterEta.C_ACCENT, [255, 154, 74, 255]);
            assert.deepStrictEqual(clusterEta.C_HUB, [242, 246, 251, 255]);
            assert.deepStrictEqual(clusterEta.C_UNIT, [142, 166, 191, 255]);
            assert.deepStrictEqual(clusterEta.C_OUTLINE, [2, 6, 12, 240]);
            assert.deepStrictEqual(clusterEta.SEP_RGB, [210, 224, 240]);
            assert.ok(Array.isArray(clusterEta.C_SEP), 'legacy C_SEP export retained');

            const cA = clusterEta.composeEtaRow(base, disp, font);
            assert.strictEqual(cA.combo, 'A');
            assert.ok(Math.abs(cA.width - 387.78) <= 1, 'baseline A width ~387.8: ' + cA.width);
            assert.strictEqual(cA.baseline, 31);
            assert.strictEqual(cA.style, 'xview-v1');
            assert.strictEqual(cA.estimate, false);
            assert.strictEqual(cA.timeText, '13分钟');
            assert.strictEqual(cA.kmNumber, '8.6');
            assert.strictEqual(cA.kmUnit, 'km', 'km unit has no leading space');
            assert.ok(/^\d{2}:\d{2}$/.test(cA.arrivalText), 'arrival 24h HH:MM: ' + cA.arrivalText);
            const iconNames = cA.parts.filter(function (p) { return p.kind === 'icon'; }).map(function (p) { return p.icon; });
            assert.deepStrictEqual(iconNames, ['clock', 'road', 'flag']);
            // value 28px bold #F2F6FB >=3; unit 16px #8EA6BF (分钟 / km)
            const valueTexts = cA.parts.filter(function (p) { return p.kind === 'text' && p.size === 28; });
            assert.ok(valueTexts.length >= 3, 'value text 28px: ' + valueTexts.length);
            for (const p of valueTexts) {
                assert.strictEqual(p.bold, true);
                assert.deepStrictEqual(p.color, clusterEta.C_WHITE);
            }
            const unitTexts = cA.parts.filter(function (p) { return p.kind === 'text' && p.size === 16; });
            assert.deepStrictEqual(unitTexts.map(function (p) { return p.text; }), ['分钟', 'km']);
            for (const p of unitTexts) {
                assert.strictEqual(p.bold, false);
                assert.deepStrictEqual(p.color, clusterEta.C_UNIT);
            }
            const sepsA = cA.parts.filter(function (p) { return p.kind === 'sep'; });
            assert.strictEqual(sepsA.length, 2);
            for (const p of sepsA) {
                assert.strictEqual(p.w, 29);
                assert.strictEqual(p.peak, 70);
                assert.deepStrictEqual(p.rgb, [210, 224, 240]);
                assert.strictEqual(p.y0, 9);
                assert.strictEqual(p.y1, 31);
            }
            const gapsA = cA.parts.filter(function (p) { return p.kind === 'gap'; }).map(function (p) { return p.w; });
            assert.deepStrictEqual(gapsA, [8, 5, 8, 5, 8]);

            // B: time + distance (A > 400); 999/999 and 9999/9999 stay B
            const c999 = clusterEta.composeEtaRow(Object.assign({}, base, { remainingMinutes: 999, remainingKm: 999 }), disp, font);
            assert.strictEqual(c999.combo, 'B');
            assert.ok(c999.width <= 400 && Math.abs(c999.width - 269.44) <= 1, '999/999 B width=' + c999.width);
            const cB = clusterEta.composeEtaRow(Object.assign({}, base, { remainingMinutes: 9999, remainingKm: 9999 }), disp, font);
            assert.strictEqual(cB.combo, 'B', '9999/9999 naturally stays B');
            assert.ok(cB.width <= 400 && Math.abs(cB.width - 302.11) <= 1, '9999/9999 B width=' + cB.width);
            assert.ok(!cB.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'flag'; }), 'B has no flag icon');
            assert.ok(!cB.parts.some(function (p) { return p.kind === 'text' && p.text === cB.arrivalText; }), 'B drops arrival text');
            assert.ok(cB.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'clock'; }));
            assert.ok(cB.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'road'; }));
            assert.strictEqual(cB.parts.filter(function (p) { return p.kind === 'sep'; }).length, 1);
            assert.ok(cB.kmNumber.length > 0 && cB.parts.some(function (p) { return p.kind === 'text' && p.text === cB.kmNumber; }));
            assert.ok(cB.parts.some(function (p) { return p.kind === 'text' && p.text === 'km'; }));

            // C: time only; 7-digit minutes + 7-digit km -> B > 400 -> C
            const cC = clusterEta.composeEtaRow(Object.assign({}, base, { remainingMinutes: 9999999, remainingKm: 9999999 }), disp, font);
            assert.strictEqual(cC.combo, 'C');
            assert.ok(cC.width <= 400 && Math.abs(cC.width - 189.33) <= 1, 'C width=' + cC.width);
            assert.strictEqual(cC.parts.filter(function (p) { return p.kind === 'sep'; }).length, 0);
            assert.ok(cC.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'clock'; }));
            assert.ok(!cC.parts.some(function (p) { return p.kind === 'icon' && (p.icon === 'flag' || p.icon === 'road'); }), 'C has no flag/road icon (old flag mismatch fixed)');
            assert.ok(!cC.parts.some(function (p) { return p.kind === 'text' && (p.text === 'km' || p.text.indexOf(':') >= 0); }), 'C has no km unit or arrival');
            // C with base 13分钟 keeps clock + 13分钟 only (huge distance forces C)
            const cC13 = clusterEta.composeEtaRow(Object.assign({}, base, { remainingKm: 123456789012 }), disp, font);
            assert.strictEqual(cC13.combo, 'C');
            assert.ok(Math.abs(cC13.width - 107.67) <= 1, 'C13 width=' + cC13.width);
            assert.strictEqual(cC13.timeText, '13分钟');
            const cC13texts = cC13.parts.filter(function (p) { return p.kind === 'text'; }).map(function (p) { return p.text; }).join('');
            assert.strictEqual(cC13texts, '13分钟');
            assert.ok(cC13.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'clock'; }));
            assert.ok(!cC13.parts.some(function (p) { return p.kind === 'icon' && (p.icon === 'flag' || p.icon === 'road'); }), 'C13 no flag/road icon');
            assert.ok(!cC13.parts.some(function (p) { return p.kind === 'text' && p.text === 'km'; }), 'C13 no km unit');

            // estimate on: ~ prefixes, all text/icons/separator C_UNIT; baseline falls to B
            const estDisp = { etaOnCluster: true, etaShowEstimate: true, etaClusterY: 668 };
            const cEst = clusterEta.composeEtaRow(Object.assign({}, base, { estimate: true }), estDisp, font);
            assert.strictEqual(cEst.estimate, true);
            assert.strictEqual(cEst.combo, 'B', 'estimate baseline naturally falls to B');
            assert.ok(Math.abs(cEst.width - 278.78) <= 1, 'estimate B width=' + cEst.width);
            assert.strictEqual(cEst.timeText, '~13分钟');
            assert.strictEqual(cEst.kmNumber, '~8.6');
            assert.ok(cEst.arrivalText.indexOf('~') === 0);
            for (const p of cEst.parts) {
                if (p.kind === 'text') assert.deepStrictEqual(p.color, clusterEta.C_UNIT, 'estimate text all #8EA6BF');
                else if (p.kind === 'icon') {
                    assert.deepStrictEqual(p.color, clusterEta.C_UNIT, 'estimate icon stroke C_UNIT');
                    assert.deepStrictEqual(p.accent, clusterEta.C_UNIT, 'estimate accent C_UNIT');
                    assert.deepStrictEqual(p.hub, clusterEta.C_UNIT, 'estimate hub C_UNIT');
                } else if (p.kind === 'sep') {
                    assert.deepStrictEqual(p.rgb, [142, 166, 191], 'estimate separator uses C_UNIT RGB');
                }
            }
            assert.ok(!cEst.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'flag'; }));
            assert.ok(cEst.parts.some(function (p) { return p.kind === 'text' && p.text === 'km'; }));
            // tiny estimate values 1/1 stay A with all three groups
            const cEstSmall = clusterEta.composeEtaRow(Object.assign({}, base, { remainingMinutes: 1, remainingKm: 1, estimate: true }), estDisp, font);
            assert.strictEqual(cEstSmall.combo, 'A', 'tiny estimate row stays A');
            assert.ok(cEstSmall.width <= 400 && Math.abs(cEstSmall.width - 394.78) <= 1, 'tiny estimate A width=' + cEstSmall.width);
            const estIcons = cEstSmall.parts.filter(function (p) { return p.kind === 'icon'; }).map(function (p) { return p.icon; });
            assert.deepStrictEqual(estIcons, ['clock', 'road', 'flag']);
            const estArrival = cEstSmall.parts.filter(function (p) { return p.kind === 'text' && /^~\d{2}:\d{2}$/.test(p.text); }).pop();
            assert.ok(estArrival, 'estimate arrival prefixed in combo A');
            assert.deepStrictEqual(estArrival.color, clusterEta.C_UNIT);
            assert.strictEqual(cEstSmall.parts.filter(function (p) { return p.kind === 'sep'; }).length, 2);
            // estimate flag set but display.etaShowEstimate false -> normal style
            const cNoEst = clusterEta.composeEtaRow(Object.assign({}, base, { estimate: true }),
                { etaOnCluster: true, etaShowEstimate: false, etaClusterY: 668 }, font);
            assert.strictEqual(cNoEst.estimate, false);
            assert.strictEqual(cNoEst.combo, 'A');
            assert.ok(cNoEst.timeText.indexOf('~') < 0);
            // rendered estimate row has no accent orange pixels, all blue-grey
            const estRender = clusterEta.renderEtaRow(Object.assign({}, base, { estimate: true }), estDisp, font);
            assert.strictEqual(estRender.combo, 'B');
            assert.strictEqual(estRender.key, '2|B|~13分钟~8.6km|1|~|31|xview-v1');
            const estStats = pixelStats(estRender.canvas.data);
            assert.strictEqual(estStats.orange, 0, 'estimate style has no accent orange');
            assert.ok(estStats.blue > 300, 'estimate style uses #8EA6BF: ' + JSON.stringify(estStats));
        }

        // estimate style via controller (renderedKey changes, redraw)
        writeEta({ estimate: true });
        advance(120);
        controller.step(now);
        let framesEst = cr.pxCalls.length;
        d = diag();
        assert.strictEqual(d.visible, true);
        assert.ok(d.renderedKey.indexOf('|0||') >= 0, 'estimate requires etaShowEstimate: ' + d.renderedKey);
        writeDisplay({ etaOnCluster: true, etaShowEstimate: true, etaClusterY: 668 });
        advance(120);
        controller.step(now);
        assert.ok(cr.pxCalls.length > framesEst, 'estimate style change redraws');
        d = diag();
        assert.ok(/^2\|B\|~13分钟~8\.6km\|1\|~\|31\|xview-v1\|y=668$/.test(d.renderedKey), 'estimate style key: ' + d.renderedKey);
        assert.strictEqual(d.style, 'xview-v1');
        assert.strictEqual(d.combo, 'B');
        assert.ok(Math.abs(d.width - 278.78) <= 1, 'estimate diag width=' + d.width);
        const estStats = pixelStats(cr.pxCalls[cr.pxCalls.length - 1].buf);
        assert.strictEqual(estStats.orange, 0, 'estimate rendered row has no accent orange');
        assert.ok(estStats.blue > 300, 'estimate rendered row uses #8EA6BF: ' + JSON.stringify(estStats));
        writeDisplay({ etaOnCluster: true, etaShowEstimate: false, etaClusterY: 668 });
        writeEta();
        advance(120);
        controller.step(now);

        // G. etaClusterY: valid from display (600..690), invalid falls back to args/default
        const yBefore = cr.pxCalls.length;
        writeDisplay({ etaOnCluster: true, etaShowEstimate: false, etaClusterY: 620 });
        writeNav(); writeEta();
        advance(120);
        controller.step(now);
        assert.ok(cr.sets.some(function (s) { return s.opts.y === 620; }), 'set({y:620}) sent');
        assert.strictEqual(layer.y, 620);
        assert.strictEqual(diag().layer.y, 620);
        assert.ok(cr.pxCalls.length > yBefore, 'y change redraws');
        for (const badY of [599, 691, true, '620', null, 12.5]) {
            writeDisplay({ etaOnCluster: true, etaShowEstimate: false, etaClusterY: badY });
            writeNav(); writeEta();
            advance(120);
            controller.step(now);
            assert.strictEqual(diag().layer.y, 668, 'invalid y ' + JSON.stringify(badY) + ' -> default 668');
            assert.strictEqual(layer.y, 668);
        }

        // H. ready resend full frame even if key unchanged
        const framesBeforeReady = cr.pxCalls.length;
        cr.emit('ready');
        advance(120);
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, framesBeforeReady + 1, 'ready resends full frame');
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].bytes, 64000);
        assert.strictEqual(diag().renderedKey.indexOf('2|A|'), 0, 'ready resend key: ' + diag().renderedKey);
        assert.ok(diag().renderedKey.indexOf('|xview-v1|y=668') >= 0);

        // I. no redraw while unchanged; hidden still no redraw
        advance(120);
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, framesBeforeReady + 1);

        // J. --no-eta disables even if config true
        const ctx2 = setup();
        try {
            ctx2.args.noEta = true;
            const c2 = clusterEta.createEtaController({ args: ctx2.args, cr: ctx2.cr, clock: function () { return ctx2.clock.now; }, font: font });
            ctx2.cr.emit('ready');
            c2.step(ctx2.clock.now);
            const d2 = ctx2.diag();
            assert.strictEqual(d2.visible, false);
            assert.strictEqual(d2.enabled, false);
            assert.strictEqual(d2.reason, 'disabled');
            assert.strictEqual(ctx2.cr.layers.size, 0);
            assert.strictEqual(ctx2.cr.pxCalls.length, 0);
        } finally {
            try { fs.rmSync(ctx2.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // K. parseDisplay / eligibility helper checks
        assert.strictEqual(clusterEta.POLL_MS, 120);
        assert.deepStrictEqual(clusterEta.parseDisplay({ display: { etaOnCluster: true, etaShowEstimate: true, etaClusterY: 650 } }, 668),
            { etaOnCluster: true, etaShowEstimate: true, etaClusterY: 650, etaClusterYValid: true });
        const pd = clusterEta.parseDisplay({ etaOnCluster: false, etaClusterY: 599 }, 640);
        assert.strictEqual(pd.etaClusterY, 640, 'invalid display y falls back to --eta-y');
        assert.strictEqual(pd.etaClusterYValid, false);
        const el = clusterEta.eligibility(validEta(now), { etaOnCluster: true }, validNav(now), now, {});
        assert.deepStrictEqual(el, { visible: true, reason: '' });
        assert.strictEqual(clusterEta.eligibility(validEta(now), { etaOnCluster: false }, validNav(now), now, {}).reason, 'disabled');
        assert.strictEqual(clusterEta.eligibility(validEta(now), { etaOnCluster: true }, validNav(now, { stale: true }), now, {}).reason, 'nav_inactive');
        // held nav (source silent <= hold limit): active even though stale/age > 7000
        const heldNav = validNav(now, {
            stale: true, held: true, holdMode: 'stopped', holdUntil: now + 20000,
            timestamp: now - 30000, sourceAgeMs: 30000,
        });
        assert.strictEqual(clusterEta.navActiveNow(heldNav, now), true, 'held nav accepted within holdUntil');
        assert.deepStrictEqual(clusterEta.eligibility(validEta(now), { etaOnCluster: true }, heldNav, now, {}),
            { visible: true, reason: '' });
        assert.strictEqual(clusterEta.navActiveNow(Object.assign({}, heldNav, { holdUntil: now - 1 }), now), false,
            'holdUntil expired -> nav_inactive');
        assert.strictEqual(clusterEta.NAV_HARD_MAX_AGE_MS, 300000);
        assert.strictEqual(clusterEta.ETA_MAX_AGE_MS, 20000);
        assert.strictEqual(clusterEta.navActiveNow(Object.assign({}, heldNav, { timestamp: now - 250000 }), now), true,
            'held age 250 s inside 300 s hard max -> still active');
        assert.strictEqual(clusterEta.navActiveNow(Object.assign({}, heldNav, { timestamp: now - 350000 }), now), false,
            'held age > hard max 300 s -> nav_inactive');
        assert.strictEqual(clusterEta.navActiveNow(Object.assign({}, heldNav, { held: undefined }), now), false,
            'stale without held flag -> nav_inactive');
        // controller-level held diagnostics
        const ctxH = setup();
        try {
            const nH = ctxH.clock.now;
            writeJson(ctxH.files.nav, validNav(nH, {
                stale: true, held: true, holdMode: 'stopped', holdUntil: nH + 20000,
                timestamp: nH - 30000, sourceAgeMs: 30000,
            }));
            writeJson(ctxH.files.eta, validEta(nH));
            ctxH.controller.step(nH);
            ctxH.cr.emit('ready');
            ctxH.controller.step(nH + 120);
            let dH = ctxH.diag();
            assert.strictEqual(dH.visible, true, 'held nav keeps ETA visible');
            assert.strictEqual(dH.reason, '');
            assert.strictEqual(dH.eta.navHeld, true);
            assert.strictEqual(dH.eta.navHoldMode, 'stopped');
            assert.ok(dH.eta.navHoldRemainingMs > 0);
            // expired hold -> nav_inactive + navHeld false
            writeJson(ctxH.files.nav, validNav(nH + 120, {
                stale: true, held: true, holdMode: 'stopped', holdUntil: nH + 100,
                timestamp: nH - 30000, sourceAgeMs: 30000,
            }));
            ctxH.controller.step(nH + 240);
            dH = ctxH.diag();
            assert.strictEqual(dH.visible, false);
            assert.strictEqual(dH.reason, 'nav_inactive');
            assert.strictEqual(dH.eta.navHeld, false);
            ctxH.controller.close();
        } finally {
            try { fs.rmSync(ctxH.tmp, { recursive: true, force: true }); } catch (e) {}
        }
        // no fixture/basis of '--': all hidden reason strings never produce placeholder text in diagnostics
        ctx.controller.close();
        assert.ok(!/--/.test(JSON.stringify(diag())));

        console.log('PASS: cluster-eta (7-key display, nav gating, visibility/checks/fields, no "--", v6 xview-v1 style, A/B/C width fallback, estimate style, etaClusterY, ready resend, diagnostics style/combo/width)');
    } finally {
        try { fs.rmSync(ctx.tmp, { recursive: true, force: true }); } catch (e) {}
    }
}

main();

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
        let orange = 0, white = 0, blue = 0, dark = 0, opaque = 0;
        for (let i = 0; i < buf.length; i += 4) {
            const r = buf[i], g = buf[i + 1], b = buf[i + 2], a = buf[i + 3];
            if (a > 0) opaque++;
            if (a > 120 && r > 200 && g > 100 && g < 190 && b < 150 && r - b > 70) orange++;
            if (a > 150 && r > 190 && g > 190 && b > 180) white++;
            if (a > 100 && r < 190 && b > 80 && (g - r) >= 8 && (b - g) >= 8) blue++;
            if (a > 100 && r < 40 && g < 40 && b < 40) dark++;
        }
        assert.ok(opaque > 500, 'row has text pixels');
        assert.ok(orange > 20, 'arrival clock uses accent #FF9A4A');
        assert.ok(white > 100, 'remaining time/km use #F2F6FB');
        assert.ok(blue > 50, 'unit/separator use #8EA6BF');
        assert.ok(dark > 50, 'text has 1px dark outline');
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
        assert.ok(d.renderedKey.indexOf('1|A|') === 0, 'renderedKey=' + d.renderedKey);
        assert.ok(d.renderedKey.indexOf('13分钟') >= 0);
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
            [{ timestamp: now - 15001 }, 'eta_stale'],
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
        // timestamp exactly at 15000ms is still fresh
        advance(120);
        writeNav();
        writeEta({ timestamp: now - 15000 });
        controller.step(now);
        assert.strictEqual(diag().visible, true, 'age <= 15000 still visible');
        assert.strictEqual(diag().reason, '');
        // missing eta file
        fs.unlinkSync(files.eta);
        advance(120);
        controller.step(now);
        assert.strictEqual(diag().visible, false);
        assert.strictEqual(diag().reason, 'eta_missing');
        // corrupt eta file
        fs.writeFileSync(files.eta, '{bad');
        advance(120);
        controller.step(now);
        assert.strictEqual(diag().reason, 'eta_missing');
        // restore valid
        writeNav(); writeEta();
        advance(120);
        controller.step(now);
        assert.strictEqual(diag().visible, true);

        // F. width fallback A -> B -> C and estimate style (pure compose)
        {
            const disp = { etaOnCluster: true, etaShowEstimate: false, etaClusterY: 668 };
            const base = { remainingMinutes: 13, remainingKm: 8.6, etaEpochSecond: 1798700780, estimate: false };
            const cA = clusterEta.composeEtaRow(base, disp, font);
            assert.strictEqual(cA.combo, 'A');
            assert.ok(cA.width <= 400);
            assert.strictEqual(cA.timeText, '13分钟');
            assert.strictEqual(cA.kmNumber, '8.6');
            assert.strictEqual(cA.kmUnit, ' km');
            assert.ok(/^\d{2}:\d{2}$/.test(cA.arrivalText), 'arrival 24h HH:MM: ' + cA.arrivalText);
            assert.ok(cA.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'clock'; }));
            assert.ok(cA.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'flag'; }));
            // text sizes never below 20 for main numbers/arrival
            const sizes = cA.parts.filter(function (p) { return p.kind === 'text' && p.size >= 20; }).length;
            assert.ok(sizes >= 4);
            // B: drops arrival when A > 400
            const cB = clusterEta.composeEtaRow(Object.assign({}, base, { remainingMinutes: 9999999, remainingKm: 9999999 }), disp, font);
            assert.strictEqual(cB.combo, 'B');
            assert.ok(cB.width <= 400);
            assert.ok(!cB.parts.some(function (p) { return p.kind === 'text' && p.text === cB.arrivalText; }), 'arrival dropped');
            assert.ok(!cB.parts.some(function (p) { return p.kind === 'icon' && p.icon === 'clock'; }));
            assert.ok(cB.kmNumber.length > 0 && cB.parts.some(function (p) { return p.kind === 'text' && p.text === cB.kmNumber; }));
            // C: drops km too when B > 400
            const cC = clusterEta.composeEtaRow(Object.assign({}, base, { remainingMinutes: 123456789, remainingKm: 1234567890 }), disp, font);
            assert.strictEqual(cC.combo, 'C');
            assert.ok(cC.width <= 400);
            assert.ok(!cC.parts.some(function (p) { return p.kind === 'text' && (p.text === cC.kmNumber || p.text === cC.kmUnit); }), 'km dropped');
            assert.ok(!cC.parts.some(function (p) { return p.kind === 'text' && p.text === cC.arrivalText; }), 'arrival dropped');
            assert.ok(cC.parts.some(function (p) { return p.kind === 'text' && p.text === cC.timeText; }), 'time kept');
            // estimate style on: ~ prefixes + unit colour, no accent
            const cEst = clusterEta.composeEtaRow(Object.assign({}, base, { estimate: true }),
                { etaOnCluster: true, etaShowEstimate: true, etaClusterY: 668 }, font);
            assert.strictEqual(cEst.estimate, true);
            assert.ok(cEst.timeText.indexOf('~') === 0);
            assert.ok(cEst.kmNumber.indexOf('~') === 0);
            assert.ok(cEst.arrivalText.indexOf('~') === 0);
            const estText = cEst.parts.filter(function (p) { return p.kind === 'text'; });
            for (const p of estText) assert.deepStrictEqual(p.color, clusterEta.C_UNIT, 'estimate text all #8EA6BF');
            const estArrival = estText.filter(function (p) { return p.text.indexOf('~') === 0 && /:\d\d$/.test(p.text); }).pop();
            assert.ok(estArrival, 'estimate arrival prefixed');
            // estimate flag set but display.etaShowEstimate false -> normal style
            const cNoEst = clusterEta.composeEtaRow(Object.assign({}, base, { estimate: true }),
                { etaOnCluster: true, etaShowEstimate: false, etaClusterY: 668 }, font);
            assert.strictEqual(cNoEst.estimate, false);
            assert.ok(cNoEst.timeText.indexOf('~') < 0);
            // rendered estimate row has no accent orange pixels
            const estRender = clusterEta.renderEtaRow(Object.assign({}, base, { estimate: true }),
                { etaOnCluster: true, etaShowEstimate: true, etaClusterY: 668 }, font);
            const cv = estRender.canvas;
            let orange = 0, unitBlue = 0;
            for (let i = 0; i < cv.data.length; i += 4) {
                const r = cv.data[i], g = cv.data[i + 1], b = cv.data[i + 2], a = cv.data[i + 3];
                if (a > 120 && r > 200 && g > 100 && g < 190 && b < 150 && r - b > 70) orange++;
                if (a > 100 && r < 190 && b > 80 && (g - r) >= 8 && (b - g) >= 8) unitBlue++;
            }
            assert.strictEqual(orange, 0, 'estimate style has no accent orange');
            assert.ok(unitBlue > 100, 'estimate style uses #8EA6BF');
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
        assert.ok(d.renderedKey.indexOf('|1|~|') >= 0, 'estimate style key: ' + d.renderedKey);
        const estBuf = cr.pxCalls[cr.pxCalls.length - 1].buf;
        let orangeEst = 0, blueEst = 0;
        for (let i = 0; i < estBuf.length; i += 4) {
            const r = estBuf[i], g = estBuf[i + 1], b = estBuf[i + 2], a = estBuf[i + 3];
            if (a > 120 && r > 200 && g > 100 && g < 190 && b < 150 && r - b > 70) orangeEst++;
            if (a > 100 && r < 190 && b > 80 && (g - r) >= 8 && (b - g) >= 8) blueEst++;
        }
        assert.strictEqual(orangeEst, 0);
        assert.ok(blueEst > 100, 'estimate rendered row uses #8EA6BF');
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
        assert.strictEqual(diag().renderedKey.indexOf('1|A|'), 0);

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
        // no fixture/basis of '--': all hidden reason strings never produce placeholder text in diagnostics
        ctx.controller.close();
        assert.ok(!/--/.test(JSON.stringify(diag())));

        console.log('PASS: cluster-eta (7-key display, nav gating, visibility/checks/fields, no "--", A/B/C fallback, estimate style, etaClusterY, ready resend, diagnostics)');
    } finally {
        try { fs.rmSync(ctx.tmp, { recursive: true, force: true }); } catch (e) {}
    }
}

main();

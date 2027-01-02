'use strict';

// Phase 2: hud_nav controller tests with an injectable clock and a fake
// cluster-render client (plus a short real-socket smoke test).

const assert = require('assert');
const cp = require('child_process');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const hudNav = require(path.join(CLUSTER, 'hud_nav.js'));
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
        ready: false, quarantine: '', targets: 'hud',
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
            if (o.visible !== undefined) {
                const l = layers.get(ref);
                if (l) l.visible = o.visible;
            }
        },
        drop: function (ref) { drops.push(ref); layers.delete(ref); },
        close: function () {},
    };
    return cr;
}

let mtimeCounter = 1000000;
function writeJson(file, obj) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(obj) + '\n');
    mtimeCounter += 7;
    const t = new Date(mtimeCounter * 1000);
    fs.utimesSync(file, t, t);
}
function writeText(file, text) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, text);
    mtimeCounter += 7;
    const t = new Date(mtimeCounter * 1000);
    fs.utimesSync(file, t, t);
}
function writeClaim(file, doc, mtimeMs) {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(doc) + '\n');
    const t = new Date(mtimeMs);
    fs.utimesSync(file, t, t);
}

function validLanes(now, over) {
    return Object.assign({
        version: 2, profile: 'nav-only', source: 'vision-lanes',
        timestamp: now, updatedAt: now, ageMs: 0, stale: false, active: true,
        state: 'S1', layout: 'full', navActive: true, displayable: true,
        displayReason: 'nav_lane', rejectReason: '', stateConfidence: 0.92,
        confidence: 0.9, confidenceThreshold: 0.65, stableFrames: 2,
        highlightAdopted: true, recommendedLaneIndex: 0, app: 'amap', side: 'LHD',
        roi: { name: 'laneFullCard', x: 6.0, y: 15.5, w: 36.0, h: 15.0 },
        lanes: [
            { info: 'NONE', follows: ['left'], others: [], hi: false },
            { info: 'NONE', follows: ['straight'], others: [], hi: true },
            { info: 'NONE', follows: ['straight'], others: [], hi: false },
            { info: 'LABEL', follows: [], others: [], hi: false },
        ],
        quality: { perimeterMatch: 0.88, fgRatio: 0.07, arrowCount: 4, brightRatio: 0.6, frameStable: 2, geometryOk: true, cellWCV: 0.03, baselineDev: 0.02, highlightContrast: 1.9 },
        mapContext: null,
        frame: { w: 1920, h: 720, format: 'bgra32', seq: 1, captureMs: 180 },
        laneHeld: false, reason: '',
    }, over || {});
}

function navOk(now, over) {
    return Object.assign({
        version: 1, active: true, stale: false, source: 'carwith-amap', timestamp: now,
        maneuver: { type: null, actionCode: 2, modifier: null, modifierCode: 5, roundaboutExit: 0, exitNumber: '' },
        distanceToManeuverMeters: 2000, segmentTotalMeters: 3700,
        remainingDistanceMeters: 5000, remainingTimeSeconds: 600, etaEpochSeconds: null,
        roadName: '东平大道', nextRoadName: '', exitName: '', lanes: [], then: null,
        speedLimit: null, junctionImage: null, raw: {},
    }, over || {});
}

function hasEtaField(obj, trail) {
    trail = trail || '';
    if (obj && typeof obj === 'object') {
        const keys = Object.keys(obj);
        for (const k of keys) {
            if (/^(eta|etaText|etaOnCluster|etaShowEstimate|etaClusterY|remainingMinutes|remainingKm|etaEpochSecond)$/.test(k)) return trail + k;
            const hit = hasEtaField(obj[k], trail + k + '.');
            if (hit) return hit;
        }
    }
    return '';
}

function setup() {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-hud-svc-'));
    const dirs = {
        tmp: tmp,
        runtime: path.join(tmp, 'run'),
        claims: path.join(tmp, 'claims'),
    };
    fs.mkdirSync(dirs.runtime, { recursive: true });
    fs.mkdirSync(dirs.claims, { recursive: true });
    const files = {
        nav: path.join(dirs.runtime, 'nav.json'),
        display: path.join(dirs.runtime, 'display.json'),
        lanes: path.join(dirs.runtime, 'lanes.json'),
        vehicle: path.join(dirs.runtime, 'vehicle.json'),
        mapOverride: path.join(tmp, 'hud-maneuver-map.json'),
        tuning: path.join(tmp, 'hud-tuning.json'),
        icon: path.join(dirs.runtime, 'nav-icon.png'),
        iconJpg: path.join(dirs.runtime, 'nav-icon.jpg'),
        status: path.join(tmp, 'status.txt'),
        hud: path.join(dirs.runtime, 'hud.json'),
    };
    const args = {
        nav: files.nav, displaySettings: files.display, lanes: files.lanes, vehicle: files.vehicle,
        map: path.join(CLUSTER, 'hud_maneuver_map.json'), mapOverride: files.mapOverride,
        tuning: files.tuning, icon: files.icon, iconJpg: files.iconJpg, socket: '',
        status: files.status, claims: dirs.claims, runtimeDir: dirs.runtime,
        dumpDir: '', noHud: false, fixture: '',
    };
    const clock = { now: 2000000000000 };
    writeJson(files.display, { version: 1, media: true, panel: true, xviewY: 22, hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true, etaOnCluster: true, etaShowEstimate: false, etaClusterY: 668 });
    writeJson(files.nav, navOk(clock.now - 500, { active: false }));
    writeJson(files.vehicle, { speedKmh: 60, updatedAt: clock.now - 100 });
    writeText(files.status, 'target hud state=shown holder=carwith_hud size=800x480\n');
    writeJson(files.mapOverride, { codes: { '5': 'left', '6': 'right' } });
    const cr = makeFakeCr();
    const controller = hudNav.createHudController({ args: args, cr: cr, clock: function () { return clock.now; }, font: font });
    cr.emit('ready');
    function hud() { return JSON.parse(fs.readFileSync(files.hud, 'utf8')); }
    function claim() {
        try { return JSON.parse(fs.readFileSync(path.join(dirs.claims, 'carwith_hud'), 'utf8')); } catch (e) { return null; }
    }
    return { tmp: tmp, dirs: dirs, files: files, args: args, clock: clock, cr: cr, controller: controller, hud: hud, claim: claim };
}

async function main() {
    const ctx = setup();
    try {
        const { clock, cr, controller, hud, files, dirs } = ctx;
        let now = clock.now;
        function advance(ms) { now += ms; clock.now = now; }
        function writeDisplay(over) {
            writeJson(files.display, Object.assign({ version: 1, media: true, panel: true, xviewY: 22, hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true }, over || {}));
        }
        function refreshNav(over) {
            const v = navOk(now - 300, over);
            writeJson(files.nav, v);
            writeJson(files.vehicle, { speedKmh: 60, updatedAt: now - 100 });
            return v;
        }
        function refreshLanes(over) {
            writeJson(files.lanes, validLanes(now - 100, over));
        }

        // A. disabled (display.hud=false)
        writeDisplay({ hud: false });
        controller.step(now);
        let h = hud();
        assert.strictEqual(h.version, 2);
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'disabled');
        assert.strictEqual(h.visible, false);
        assert.strictEqual(h.configHud, false);
        assert.strictEqual(cr.layers.size, 0, 'no layers built when disabled');
        assert.strictEqual(ctx.claim().held, false);
        assert.strictEqual(hasEtaField(h), '', 'hud.json must not contain ETA fields');

        // B. enabled, nav inactive -> hidden nav_inactive
        writeDisplay();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'nav_inactive');
        assert.strictEqual(h.visible, false);

        // C. nav active: 2 consecutive polls (120ms apart) required
        refreshNav();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'nav_inactive', 'first positive poll not yet confirmed');
        assert.strictEqual(h.nav.confirmed, false);
        advance(120);
        refreshNav(); // keep timestamp fresh
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'nav');
        assert.strictEqual(h.rejectReason, '');
        assert.strictEqual(h.visible, true);
        assert.strictEqual(h.nav.confirmed, true);
        // no lanes -> roadName present -> L2 (full)
        assert.strictEqual(h.layout, 'L2');
        assert.strictEqual(h.profile, 'full');
        assert.strictEqual(h.profileSource, 'auto-full');
        assert.strictEqual(h.maneuverPlan.stage, 'approach');
        assert.strictEqual(h.maneuverPlan.displayKind, 'straight');
        assert.strictEqual(h.maneuverPlan.goalHint.kind, 'left');
        assert.strictEqual(h.maneuverPlan.hintSource, 'goalHint');
        assert.strictEqual(cr.layers.size, 1, 'full layers: main only (banner removed in v0.11.4)');
        for (const l of cr.layers.values()) {
            assert.strictEqual(l.target, 'hud');
            assert.strictEqual(l.klass, 'overlay');
            assert.strictEqual(l.contend, false);
            assert.strictEqual(l.iw, l.w);
            assert.strictEqual(l.ih, l.h);
            assert.strictEqual(l.exclusive, undefined, 'no exclusive');
            assert.strictEqual(l.yield, undefined, 'no yield:0');
            assert.strictEqual(l.guide_hold, undefined);
            assert.strictEqual(l.prewarm, undefined);
            assert.strictEqual(l.preload, undefined);
            assert.strictEqual(l.visible, true, 'shown after ready');
        }
        assert.ok(!Array.from(cr.layers.values()).some(function (l) { return l.z === 20; }), 'no banner layer (removed)');
        assert.ok(Array.from(cr.layers.values()).some(function (l) { return l.z === 21 && l.x === 408 && l.y === 140 && l.w === 268 && l.h === 240; }), 'main layer');
        assert.strictEqual(cr.pxCalls.length, 1, 'one full main upload on first show');
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].rects, null, 'first upload is a full frame');
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].bytes, 268 * 240 * 4);
        // v0.11.4: banner removed from hud.json; upload diagnostics present
        assert.strictEqual(h.layers.banner, false, 'hud.json.layers.banner always false');
        assert.strictEqual(h.layers.main, true);
        assert.strictEqual(h.upload.full, 1);
        assert.strictEqual(h.upload.partial, 0);
        assert.strictEqual(h.upload.partialFailed, 0);
        assert.strictEqual(h.upload.none, 0);
        assert.deepStrictEqual(h.upload.byLayer.main, { writes: 1, bytes: 268 * 240 * 4 });
        assert.deepStrictEqual(h.upload.byLayer.banner, { writes: 0, bytes: 0 });
        assert.strictEqual(h.upload.lastMode, 'full');
        assert.strictEqual(h.upload.lastReason, 'need_full');
        assert.strictEqual(h.maneuverPlan.displayLabel, '直行');
        assert.strictEqual(h.maneuverPlan.actionLabel, '左转');
        assert.strictEqual(h.maneuverPlan.roadNameValid, '东平大道');
        assert.strictEqual(h.maneuverPlan.hintText, '随后 左转 东平大道');
        assert.deepStrictEqual(ctx.claim(), { held: true, at: now });
        assert.ok(h.renderedKey.length > 10);
        assert.strictEqual(hasEtaField(h), '');
        // Diagnostics fields: status block, ready/targets/hudSize/fontLoaded/stageEvaluated/iconL0.
        assert.ok(h.status && typeof h.status === 'object');
        assert.strictEqual(h.status.path, files.status);
        assert.strictEqual(h.status.present, true);
        assert.ok(h.status.bytes > 0);
        assert.ok(h.status.mtimeMs > 0);
        assert.strictEqual(h.status.available, true);
        assert.strictEqual(h.status.parseMode, 'strict');
        assert.strictEqual(h.status.guidance, false);
        assert.strictEqual(h.status.popup, false);
        assert.strictEqual(h.status.panelFallback, false);
        assert.ok(h.status.matches && Array.isArray(h.status.matches.guidance));
        assert.ok(Array.isArray(h.status.mentions));
        assert.strictEqual(h.status.statusUnavailableMs, 0);
        assert.strictEqual(h.ready, true);
        assert.strictEqual(h.targets, 'hud');
        assert.strictEqual(typeof h.hudSize, 'string');
        assert.strictEqual(h.fontLoaded, true);
        assert.strictEqual(h.stageEvaluated, true);
        assert.ok(h.iconL0 && typeof h.iconL0 === 'object');
        for (const k of ['usable', 'sig', 'sha1', 'mtimeMs', 'navTs', 'bytes', 'decodedW', 'decodedH']) {
            assert.ok(Object.prototype.hasOwnProperty.call(h.iconL0, k), 'iconL0.' + k);
        }
        assert.strictEqual(h.iconL0.sha1, '');

        // D. valid lanes -> L1, full upload because lanesSig changes
        refreshLanes();
        advance(120);
        refreshNav();
        const framesBeforeL1 = cr.pxCalls.length;
        controller.step(now);
        h = hud();
        assert.strictEqual(h.layout, 'L1');
        assert.strictEqual(h.nav.lanesValid, true);
        assert.strictEqual(h.displayReason, 'nav_lane');
        const framesAfterL1 = cr.pxCalls.length;
        assert.strictEqual(framesAfterL1, framesBeforeL1 + 1, 'one full main frame after lane sig change');
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].rects, null, 'lane sig change -> full');
        // E. distance-only change -> partial upload with exact dirty rects
        advance(120);
        refreshNav({ distanceToManeuverMeters: 1500 });
        refreshLanes();
        const framesBeforePartial = cr.pxCalls.length;
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, framesBeforePartial + 1, 'one dirty-rect upload for main layer only');
        const lastPx = cr.pxCalls[cr.pxCalls.length - 1];
        assert.deepStrictEqual(lastPx.rects, [{ x: 120, y: 12, w: 144, h: 79 }, { x: 130, y: 110, w: 128, h: 12 }]);
        assert.strictEqual(lastPx.bytes, (144 * 79 + 128 * 12) * 4, 'packed dirty rect bytes');
        h = hud();
        assert.strictEqual(h.upload.lastFrameBytes, lastPx.bytes);
        assert.strictEqual(h.upload.lastMode, 'partial');
        assert.strictEqual(h.upload.lastReason, 'partial');
        assert.strictEqual(h.upload.partial, 1);
        assert.strictEqual(h.upload.full, 2, 'initial + lane-sig full; no extra full resend for partial');
        assert.strictEqual(h.upload.partialFailed, 0);
        assert.deepStrictEqual(h.upload.byLayer.main, { writes: 3, bytes: 2 * 268 * 240 * 4 + lastPx.bytes });
        assert.deepStrictEqual(h.upload.byLayer.banner, { writes: 0, bytes: 0 });
        assert.strictEqual(h.maneuverPlan.stage, 'approach');
        // E2. second consecutive distance-only change -> partial again, no full
        advance(120);
        refreshNav({ distanceToManeuverMeters: 1200 });
        refreshLanes();
        const framesBeforePartial2 = cr.pxCalls.length;
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, framesBeforePartial2 + 1, 'second distance change stays partial');
        const lastPx2 = cr.pxCalls[cr.pxCalls.length - 1];
        assert.deepStrictEqual(lastPx2.rects, lastPx.rects, 'same small dirty rects on the second partial');
        assert.strictEqual(lastPx2.bytes, lastPx.bytes, 'second frame is not a full layer resend');
        h = hud();
        assert.strictEqual(h.upload.partial, 2);
        assert.strictEqual(h.upload.full, 2);
        // F. no change -> zero redraw (counted as none)
        const framesNoop = cr.pxCalls.length;
        advance(120);
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, framesNoop, 'visualKey unchanged -> no upload');
        h = hud();
        assert.strictEqual(h.upload.none, 1);
        assert.strictEqual(h.upload.lastMode, 'none');
        // G. lanes invalid -> L2 full
        refreshLanes({ displayable: false });
        advance(120);
        refreshNav();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.layout, 'L2');
        assert.strictEqual(h.nav.lanesValid, false);
        assert.strictEqual(h.nav.lanesReason, 'not_displayable');
        assert.strictEqual(cr.pxCalls.length, framesNoop + 1, 'layout change full layer upload');
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].rects, null);
        h = hud();
        assert.strictEqual(h.upload.full, 3);

        // H. yield: status stock guidance -> hidden + release claim; recover -> show
        writeText(files.status, 'slot 0x323 state 1 content 0x01000201 map 2\n');
        advance(120);
        refreshNav();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'stock_guidance');
        assert.strictEqual(h.visible, false);
        assert.strictEqual(ctx.claim().held, false);
        assert.strictEqual(h.status.guidance, true);
        assert.strictEqual(h.status.parseMode, 'strict');
        assert.strictEqual(h.status.matches.guidance.length, 1);
        assert.strictEqual(h.status.matches.guidance[0].slot, '0x323');
        assert.strictEqual(h.status.matches.guidance[0].state, '1');
        assert.strictEqual(h.status.matches.guidance[0].map, 2);
        assert.strictEqual(h.status.matches.guidance[0].content, '0x01000201');
        assert.strictEqual(h.stageEvaluated, false, 'yield path does not run the stage machine');
        for (const l of cr.layers.values()) assert.strictEqual(l.visible, false, 'all layers hidden on yield');
        // multiple hides do not rewrite claim every poll
        const claimAt = ctx.claim().at;
        advance(120);
        controller.step(now);
        assert.strictEqual(ctx.claim().at, claimAt, 'no claim touch while yielded');
        // recover
        writeText(files.status, 'target hud state=shown holder=carwith_hud\n');
        advance(120);
        refreshNav();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'nav');
        assert.strictEqual(h.visible, true);
        assert.strictEqual(ctx.claim().held, true);
        assert.strictEqual(h.yieldReason, '');
        assert.strictEqual(h.status.guidance, false);
        for (const l of cr.layers.values()) assert.strictEqual(l.visible, true);
        // H1b. hide -> show: first frame of the re-shown layout (lanes valid ->
        // L1) is a complete layer upload; subsequent distance-only changes
        // return to the small partial path without a full resend.
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.layout, 'L1');
        assert.strictEqual(h.upload.lastMode, 'full', 'first frame after hide->show is full');
        const afterShowCalls = cr.pxCalls.length;
        const partialBeforeShow = h.upload.partial;
        const fullBeforeShow = h.upload.full;
        advance(120);
        refreshNav({ distanceToManeuverMeters: 1800 });
        refreshLanes();
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, afterShowCalls + 1, 'post-show distance change is partial only');
        const postShowPx = cr.pxCalls[cr.pxCalls.length - 1];
        assert.deepStrictEqual(postShowPx.rects, [{ x: 120, y: 12, w: 144, h: 79 }, { x: 130, y: 110, w: 128, h: 12 }]);
        h = hud();
        assert.strictEqual(h.upload.partial, partialBeforeShow + 1);
        assert.strictEqual(h.upload.full, fullBeforeShow, 'no full resend on post-show partial');
        assert.strictEqual(h.upload.lastMode, 'partial');
        // second distance-only change after re-show: still partial, no full resend
        const fullBeforeSecond = h.upload.full;
        advance(120);
        refreshNav({ distanceToManeuverMeters: 1600 });
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.upload.partial, partialBeforeShow + 2);
        assert.strictEqual(h.upload.full, fullBeforeSecond);
        refreshNav();
        refreshLanes();
        // H2. false-positive status lines must NOT hide the HUD (real status.txt case)
        writeText(files.status, 'scene list: 0x01000200 parked\npanel_fallback_scene_id=0x01000400\ncontent 0x01000200 map 0 state 0\n');
        advance(120);
        refreshNav();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'nav', 'false-positive status must keep HUD visible');
        assert.strictEqual(h.yieldReason, '');
        assert.strictEqual(h.status.guidance, false);
        assert.strictEqual(h.status.popup, false);
        assert.strictEqual(h.status.panelFallback, false);
        assert.strictEqual(h.status.parseMode, 'strict');
        assert.ok(h.status.mentions.length >= 2, 'mentions record code-only lines');
        writeText(files.status, 'target hud state=shown\n');
        advance(120);
        refreshNav();
        controller.step(now);
        // popup (structured strict form)
        writeText(files.status, 'slot 0x323 state 1 alert 0x321\n');
        advance(120);
        refreshNav();
        controller.step(now);
        assert.strictEqual(hud().rejectReason, 'stock_popup');
        // panel fallback
        writeText(files.status, 'target panel fallback scene 0x01000400\n');
        advance(120);
        refreshNav();
        controller.step(now);
        assert.strictEqual(hud().rejectReason, 'panel_fallback');

        // I. other app claim
        writeText(files.status, 'target hud state=shown\n');
        writeClaim(path.join(dirs.claims, 'other_app'), { held: true, at: now }, now - 100);
        advance(120);
        refreshNav();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'other_app_claim');
        assert.strictEqual(h.claim.held, false);
        assert.deepStrictEqual(h.claim.others, ['other_app']);
        fs.unlinkSync(path.join(dirs.claims, 'other_app'));

        // J. status missing > 5s -> status_unavailable; requireStatus=false via tuning disables it
        fs.unlinkSync(files.status);
        advance(120);
        refreshNav();
        controller.step(now);
        assert.strictEqual(hud().mode, 'nav', 'missing status <5s still shows');
        advance(5100);
        refreshNav();
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'status_unavailable');
        assert.strictEqual(h.status.present, false);
        assert.strictEqual(h.status.available, false);
        assert.ok(h.status.statusUnavailableMs > 5000, 'statusUnavailableMs exposed');
        writeJson(files.tuning, { requireStatus: false });
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        assert.strictEqual(hud().mode, 'nav', 'requireStatus=false from hud-tuning.json');
        fs.unlinkSync(files.tuning);
        writeText(files.status, 'target hud state=shown\n');
        // J2. hud-tuning.json statusParse=legacy restores the old token scan
        writeJson(files.tuning, { statusParse: 'legacy' });
        writeText(files.status, 'scene list: 0x01000200 parked\n');
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden', 'legacy scan yields on bare guidance token');
        assert.strictEqual(h.rejectReason, 'stock_guidance');
        assert.strictEqual(h.status.parseMode, 'legacy');
        writeJson(files.tuning, { statusParse: 'strict' });
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'nav', 'strict scan ignores the parked scene list');
        assert.strictEqual(h.status.parseMode, 'strict');
        assert.strictEqual(h.status.guidance, false);
        fs.unlinkSync(files.tuning);
        writeText(files.status, 'target hud state=shown\n');
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);

        // K. non-nav: actionCode=3 hides on the next poll, releases claim, no hold
        advance(120);
        refreshNav({ maneuver: { actionCode: 3, modifierCode: 5, roundaboutExit: 0 } });
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'nav_inactive');
        assert.strictEqual(h.visible, false);
        assert.strictEqual(h.claim.held, false);
        assert.strictEqual(ctx.claim().held, false);
        // active=true with actionCode=null is also non-nav
        advance(120);
        refreshNav({ maneuver: { actionCode: null, modifierCode: 5, roundaboutExit: 0 } });
        controller.step(now);
        assert.strictEqual(hud().rejectReason, 'nav_inactive');
        // stale=true -> stale_failsafe
        advance(120);
        refreshNav({ stale: true });
        controller.step(now);
        assert.strictEqual(hud().rejectReason, 'stale_failsafe');
        // old timestamp > 7000ms -> stale_failsafe
        advance(120);
        const old = navOk(now - 8000);
        writeJson(files.nav, old);
        controller.step(now);
        assert.strictEqual(hud().rejectReason, 'stale_failsafe');
        // missing nav -> nav_inactive
        fs.unlinkSync(files.nav);
        advance(120);
        controller.step(now);
        assert.strictEqual(hud().rejectReason, 'nav_inactive');
        // corrupt nav JSON -> nav_inactive
        writeText(files.nav, '{not json');
        advance(120);
        controller.step(now);
        assert.strictEqual(hud().rejectReason, 'nav_inactive');

        // restore nav -> needs 2 polls again
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        assert.strictEqual(hud().mode, 'hidden', 're-confirm after interruption');
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        assert.strictEqual(hud().mode, 'nav');
        assert.strictEqual(hud().layout, 'L1');

        // L. profile switch full -> half: drop old layers, build main_h, full frame
        const dropsBefore = cr.drops.length;
        writeDisplay({ hudProfile: 'half' });
        advance(120);
        refreshNav();
        refreshLanes({ state: 'S3', layout: 'split' });
        const framesBeforeHalf = cr.pxCalls.length;
        controller.step(now);
        h = hud();
        assert.strictEqual(h.profile, 'half');
        assert.strictEqual(h.profileSource, 'manual-half');
        assert.strictEqual(h.layout, 'L1h');
        assert.ok(cr.drops.length > dropsBefore, 'old layers dropped on profile switch');
        assert.strictEqual(cr.layers.size, 1, 'half only builds main_h');
        const halfLayer = Array.from(cr.layers.values())[0];
        assert.strictEqual(halfLayer.z, 21);
        assert.strictEqual(halfLayer.x, 440);
        assert.strictEqual(halfLayer.y, 212);
        assert.strictEqual(halfLayer.w, 208);
        assert.strictEqual(halfLayer.h, 170);
        assert.strictEqual(halfLayer.visible, true);
        assert.strictEqual(cr.pxCalls.length, framesBeforeHalf + 1);
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].rects, null, 'full frame after profile switch');
        // half distance-only change -> half dirty rects
        advance(120);
        refreshNav({ distanceToManeuverMeters: 1200 });
        refreshLanes({ state: 'S3', layout: 'split' });
        controller.step(now);
        const halfPx = cr.pxCalls[cr.pxCalls.length - 1];
        assert.deepStrictEqual(halfPx.rects, [{ x: 64, y: 10, w: 144, h: 69 }, { x: 92, y: 92, w: 108, h: 12 }]);
        // half lanes invalid -> L2h
        refreshLanes({ displayable: false, state: 'S3', layout: 'split' });
        advance(120);
        refreshNav({ distanceToManeuverMeters: 1200 });
        controller.step(now);
        assert.strictEqual(hud().layout, 'L2h');
        // half with no roadName & no hint -> L3h: goalHint is null only in action; latch action.
        // A blank roadName does not overwrite an already accepted road name in the same
        // maneuver, so start a fresh maneuver (new segmentTotal) with roadName ''.
        advance(120);
        refreshNav({ roadName: '', segmentTotalMeters: 3701, distanceToManeuverMeters: 200 });
        controller.step(now);
        h = hud();
        assert.strictEqual(h.maneuverPlan.stage, 'action');
        assert.strictEqual(h.maneuverPlan.goalHint, null);
        assert.strictEqual(h.maneuverPlan.hintSource, '');
        assert.strictEqual(h.layout, 'L3h');
        assert.strictEqual(cr.layers.size, 1, 'half L3h keeps main_h only');
        // switch back to full L3 (no banner layer built)
        writeDisplay();
        advance(120);
        refreshNav({ roadName: '', segmentTotalMeters: 3701, distanceToManeuverMeters: 200 });
        controller.step(now);
        h = hud();
        assert.strictEqual(h.layout, 'L3');
        assert.strictEqual(cr.layers.size, 1, 'full L3 does not build banner/then');
        assert.strictEqual(Array.from(cr.layers.values())[0].w, 268);

        // M. target events: waiting -> WAIT (no redraw, claim held); >5000ms -> hidden + release
        // First return to L1 with lanes and roadName so content is stable
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        assert.strictEqual(hud().layout, 'L1');
        const framesBeforeWait = cr.pxCalls.length;
        cr.emit('target', 'hud', 'waiting', 'other', 'popup');
        advance(120);
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'wait');
        assert.strictEqual(h.visible, false);
        assert.strictEqual(h.target.state, 'waiting');
        assert.strictEqual(h.claim.held, true);
        assert.strictEqual(cr.pxCalls.length, framesBeforeWait, 'WAIT does not redraw');
        advance(3000);
        refreshNav();
        refreshLanes();
        controller.step(now);
        assert.strictEqual(hud().mode, 'wait', 'WAIT kept under 5s');
        advance(2500);
        refreshNav();
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'target_transient_timeout');
        assert.strictEqual(h.claim.held, false);
        for (const l of cr.layers.values()) assert.strictEqual(l.visible, false);
        // shown again -> SHOW
        cr.emit('target', 'hud', 'shown', 'carwith_hud');
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'nav');
        assert.strictEqual(h.visible, true);
        assert.strictEqual(h.target.state, 'shown');

        // N. ready resend: reconnect triggers full frame re-upload even if visualKey unchanged
        const framesBeforeReady = cr.pxCalls.length;
        controller.ready = false;
        cr.emit('ready');
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        assert.strictEqual(cr.pxCalls.length, framesBeforeReady + 1, 'ready resends the full main frame');
        assert.strictEqual(cr.pxCalls[cr.pxCalls.length - 1].rects, null);
        h = hud();
        assert.strictEqual(h.upload.lastMode, 'full');
        assert.strictEqual(h.upload.lastReason, 'need_full');

        // O. quarantine -> hidden quarantine
        cr.emit('quarantine', 'loss_guard');
        advance(120);
        refreshNav();
        refreshLanes();
        controller.step(now);
        h = hud();
        assert.strictEqual(h.mode, 'hidden');
        assert.strictEqual(h.rejectReason, 'quarantine');
        assert.strictEqual(h.yieldReason, 'quarantine');
        assert.strictEqual(h.target.quarantine, 'loss_guard');
        assert.strictEqual(h.claim.held, false);

        // P. close releases claim
        controller.close();
        assert.strictEqual(ctx.claim().held, false);

        // Q. freshness: lanes older than lanesMaxAgeMs (14000 default) -> L2; timestamp conditions
        const ctx2 = setup();
        try {
            const c2 = ctx2.controller;
            let n2 = ctx2.clock.now;
            writeJson(ctx2.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeJson(ctx2.files.nav, navOk(n2 - 200));
            writeJson(ctx2.files.vehicle, { speedKmh: 60, updatedAt: n2 - 100 });
            writeText(ctx2.files.status, 'target hud state=shown\n');
            writeJson(ctx2.files.lanes, validLanes(n2 - 100, { state: 'S2' })); // wrong state for nav
            c2.step(n2); c2.step(n2 + 120);
            let h2 = ctx2.hud();
            assert.strictEqual(h2.mode, 'nav');
            assert.strictEqual(h2.layout, 'L2', 'S2 lanes rejected while navigating');
            assert.strictEqual(h2.nav.lanesReason, 'state');
            // v0.11.5: default lanesMaxAgeMs is 14000; 8.5 s old lanes are still valid (L1)
            writeJson(ctx2.files.lanes, validLanes(n2 + 240 - 8500));
            writeJson(ctx2.files.nav, navOk(n2 + 240 - 200));
            c2.step(n2 + 240);
            h2 = ctx2.hud();
            assert.strictEqual(h2.layout, 'L1', '8.5 s old lanes accepted by 14 s default');
            // stale lanes > 14000 ms (lanesMaxAgeMs default)
            writeJson(ctx2.files.lanes, validLanes(n2 + 360 - 14500));
            writeJson(ctx2.files.nav, navOk(n2 + 360 - 200));
            c2.step(n2 + 360);
            h2 = ctx2.hud();
            assert.strictEqual(h2.layout, 'L2');
            assert.strictEqual(h2.nav.lanesReason, 'stale');
            // the next checks use their own wall-clock slots (n2 + 480, 600, ...)
            // navActive mismatch
            writeJson(ctx2.files.lanes, validLanes(n2 + 480 - 50, { navActive: false }));
            writeJson(ctx2.files.nav, navOk(n2 + 480 - 200));
            c2.step(n2 + 480);
            assert.strictEqual(ctx2.hud().nav.lanesReason, 'nav_active');
            // rejectReason non-empty
            writeJson(ctx2.files.lanes, validLanes(n2 + 600 - 50, { rejectReason: 'something' }));
            writeJson(ctx2.files.nav, navOk(n2 + 600 - 200));
            c2.step(n2 + 600);
            assert.strictEqual(ctx2.hud().nav.lanesReason, 'reject');
            // displayReason wrong
            writeJson(ctx2.files.lanes, validLanes(n2 + 720 - 50, { displayReason: 'non_nav_lane' }));
            writeJson(ctx2.files.nav, navOk(n2 + 720 - 200));
            c2.step(n2 + 720);
            assert.strictEqual(ctx2.hud().nav.lanesReason, 'display_reason');
            // hudShowLanes=false disables lanes
            writeJson(ctx2.files.lanes, validLanes(n2 + 840 - 50));
            writeJson(ctx2.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: false, hudGoalHint: true });
            writeJson(ctx2.files.nav, navOk(n2 + 840 - 200));
            c2.step(n2 + 840);
            assert.strictEqual(ctx2.hud().nav.lanesReason, 'lanes_disabled');
            assert.strictEqual(ctx2.hud().layout, 'L2');
            // invalid lanes schema (bad info / empty)
            writeJson(ctx2.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeJson(ctx2.files.lanes, validLanes(n2 + 960 - 50, { lanes: [] }));
            writeJson(ctx2.files.nav, navOk(n2 + 960 - 200));
            c2.step(n2 + 960);
            assert.strictEqual(ctx2.hud().nav.lanesReason, 'schema');
            // hudGoalHint=false -> approach has no goalHint -> hintSource roadName
            writeJson(ctx2.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: false });
            writeJson(ctx2.files.nav, navOk(n2 + 1080 - 200, { maneuver: { actionCode: 2, modifierCode: 5 }, distanceToManeuverMeters: 2000 }));
            c2.step(n2 + 1080);
            h2 = ctx2.hud();
            assert.strictEqual(h2.maneuverPlan.goalHint, null);
            assert.strictEqual(h2.maneuverPlan.hintSource, 'roadName');
            // nav surfaced without lanes and no road name -> L3 through controller
            // (new maneuver with segmentTotalMeters=3702 so the blank roadName is accepted)
            writeJson(ctx2.files.nav, navOk(n2 + 1200 - 200, { roadName: '', segmentTotalMeters: 3702, maneuver: { actionCode: 2, modifierCode: 5 }, distanceToManeuverMeters: 100 }));
            writeJson(ctx2.files.vehicle, { speedKmh: 60, updatedAt: n2 + 1200 - 100 });
            c2.step(n2 + 1200);
            assert.strictEqual(ctx2.hud().layout, 'L3');
            c2.close();
        } finally {
            try { fs.rmSync(ctx2.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // R. --no-hud -> disabled
        const ctx3 = setup();
        try {
            ctx3.args.noHud = true;
            const c3 = hudNav.createHudController({ args: ctx3.args, cr: ctx3.cr, clock: function () { return ctx3.clock.now; }, font: font });
            ctx3.cr.emit('ready');
            c3.step(ctx3.clock.now);
            assert.strictEqual(ctx3.hud().rejectReason, 'disabled');
            assert.strictEqual(ctx3.hud().enabled, false);
            c3.close();
        } finally {
            try { fs.rmSync(ctx3.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // S. priority 2: targets missing hud -> hud_unavailable; wrong size -> hud_wrong_size
        for (const scenario of [
            { name: 'hud_unavailable', opts: { targets: 'map panel' } },
            { name: 'hud_wrong_size', opts: { targets: 'hud', hudSize: { w: 480, h: 240 } } },
        ]) {
            const c = setup();
            try {
                const cc = hudNav.createHudController({
                    args: c.args, cr: c.cr, clock: function () { return c.clock.now; }, font: font,
                    targets: scenario.opts.targets, hudSize: scenario.opts.hudSize,
                });
                c.cr.targets = scenario.opts.targets;
                c.cr.emit('ready');
                writeJson(c.files.nav, navOk(c.clock.now - 200));
                cc.step(c.clock.now);
                cc.step(c.clock.now + 120);
                const hh = c.hud();
                assert.strictEqual(hh.mode, 'hidden');
                assert.strictEqual(hh.rejectReason, scenario.name);
                assert.strictEqual(c.cr.layers.size, 0, 'no layer creation when target blocked');
                assert.strictEqual(hh.claim.held, false);
                cc.close();
            } finally {
                try { fs.rmSync(c.tmp, { recursive: true, force: true }); } catch (e) {}
            }
        }

        // T. corruption handling: hud.json write target dir is enough; icon L0 decode
        // (unknown kind + fresh PNG icon)
        const ctx4 = setup();
        try {
            const c4 = ctx4.controller;
            let n4 = ctx4.clock.now;
            writeJson(ctx4.files.nav, navOk(n4 - 200, { maneuver: { actionCode: 2, modifierCode: 3 }, roadName: '路口', junctionImage: { mime: 'image/png', bytes: 100 } }));
            writeJson(ctx4.files.vehicle, { speedKmh: 60, updatedAt: n4 - 100 });
            const cvIcon = new (require(path.join(CLUSTER, 'hud_util.js')).HudCanvas)(64, 64);
            cvIcon.fillRect(8, 8, 48, 48, [0, 200, 60, 255]);
            fs.writeFileSync(ctx4.files.icon, require(path.join(CLUSTER, 'hud_util.js')).encodePng(cvIcon));
            const ti = new Date(n4 - 200 + 50);
            fs.utimesSync(ctx4.files.icon, ti, ti);
            c4.step(n4); c4.step(n4 + 120);
            const h4 = ctx4.hud();
            assert.strictEqual(h4.mode, 'nav');
            assert.strictEqual(h4.nav.kind, 'unknown');
            assert.ok(h4.renderedKey.indexOf('L0:') >= 0, 'unknown uses L0 icon when fresh and >=64x64');
            // stale icon (older than nav timestamp) -> L1 fallback
            const old = new Date(n4 + 120 - 5000);
            fs.utimesSync(ctx4.files.icon, old, old);
            writeJson(ctx4.files.nav, navOk(n4 + 120 - 100, { maneuver: { actionCode: 2, modifierCode: 3 }, roadName: '路口', junctionImage: { mime: 'image/png', bytes: 100 } }));
            c4.step(n4 + 240);
            assert.ok(ctx4.hud().renderedKey.indexOf('L0:') < 0, 'stale icon falls back to L1');
            c4.close();
        } finally {
            try { fs.rmSync(ctx4.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // Z. v0.11.5 icon content sha1: content-addressed freshness + partial uploads
        const ctxZ = setup();
        try {
            const cZ = ctxZ.controller;
            const nZ = ctxZ.clock.now;
            const crypto = require('crypto');
            const utilZ = require(path.join(CLUSTER, 'hud_util.js'));
            const mkIcon = function (r, g, b) {
                const cv = new utilZ.HudCanvas(64, 64);
                cv.fillRect(8, 8, 56, 56, [r, g, b, 255]);
                return utilZ.encodePng(cv);
            };
            const pngA = mkIcon(0, 200, 60);
            const shaA = crypto.createHash('sha1').update(pngA).digest('hex');
            fs.writeFileSync(ctxZ.files.icon, pngA);
            // deliberately stale mtime: sha1 freshness must not rely on mtime
            const oldT = new Date(nZ - 120000);
            fs.utimesSync(ctxZ.files.icon, oldT, oldT);
            const navZ = function (dist, img) {
                return navOk(nZ - 200, {
                    maneuver: { actionCode: 2, modifierCode: 3, roundaboutExit: 0 },
                    roadName: '路口', distanceToManeuverMeters: dist, junctionImage: img,
                });
            };
            const imgA = { mime: 'image/png', bytes: pngA.length, sha1: shaA };
            writeJson(ctxZ.files.nav, navZ(200, imgA));
            writeJson(ctxZ.files.vehicle, { speedKmh: 60, updatedAt: nZ - 100 });
            writeJson(ctxZ.files.lanes, validLanes(nZ - 100));
            cZ.step(nZ); cZ.step(nZ + 120);
            let hZ = ctxZ.hud();
            assert.strictEqual(hZ.mode, 'nav');
            assert.strictEqual(hZ.layout, 'L1');
            assert.strictEqual(hZ.iconL0.usable, true, 'sha1-matched icon usable even with old mtime');
            assert.strictEqual(hZ.iconL0.sha1, shaA);
            assert.strictEqual(hZ.iconL0.sig, 'L0:' + shaA + '|' + pngA.length);
            assert.ok(hZ.renderedKey.indexOf('L0:' + shaA) >= 0, 'unknown action uses sha L0 icon');
            assert.strictEqual(hZ.upload.lastMode, 'full');
            const sigBefore = hZ.iconL0.sig;
            const partialBefore = hZ.upload.partial;
            const fullBefore = hZ.upload.full;
            // same content, refreshed mtime, distance changes -> icon sig unchanged + partial upload
            const newT = new Date(nZ + 130);
            fs.utimesSync(ctxZ.files.icon, newT, newT);
            writeJson(ctxZ.files.lanes, validLanes(nZ + 130));
            writeJson(ctxZ.files.nav, navZ(150, imgA));
            cZ.step(nZ + 240);
            hZ = ctxZ.hud();
            assert.strictEqual(hZ.iconL0.sig, sigBefore, 'same content sha -> same icon sig despite new mtime');
            assert.strictEqual(hZ.iconL0.usable, true);
            assert.strictEqual(hZ.upload.partial, partialBefore + 1, 'distance change with same icon -> partial');
            assert.strictEqual(hZ.upload.full, fullBefore, 'no full frame on distance-only change');
            assert.strictEqual(hZ.upload.lastMode, 'partial');
            const lastPx = ctxZ.cr.pxCalls[ctxZ.cr.pxCalls.length - 1];
            assert.ok(Array.isArray(lastPx.rects) && lastPx.rects.length >= 1, 'partial upload uses dirty rects');
            assert.ok(lastPx.bytes < 268 * 240 * 4, 'partial frame smaller than full layer');
            // repeated identical nav sample with unchanged icon: icon sig stays, no full resend
            writeJson(ctxZ.files.lanes, validLanes(nZ + 250));
            writeJson(ctxZ.files.nav, navZ(150, imgA));
            cZ.step(nZ + 360);
            hZ = ctxZ.hud();
            assert.strictEqual(hZ.iconL0.sig, sigBefore);
            assert.strictEqual(hZ.renderedKey.indexOf('L0:' + shaA) >= 0, true);
            // icon bytes change (new sha in nav) -> new L0 sig + full upload
            const pngB = mkIcon(60, 90, 230);
            const shaB = crypto.createHash('sha1').update(pngB).digest('hex');
            fs.writeFileSync(ctxZ.files.icon, pngB);
            writeJson(ctxZ.files.lanes, validLanes(nZ + 370));
            writeJson(ctxZ.files.nav, navZ(150, { mime: 'image/png', bytes: pngB.length, sha1: shaB }));
            cZ.step(nZ + 480);
            hZ = ctxZ.hud();
            assert.strictEqual(hZ.iconL0.usable, true);
            assert.strictEqual(hZ.iconL0.sha1, shaB);
            assert.ok(hZ.renderedKey.indexOf('L0:' + shaB) >= 0, 'new icon sha in renderedKey');
            assert.strictEqual(hZ.upload.lastMode, 'full', 'icon content change -> full upload');
            assert.strictEqual(ctxZ.cr.pxCalls[ctxZ.cr.pxCalls.length - 1].rects, null);
            // declared sha does not match file content -> icon rejected (L1 fallback icon)
            writeJson(ctxZ.files.lanes, validLanes(nZ + 490));
            writeJson(ctxZ.files.nav, navZ(150, { mime: 'image/png', bytes: pngB.length, sha1: shaA }));
            cZ.step(nZ + 600);
            hZ = ctxZ.hud();
            assert.strictEqual(hZ.iconL0.usable, false, 'sha1 mismatch -> not usable');
            assert.strictEqual(hZ.iconL0.sha1, shaA);
            assert.ok(hZ.renderedKey.indexOf('L0:') < 0, 'sha mismatch falls back to L1 icon');
            // declared byte length mismatch -> rejected without decoding
            writeJson(ctxZ.files.lanes, validLanes(nZ + 610));
            writeJson(ctxZ.files.nav, navZ(150, { mime: 'image/png', bytes: pngB.length + 1, sha1: shaB }));
            cZ.step(nZ + 720);
            hZ = ctxZ.hud();
            assert.strictEqual(hZ.iconL0.usable, false, 'byte size mismatch -> not usable');
            cZ.close();
        } finally {
            try { fs.rmSync(ctxZ.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // W. held nav (source silent <= hold limit): valid, no stage advance, expiry -> stale_failsafe
        const ctxW = setup();
        try {
            const cW = ctxW.controller;
            const nW = ctxW.clock.now;
            writeJson(ctxW.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeText(ctxW.files.status, 'target hud state=shown\n');
            writeJson(ctxW.files.vehicle, { speedKmh: 0, updatedAt: nW - 100 });
            const heldNav = navOk(nW - 30000, {
                stale: true, held: true, holdMode: 'stopped', holdUntil: nW + 20000, sourceAgeMs: 30000,
                maneuver: { actionCode: 2, modifierCode: 5, roundaboutExit: 0 },
                distanceToManeuverMeters: 2000, roadName: '东平大道',
            });
            writeJson(ctxW.files.nav, heldNav);
            cW.step(nW);
            cW.step(nW + 120);
            let hW = ctxW.hud();
            assert.strictEqual(hW.mode, 'nav', 'held nav accepted (not stale_failsafe)');
            assert.strictEqual(hW.visible, true);
            assert.strictEqual(hW.nav.held, true);
            assert.strictEqual(hW.nav.holdMode, 'stopped');
            assert.ok(hW.nav.holdUntil > nW + 120);
            assert.ok(hW.nav.holdRemainingMs > 0);
            assert.strictEqual(hW.nav.sourceAgeMs, 30000);
            assert.strictEqual(hW.maneuverPlan.stage, 'approach');
            const stageChangedW = hW.maneuverPlan.stageChangedAt;
            // held does not advance the stage or reset the 2-poll confirm
            writeJson(ctxW.files.nav, Object.assign({}, heldNav, { distanceToManeuverMeters: 100 }));
            cW.step(nW + 240);
            hW = ctxW.hud();
            assert.strictEqual(hW.mode, 'nav');
            assert.strictEqual(hW.maneuverPlan.stage, 'approach', 'held never advances the stage');
            assert.strictEqual(hW.maneuverPlan.stageChangedAt, stageChangedW);
            assert.strictEqual(hW.nav.confirmed, true, 'held keeps confirm');
            // hold expiry -> stale_failsafe
            writeJson(ctxW.files.nav, Object.assign({}, heldNav, { holdUntil: nW + 200 }));
            cW.step(nW + 360);
            hW = ctxW.hud();
            assert.strictEqual(hW.mode, 'hidden');
            assert.strictEqual(hW.rejectReason, 'stale_failsafe', 'expired hold -> stale_failsafe');
            // v0.11.5: hard max age is 300 s; held age 250 s is accepted again
            writeJson(ctxW.files.nav, navOk(nW + 480 - 250000, {
                stale: true, held: true, holdMode: 'stopped', holdUntil: nW + 900000, sourceAgeMs: 250000,
            }));
            cW.step(nW + 480); cW.step(nW + 600);
            assert.strictEqual(ctxW.hud().mode, 'nav', 'held age 250s inside 300s hard max accepted');
            assert.strictEqual(ctxW.hud().nav.held, true);
            // hard max age (300 s) even with a future holdUntil -> stale_failsafe
            const beyondHard = navOk(nW + 720 - 350000, {
                stale: true, held: true, holdMode: 'moving', holdUntil: nW + 900000, sourceAgeMs: 350000,
            });
            writeJson(ctxW.files.nav, beyondHard);
            cW.step(nW + 720); cW.step(nW + 840);
            assert.strictEqual(ctxW.hud().rejectReason, 'stale_failsafe', 'held age > hard max 300s rejected');
            // navHardMaxAgeMs tuning raises the ceiling (clamped 30000..600000)
            writeJson(ctxW.files.tuning, { navHardMaxAgeMs: 600000 });
            cW.step(nW + 960); cW.step(nW + 1080);
            assert.strictEqual(ctxW.hud().mode, 'nav', 'navHardMaxAgeMs tuning accepts held age 350s');
            assert.strictEqual(ctxW.hud().nav.held, true);
            fs.unlinkSync(ctxW.files.tuning);
            // held nav.json alone (without sourceAgeMs) also reports hold diagnostics
            cW.close();
        } finally {
            try { fs.rmSync(ctxW.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // X. lanes age base (frame.capturedAt), source stale ignored, lanesMaxAgeMs tuning
        const ctxX = setup();
        try {
            const cX = ctxX.controller;
            const nX = ctxX.clock.now;
            writeJson(ctxX.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeText(ctxX.files.status, 'target hud state=shown\n');
            writeJson(ctxX.files.vehicle, { speedKmh: 60, updatedAt: nX - 100 });
            writeJson(ctxX.files.nav, navOk(nX - 200));
            // timestamp old (>8000) but frame.capturedAt fresh -> valid via capturedAt
            const cap = validLanes(nX - 50);
            cap.timestamp = nX - 20000;
            cap.frame = { w: 1920, h: 720, format: 'bgra32', seq: 3, captureMs: 55, capturedAt: nX - 50 };
            writeJson(ctxX.files.lanes, cap);
            cX.step(nX); cX.step(nX + 120);
            let hX = ctxX.hud();
            assert.strictEqual(hX.layout, 'L1', 'age uses frame.capturedAt');
            assert.strictEqual(hX.lanesFile.capturedAt, nX - 50);
            assert.strictEqual(hX.lanesFile.ageMs, 170);
            // source lanes.stale=true is diagnostic only
            const staleSrc = validLanes(nX + 120 - 50);
            staleSrc.stale = true;
            staleSrc.frame = { w: 1920, h: 720, format: 'bgra32', seq: 4, captureMs: 55, capturedAt: nX + 120 - 50 };
            writeJson(ctxX.files.lanes, staleSrc);
            writeJson(ctxX.files.nav, navOk(nX + 120 - 200));
            cX.step(nX + 240);
            hX = ctxX.hud();
            assert.strictEqual(hX.layout, 'L1', 'source lanes.stale does not gate HUD lanes');
            assert.strictEqual(hX.lanesFile.sourceStale, true);
            // lanesMaxAgeMs tuning 3000 rejects 3500 ms old capturedAt
            writeJson(ctxX.files.tuning, { lanesMaxAgeMs: 3000 });
            const oldCap = validLanes(nX + 240 - 3500);
            oldCap.frame = { w: 1920, h: 720, format: 'bgra32', seq: 5, captureMs: 55, capturedAt: nX + 240 - 3500 };
            writeJson(ctxX.files.lanes, oldCap);
            writeJson(ctxX.files.nav, navOk(nX + 240 - 200));
            cX.step(nX + 360);
            hX = ctxX.hud();
            assert.strictEqual(hX.layout, 'L2');
            assert.strictEqual(hX.nav.lanesReason, 'stale');
            fs.unlinkSync(ctxX.files.tuning);
            // default 14000 ms accepts 3500 ms old capturedAt
            writeJson(ctxX.files.lanes, oldCap);
            writeJson(ctxX.files.nav, navOk(nX + 360 - 200));
            cX.step(nX + 480);
            assert.strictEqual(ctxX.hud().layout, 'L1');
            // default 14000 ms rejects 14500 ms old capturedAt
            const oldCap14 = validLanes(nX + 480 - 14500);
            oldCap14.frame = { w: 1920, h: 720, format: 'bgra32', seq: 6, captureMs: 55, capturedAt: nX + 480 - 14500 };
            writeJson(ctxX.files.lanes, oldCap14);
            writeJson(ctxX.files.nav, navOk(nX + 480 - 200));
            cX.step(nX + 600);
            assert.strictEqual(ctxX.hud().layout, 'L2');
            assert.strictEqual(ctxX.hud().nav.lanesReason, 'stale');
            // lanesMaxAgeMs tuning can raise to 20000 (clamp 2000..20000)
            writeJson(ctxX.files.tuning, { lanesMaxAgeMs: 20000 });
            writeJson(ctxX.files.lanes, oldCap14);
            writeJson(ctxX.files.nav, navOk(nX + 600 - 200));
            cX.step(nX + 720);
            assert.strictEqual(ctxX.hud().layout, 'L1', 'lanesMaxAgeMs tuning 20000 accepts ~14.6 s');
            // tuning bounds: default 14000, clamp 2000..20000
            assert.strictEqual(hudNav.lanesMaxAgeMs(null), 14000);
            assert.strictEqual(hudNav.lanesMaxAgeMs({ lanesMaxAgeMs: 99999 }), 20000);
            assert.strictEqual(hudNav.lanesMaxAgeMs({ lanesMaxAgeMs: 10 }), 2000);
            assert.strictEqual(hudNav.navHardMaxAgeMs(null), 300000);
            assert.strictEqual(hudNav.NAV_HARD_MAX_AGE_MS, 300000);
            assert.strictEqual(hudNav.LANES_MAX_AGE_MS, 14000);
            cX.close();
        } finally {
            try { fs.rmSync(ctxX.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // Y. real status.txt statusFormat strict vs v2 (075232 / 063309 lines)
        const STATUS_075232 = [
            'target hud: slot 0x323 scene 0x1000400 800x480: idle; scene published',
            'slot 0x321 status 1: 0x0 class 0 map 0',
            'slot 0x322 status 1: 0x0 class 0 map 0',
            'slot 0x323 status 1: 0x1000400 class 0 map 0',
            'slot 0x330 status 2: 0x1000210 class 0 map 1',
        ].join('\n') + '\n';
        const STATUS_063309 = [
            'target hud: slot 0x323 scene 0x1000400 800x480: shown (us); rendered: renderer subscribed',
            'slot 0x321 status 1: 0x1000600 class 0 map 0',
            'slot 0x322 status 1: 0x0 class 0 map 0',
            'slot 0x323 status 2: 0x1000400 class 0 map 1',
            'slot 0x330 status 0: 0x1000210 class 0 map 0',
        ].join('\n') + '\n';
        const yieldMod = require(path.join(CLUSTER, 'hud_yield.js'));
        const strict075 = yieldMod.parseStatus(STATUS_075232, { statusParse: 'strict', statusFormat: 'strict' });
        assert.strictEqual(strict075.guidance, false, 'strict never triggers on real status lines');
        assert.strictEqual(strict075.slotScenes.length, 4);
        assert.strictEqual(strict075.slotScenes[3].slot, '0x330');
        assert.strictEqual(strict075.slotScenes[3].status, 2);
        assert.strictEqual(strict075.slotScenes[3].map, 1);
        assert.strictEqual(strict075.slotScenes[3].scene, '0x1000210');
        assert.strictEqual(strict075.slotScenes[3].class, 0);
        assert.ok(strict075.slotScenes[3].raw.length <= 160);
        assert.strictEqual(strict075.guidanceCandidates.length, 1, '0x330 status2/map1 scene guidance is a candidate only');
        assert.strictEqual(strict075.guidanceCandidates[0].slot, '0x330');
        const v2_075 = yieldMod.parseStatus(STATUS_075232, { statusParse: 'strict', statusFormat: 'v2' });
        assert.strictEqual(v2_075.guidance, true, 'v2 triggers 075232 slot 0x330 status 2 map 1');
        assert.strictEqual(v2_075.matches.guidance[0].slot, '0x330');
        assert.strictEqual(v2_075.matches.guidance[0].content, '0x01000210');
        assert.strictEqual(v2_075.statusFormat, 'v2');
        const v2_063 = yieldMod.parseStatus(STATUS_063309, { statusParse: 'strict', statusFormat: 'v2' });
        assert.strictEqual(v2_063.guidance, false, 'v2 does not trigger 063309 status 0/map 0');
        assert.strictEqual(v2_063.popup, false);
        assert.strictEqual(v2_063.panelFallback, false);
        assert.ok(v2_063.slotScenes.some(function (s) { return s.slot === '0x323' && s.status === 2 && s.scene === '0x1000400'; }));
        // 0x323 status 2 with 0x1000400 is NOT guidance
        const only323 = yieldMod.parseStatus('slot 0x323 status 2: 0x1000400 class 0 map 1\n', { statusFormat: 'v2' });
        assert.strictEqual(only323.guidance, false);
        // invalid statusFormat falls back to strict
        assert.strictEqual(yieldMod.normalizeStatusFormat('bogus'), 'strict');
        // hud-tuning statusFormat v2 drives the service yield
        const ctxY = setup();
        try {
            const cY = ctxY.controller;
            const nY = ctxY.clock.now;
            writeJson(ctxY.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeJson(ctxY.files.nav, navOk(nY - 200));
            writeJson(ctxY.files.vehicle, { speedKmh: 60, updatedAt: nY - 100 });
            writeText(ctxY.files.status, STATUS_075232);
            cY.step(nY); cY.step(nY + 120);
            let hY = ctxY.hud();
            assert.strictEqual(hY.mode, 'nav', 'strict default: 075232 status does not yield');
            assert.strictEqual(hY.status.statusFormat, 'strict');
            assert.strictEqual(hY.status.guidanceCandidates.length, 1);
            writeJson(ctxY.files.tuning, { statusFormat: 'v2' });
            writeJson(ctxY.files.nav, navOk(nY + 120 - 200));
            cY.step(nY + 240);
            hY = ctxY.hud();
            assert.strictEqual(hY.mode, 'hidden');
            assert.strictEqual(hY.rejectReason, 'stock_guidance');
            assert.strictEqual(hY.status.statusFormat, 'v2');
            writeText(ctxY.files.status, STATUS_063309);
            writeJson(ctxY.files.nav, navOk(nY + 240 - 200));
            cY.step(nY + 360);
            hY = ctxY.hud();
            assert.strictEqual(hY.mode, 'nav', 'v2 + 063309 status 0/map 0 does not yield');
            cY.close();
        } finally {
            try { fs.rmSync(ctxY.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // V. cr.pixels partial failures: multi-rect refusal retried per single
        // rect; when even a single rect fails the layer falls back to full.
        const ctxV = setup();
        try {
            const cV = ctxV.controller;
            let nV = ctxV.clock.now;
            writeJson(ctxV.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeText(ctxV.files.status, 'target hud state=shown\n');
            const stepV = function (over) {
                nV += 120;
                writeJson(ctxV.files.nav, navOk(nV - 300, over));
                writeJson(ctxV.files.vehicle, { speedKmh: 60, updatedAt: nV - 100 });
                writeJson(ctxV.files.lanes, validLanes(nV - 100));
                cV.step(nV);
                return ctxV.hud();
            };
            let hV = stepV();
            hV = stepV({ distanceToManeuverMeters: 1800 });
            assert.strictEqual(hV.layout, 'L1');
            assert.ok(hV.upload.full >= 1);
            const origPixels = ctxV.cr.pixels;
            let modeV = 'multi';
            ctxV.cr.pixels = function (ref, rects, buf) {
                const ok = origPixels(ref, rects, buf);
                if (rects && rects.length > 1 && modeV === 'multi') return false; // refuse multi-rect
                if (rects && rects.length >= 1 && modeV === 'allrect') return false; // refuse every rect
                return ok;
            };
            // V1. multi-rect refused -> retried as two single-rect uploads
            const beforeV1 = ctxV.cr.pxCalls.length;
            hV = stepV({ distanceToManeuverMeters: 1500 });
            const callsV1 = ctxV.cr.pxCalls.slice(beforeV1);
            assert.strictEqual(callsV1.length, 3, 'multi-rect call + two single-rect retries');
            assert.strictEqual(callsV1[0].rects.length, 2, 'first call is the packed 2-rect upload');
            assert.strictEqual(callsV1[1].rects.length, 1);
            assert.strictEqual(callsV1[2].rects.length, 1);
            assert.strictEqual(callsV1[1].rects[0].x, 120);
            assert.strictEqual(callsV1[2].rects[0].x, 130);
            assert.strictEqual(hV.upload.partialFailed, 1, 'one failed multi-rect attempt counted');
            assert.strictEqual(hV.upload.partial, 1, 'split-rect retry still counts as partial');
            assert.strictEqual(hV.upload.lastMode, 'partial');
            assert.strictEqual(hV.upload.lastReason, 'partial_split_rects');
            assert.strictEqual(hV.upload.lastFrameBytes, (144 * 79 + 128 * 12) * 4, 'packed bytes counted once');
            // V2. even single rects refused -> complete layer resend, counted
            modeV = 'allrect';
            const fullBeforeV2 = hV.upload.full;
            const writesBeforeV2 = hV.upload.byLayer.main.writes;
            hV = stepV({ distanceToManeuverMeters: 1200 });
            assert.strictEqual(hV.upload.partialFailed, 2, 'fallback attempt counted once');
            assert.strictEqual(hV.upload.full, fullBeforeV2 + 1, 'fell back to a full layer resend');
            assert.strictEqual(hV.upload.byLayer.main.writes, writesBeforeV2 + 1);
            assert.strictEqual(hV.upload.lastMode, 'full');
            assert.strictEqual(hV.upload.lastReason, 'partial_fallback_full');
            assert.strictEqual(hV.upload.lastFrameBytes, 268 * 240 * 4);
            // V3. renderer healthy again -> next distance change is partial again
            modeV = 'ok';
            const partialBeforeV3 = hV.upload.partial;
            hV = stepV({ distanceToManeuverMeters: 1000 });
            assert.strictEqual(hV.upload.partial, partialBeforeV3 + 1);
            assert.strictEqual(hV.upload.lastMode, 'partial');
            cV.close();
        } finally {
            try { fs.rmSync(ctxV.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // W2. road placeholders and unknown action: "无名道路" is not a road
        // name; unknown action still selects L2 with 前方路口 fallback and
        // banner stays false in hud.json.
        const ctxR = setup();
        try {
            const cR = ctxR.controller;
            let nR = ctxR.clock.now;
            writeJson(ctxR.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeText(ctxR.files.status, 'target hud state=shown\n');
            const roadNav = function (dist) {
                return navOk(nR - 200, {
                    roadName: '无名道路', segmentTotalMeters: 3700,
                    maneuver: { actionCode: 2, modifierCode: 3, roundaboutExit: 0 },
                    distanceToManeuverMeters: dist,
                });
            };
            writeJson(ctxR.files.nav, roadNav(200));
            writeJson(ctxR.files.vehicle, { speedKmh: 0, updatedAt: nR - 100 });
            cR.step(nR); cR.step(nR + 120);
            const hr = ctxR.hud();
            assert.strictEqual(hr.mode, 'nav');
            assert.strictEqual(hr.layout, 'L2', 'unknown action + no valid road still L2 (前方路口 fallback)');
            assert.strictEqual(hr.maneuverPlan.kind, 'unknown');
            assert.strictEqual(hr.maneuverPlan.stage, 'action');
            assert.strictEqual(hr.maneuverPlan.roadNameValid, '');
            assert.strictEqual(hr.maneuverPlan.displayLabel, '前方路口');
            assert.strictEqual(hr.maneuverPlan.actionLabel, '前方路口');
            assert.strictEqual(hr.maneuverPlan.hintSource, '');
            assert.strictEqual(hr.maneuverPlan.hintText, '');
            assert.strictEqual(hr.layers.banner, false);
            // known action (modifier 5 left) with placeholder road and no hint -> L3
            nR += 120;
            writeJson(ctxR.files.nav, navOk(nR - 200, {
                roadName: '目的地', segmentTotalMeters: 3701,
                maneuver: { actionCode: 2, modifierCode: 5, roundaboutExit: 0 },
                distanceToManeuverMeters: 100,
            }));
            cR.step(nR);
            const h3 = ctxR.hud();
            assert.strictEqual(h3.layout, 'L3', 'known action + placeholder road -> L3');
            assert.strictEqual(h3.maneuverPlan.roadNameValid, '');
            assert.strictEqual(h3.maneuverPlan.displayLabel, '左转');
            assert.strictEqual(h3.maneuverPlan.actionLabel, '左转');
            assert.strictEqual(h3.maneuverPlan.hintSource, '');
            assert.strictEqual(h3.layers.banner, false);
            assert.strictEqual(h3.maneuverPlan.goalHint, null);
            // known action with a valid road -> L2, road name is the hint
            nR += 120;
            writeJson(ctxR.files.nav, navOk(nR - 200, {
                roadName: '湖畔北路', segmentTotalMeters: 3702,
                maneuver: { actionCode: 2, modifierCode: 5, roundaboutExit: 0 },
                distanceToManeuverMeters: 100,
            }));
            cR.step(nR);
            const h4 = ctxR.hud();
            assert.strictEqual(h4.layout, 'L2', 'known action + valid road -> L2');
            assert.strictEqual(h4.maneuverPlan.roadNameValid, '湖畔北路');
            assert.strictEqual(h4.maneuverPlan.displayLabel, '左转');
            assert.strictEqual(h4.maneuverPlan.hintSource, 'roadName');
            assert.strictEqual(h4.maneuverPlan.hintText, '湖畔北路');
            cR.close();
        } finally {
            try { fs.rmSync(ctxR.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // Z2. v0.11.5 straight-road (modifier 1) through the controller: L2,
        // straight maneuverPlan fields, scheme B road sub copy, partial on distance
        const ctxS = setup();
        try {
            const cS = ctxS.controller;
            let nS = ctxS.clock.now;
            writeJson(ctxS.files.display, { hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true });
            writeText(ctxS.files.status, 'target hud state=shown\n');
            writeJson(ctxS.files.vehicle, { speedKmh: 60, updatedAt: nS - 100 });
            const straightNav = function (over) {
                return navOk(nS - 200, Object.assign({
                    roadName: '环城西路', segmentTotalMeters: 24600,
                    maneuver: { actionCode: 2, modifierCode: 1, roundaboutExit: 0 },
                    distanceToManeuverMeters: 19000,
                }, over || {}));
            };
            writeJson(ctxS.files.nav, straightNav());
            cS.step(nS); cS.step(nS + 120);
            let hS = ctxS.hud();
            assert.strictEqual(hS.mode, 'nav');
            assert.strictEqual(hS.layout, 'L2', 'straight + valid road without lanes -> L2');
            assert.strictEqual(hS.maneuverPlan.kind, 'straight');
            assert.strictEqual(hS.maneuverPlan.split, false);
            assert.strictEqual(hS.maneuverPlan.stage, 'action');
            assert.strictEqual(hS.maneuverPlan.displayKind, 'straight');
            assert.strictEqual(hS.maneuverPlan.displayLabel, '直行');
            assert.strictEqual(hS.maneuverPlan.actionLabel, '直行');
            assert.strictEqual(hS.maneuverPlan.roadNameValid, '环城西路');
            assert.strictEqual(hS.maneuverPlan.goalHint, null);
            assert.strictEqual(hS.maneuverPlan.hintSource, 'roadName');
            assert.strictEqual(hS.maneuverPlan.hintText, '环城西路');
            assert.strictEqual(hS.maneuverPlan.splitSource, 'mapped');
            assert.strictEqual(hS.maneuverPlan.unknownSplit, false);
            assert.strictEqual(hS.maneuverPlan.stageReason, 'no_split_action');
            assert.strictEqual(hS.maneuverPlan.variant, 'action');
            assert.strictEqual(hS.nav.unit, 'km');
            assert.strictEqual(hS.nav.distanceText, '19');
            assert.ok(hS.renderedKey.indexOf('straight|action') >= 0);
            assert.ok(hS.renderedKey.indexOf('roadName|roadName|环城西路') >= 0,
                'renderedKey carries roadName hint source + text');
            // distance-only change -> partial upload (no full frame)
            const partialBeforeS = hS.upload.partial;
            const fullBeforeS = hS.upload.full;
            nS += 120;
            writeJson(ctxS.files.nav, navOk(nS - 200, {
                roadName: '环城西路', segmentTotalMeters: 24600,
                maneuver: { actionCode: 2, modifierCode: 1, roundaboutExit: 0 },
                distanceToManeuverMeters: 15000,
            }));
            writeJson(ctxS.files.vehicle, { speedKmh: 60, updatedAt: nS - 100 });
            cS.step(nS);
            hS = ctxS.hud();
            assert.strictEqual(hS.upload.partial, partialBeforeS + 1, 'straight distance change -> partial');
            assert.strictEqual(hS.upload.full, fullBeforeS, 'no full resend for straight distance change');
            assert.strictEqual(hS.upload.lastMode, 'partial');
            // modifier 1 -> 3 returns to unknown_split approach (随后 前往 + road)
            nS += 120;
            writeJson(ctxS.files.nav, navOk(nS - 200, {
                roadName: '环城西路', segmentTotalMeters: 24600,
                maneuver: { actionCode: 2, modifierCode: 3, roundaboutExit: 0 },
                distanceToManeuverMeters: 15000,
            }));
            writeJson(ctxS.files.vehicle, { speedKmh: 200, updatedAt: nS - 100 });
            writeJson(ctxS.files.tuning, { fallback: 500 });
            cS.step(nS);
            hS = ctxS.hud();
            assert.strictEqual(hS.maneuverPlan.kind, 'unknown');
            assert.strictEqual(hS.maneuverPlan.split, true);
            assert.strictEqual(hS.maneuverPlan.unknownSplit, true);
            assert.strictEqual(hS.maneuverPlan.splitSource, 'unknown_split');
            assert.strictEqual(hS.maneuverPlan.stage, 'approach');
            assert.strictEqual(hS.maneuverPlan.goalHint.kind, 'unknown');
            assert.strictEqual(hS.maneuverPlan.hintSource, 'goalHint');
            assert.strictEqual(hS.maneuverPlan.hintText, '随后 前往 环城西路');
            assert.strictEqual(hS.maneuverPlan.displayLabel, '直行');
            assert.strictEqual(hS.layout, 'L2');
            fs.unlinkSync(ctxS.files.tuning);
            cS.close();
        } finally {
            try { fs.rmSync(ctxS.tmp, { recursive: true, force: true }); } catch (e) {}
        }

        // U. real cluster-render socket smoke test: hud_nav creates layers on target hud
        await smokeSocketTest();
        console.log('PASS: hud-service (priority chain, nav confirm, layouts L1-L3/L1h-L3h, lanes validity, yield/claims, target WAIT, profile switch, icon L0, socket smoke)');
    } finally {
        try { fs.rmSync(ctx.tmp, { recursive: true, force: true }); } catch (e) {}
    }
}

function frameJson(obj) {
    const body = Buffer.from(JSON.stringify(obj), 'utf8');
    const out = Buffer.alloc(5 + body.length);
    out.writeUInt32LE(body.length + 1, 0);
    out[4] = 0x4a;
    body.copy(out, 5);
    return out;
}

function waitFor(fn, timeoutMs, label) {
    const started = Date.now();
    return new Promise(function (resolve, reject) {
        (function poll() {
            let ok = false;
            try { ok = !!fn(); } catch (e) { reject(e); return; }
            if (ok) { resolve(); return; }
            if (Date.now() - started > timeoutMs) { reject(new Error('timeout waiting for ' + label)); return; }
            setTimeout(poll, 30);
        })();
    });
}

async function smokeSocketTest() {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-hud-sock-'));
    const socketPath = process.platform === 'win32'
        ? '\\\\.\\pipe\\carwith-hud-test-' + process.pid + '-' + Date.now()
        : path.join(tmp, 'render.sock');
    const runtime = path.join(tmp, 'run');
    const claims = path.join(tmp, 'claims');
    fs.mkdirSync(runtime); fs.mkdirSync(claims);
    const navPath = path.join(runtime, 'nav.json');
    const displayPath = path.join(runtime, 'display.json');
    const lanesPath = path.join(runtime, 'lanes.json');
    const vehiclePath = path.join(runtime, 'vehicle.json');
    const statusPath = path.join(tmp, 'status.txt');
    const mapOverride = path.join(tmp, 'map-override.json');
    const now = Date.now();
    fs.writeFileSync(displayPath, JSON.stringify({ hud: true, hudProfile: 'auto', hudShowLanes: true, hudGoalHint: true }));
    fs.writeFileSync(navPath, JSON.stringify(navOk(now, { timestamp: now })));
    fs.writeFileSync(vehiclePath, JSON.stringify({ speedKmh: 60, updatedAt: now }));
    fs.writeFileSync(lanesPath, JSON.stringify(validLanes(now, { timestamp: now })));
    fs.writeFileSync(statusPath, 'target hud state=shown\n');
    fs.writeFileSync(mapOverride, JSON.stringify({ codes: { '5': 'left' } }));
    const layers = new Map();
    const visible = new Map();
    const frameCounts = new Map();
    let badFrame = null;
    let server = null, child = null;
    try {
        server = net.createServer(function (sock) {
            let inbuf = Buffer.alloc(0);
            sock.on('data', function (chunk) {
                inbuf = Buffer.concat([inbuf, chunk]);
                let off = 0;
                while (inbuf.length - off >= 5) {
                    const len = inbuf.readUInt32LE(off);
                    if (inbuf.length - off < 4 + len) break;
                    const type = inbuf[off + 4];
                    const body = inbuf.slice(off + 5, off + 4 + len);
                    off += 4 + len;
                    if (type === 0x4a) {
                        let msg;
                        try { msg = JSON.parse(body.toString('utf8')); } catch (e) { badFrame = 'bad json'; continue; }
                        if (msg.op === 'hello') {
                            sock.write(frameJson({ ev: 'hello', backend: 'test', targets: 'hud panel' }));
                            setTimeout(function () {
                                try { sock.write(frameJson({ ev: 'target', target: 'hud', state: 'shown', holder: 'carwith_hud' })); } catch (e) {}
                            }, 80);
                        } else if (msg.op === 'layer') {
                            layers.set(msg.ref, msg);
                            visible.set(msg.ref, msg.visible === 1);
                        } else if (msg.op === 'set') {
                            if (msg.visible !== undefined) visible.set(msg.ref, msg.visible === 1);
                        }
                    } else if (type === 0x46) {
                        const ref = body.readUInt32LE(0);
                        frameCounts.set(ref, (frameCounts.get(ref) || 0) + 1);
                        const layer = layers.get(ref);
                        if (!layer) { badFrame = 'frame unknown layer'; continue; }
                        if (layer.w > 0 && layer.iw !== layer.w) badFrame = 'iw mismatch';
                    }
                }
                inbuf = inbuf.slice(off);
            });
            sock.on('error', function () {});
        });
        await new Promise(function (resolve, reject) {
            server.once('error', reject);
            server.listen(socketPath, resolve);
        });
        child = cp.spawn(process.execPath, [
            path.join(CLUSTER, 'hud_nav.js'),
            '--nav', navPath, '--display-settings', displayPath, '--lanes', lanesPath,
            '--vehicle', vehiclePath, '--map', path.join(CLUSTER, 'hud_maneuver_map.json'),
            '--map-override', mapOverride, '--tuning', path.join(tmp, 'no-tuning.json'),
            '--icon', path.join(runtime, 'nav-icon.png'), '--icon-jpg', path.join(runtime, 'nav-icon.jpg'),
            '--socket', socketPath, '--status', statusPath, '--claims', claims, '--runtime-dir', runtime,
        ], { stdio: ['ignore', 'ignore', 'pipe'] });
        await waitFor(function () {
            return layers.size >= 1 && Array.from(layers.keys()).every(function (r) { return (frameCounts.get(r) || 0) >= 1; }) &&
                Array.from(layers.keys()).every(function (r) { return visible.get(r) === true; });
        }, 8000, 'hud layers, frames and visible');
        assert.strictEqual(badFrame, null, String(badFrame));
        const hudTargetLayers = Array.from(layers.values());
        assert.ok(hudTargetLayers.every(function (l) { return l.target === 'hud' && l.class === 'overlay' && l.contend === 0; }));
        // v0.11.4: no banner layer; only main (z=21, 268x240)
        assert.ok(!hudTargetLayers.some(function (l) { return l.z === 20; }), 'no banner layer on the wire');
        assert.ok(hudTargetLayers.some(function (l) { return l.z === 21 && l.w === 268 && l.h === 240; }));
        // hud.json written and no ETA fields
        await waitFor(function () { return fs.existsSync(path.join(runtime, 'hud.json')); }, 3000, 'hud.json');
        const hj = JSON.parse(fs.readFileSync(path.join(runtime, 'hud.json'), 'utf8'));
        assert.strictEqual(hj.version, 2);
        assert.strictEqual(hj.mode, 'nav');
        assert.strictEqual(hasEtaField(hj), '');
        assert.ok(fs.existsSync(path.join(claims, 'carwith_hud')));
    } finally {
        if (child) { try { child.kill(); } catch (e) {} }
        if (server) { try { server.close(); } catch (e) {} }
        await new Promise(function (r) { setTimeout(r, 80); });
        try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) {}
    }
}

main().catch(function (error) { console.error(error && error.stack || error); process.exit(1); });

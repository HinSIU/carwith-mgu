'use strict';

/**
 * CarWith HUD navigation service (navigation-only release).
 *
 * Polls nav.json / display.json / lanes.json / vehicle.json / status.txt and
 * the mgu-hud claim directory every 120 ms, runs the stage machine, renders
 * layers with hud_render.js and drives cluster-render on target 'hud'.
 * Non-navigation states are always hidden (no lane-only or hold mode).
 *
 * Node 8.16.2 / ES2017 only.
 */

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const util = require('./hud_util.js');
const layout = require('./hud_layout.js');
const stageMod = require('./hud_stage.js');
const yieldMod = require('./hud_yield.js');
const renderMod = require('./hud_render.js');
const mediaMod = require('./cluster_media.js');
const { ClusterRender } = require('./cluster_render_client.js');

const NAV_MAX_AGE_MS = 7000;
const NAV_HARD_MAX_AGE_MS = 300000;
const NAV_CONFIRM_POLLS = 2;
const LANES_MAX_AGE_MS = 14000;
const LANES_MAX_AGE_MIN_MS = 2000;
const LANES_MAX_AGE_MAX_MS = 20000;
const NAV_HARD_MAX_AGE_MIN_MS = 30000;
const NAV_HARD_MAX_AGE_MAX_MS = 600000;
const CLAIM_TOUCH_MS = 2000;
const TARGET_TRANSIENT_MS = 5000;
const HUD_W = 800;
const HUD_H = 480;
const SELF_CLAIM = 'carwith_hud';
const POLL_MS = 120;

function log(message) {
    process.stderr.write('carwith-hud: ' + String(message) + '\n');
}

function parseArgs(argv) {
    const out = {
        nav: '/run/carwith/nav.json',
        displaySettings: '/run/carwith/display.json',
        lanes: '/run/carwith/lanes.json',
        vehicle: '/run/carwith/vehicle.json',
        map: path.join(__dirname, 'hud_maneuver_map.json'),
        mapOverride: '/var/opt/carwith/hud-maneuver-map.json',
        tuning: '/var/opt/carwith/hud-tuning.json',
        icon: '/run/carwith/nav-icon.png',
        iconJpg: '/run/carwith/nav-icon.jpg',
        socket: '/dev/shm/cluster-render/render.sock',
        status: '/run/cluster-render/status.txt',
        claims: process.env.MGU_HUD_CLAIMS || '/dev/shm/mgu-hud',
        runtimeDir: '/run/carwith',
        dumpDir: '',
        noHud: false,
        fixture: '',
    };
    for (let i = 0; i < argv.length; i++) {
        const a = argv[i];
        if (a === '--nav' && i + 1 < argv.length) out.nav = argv[++i];
        else if (a === '--display-settings' && i + 1 < argv.length) out.displaySettings = argv[++i];
        else if (a === '--lanes' && i + 1 < argv.length) out.lanes = argv[++i];
        else if (a === '--vehicle' && i + 1 < argv.length) out.vehicle = argv[++i];
        else if (a === '--map' && i + 1 < argv.length) out.map = argv[++i];
        else if (a === '--map-override' && i + 1 < argv.length) out.mapOverride = argv[++i];
        else if (a === '--tuning' && i + 1 < argv.length) out.tuning = argv[++i];
        else if (a === '--icon' && i + 1 < argv.length) out.icon = argv[++i];
        else if (a === '--icon-jpg' && i + 1 < argv.length) out.iconJpg = argv[++i];
        else if (a === '--socket' && i + 1 < argv.length) out.socket = argv[++i];
        else if (a === '--status' && i + 1 < argv.length) out.status = argv[++i];
        else if (a === '--claims' && i + 1 < argv.length) out.claims = argv[++i];
        else if (a === '--runtime-dir' && i + 1 < argv.length) out.runtimeDir = argv[++i];
        else if (a === '--dump-dir' && i + 1 < argv.length) out.dumpDir = argv[++i];
        else if (a === '--no-hud') out.noHud = true;
        else if (a === '--fixture' && i + 1 < argv.length) out.fixture = argv[++i];
    }
    return out;
}

/* ---------- file cache (size:mtime key) ---------- */

function fileKey(file, fsImpl) {
    try {
        const st = (fsImpl || fs).statSync(file);
        return st.size + ':' + st.mtime.getTime();
    } catch (e) { return ''; }
}

function readJsonCached(cache, key, file, fsImpl) {
    const impl = fsImpl || fs;
    const fk = fileKey(file, impl);
    const token = file + '|' + fk;
    if (cache[key] && cache[key].token === token) return cache[key].value;
    let value = null;
    if (fk) {
        try { value = JSON.parse(impl.readFileSync(file, 'utf8')); } catch (e) { value = null; }
    }
    cache[key] = { token: token, value: value, key: fk };
    return value;
}

function emptyStatusDiag(statusPath) {
    return {
        path: String(statusPath || ''),
        present: false,
        bytes: 0,
        mtimeMs: 0,
        available: false,
        parseMode: 'unrecognized',
        statusFormat: 'strict',
        guidance: false,
        popup: false,
        panelFallback: false,
        matches: { guidance: [], popup: [], panelFallback: [] },
        mentions: [],
        slotScenes: [],
        guidanceCandidates: [],
        statusUnavailableMs: 0,
    };
}

function readTextCached(cache, key, file, fsImpl) {
    const impl = fsImpl || fs;
    const fk = fileKey(file, impl);
    const token = file + '|' + fk;
    if (cache[key] && cache[key].token === token) return cache[key].value;
    let value = '';
    if (fk) {
        try { value = impl.readFileSync(file, 'utf8'); } catch (e) { value = ''; }
    }
    cache[key] = { token: token, value: value, key: fk };
    return value;
}

/* ---------- display settings ---------- */

function parseDisplay(raw) {
    const d = raw && typeof raw === 'object'
        ? (raw.display && typeof raw.display === 'object' ? raw.display : raw)
        : {};
    let profile = 'auto';
    if (d.hudProfile === 'full' || d.hudProfile === 'half' || d.hudProfile === 'auto') profile = d.hudProfile;
    return {
        hud: d.hud === true,
        hudProfile: profile,
        hudShowLanes: d.hudShowLanes !== false,
        hudGoalHint: d.hudGoalHint !== false,
        etaOnCluster: d.etaOnCluster === true,
        raw: d,
    };
}

/* ---------- tuning helpers (raw hud-tuning.json values) ---------- */

function tuningNumber(tuning, key, def, lo, hi) {
    const raw = tuning && typeof tuning === 'object' ? tuning[key] : undefined;
    if (typeof raw !== 'number' || !isFinite(raw)) return def;
    return Math.max(lo, Math.min(hi, raw));
}

function navHardMaxAgeMs(tuning) {
    return tuningNumber(tuning, 'navHardMaxAgeMs', NAV_HARD_MAX_AGE_MS, NAV_HARD_MAX_AGE_MIN_MS, NAV_HARD_MAX_AGE_MAX_MS);
}

function lanesMaxAgeMs(tuning) {
    return tuningNumber(tuning, 'lanesMaxAgeMs', LANES_MAX_AGE_MS, LANES_MAX_AGE_MIN_MS, LANES_MAX_AGE_MAX_MS);
}

/* ---------- nav / lanes validation ---------- */

/**
 * Nav acceptance shared by hud / cluster-eta / vision:
 *   - active + maneuver(actionCode 1|2) required;
 *   - held===true && holdUntil > now && 0 <= age <= hardMax(300s) is VALID
 *     (held keeps rendering the last guidance while the source is silent);
 *   - otherwise stale===true || age outside [0, 7000] is stale_failsafe.
 * Held never advances the stage machine because nav.timestamp does not change.
 */
function navActiveCheck(nav, now, tuning) {
    const out = {
        valid: false, staleFail: false, reason: 'nav_inactive', ageMs: null,
        actionCode: null, modifierCode: null, held: false, holdMode: '',
        holdUntil: 0, holdRemainingMs: 0, sourceAgeMs: null,
    };
    if (!nav || typeof nav !== 'object') return out;
    const maneuver = nav.maneuver && typeof nav.maneuver === 'object' ? nav.maneuver : null;
    const actionCode = maneuver ? maneuver.actionCode : null;
    out.actionCode = actionCode;
    out.modifierCode = maneuver ? maneuver.modifierCode : null;
    if (nav.active !== true) return out;
    if (!maneuver || (actionCode !== 1 && actionCode !== 2)) return out;
    const ts = Number(nav.timestamp);
    if (!isFinite(ts) || ts <= 0) { out.staleFail = true; out.reason = 'stale_failsafe'; return out; }
    const age = now - ts;
    out.ageMs = age;
    out.sourceAgeMs = typeof nav.sourceAgeMs === 'number' && isFinite(nav.sourceAgeMs) ? nav.sourceAgeMs : null;
    const hardMax = navHardMaxAgeMs(tuning);
    const holdUntil = Number(nav.holdUntil) || 0;
    if (nav.held === true && holdUntil > now && age >= 0 && age <= hardMax) {
        out.valid = true;
        out.held = true;
        out.holdMode = typeof nav.holdMode === 'string' ? nav.holdMode : '';
        out.holdUntil = holdUntil;
        out.holdRemainingMs = Math.max(0, holdUntil - now);
        out.reason = '';
        return out;
    }
    if (nav.stale === true || age < 0 || age > NAV_MAX_AGE_MS) {
        out.staleFail = true;
        out.reason = 'stale_failsafe';
        return out;
    }
    out.valid = true;
    out.reason = '';
    return out;
}

const LANE_INFO = ['NONE', 'BLOCKED', 'ELLIPSIS', 'LABEL'];
const LANE_FOLLOW_ENUM = ['straight', 'slight_left', 'left', 'sharp_left', 'uturn_left',
    'slight_right', 'right', 'sharp_right', 'uturn_right', 'straight_left', 'straight_right',
    'fork_left', 'fork_right', 'keep_left', 'keep_right', 'bus', 'variable'];

function lanesSchemaOk(lanes) {
    if (!Array.isArray(lanes.lanes)) return false;
    if (lanes.lanes.length < 1 || lanes.lanes.length > 8) return false;
    for (let i = 0; i < lanes.lanes.length; i++) {
        const item = lanes.lanes[i];
        if (!item || typeof item !== 'object') return false;
        if (LANE_INFO.indexOf(item.info) < 0) return false;
        if (!Array.isArray(item.follows) || !Array.isArray(item.others)) return false;
        if (typeof item.hi !== 'boolean') return false;
        for (let k = 0; k < item.follows.length; k++) if (LANE_FOLLOW_ENUM.indexOf(item.follows[k]) < 0) return false;
        for (let k = 0; k < item.others.length; k++) if (LANE_FOLLOW_ENUM.indexOf(item.others[k]) < 0) return false;
    }
    return true;
}

function lanesTimestamp(lanes) {
    // Age is measured from frame capture time (capturedAt) when available;
    // older producers only wrote timestamp.
    const frame = lanes && lanes.frame && typeof lanes.frame === 'object' ? lanes.frame : null;
    const cap = frame && Number(frame.capturedAt);
    if (isFinite(cap) && cap > 0) return cap;
    return Number(lanes && lanes.timestamp);
}

function lanesValidCheck(lanes, now, navActive, settings, tuning) {
    const out = { valid: false, reason: '', ageMs: null, capturedAt: null, sourceStale: null };
    if (settings && settings.hudShowLanes === false) { out.reason = 'lanes_disabled'; return out; }
    if (!lanes || typeof lanes !== 'object') { out.reason = 'missing'; return out; }
    if (lanes.version !== 2) { out.reason = 'schema'; return out; }
    if (lanes.active !== true) { out.reason = 'inactive'; return out; }
    if (lanes.displayable !== true) { out.reason = 'not_displayable'; return out; }
    // Source-side lanes.stale is diagnostic only; the HUD enforces its own age
    // gate (lanesMaxAgeMs, default 14000 ms, clamp 2000..20000) against capturedAt.
    out.sourceStale = typeof lanes.stale === 'boolean' ? lanes.stale : null;
    if (lanes.state !== 'S1' && lanes.state !== 'S3') { out.reason = 'state'; return out; }
    if (lanes.navActive !== true || navActive !== true) { out.reason = 'nav_active'; return out; }
    if (lanes.rejectReason !== '') { out.reason = 'reject'; return out; }
    if (lanes.displayReason !== 'nav_lane') { out.reason = 'display_reason'; return out; }
    const ts = lanesTimestamp(lanes);
    if (!isFinite(ts) || ts <= 0) { out.reason = 'timestamp'; return out; }
    out.capturedAt = ts;
    const age = now - ts;
    out.ageMs = age;
    if (age < 0 || age > lanesMaxAgeMs(tuning)) { out.reason = 'stale'; return out; }
    if (!lanesSchemaOk(lanes)) { out.reason = 'schema'; return out; }
    out.valid = true;
    out.reason = '';
    return out;
}

/* ---------- state/render inputs ---------- */

function buildRenderState(input) {
    const now = input.now;
    const settings = input.settings;
    const map = input.map;
    const profile = layout.resolveProfile(settings.hudProfile);
    const nav = input.nav;
    const lanes = input.lanes;
    const lanesCheck = lanesValidCheck(lanes, now, true, settings, input.tuning);
    const stage = stageMod.stepStage(input.stageState, {
        nav: nav, vehicle: input.vehicle, map: map, tuning: input.tuning, hudGoalHint: settings.hudGoalHint,
    }, now);
    const stabilizedRoad = (stage && typeof stage.roadNameEffective === 'string') ? stage.roadNameEffective : '';
    const rawRoad = (nav && typeof nav.roadName === 'string') ? nav.roadName : '';
    // v0.11.4: placeholders ("无名道路"/"目的地") are never treated as a road name.
    const roadName = stageMod.validRoadName(stabilizedRoad) || stageMod.validRoadName(rawRoad);
    // L1 needs valid lanes; L2 when there is a road/hint OR an unknown-action
    // fallback ("前方路口"); otherwise L3. Unknown action always selects L2.
    const hasRoadOrHint = !!(stage.hintSource || stage.hintText || roadName ||
        (stage.stage === 'action' && stage.kind === 'unknown'));
    const stageLayout = layout.selectLayout(profile, lanesCheck.valid, hasRoadOrHint);
    const actionText = stage.stage === 'approach'
        ? stageMod.labelForKind('straight', map)
        : (stage.displayLabel || stage.label || '');
    const renderState = {
        profile: profile,
        layout: stageLayout,
        kind: stage.kind,
        variant: stage.variant,
        actionText: actionText,
        label: stage.label,
        displayLabel: stage.displayLabel || stage.label || '',
        roadNameValid: stage.roadNameValid || '',
        distanceMeters: stage.distanceMeters,
        distanceInfo: stage.distanceInfo,
        progressQ: stage.progressQ,
        lanes: lanesCheck.valid ? lanes.lanes : null,
        goalHint: stage.goalHint,
        hintSource: stage.hintSource,
        hintText: stage.hintText,
        roadName: roadName,
        roundaboutExit: nav && nav.maneuver ? nav.maneuver.roundaboutExit : undefined,
        navIcon: input.navIcon || null,
        iconL0Sig: input.iconL0Sig || '',
    };
    return { renderState: renderState, stage: stage, lanesCheck: lanesCheck, profile: profile, stageLayout: stageLayout };
}

function packRects(layer, rects) {
    const clipped = [];
    for (let i = 0; i < rects.length; i++) {
        const r = rects[i];
        const x0 = Math.max(0, r.x), y0 = Math.max(0, r.y);
        const x1 = Math.min(layer.rect.w, r.x + r.w), y1 = Math.min(layer.rect.h, r.y + r.h);
        if (x1 > x0 && y1 > y0) clipped.push({ x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
    }
    if (!clipped.length) return null;
    const parts = [];
    for (let i = 0; i < clipped.length; i++) {
        const r = clipped[i];
        const row = Buffer.alloc(r.w * 4);
        for (let y = 0; y < r.h; y++) {
            const start = ((r.y + y) * layer.rect.w + r.x) * 4;
            layer.buffer.copy(row, 0, start, start + r.w * 4);
            parts.push(Buffer.from(row));
        }
    }
    return { rects: clipped, data: Buffer.concat(parts) };
}

function compositePng(layers, w, h) {
    const bg = new util.HudCanvas(w, h);
    bg.fillRect(0, 0, w, h, [7, 12, 18, 255]);
    for (let i = 0; i < layers.length; i++) {
        const l = layers[i];
        const rect = l.rect;
        const src = l.buffer;
        for (let y = 0; y < rect.h; y++) {
            for (let x = 0; x < rect.w; x++) {
                const si = (y * rect.w + x) * 4;
                const a = src[si + 3] / 255;
                if (a <= 0) continue;
                const dx = rect.x + x, dy = rect.y + y;
                if (dx < 0 || dy < 0 || dx >= w || dy >= h) continue;
                bg.blend(dx, dy, src[si], src[si + 1], src[si + 2], a);
            }
        }
    }
    return util.encodePng(bg);
}

function dumpLayers(dir, name, rendered) {
    util.mkdirp(dir);
    for (let i = 0; i < rendered.layers.length; i++) {
        const l = rendered.layers[i];
        util.writeFileAtomic(path.join(dir, name + '-' + l.name + '.png'), util.encodePng(l.buffer, l.rect.w, l.rect.h));
    }
    if (rendered.layers.length) {
        util.writeFileAtomic(path.join(dir, name + '.png'), compositePng(rendered.layers, HUD_W, HUD_H));
    }
}

/* ---------- controller ---------- */

function createHudController(options) {
    const opts = options || {};
    const args = opts.args || parseArgs([]);
    const clock = opts.clock || function () { return Date.now(); };
    const fsImpl = opts.fs || fs;
    const cr = opts.cr || null;
    const cache = {};

    const self = {
        args: args,
        cr: cr,
        ready: false,
        crQuarantine: '',
        targets: opts.targets || '',
        hudSize: opts.hudSize || (cr && cr.hudSize) || null,
        buildBlocked: false,
        layers: {},            // name -> { ref, rect, w, h }
        layerNeedFull: {},     // per-layer: send a complete frame before partials
        layerProfile: '',
        layersReady: false,
        needFullResend: false,
        prevState: null,
        rendered: null,
        renderedKey: '',
        visibleLayers: {},
        targetState: '',
        targetStartedAt: 0,
        targetHolder: '',
        navConfirmCount: 0,
        navConfirmed: false,
        stageState: stageMod.createStageState(),
        lastStatusOkAt: 0,
        statusMissingSince: 0,
        claimHeld: false,
        claimAt: 0,
        claimReleasedOnce: false,
        claimNames: [],
        claimFailed: false,
        iconKey: '',
        iconSha: '',
        iconBytes: 0,
        navIcon: null,
        iconL0Sig: '',
        iconL0: { usable: false, sig: '', sha1: '', mtimeMs: 0, navTs: 0, bytes: 0, decodedW: 0, decodedH: 0 },
        font: opts.font || null,
        fontLoaded: !!opts.font,
        stageEvaluated: false,
        statusDiag: null,
        upload: {
            bytesTotal: 0, lastFrameBytes: 0, frames: 0,
            full: 0, partial: 0, partialFailed: 0, none: 0,
            byLayer: {
                banner: { writes: 0, bytes: 0 },
                main: { writes: 0, bytes: 0 },
                then: { writes: 0, bytes: 0 },
                main_h: { writes: 0, bytes: 0 },
            },
            lastMode: '', lastReason: '',
        },
        errors: [],
        lastHudJson: '',
        lastHudWriteAt: 0,
        lastDumpKey: '',
        mode: 'hidden',
        visible: false,
        yieldReason: '',
        rejectReason: '',
        displayReason: '',
        stageLayout: '',
        profile: 'full',
        profileSource: 'auto-full',
        settings: parseDisplay(null),
        lanesInfo: null,
        lastNavInfo: null,
        lastStepAt: 0,
        stopped: false,
    };

    function pushError(msg) {
        const text = String(msg || '').slice(0, 200);
        if (self.errors.indexOf(text) < 0) self.errors.push(text);
        if (self.errors.length > 8) self.errors.shift();
        log(text);
    }

    function readMap() {
        const base = readJsonCached(cache, 'map', args.map, fsImpl);
        const override = readJsonCached(cache, 'mapOverride', args.mapOverride, fsImpl);
        return stageMod.mergeManeuverMap(base, override);
    }

    function readTuningRaw() {
        const raw = readJsonCached(cache, 'tuning', args.tuning, fsImpl);
        return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : null;
    }

    function getFont() {
        if (self.font) { self.fontLoaded = true; return self.font; }
        try {
            self.font = mediaMod.loadFont(__dirname);
            self.fontLoaded = !!self.font;
        } catch (e) {
            pushError('font load failed: ' + (e && e.message || e));
            self.font = null;
            self.fontLoaded = false;
        }
        return self.font;
    }

    function writeClaim(held, now) {
        try {
            util.writeJsonAtomic(path.join(args.claims, SELF_CLAIM), { held: !!held, at: now });
        } catch (e) {
            self.claimFailed = true;
            pushError('claim write failed: ' + (e && e.message || e));
        }
    }

    function holdClaim(held, now) {
        if (held) {
            if (!self.claimHeld || now - self.claimAt >= CLAIM_TOUCH_MS) {
                writeClaim(true, now);
                self.claimAt = now;
                self.claimHeld = true;
                self.claimReleasedOnce = false;
            }
            return;
        }
        if (self.claimHeld || !self.claimReleasedOnce) {
            writeClaim(false, now);
            self.claimHeld = false;
            self.claimReleasedOnce = true;
            self.claimAt = now;
        }
    }

    function createLayersFor(profile, rendered) {
        self.layers = {};
        self.layerNeedFull = {};
        for (let i = 0; i < rendered.layers.length; i++) {
            const l = rendered.layers[i];
            const r = l.rect;
            if (!cr) continue;
            const ref = cr.image({
                target: 'hud', klass: 'overlay', z: r.z, x: r.x, y: r.y, w: r.w, h: r.h,
                iw: r.w, ih: r.h, visible: false, contend: false,
            });
            if (ref) {
                self.layers[l.name] = { ref: ref, rect: r, w: r.w, h: r.h };
                self.layerNeedFull[l.name] = true; // first frame of a new layer is always complete
            }
        }
        self.layerProfile = profile;
        self.layersReady = true;
        self.visibleLayers = {};
    }

    function dropLayers() {
        if (cr) {
            const names = Object.keys(self.layers);
            for (let i = 0; i < names.length; i++) {
                try { cr.drop(self.layers[names[i]].ref); } catch (e) {}
            }
        }
        self.layers = {};
        self.layerNeedFull = {};
        self.layerProfile = '';
        self.layersReady = false;
        self.visibleLayers = {};
    }

    function hideAllLayers() {
        if (!cr) return;
        const names = Object.keys(self.layers);
        for (let i = 0; i < names.length; i++) {
            const name = names[i];
            if (self.visibleLayers[name] === true) {
                try { cr.set(self.layers[name].ref, { visible: false }); } catch (e) {}
                self.visibleLayers[name] = false;
            }
            // after hidden -> shown each layer needs a complete first frame
            // before partial dirty-rect uploads are allowed again
            self.layerNeedFull[name] = true;
        }
    }

    function markAllLayersNeedFull() {
        const names = Object.keys(self.layers);
        for (let i = 0; i < names.length; i++) self.layerNeedFull[names[i]] = true;
    }

    function uploadRendered(rendered, mode, dirtyRects, forceFull) {
        if (!cr) return;
        const diag = self.upload;
        for (let i = 0; i < rendered.layers.length; i++) {
            const layer = rendered.layers[i];
            const layerName = layer.name;
            const entry = self.layers[layerName];
            if (!entry) continue;
            const isMain = layerName === 'main' || layerName === 'main_h';
            const needFull = !!forceFull || self.layerNeedFull[layerName] !== false;
            // Partial distance/progress updates only touch the main layer.
            if (!needFull && mode === 'partial' && !isMain) continue;
            let sent = null;
            let how = '';
            let reason = '';
            let partialFailedHere = false;
            if (!needFull && mode === 'partial' && dirtyRects && dirtyRects.length && self.renderedKey) {
                const packed = packRects(layer, dirtyRects);
                if (packed) {
                    if (cr.pixels(entry.ref, packed.rects, packed.data)) {
                        sent = packed.data;
                        how = 'partial';
                        reason = 'partial';
                    } else {
                        // multi-rect upload refused by the renderer: retry each
                        // dirty rect as its own single-rect call, full only if
                        // that still fails.
                        partialFailedHere = true;
                        diag.partialFailed++;
                        diag.lastReason = 'partial_multi_failed';
                        let ok = true;
                        for (let r = 0; r < packed.rects.length; r++) {
                            const one = packRects(layer, [packed.rects[r]]);
                            if (!one || !cr.pixels(entry.ref, one.rects, one.data)) { ok = false; break; }
                        }
                        if (ok) {
                            sent = packed.data;
                            how = 'partial';
                            reason = 'partial_split_rects';
                        }
                    }
                }
            }
            if (!sent) {
                const fullReason = needFull ? 'need_full' : (mode === 'partial' ? 'partial_fallback' : (mode === 'none' ? 'ready_resend' : 'full'));
                if (cr.pixels(entry.ref, null, layer.buffer)) {
                    sent = layer.buffer;
                    how = 'full';
                    reason = fullReason;
                    if (mode === 'partial' && !needFull) {
                        if (!partialFailedHere) diag.partialFailed++;
                        reason = 'partial_fallback_full';
                    }
                }
            }
            if (sent) {
                const by = diag.byLayer[layerName] || (diag.byLayer[layerName] = { writes: 0, bytes: 0 });
                by.writes++;
                by.bytes += sent.length;
                diag.frames++;
                diag.lastFrameBytes = sent.length;
                diag.bytesTotal += sent.length;
                if (how === 'partial') diag.partial++;
                else diag.full++;
                diag.lastMode = how;
                diag.lastReason = reason;
                self.layerNeedFull[layerName] = false;
            } else {
                diag.none++;
                diag.lastMode = 'none';
                if (!diag.lastReason) diag.lastReason = 'send_failed';
            }
            if (self.visibleLayers[layerName] !== true) {
                cr.set(entry.ref, { visible: true });
                self.visibleLayers[layerName] = true;
            }
        }
        // Hide layers that this layout no longer renders.
        const present = {};
        for (let i = 0; i < rendered.layers.length; i++) present[rendered.layers[i].name] = true;
        const names = Object.keys(self.layers);
        for (let i = 0; i < names.length; i++) {
            const n = names[i];
            if (!present[n] && self.visibleLayers[n] === true) {
                cr.set(self.layers[n].ref, { visible: false });
                self.visibleLayers[n] = false;
                self.layerNeedFull[n] = true;
            }
        }
    }

    function resetIconL0(nav, extra) {
        const navTs = nav ? Number(nav.timestamp) || 0 : 0;
        self.navIcon = null;
        self.iconKey = '';
        self.iconSha = '';
        self.iconBytes = 0;
        self.iconL0Sig = '';
        self.iconL0 = Object.assign({
            usable: false, sig: '', sha1: '', mtimeMs: 0, navTs: navTs, bytes: 0, decodedW: 0, decodedH: 0,
        }, extra || {});
    }

    function refreshIcon(nav, now) {
        if (!nav || nav.maneuver === null || nav.maneuver === undefined) { resetIconL0(nav); return; }
        const j = nav.junctionImage;
        if (!j || typeof j !== 'object' || !(Number(j.bytes) > 0)) { resetIconL0(nav); return; }
        let file = args.icon;
        if (j.mime === 'image/jpeg') file = args.iconJpg;
        else if (j.mime === 'image/png') file = args.icon;
        else { resetIconL0(nav, { bytes: Number(j.bytes) || 0 }); return; }
        const navTs = Number(nav.timestamp) || 0;
        const declaredBytes = Number(j.bytes) || 0;
        const sha = typeof j.sha1 === 'string' && /^[0-9a-f]{40}$/.test(j.sha1) ? j.sha1 : '';
        if (sha) {
            // v0.11.5 content-addressed icon identity (navd >= 0.11.5):
            // freshness = nav sample declares this sha1 and the file matches it.
            if (self.navIcon && self.iconSha === sha && self.iconBytes === declaredBytes) {
                const sig = 'L0:' + sha + '|' + declaredBytes;
                self.iconL0Sig = sig;
                self.iconL0 = {
                    usable: true, sig: sig, sha1: sha,
                    mtimeMs: self.iconL0 ? self.iconL0.mtimeMs : 0,
                    navTs: navTs, bytes: declaredBytes,
                    decodedW: self.navIcon.w, decodedH: self.navIcon.h,
                };
                return;
            }
            let st = null;
            try { st = fsImpl.statSync(file); } catch (e) { st = null; }
            if (!st) { resetIconL0(nav, { sha1: sha, bytes: declaredBytes }); return; }
            const mtime = st.mtime ? new Date(st.mtime).getTime() : 0;
            if ((Number(st.size) || 0) !== declaredBytes) {
                resetIconL0(nav, { sha1: sha, mtimeMs: mtime, bytes: declaredBytes });
                return;
            }
            let raw = null;
            try { raw = fsImpl.readFileSync(file); } catch (e) { raw = null; }
            let actualSha = '';
            if (raw) {
                try { actualSha = crypto.createHash('sha1').update(raw).digest('hex'); } catch (e) { actualSha = ''; }
            }
            if (!raw || actualSha !== sha) {
                resetIconL0(nav, { sha1: sha, mtimeMs: mtime, bytes: declaredBytes });
                return;
            }
            self.iconSha = sha;
            self.iconBytes = declaredBytes;
            self.iconKey = '';
            let decoded = null;
            try { decoded = mediaMod.decodeCover(raw); } catch (e) { decoded = null; }
            if (decoded && decoded.w >= 64 && decoded.h >= 64) self.navIcon = decoded;
            else self.navIcon = null;
            if (self.navIcon) self.iconL0Sig = 'L0:' + sha + '|' + declaredBytes;
            else self.iconL0Sig = '';
            self.iconL0 = {
                usable: !!self.navIcon,
                sig: self.iconL0Sig,
                sha1: sha,
                mtimeMs: mtime,
                navTs: navTs,
                bytes: declaredBytes,
                decodedW: self.navIcon ? self.navIcon.w : 0,
                decodedH: self.navIcon ? self.navIcon.h : 0,
            };
            return;
        }
        // Legacy navd without junctionImage.sha1: mtime-based freshness.
        self.iconSha = '';
        self.iconBytes = 0;
        const fk = fileKey(file, fsImpl);
        if (!fk) { resetIconL0(nav, { bytes: declaredBytes }); return; }
        let st;
        try { st = fsImpl.statSync(file); } catch (e) { resetIconL0(nav, { bytes: declaredBytes }); return; }
        const mtime = st.mtime ? new Date(st.mtime).getTime() : 0;
        const bytes = Number(st.size) || declaredBytes || 0;
        const fresh = mtime >= navTs - 1500 && mtime <= now + 1000;
        if (!fresh) { resetIconL0(nav, { mtimeMs: mtime, bytes: bytes }); return; }
        if (self.iconKey !== fk) {
            self.iconKey = fk;
            let decoded = null;
            try {
                decoded = mediaMod.decodeCover(fsImpl.readFileSync(file));
            } catch (e) { decoded = null; }
            if (decoded && decoded.w >= 64 && decoded.h >= 64) self.navIcon = decoded;
            else self.navIcon = null;
        }
        if (self.navIcon) self.iconL0Sig = 'L0:' + fk;
        else self.iconL0Sig = '';
        self.iconL0 = {
            usable: !!self.navIcon,
            sig: self.iconL0Sig,
            sha1: '',
            mtimeMs: mtime,
            navTs: navTs,
            bytes: bytes,
            decodedW: self.navIcon ? self.navIcon.w : 0,
            decodedH: self.navIcon ? self.navIcon.h : 0,
        };
    }

    function writeHudJson(now, extra) {
        const nav = self.lastNavInfo ? self.lastNavInfo.nav : null;
        const navInfo = self.lastNavInfo ? self.lastNavInfo.check : null;
        const st = self.stageState || stageMod.createStageState();
        const stageObj = self.lastStageInfo ? self.lastStageInfo.stage : st;
        const lanes = self.lanesInfo || { present: false, check: { valid: false, reason: 'missing' }, file: null };
        const lanesFile = lanes.file || {};
        const vision = readJsonCached(cache, 'vision', path.join(args.runtimeDir, 'vision.json'), fsImpl) || {};
        const layerNames = Object.keys(self.layers);
        // v0.11.4: the banner layer is removed; banner stays false for schema compat.
        const layersObj = { banner: false, main: false, then: false, main_h: false };
        for (let i = 0; i < layerNames.length; i++) {
            const n = layerNames[i];
            if (n === 'banner') continue;
            if (n in layersObj) layersObj[n] = self.visibleLayers[n] === true || (self.mode === 'nav' && self.layers[n] && self.rendered && self.rendered.byName[n]);
        }
        const maneuverPlan = {
            kind: stageObj.kind || (stageObj.stageState ? stageObj.stageState.kind : 'unknown'),
            split: !!stageObj.split,
            stage: stageObj.stage || '',
            displayKind: stageObj.displayKind || 'unknown',
            displayLabel: stageObj.displayLabel || stageObj.label || '',
            actionLabel: stageObj.label || '',
            roadNameValid: stageObj.roadNameValid || '',
            stageThresholdM: stageObj.thresholdM === undefined ? null : stageObj.thresholdM,
            stageThresholdRawM: stageObj.thresholdRawM === undefined ? null : stageObj.thresholdRawM,
            hysteresisM: (stageObj.tuning && stageObj.tuning.hysteresis !== undefined) ? stageObj.tuning.hysteresis : stageMod.DEFAULT_TUNING.hysteresis,
            speedKmh: stageObj.speedKmh === undefined ? null : stageObj.speedKmh,
            speedSource: stageObj.speedSource || 'fallback',
            thresholdT: stageObj.tuning ? stageObj.tuning.T : stageMod.DEFAULT_TUNING.T,
            thresholdMin: stageObj.tuning ? stageObj.tuning.MIN : stageMod.DEFAULT_TUNING.MIN,
            thresholdMax: stageObj.tuning ? stageObj.tuning.MAX : stageMod.DEFAULT_TUNING.MAX,
            distanceAtSwitchM: stageObj.distanceAtSwitchM === undefined ? null : stageObj.distanceAtSwitchM,
            stageChangedAt: stageObj.stageChangedAt || 0,
            stageReason: stageObj.stageReason || '',
            maneuverKey: stageObj.maneuverKey || '',
            held: !!(navInfo && navInfo.held === true),
            splitSource: stageObj.splitSource || '',
            splitUnknown: !!(stageObj.tuning && stageObj.tuning.splitUnknown),
            unknownSplit: !!(stageObj.split && stageObj.unknownSplit),
            rawSegmentTotal: stageObj.rawSegmentTotal === undefined ? null : stageObj.rawSegmentTotal,
            rawRoadName: stageObj.rawRoadName === undefined ? '' : stageObj.rawRoadName,
            locked: !!stageObj.latched,
            goalHint: stageObj.goalHint || null,
            goalHintEnabled: stageObj.goalHintEnabled !== false,
            hintSource: stageObj.hintSource || '',
            hintText: stageObj.hintText || '',
            variant: stageObj.variant || '',
        };
        const doc = {
            version: 2,
            updatedAt: now,
            enabled: !args.noHud,
            configHud: self.settings.hud,
            visible: !!self.visible,
            profile: self.profile,
            profileSource: self.profileSource,
            mode: self.mode,
            layout: self.stageLayout || '',
            stageLayout: self.stageLayout || '',
            yieldReason: self.yieldReason || '',
            rejectReason: self.rejectReason || '',
            displayReason: self.displayReason || '',
            nav: {
                active: !!(nav && nav.active === true),
                stale: !!(nav && nav.stale === true),
                held: !!(navInfo && navInfo.held === true),
                holdMode: navInfo && navInfo.holdMode ? navInfo.holdMode : '',
                holdUntil: navInfo && navInfo.holdUntil ? navInfo.holdUntil : 0,
                holdRemainingMs: navInfo && navInfo.holdRemainingMs ? navInfo.holdRemainingMs : 0,
                sourceAgeMs: navInfo && navInfo.sourceAgeMs !== null && navInfo.sourceAgeMs !== undefined
                    ? navInfo.sourceAgeMs : null,
                ageMs: navInfo ? navInfo.ageMs : null,
                actionCode: nav && nav.maneuver ? nav.maneuver.actionCode : null,
                modifierCode: nav && nav.maneuver ? nav.maneuver.modifierCode : null,
                kind: stageObj.kind || 'unknown',
                distanceMeters: nav ? nav.distanceToManeuverMeters : null,
                distanceText: st.distanceText === undefined ? null : st.distanceText,
                unit: st.distanceUnit || '',
                roadName: nav && typeof nav.roadName === 'string' ? nav.roadName : '',
                segmentTotalMeters: nav ? nav.segmentTotalMeters : null,
                lanesValid: !!(lanes.check && lanes.check.valid),
                laneCount: lanes.file && Array.isArray(lanes.file.lanes) ? lanes.file.lanes.length : 0,
                lanesReason: lanes.check ? lanes.check.reason : '',
                lanesRejectReason: lanes.file && lanes.file.rejectReason ? lanes.file.rejectReason : '',
                thenPresent: false,
                exitNumber: nav && nav.exitName ? nav.exitName : '',
                confirmed: !!self.navConfirmed,
            },
            maneuverPlan: maneuverPlan,
            lanesFile: {
                present: !!(lanes.file),
                capturedAt: lanes.check && lanes.check.capturedAt !== null && lanes.check.capturedAt !== undefined
                    ? lanes.check.capturedAt : null,
                processedAt: lanes.file && lanes.file.processedAt !== undefined ? lanes.file.processedAt : null,
                ageMs: lanes.check && lanes.check.ageMs !== null && lanes.check.ageMs !== undefined
                    ? lanes.check.ageMs
                    : (lanes.file && typeof lanesTimestamp(lanes.file) === 'number' && isFinite(lanesTimestamp(lanes.file)) && lanesTimestamp(lanes.file) > 0
                        ? (now - lanesTimestamp(lanes.file)) : null),
                sourceStale: lanes.file && typeof lanes.file.stale === 'boolean' ? lanes.file.stale : null,
                state: lanes.file ? lanes.file.state || null : null,
                confidence: lanes.file && typeof lanes.file.confidence === 'number' ? lanes.file.confidence : null,
                confidenceThreshold: lanes.file && typeof lanes.file.confidenceThreshold === 'number' ? lanes.file.confidenceThreshold : null,
                stableFrames: lanes.file ? Number(lanes.file.stableFrames) || 0 : 0,
                mapContextOk: lanes.file && lanes.file.mapContext && typeof lanes.file.mapContext.ok === 'boolean' ? lanes.file.mapContext.ok : null,
                geometryOk: lanes.file && lanes.file.quality && typeof lanes.file.quality.geometryOk === 'boolean' ? lanes.file.quality.geometryOk : null,
                highlightAdopted: lanes.file && typeof lanes.file.highlightAdopted === 'boolean' ? lanes.file.highlightAdopted : null,
                displayReason: lanes.file && lanes.file.displayReason ? lanes.file.displayReason : '',
                rejectReason: lanes.file && lanes.file.rejectReason ? lanes.file.rejectReason : '',
                source: lanes.file && lanes.file.source ? lanes.file.source : null,
                displayable: !!(lanes.file && lanes.file.displayable),
                roi: lanes.file && lanes.file.roi ? lanes.file.roi : null,
            },
            vision: {
                daemonAlive: vision.daemonAlive === true,
                grabberAlive: vision.grabberAlive === true,
                failureStreak: Number(vision.failureStreak) || 0,
                backoffMs: Number(vision.backoffMs) || 0,
                lastError: vision.lastError ? String(vision.lastError).slice(0, 200) : '',
                captureMs: typeof vision.captureMs === 'number' ? vision.captureMs : null,
                lastProcMs: typeof vision.lastProcMs === 'number' ? vision.lastProcMs : null,
                avgProcMs: typeof vision.avgProcMs === 'number' ? vision.avgProcMs : null,
                captureIntervalMs: typeof vision.captureIntervalMs === 'number' ? vision.captureIntervalMs : null,
                configErrors: Array.isArray(vision.configErrors) ? vision.configErrors.slice(0, 8) : [],
                state: vision.state || null,
            },
            stageTransition: 'cut',
            layers: layersObj,
            renderedKey: self.renderedKey || '',
            upload: {
                bytesTotal: self.upload.bytesTotal,
                lastFrameBytes: self.upload.lastFrameBytes,
                frames: self.upload.frames,
                full: self.upload.full,
                partial: self.upload.partial,
                partialFailed: self.upload.partialFailed,
                none: self.upload.none,
                byLayer: {
                    banner: Object.assign({}, self.upload.byLayer.banner),
                    main: Object.assign({}, self.upload.byLayer.main),
                    then: Object.assign({}, self.upload.byLayer.then),
                    main_h: Object.assign({}, self.upload.byLayer.main_h),
                },
                lastMode: self.upload.lastMode || '',
                lastReason: self.upload.lastReason || '',
            },
            claim: {
                held: !!self.claimHeld,
                others: self.claimNames || [],
                standingOn: self.claimStandingOn === true,
                failed: !!self.claimFailed,
            },
            target: {
                state: self.targetState || '',
                holder: self.targetHolder || '',
                size: self.hudSize ? (self.hudSize.w + 'x' + self.hudSize.h) : '',
                quarantine: self.crQuarantine || '',
            },
            status: self.statusDiag || emptyStatusDiag(args.status),
            ready: !!self.ready,
            targets: String(self.targets || (cr && cr.targets) || ''),
            hudSize: self.hudSize ? (self.hudSize.w + 'x' + self.hudSize.h) : '',
            fontLoaded: !!self.fontLoaded || !!self.font,
            stageEvaluated: !!self.stageEvaluated,
            iconL0: {
                usable: !!(self.iconL0 && self.iconL0.usable),
                sig: (self.iconL0 && self.iconL0.sig) || '',
                sha1: (self.iconL0 && self.iconL0.sha1) || '',
                mtimeMs: (self.iconL0 && self.iconL0.mtimeMs) || 0,
                navTs: (self.iconL0 && self.iconL0.navTs) || 0,
                bytes: (self.iconL0 && self.iconL0.bytes) || 0,
                decodedW: (self.iconL0 && self.iconL0.decodedW) || 0,
                decodedH: (self.iconL0 && self.iconL0.decodedH) || 0,
            },
            errors: self.errors.slice(0, 8),
        };
        if (extra) Object.assign(doc, extra);
        const text = JSON.stringify(doc);
        if (text !== self.lastHudJson || now - self.lastHudWriteAt >= 1000) {
            try {
                util.writeJsonAtomic(path.join(args.runtimeDir, 'hud.json'), doc);
            } catch (e) {
                pushError('hud.json write failed: ' + (e && e.message || e));
            }
            self.lastHudJson = text;
            self.lastHudWriteAt = now;
        }
        return doc;
    }

    function setOutcomeHidden(reason, now, extra) {
        self.mode = 'hidden';
        self.visible = false;
        self.rejectReason = reason || '';
        self.displayReason = '';
        if (extra && extra.yieldReason !== undefined) self.yieldReason = extra.yieldReason;
        hideAllLayers();
        self.renderedKey = '';
        self.prevState = null;
        holdClaim(false, now);
    }

    self.step = function (nowMs) {
        if (self.stopped) return null;
        const now = typeof nowMs === 'number' ? nowMs : clock();
        self.lastStepAt = now;
        try {
            return stepInner(now);
        } catch (e) {
            pushError('tick error: ' + (e && e.stack || e));
            try { setOutcomeHidden('error', now); } catch (e2) {}
            return writeHudJson(now);
        }
    };

    function stepInner(now) {
        const args2 = args;
        self.errors = [];
        self.stageEvaluated = false;
        // 1. files
        const displayRaw = readJsonCached(cache, 'display', args2.displaySettings, fsImpl);
        const settings = parseDisplay(displayRaw);
        self.settings = settings;
        self.profile = layout.resolveProfile(settings.hudProfile);
        self.profileSource = layout.profileSource(settings.hudProfile);
        const nav = readJsonCached(cache, 'nav', args2.nav, fsImpl);
        const lanes = readJsonCached(cache, 'lanes', args2.lanes, fsImpl);
        const vehicle = readJsonCached(cache, 'vehicle', args2.vehicle, fsImpl);
        const map = readMap();
        const tuningRaw = readTuningRaw();
        const requireStatus = !(tuningRaw && tuningRaw.requireStatus === false);
        const statusParse = yieldMod.normalizeStatusParse(tuningRaw && tuningRaw.statusParse);
        const statusFormat = yieldMod.normalizeStatusFormat(tuningRaw && tuningRaw.statusFormat);
        self.tuningRaw = tuningRaw;
        const statusText = readTextCached(cache, 'status', args2.status, fsImpl);
        const status = yieldMod.parseStatus(statusText, { statusParse: statusParse, statusFormat: statusFormat });
        self.lastNavInfo = { nav: nav, check: navActiveCheck(nav, now, tuningRaw) };
        const navCheck = self.lastNavInfo.check;
        self.lanesInfo = { file: lanes || null, check: lanesValidCheck(lanes, now, navCheck.valid, settings, tuningRaw) };

        // 2. nav confirm (2 consecutive polls)
        if (navCheck.valid) {
            self.navConfirmCount++;
            if (self.navConfirmCount >= NAV_CONFIRM_POLLS) self.navConfirmed = true;
        } else {
            self.navConfirmCount = 0;
            self.navConfirmed = false;
            self.stageState = stageMod.resetStageState(self.stageState);
        }

        // 3. status/claims tracking + yield evaluation
        if (status.available) { self.lastStatusOkAt = now; self.statusMissingSince = 0; }
        else if (!self.lastStatusOkAt) { if (!self.statusMissingSince) self.statusMissingSince = now; }
        const statusUnavailableMs = status.available ? 0 : (self.lastStatusOkAt ? now - self.lastStatusOkAt : now - (self.statusMissingSince || now));
        let statusStat = null;
        try { statusStat = fsImpl.statSync(args2.status); } catch (e) { statusStat = null; }
        self.statusDiag = Object.assign(emptyStatusDiag(args2.status), {
            present: !!statusStat,
            bytes: statusStat ? (Number(statusStat.size) || 0) : 0,
            mtimeMs: statusStat && statusStat.mtime ? new Date(statusStat.mtime).getTime() : 0,
            available: status.available === true,
            parseMode: status.parseMode || 'unrecognized',
            statusFormat: status.statusFormat || statusFormat,
            guidance: status.guidance === true,
            popup: status.popup === true,
            panelFallback: status.panelFallback === true,
            matches: status.matches || { guidance: [], popup: [], panelFallback: [] },
            mentions: status.mentions || [],
            slotScenes: Array.isArray(status.slotScenes) ? status.slotScenes : [],
            guidanceCandidates: Array.isArray(status.guidanceCandidates) ? status.guidanceCandidates : [],
            statusUnavailableMs: statusUnavailableMs,
        });
        const claims = yieldMod.readClaims(args2.claims, SELF_CLAIM, now, fsImpl);
        self.claimFailed = claims.failed;
        self.claimNames = claims.names;
        self.claimStandingOn = claims.standingOn;
        const yReason = yieldMod.yieldReason({
            otherClaim: claims.other,
            standingOn: claims.standingOn,
            status: status,
            statusAvailable: status.available,
            statusUnavailableMs: statusUnavailableMs,
            requireStatus: requireStatus,
        });

        // target transient handling bookkeeping
        const transientStates = ['waiting', 'suspended', 'stalled', 'loaded'];
        const isTransient = transientStates.indexOf(self.targetState) >= 0;
        if (isTransient && !self.targetStartedAt) self.targetStartedAt = now;
        if (!isTransient) self.targetStartedAt = 0;

        // Priority 1: disabled
        if (args2.noHud || !settings.hud) {
            self.yieldReason = '';
            setOutcomeHidden('disabled', now);
            return writeHudJson(now);
        }
        // Priority 2: quarantine / target availability / size
        if (self.crQuarantine) {
            self.buildBlocked = true;
            self.yieldReason = 'quarantine';
            setOutcomeHidden('quarantine', now);
            return writeHudJson(now);
        }
        if (self.ready && !self.buildBlocked) {
            const targets = String(self.targets || '');
            if (targets && !(/(^|\s)hud(\s|$)/.test(targets))) {
                self.buildBlocked = true;
                setOutcomeHidden('hud_unavailable', now);
                return writeHudJson(now);
            }
            if (self.hudSize && (self.hudSize.w !== HUD_W || self.hudSize.h !== HUD_H)) {
                self.buildBlocked = true;
                setOutcomeHidden('hud_wrong_size', now);
                return writeHudJson(now);
            }
        }
        if (self.buildBlocked) {
            setOutcomeHidden(self.rejectReason || 'hud_unavailable', now);
            return writeHudJson(now);
        }
        // Priority 3: nav not confirmed
        if (!navCheck.valid || !self.navConfirmed) {
            self.yieldReason = '';
            setOutcomeHidden(navCheck.staleFail ? 'stale_failsafe' : 'nav_inactive', now);
            return writeHudJson(now);
        }
        // Priority 4: yield (claims / stock guidance / popup / panel fallback / status)
        if (yReason) {
            self.yieldReason = yReason;
            setOutcomeHidden(yReason, now, { yieldReason: yReason });
            return writeHudJson(now);
        }
        self.yieldReason = '';
        // Priority 5: target transient WAIT
        if (isTransient && self.prevState) {
            if (now - self.targetStartedAt > TARGET_TRANSIENT_MS) {
                setOutcomeHidden('target_transient_timeout', now);
                return writeHudJson(now);
            }
            self.mode = 'wait';
            self.rejectReason = '';
            holdClaim(true, now);
            self.visible = false;
            return writeHudJson(now);
        }

        // Priority 6: SHOW navigation layout
        const font = getFont();
        if (!font) {
            setOutcomeHidden('font_unavailable', now);
            return writeHudJson(now);
        }
        refreshIcon(nav, now);
        self.stageEvaluated = true;
        const built = buildRenderState({
            nav: nav, vehicle: vehicle, settings: settings, lanes: lanes, stageState: self.stageState,
            map: map, tuning: tuningRaw, navIcon: self.navIcon, iconL0Sig: self.iconL0Sig, now: now,
        });
        self.stageState = built.stage;
        self.lastStageInfo = built;
        self.stageLayout = built.stageLayout;
        self.profile = built.profile;

        const rendered = renderMod.renderState(built.renderState, font);
        if (self.layersReady && self.layerProfile && self.layerProfile !== built.profile) {
            dropLayers();
        }
        if (!cr) {
            // No renderer (dry run): still compute outputs for hud.json.
            self.mode = 'nav';
            self.rejectReason = '';
            self.displayReason = built.lanesCheck.valid ? 'nav_lane' : '';
            self.renderedKey = rendered.visualKey;
            self.rendered = rendered;
            self.prevState = built.renderState;
            self.visible = true;
            self.stageLayout = built.stageLayout;
            return writeHudJson(now);
        }
        if (!self.ready) {
            // Layers are created after the renderer says hello (ready).
            self.mode = 'nav';
            self.rejectReason = 'waiting_renderer';
            self.visible = false;
            self.rendered = rendered;
            self.renderedKey = rendered.visualKey;
            self.prevState = built.renderState;
            return writeHudJson(now);
        }
        const diff = renderMod.diffMode(self.prevState, built.renderState);
        const missingLayer = !self.layersReady || rendered.layers.some(function (l) { return !self.layers[l.name]; });
        let uploadMode = diff.mode;
        let dirty = diff.rects;
        if (missingLayer) {
            dropLayers();
            createLayersFor(built.profile, rendered);
            uploadMode = 'full'; dirty = [];
        } else if (self.needFullResend) {
            uploadMode = 'full'; dirty = [];
        }
        if (uploadMode !== 'none' || self.needFullResend) {
            uploadRendered(rendered, uploadMode, dirty, uploadMode === 'full');
            self.needFullResend = false;
            if (uploadMode !== 'none') self.renderedKey = rendered.visualKey;
        } else {
            self.upload.none++;
            self.upload.lastMode = 'none';
            self.upload.lastReason = 'unchanged';
        }
        self.rendered = rendered;
        self.prevState = built.renderState;
        self.mode = 'nav';
        self.rejectReason = '';
        self.displayReason = built.lanesCheck.valid ? 'nav_lane' : '';
        self.stageLayout = built.stageLayout;
        self.visible = self.targetState === 'shown' || (self.targetState === '' && self.ready);
        holdClaim(true, now);
        if (args2.dumpDir && rendered.visualKey !== self.lastDumpKey) {
            self.lastDumpKey = rendered.visualKey;
            dumpLayers(args2.dumpDir, 'hud', rendered);
        }
        return writeHudJson(now);
    }

    // cluster-render events
    self.handleReady = function () {
        self.ready = true;
        self.needFullResend = true;
        markAllLayersNeedFull();
        if (self.buildBlocked) return;
        if (self.layerProfile) {
            // Reconnected: layers replayed by the client; resend full frames.
            return;
        }
    };
    self.handleTarget = function (target, state, holder, reason) {
        if (target !== 'hud') return;
        self.targetState = state || '';
        self.targetHolder = holder || '';
        if (self.targetState !== '' && self.targetState !== 'shown' && self.targetState !== 'waiting' &&
            self.targetState !== 'suspended' && self.targetState !== 'stalled' && self.targetState !== 'loaded') {
            // e.g. hidden/disabled/error
        }
        if (self.targetState === 'shown') self.visible = self.mode === 'nav';
    };
    self.handleQuarantine = function (reason) {
        self.crQuarantine = reason || 'quarantined';
    };
    self.handleRefused = function (op, ref, reason) {
        pushError('refused ' + op + ' ref=' + ref + ' ' + reason);
    };
    self.handleLayer = function (ref, state, reason) {
        if (state === 'error') pushError('layer error ref=' + ref + ' ' + reason);
    };
    self.handleDisconnected = function () {
        self.ready = false;
        self.visible = false;
    };

    self.close = function () {
        holdClaim(false, clock());
        self.stopped = true;
    };

    if (cr && typeof cr.on === 'function') {
        cr.on('ready', self.handleReady);
        cr.on('target', self.handleTarget);
        cr.on('quarantine', self.handleQuarantine);
        cr.on('refused', self.handleRefused);
        cr.on('layer', self.handleLayer);
        cr.on('disconnected', self.handleDisconnected);
    }
    return self;
}

/* ---------- fixture / offline dump ---------- */

function runFixture(args) {
    const font = mediaMod.loadFont(__dirname);
    let fixture;
    try {
        fixture = JSON.parse(fs.readFileSync(args.fixture, 'utf8'));
    } catch (e) {
        throw new Error('cannot read fixture ' + args.fixture + ': ' + (e && e.message || e));
    }
    const now = typeof fixture.now === 'number' ? fixture.now : Date.now();
    const settings = parseDisplay({ display: Object.assign({
        hud: true, hudProfile: fixture.profile || 'auto', hudShowLanes: true, hudGoalHint: true,
    }, fixture.display || {}) });
    const nav = fixture.nav || null;
    const vehicle = fixture.vehicle || null;
    const lanes = fixture.lanes || null;
    const base = JSON.parse(fs.readFileSync(args.map, 'utf8'));
    let override = null;
    try { override = JSON.parse(fs.readFileSync(args.mapOverride, 'utf8')); } catch (e) { override = fixture.mapOverride || null; }
    if (!override && fixture.mapOverride) override = fixture.mapOverride;
    const map = stageMod.mergeManeuverMap(base, override);
    let navIcon = null, iconL0Sig = '';
    if (fixture.iconFile) {
        try {
            const img = mediaMod.decodeCover(fs.readFileSync(fixture.iconFile));
            if (img && img.w >= 64 && img.h >= 64) { navIcon = img; iconL0Sig = 'L0:' + fileKey(fixture.iconFile); }
        } catch (e) {}
    }
    // A fixture may set confirmPolls=0 to skip confirmation (offline render uses nav directly).
    const built = buildRenderState({
        nav: nav, vehicle: vehicle, settings: settings, lanes: lanes,
        stageState: fixture.stageState || stageMod.createStageState(),
        map: map, tuning: fixture.tuning || null, navIcon: navIcon, iconL0Sig: iconL0Sig, now: now,
    });
    // Optional forced layout/profile for layout-only fixtures.
    if (fixture.layout) built.renderState.layout = fixture.layout;
    const rendered = renderMod.renderState(built.renderState, font);
    if (args.dumpDir) {
        const name = fixture.name || 'hud-fixture';
        dumpLayers(args.dumpDir, name, rendered);
        util.writeFileAtomic(path.join(args.dumpDir, name + '.json'), Buffer.from(JSON.stringify({
            profile: built.renderState.profile,
            layout: built.renderState.layout,
            visualKey: rendered.visualKey,
            stage: built.stage.stage,
            kind: built.stage.kind,
            distanceText: built.stage.distanceText,
            lanesValid: built.lanesCheck.valid,
            layers: rendered.layers.map(function (l) { return { name: l.name, w: l.rect.w, h: l.rect.h, rect: l.rect }; }),
        }, null, 2) + '\n', 'utf8'));
    }
    const summary = {
        name: fixture.name || 'hud-fixture',
        profile: rendered.byName.main ? built.renderState.profile : built.renderState.profile,
        layout: built.renderState.layout,
        stage: built.stage.stage,
        kind: built.stage.kind,
        variant: built.stage.variant,
        visualKey: rendered.visualKey,
        layers: rendered.layers.map(function (l) { return l.name; }),
    };
    console.log(JSON.stringify(summary));
    return summary;
}

function main() {
    const args = parseArgs(process.argv.slice(2));
    if (args.dumpDir && args.fixture) {
        runFixture(args);
        return;
    }
    const cr = new ClusterRender('carwith_hud', args.socket);
    const controller = createHudController({ args: args, cr: cr });
    cr.connect();
    controller.step(Date.now());
    const timer = setInterval(function () {
        try { controller.step(Date.now()); } catch (e) { log('loop: ' + (e && e.message || e)); }
    }, POLL_MS);
    function stop() {
        clearInterval(timer);
        try { controller.close(); } catch (e) {}
        try { cr.close(); } catch (e) {}
        process.exit(0);
    }
    process.once('SIGTERM', stop);
    process.once('SIGINT', stop);
}

if (require.main === module) main();

module.exports = {
    POLL_MS: POLL_MS,
    SELF_CLAIM: SELF_CLAIM,
    NAV_MAX_AGE_MS: NAV_MAX_AGE_MS,
    NAV_HARD_MAX_AGE_MS: NAV_HARD_MAX_AGE_MS,
    LANES_MAX_AGE_MS: LANES_MAX_AGE_MS,
    navHardMaxAgeMs: navHardMaxAgeMs,
    lanesMaxAgeMs: lanesMaxAgeMs,
    lanesTimestamp: lanesTimestamp,
    TARGET_TRANSIENT_MS: TARGET_TRANSIENT_MS,
    HUD_W: HUD_W,
    HUD_H: HUD_H,
    parseArgs: parseArgs,
    parseDisplay: parseDisplay,
    navActiveCheck: navActiveCheck,
    lanesValidCheck: lanesValidCheck,
    lanesSchemaOk: lanesSchemaOk,
    buildRenderState: buildRenderState,
    createHudController: createHudController,
    runFixture: runFixture,
    fileKey: fileKey,
    readJsonCached: readJsonCached,
};

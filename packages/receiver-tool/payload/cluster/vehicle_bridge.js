'use strict';

/**
 * CarWith vehicle data bridge (Node 8 / ES2017).
 *
 * Reads a small set of BMW SOME/IP signals (the same interfaces used by the
 * iDrive 7 Cockpit+ project) through /usr/lib/someip.node and writes a compact
 * snapshot to /run/carwith/vehicle.json for cluster_media.js.
 *
 * It is deliberately best-effort: if the SOME/IP native module, the OAP
 * generator or an interface is unavailable, it logs and keeps the affected
 * fields as null so the cluster shows "--" instead of failing.
 */
const cp = require('child_process');
const fs = require('fs');
const path = require('path');
const unitsMod = require('./units.js');

function parseArgs(argv) {
    const out = {
        out: '/run/carwith/vehicle.json',
        runtimeDir: '/run/carwith',
        configDir: '',
        manifest: path.join(__dirname, 'vehicle_manifest.json'),
        db: '/etc/oap/someip/someip-interfaces.json',
        someipModule: process.env.CARWITH_SOMEIP_MODULE || '',
        intervalMs: 200,
        knobOut: '',
    };
    for (let i = 0; i < argv.length; i++) {
        const a = argv[i];
        if (a === '--out' && i + 1 < argv.length) out.out = argv[++i];
        else if (a === '--runtime-dir' && i + 1 < argv.length) out.runtimeDir = argv[++i];
        else if (a === '--config-dir' && i + 1 < argv.length) out.configDir = argv[++i];
        else if (a === '--manifest' && i + 1 < argv.length) out.manifest = argv[++i];
        else if (a === '--db' && i + 1 < argv.length) out.db = argv[++i];
        else if (a === '--someip-module' && i + 1 < argv.length) out.someipModule = argv[++i];
        else if (a === '--knob-out' && i + 1 < argv.length) out.knobOut = argv[++i];
        else if (a === '--interval-ms' && i + 1 < argv.length) out.intervalMs = Math.max(200, parseInt(argv[++i], 10) || 500);
    }
    if (!out.configDir) out.configDir = path.join(out.runtimeDir, 'someip');
    if (!out.knobOut) out.knobOut = path.join(out.runtimeDir, 'knob.json');
    return out;
}

function log(message) {
    process.stderr.write('carwith-vehicle: ' + String(message) + '\n');
}

function mkdirp(dir) {
    if (!dir || fs.existsSync(dir)) return;
    mkdirp(path.dirname(dir));
    try { fs.mkdirSync(dir); } catch (e) { if (!fs.existsSync(dir)) throw e; }
}

function num(v) {
    return typeof v === 'number' && isFinite(v) ? v : null;
}

function writeJsonAtomic(file, data) {
    const dir = path.dirname(file);
    try { mkdirp(dir); } catch (e) {}
    const tmp = file + '.' + process.pid + '.' + Date.now() + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(data) + '\n', 'utf8');
    fs.renameSync(tmp, file);
}

function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }

function state() {
    return {
        updatedAt: Date.now(),
        someip: false,
        error: '',
        tpms: { FL: {}, FR: {}, RL: {}, RR: {} },
        rawTpms: { p: {}, t: {}, target: {}, psiSeen: false },
        unitsRaw: {},
        units: unitsMod.decodeUnits(null, null, null),
        v12: null,
        soc12: null,
        altitudeM: null,
        altitudeSource: '',
        altitudeAt: 0,
        headingDeg: null,
        headingSource: '',
        headingAt: 0,
        oilTempC: null,
        coolantTempC: null,
        gearboxOilC: null,
        rpm: null,
        speedKmh: null,
        torqueNm: null,
        torqueRawNm: null,
        powerKw: null,
        boostBar: null,
        avgFuelL100: null,
        instFuelL100: null,
        fuelLh: null,
        odoKm: null,
        tripKm: null,
        gLong: null,
        gLat: null,
        maxG: null,
        gWindowMs: 60000,
        udsFuel: false,
        uds: false,
        udsError: '',
        injVolumeRaw: null,
        bcClicks: 0,
        lastBcAt: 0,
        lastBcSource: "",
        watchErrors: [],
    };
}

const ST = state();
/* Left-stalk BC button tracking (same decoding as idrive7-cockpit-plus):
 * operationColumnStalks bit 0x40; a short release (<= 1200 ms) is one click.
 * KombiIF pack counter is a fallback when the stalk broadcast is absent. */
const BC = {
    stalk: {},
    kombiSeen: false,
    kombiBcBase: null,
    kombiSelBase: null,
    rawStalk: null,
    rawKombi: "",
};
let notifyBcChange = null;

/* iDrive rotary controller (FrontCCU) -> /run/carwith/knob.json. The OAP app
 * toggles an xView adjustment mode and carwith-ui consumes these events. */
const KNOB_INVERT = false;
const KNOB_HISTORY = 16;
const KNOB = {
    seq: 0, at: 0, op: '', delta: 0, dir: '', pressed: false,
    available: false, error: '', events: [], updatedAt: Date.now(),
};
let knobPrevN = null;
let knobPrevPressed = false;
let knobFile = '';

function knobPayload() {
    return {
        seq: KNOB.seq,
        at: KNOB.at,
        op: KNOB.op,
        delta: KNOB.delta,
        dir: KNOB.dir,
        pressed: KNOB.pressed,
        available: KNOB.available,
        error: KNOB.error,
        events: KNOB.events.slice(),
        updatedAt: Date.now(),
    };
}

function writeKnob() {
    if (!knobFile) return;
    try { writeJsonAtomic(knobFile, knobPayload()); } catch (e) { log('knob write failed: ' + (e && e.message || e)); }
}

function setKnobUnavailable(error) {
    KNOB.available = false;
    KNOB.error = String(error || '').slice(0, 200);
    writeKnob();
}

function knobEvent(op, delta, dir, pressed) {
    KNOB.seq += 1;
    KNOB.at = Date.now();
    KNOB.op = op;
    KNOB.delta = delta;
    KNOB.dir = dir;
    KNOB.pressed = !!pressed;
    KNOB.available = true;
    KNOB.error = '';
    const event = { seq: KNOB.seq, at: KNOB.at, op: op, delta: delta, dir: dir, pressed: !!pressed };
    KNOB.events.push(event);
    if (KNOB.events.length > KNOB_HISTORY) KNOB.events.shift();
    return event;
}

/* Decoding follows Hyperionism/idrive7-cockpit-plus cockpit_menu.js
 * (275-301/371-375): frontRotaryEncoderOperation is a 16-bit wrapping counter,
 * frontRotaryEncoderPushButton flags a push, and deflection names appear in
 * the same payload. 15/15 is the idle/empty packet. */
function decodeKnobValue(v) {
    if (!isObj(v)) return null;
    const n = num(v.frontRotaryEncoderOperation);
    const pb = v.frontRotaryEncoderPushButton;
    const def = v.frontRotaryEncoderDeflection;
    const pressed = pb === 1 || pb === 2 || /^DREHGEBER_(KURZ|LANG)_GEDRUECKT$/.test(String(pb));
    let defDir = '';
    ['NORD', 'OST', 'SUED', 'WEST'].forEach(function (name, j) {
        if (def === 1 + j * 3 || def === 2 + j * 3 ||
            (String(def).indexOf(name + '_') === 0 && /_(KURZ|LANG)_GEDRUECKT$/.test(String(def)))) defDir = name;
    });
    if (pb === 15 && def === 15) {
        if (n !== null) knobPrevN = n;
        return { empty: true, delta: 0, pressed: false, defDir: defDir };
    }
    let delta = 0;
    if (n !== null) {
        if (knobPrevN === null) knobPrevN = n;
        else {
            delta = ((n - knobPrevN + 32768) & 65535) - 32768;
            knobPrevN = n;
        }
    }
    const risingPress = pressed && !knobPrevPressed;
    knobPrevPressed = pressed;
    let dir = '';
    if (delta !== 0) dir = (delta > 0) !== KNOB_INVERT ? 'right' : 'left';
    return { empty: false, delta: delta, dir: dir, pressed: risingPress, held: pressed, defDir: defDir };
}

function feedKnob(v) {
    let decoded;
    try { decoded = decodeKnobValue(v); } catch (e) {
        setKnobUnavailable('decode: ' + (e && e.message || e));
        return;
    }
    if (!decoded) return;
    const wasAvailable = KNOB.available;
    if (!KNOB.available) { KNOB.available = true; KNOB.error = ''; }
    if (decoded.empty) {
        // Empty packet only refreshes the counter baseline.
        if (!wasAvailable) writeKnob();
        return;
    }
    let changed = false;
    if (decoded.delta !== 0) {
        knobEvent('rotate', decoded.delta, decoded.dir, false);
        log('knob rotate delta=' + decoded.delta + ' dir=' + decoded.dir);
        changed = true;
    }
    if (decoded.pressed) {
        knobEvent('press', 0, '', true);
        log('knob pressed');
        changed = true;
    }
    if (changed) writeKnob();
}


function isObj(v) {
    return !!v && typeof v === "object";
}

function triggerBcClick(reason, nowMs) {
    const now = typeof nowMs === "number" ? nowMs : Date.now();
    const src = reason || "bc";
    const minGap = ST.lastBcSource && ST.lastBcSource !== src ? 650 : 160;
    if (ST.lastBcAt > 0 && now - ST.lastBcAt < minGap) return false;
    ST.lastBcAt = now;
    ST.bcClicks = (ST.bcClicks || 0) + 1;
    ST.lastBcSource = src;
    ST.updatedAt = now;
    if (notifyBcChange) {
        try { notifyBcChange(); } catch (e) {}
    }
    return true;
}

function feedStalk(v, nowMs, channel) {
    const now = typeof nowMs === "number" ? nowMs : Date.now();
    const raw = isObj(v) ? v.operationColumnStalks : v;
    if (typeof raw === "number" && isFinite(raw)) BC.rawStalk = raw;
    if (typeof raw !== "number" || !isFinite(raw) || raw < 0 || raw >= 255) return false;
    const chKey = channel || "default";
    const bcPressed = (raw & 0x40) !== 0;
    let st = BC.stalk[chKey];
    if (!st) {
        BC.stalk[chKey] = { bcDown: bcPressed, downAt: bcPressed ? now : 0 };
        return false;
    }
    if (isObj(v)) {
        const hba = String(v.statusPushButtonMainBeamAssistant || "").toUpperCase();
        if (hba && /GEDRUECKT|PRESSED|ACTIVE|ON/.test(hba) && !/KEINE|NOT|INACTIVE|OFF/.test(hba)) {
            st.bcDown = false;
            return false;
        }
    }
    if (bcPressed) {
        if (!st.bcDown) {
            st.bcDown = true;
            st.downAt = now;
        }
        return false;
    }
    if (st.bcDown) {
        const heldMs = now - st.downAt;
        st.bcDown = false;
        if (heldMs >= 0 && heldMs <= 1200) return triggerBcClick("stalk_" + chKey, now);
    }
    return false;
}

function feedKombiSelection(v, nowMs) {
    if (!isObj(v)) return false;
    const c1 = typeof v.statusActivationInstrumentPackContent === "number" && v.statusActivationInstrumentPackContent < 65535
        ? v.statusActivationInstrumentPackContent : null;
    const c2 = typeof v.statusActivationInstrumentPackBC === "number" && v.statusActivationInstrumentPackBC < 2147483647
        ? v.statusActivationInstrumentPackBC : null;
    if (c1 === null && c2 === null) return false;
    BC.rawKombi = String(c1) + ":" + String(c2);
    if (c2 !== null) {
        BC.kombiSeen = true;
        if (BC.kombiBcBase === null || BC.kombiBcBase === undefined) {
            BC.kombiBcBase = c2;
            return false;
        }
        if (c2 !== BC.kombiBcBase) {
            BC.kombiBcBase = c2;
            return triggerBcClick("kombi_sel", nowMs);
        }
        return false;
    }
    if (BC.kombiSeen) return false;
    if (BC.kombiSelBase === null || BC.kombiSelBase === undefined) {
        BC.kombiSelBase = c1;
        return false;
    }
    if (String(c1) !== String(BC.kombiSelBase)) {
        BC.kombiSelBase = c1;
        return triggerBcClick("kombi_sel", nowMs);
    }
    return false;
}

/* Crankshaft torque is signed: negative during overrun/engine braking (and a
 * raw value around 0 when the engine is off).  The BC card shows drive power
 * and torque, so the shown values are clamped to non-negative; the signed
 * raw value stays in vehicle.json for diagnostics. */
function applyTorque(raw) {
    if (num(raw) === null || raw >= 4095) return;
    const signed = Math.round((raw * 0.5 - 1023.5) * 10) / 10;
    ST.torqueRawNm = signed;
    ST.torqueNm = Math.max(0, signed);
    recomputePower();
}

function recomputePower() {
    if (num(ST.torqueNm) !== null && num(ST.rpm) !== null) {
        const torque = Math.max(0, ST.torqueNm);
        const kw = torque * ST.rpm * Math.PI * 2 / 60 / 1000;
        ST.powerKw = Math.max(0, Math.round(kw * 10) / 10);
    } else {
        ST.powerKw = null;
    }
}

/* Instant consumption in L/100 km from the DME fuel rate (L/h) and vehicle
 * speed.  At standstill there is no meaningful L/100 km value. */
function recomputeFuel(force) {
    if (!ST.udsFuel && !force) return;
    const lh = num(ST.fuelLh);
    const spd = num(ST.speedKmh);
    if (lh !== null && spd !== null && spd >= 5) {
        ST.instFuelL100 = Math.round((lh / spd * 100) * 10) / 10;
    } else {
        ST.instFuelL100 = null;
    }
}

function recomputeUnits() {
    const raw = ST.unitsRaw || {};
    ST.units = unitsMod.decodeUnits(raw.ext || null, raw.bn || null, raw.bc || null);
}

/* Rolling window maximum of total G (sqrt(long^2 + lat^2)); default 60 s. */
const gSamples = [];
function pruneGSamples(now) {
    const cutoff = now - (ST.gWindowMs || 60000);
    while (gSamples.length && gSamples[0].t < cutoff) gSamples.shift();
}
function updateMaxG(now) {
    const lon = num(ST.gLong);
    const lat = num(ST.gLat);
    if (lon === null && lat === null) {
        ST.maxG = null;
        return;
    }
    const g = Math.sqrt((lon || 0) * (lon || 0) + (lat || 0) * (lat || 0));
    gSamples.push({ t: now, g: g });
    pruneGSamples(now);
    let max = 0;
    for (let i = 0; i < gSamples.length; i++) if (gSamples[i].g > max) max = gSamples[i].g;
    ST.maxG = Math.round(max * 1000) / 1000;
}

function decodeAccelerationG(v) {
    if (!v || num(v) === null) return null;
    const raw = v;
    if (raw >= 65535) return null;
    const accel = raw * 0.002 - 65;
    const g = accel / 9.80665;
    return isFinite(g) ? g : null;
}

// iDrive 7 xView / navigation altitude. GPSData.GPSPositionExtendedCAN
// statusHeightGPSCAN is a 16-bit word in metres centred at 32768 (65535 none);
// Positioning.currentLocation.height.rawLengthMeter is the navigation fallback.
function decodeGpsHeight(raw) {
    const n = num(raw);
    if (n === null || n < 0 || n >= 65535) return null;
    const m = Math.round(n - 32768);
    return (m >= -1000 && m <= 10000) ? m : null;
}

function decodePositioningHeight(v) {
    if (!isObj(v) || v.heightValid === false || v.coordinatesValid === false) return null;
    const h = v.height;
    let m = null;
    if (isObj(h)) {
        if (num(h.rawLengthMeter) !== null) m = h.rawLengthMeter;
        else if (num(h.displayLength) !== null) m = h.displayLength;
    } else if (num(h) !== null) {
        m = h;
    }
    if (m === null) return null;
    const rounded = Math.round(m);
    return (rounded >= -1000 && rounded <= 10000) ? rounded : null;
}

function applyAltitude(m, source) {
    if (num(m) === null || m < -1000 || m > 10000) return;
    const at = Date.now();
    // Prefer the fresh GPS receiver height over the navigation fallback.
    if (source !== 'gps' && ST.altitudeSource === 'gps' && ST.altitudeAt && at - ST.altitudeAt < 10000) return;
    ST.altitudeM = Math.round(m);
    ST.altitudeSource = source;
    ST.altitudeAt = at;
}

// GPSPositionExtendedCAN.statusHeadingGPSCAN is one byte in 360/256 degree
// steps counting left; compass degrees (north 0, clockwise) = 360 - raw*1.40625.
// 255 means no heading. Positioning.currentLocation.heading is a fallback.
function decodeGpsHeading(raw) {
    const n = num(raw);
    if (n === null || n < 0 || n >= 255) return null;
    return ((Math.round(360 - n * 1.40625) % 360) + 360) % 360;
}

function decodePositioningHeading(v) {
    if (!isObj(v) || v.coordinatesValid === false) return null;
    const h = isObj(v.heading) ? v.heading.heading : v.heading;
    const n = num(h);
    if (n === null || !isFinite(n)) return null;
    return ((Math.round(n) % 360) + 360) % 360;
}

function applyHeading(deg, source) {
    const n = num(deg);
    if (n === null || !isFinite(n)) return;
    const at = Date.now();
    if (source !== 'gps' && ST.headingSource === 'gps' && ST.headingAt && at - ST.headingAt < 10000) return;
    ST.headingDeg = ((Math.round(n) % 360) + 360) % 360;
    ST.headingSource = source;
    ST.headingAt = at;
}

function pressureToBar(raw) {
    if (num(raw) === null || raw <= 0 || raw >= 65532) return null;
    const v = raw * 0.1;
    if (v >= 0.5 && v <= 6.5) return v;
    if (v >= 7.0 && v < 65.0) { ST.rawTpms.psiSeen = true; return v / 14.5038; }
    if (v >= 65.0 && v <= 600.0) return v / 100;
    return null;
}

function tempToC(raw) {
    if (num(raw) === null || raw >= 65532) return null;
    const v = raw - 40;
    const isF = ST.rawTpms.psiSeen;
    const c = isF ? ((v - 32) * 5 / 9) : v;
    return (c >= -45 && c <= 160) ? c : null;
}

function recomputeTpms() {
    const corners = ['FL', 'FR', 'RL', 'RR'];
    for (let i = 0; i < corners.length; i++) {
        const c = corners[i];
        const entry = ST.tpms[c] || (ST.tpms[c] = {});
        if (ST.rawTpms.p[c] !== undefined) entry.pressureBar = pressureToBar(ST.rawTpms.p[c]);
        if (ST.rawTpms.target[c] !== undefined) entry.targetBar = pressureToBar(ST.rawTpms.target[c]);
        if (ST.rawTpms.t[c] !== undefined) entry.tempC = tempToC(ST.rawTpms.t[c]);
    }
}

function updateTpms(kind, v) {
    if (!v || typeof v !== 'object') return;
    const map = [
        ['FL', 'actualValuePressureTyreFLH', 'actualValueTemperatureTyreFLH', 'targetPressureTyreFLH'],
        ['FR', 'actualValuePressureTyreFRH', 'actualValueTemperatureTyreFRH', 'targetPressureTyreFRH'],
        ['RL', 'actualValuePressureTyreRLH', 'actualValueTemperatureTyreRLH', 'targetPressureTyreRLH'],
        ['RR', 'actualValuePressureTyreRRH', 'actualValueTemperatureTyreRRH', 'targetPressureTyreRRH'],
    ];
    for (let i = 0; i < map.length; i++) {
        const corner = map[i][0], pf = map[i][1], tf = map[i][2], tgf = map[i][3];
        if (kind === 'pressure' && typeof v[pf] === 'number') ST.rawTpms.p[corner] = v[pf];
        else if (kind === 'target' && typeof v[tgf] === 'number') ST.rawTpms.target[corner] = v[tgf];
        else if (kind === 'temp' && typeof v[tf] === 'number') ST.rawTpms.t[corner] = v[tf];
    }
    recomputeTpms();
}

function decodeBattery2(v) {
    if (v && typeof v === 'object') {
        const s = v.conditionBatteryChargingCondition;
        if (num(s) !== null && s >= 0 && s <= 100) return s;
        if (Array.isArray(v.list) && v.list[0] && num(v.list[0].conditionBatteryChargingCondition) !== null) return v.list[0].conditionBatteryChargingCondition;
    }
    if (num(v) !== null && v >= 0 && v <= 100) return v;
    return null;
}

function bcToL100(rawVal, unitVal) {
    if (num(rawVal) === null || rawVal <= 0 || rawVal >= 6553) return null;
    if (unitVal === 7) return null;
    if (unitVal === 3) return 235.214583 / rawVal;
    if (unitVal === 2) return 282.480936 / rawVal;
    if (unitVal === 4) return 100 / rawVal;
    const u = String(unitVal || '').toUpperCase();
    if (/UNGUELTIG|UNBEFUELLT|INVALID/.test(u)) return null;
    if (/MPG_?_?US/.test(u)) return 235.214583 / rawVal;
    if (/MPG_?_?UK/.test(u)) return 282.480936 / rawVal;
    if (/KM_?_?S_?_?L/.test(u)) return 100 / rawVal;
    return rawVal;
}

function readExtra(file) {
    try {
        const j = JSON.parse(fs.readFileSync(file, 'utf8'));
        if (!j || typeof j !== 'object') return;
        if (num(j.v12) !== null) ST.v12 = j.v12;
        if (num(j.instFuelL100) !== null) ST.instFuelL100 = j.instFuelL100;
        if (num(j.fuelLh) !== null) ST.fuelLh = j.fuelLh;
        if (num(j.avgFuelL100) !== null && ST.avgFuelL100 === null) ST.avgFuelL100 = j.avgFuelL100;
        if (num(j.powerKw) !== null && ST.powerKw === null) ST.powerKw = j.powerKw;
    } catch (e) { /* optional */ }
}

/* Serialized native calls (someip.node deadlocks when called inline). */
const lanes = [[], []];
let running = false;
let urgentRun = 0;
const URGENT_RUN = 4;
function pump() {
    if (running) return;
    const setup = lanes[1].length > 0 && (!lanes[0].length || urgentRun >= URGENT_RUN);
    const job = setup ? lanes[1].shift() : lanes[0].shift();
    if (!job) return;
    urgentRun = setup ? 0 : urgentRun + 1;
    running = true;
    setImmediate(() => {
        let p;
        try { p = Promise.resolve(job.fn()); } catch (e) { p = Promise.reject(e); }
        p.then(job.resolve, job.reject).then(() => { running = false; pump(); });
    });
}
function nativeTick(fn, urgent) {
    return new Promise((resolve, reject) => {
        lanes[urgent ? 0 : 1].push({ fn: fn, resolve: resolve, reject: reject });
        pump();
    });
}

function ensureConfigs(args) {
    const dir = args.configDir;
    const marker = path.join(dir, 'acl.json');
    if (fs.existsSync(marker)) return true;
    try { mkdirp(dir); } catch (e) {}
    const gen = path.join(__dirname, 'someip_gen.js');
    const res = cp.spawnSync(process.execPath, [gen, args.db, args.manifest, '61010', dir], {
        encoding: 'utf8', timeout: 20000,
    });
    if (res.status !== 0) {
        log('someip config generation failed: ' + ((res.stderr || res.stdout || '').trim() || ('exit ' + res.status)));
        return false;
    }
    return fs.existsSync(marker);
}

function main() {
    const args = parseArgs(process.argv.slice(2));
    knobFile = args.knobOut;
    writeKnob();
    let someip = null;
    const someipPaths = args.someipModule ? [args.someipModule] : [
        '/usr/lib/someip.node', '/usr/lib/node_modules/someip.node', '/opt/oap/lib/someip.node', 'someip'
    ];
    let someipErrors = [];
    for (let i = 0; i < someipPaths.length; i++) {
        try {
            someip = require(someipPaths[i]);
            if (someip) break;
        } catch (e) {
            someipErrors.push(someipPaths[i] + ': ' + (e && e.message || e));
        }
    }
    if (!someip) {
        ST.error = 'someip module unavailable: ' + someipErrors.join(' | ').slice(0, 300);
        log(ST.error);
        setKnobUnavailable(ST.error);
    }
    let configsOk = false;
    if (someip) {
        configsOk = ensureConfigs(args);
        if (!configsOk) {
            ST.error = 'someip configs unavailable';
            setKnobUnavailable(ST.error);
        }
    }

    notifyBcChange = function () {
        try { writeJsonAtomic(args.out, ST); } catch (e) { log('bc write failed: ' + e.message); }
    };

    function noteWatchError(message) {
        log(message);
        const list = Array.isArray(ST.watchErrors) ? ST.watchErrors : (ST.watchErrors = []);
        list.push(String(message).slice(0, 200));
        if (list.length > 10) list.shift();
    }

    function loadConfig(iface) {
        const file = path.join(args.configDir, iface.replace(/\./g, '_') + '.json');
        return JSON.parse(fs.readFileSync(file, 'utf8'));
    }

    const timers = [];

    function watch(iface, instance, handlers) {
        if (!someip || !configsOk) return Promise.resolve(null);
        let cfg;
        try { cfg = loadConfig(iface); } catch (e) { noteWatchError('no config ' + iface + ': ' + e.message); return Promise.resolve(null); }
        return nativeTick(() => someip.buildProxy(cfg, String(instance)).then((px) => px.init().then(() => px)))
            .then((px) => nativeTick(() => {
                try {
                    px.subscribeToAvailability((a) => {
                        ST.someip = ST.someip || !!a;
                        if (iface === 'de.bmw.infotainment.controlelements.FrontCCU') {
                            if (a) { KNOB.available = true; KNOB.error = ''; writeKnob(); }
                            else setKnobUnavailable('FrontCCU unavailable');
                        }
                    });
                } catch (e) {}
                const fields = Object.keys(handlers);
                fields.forEach((f) => {
                    try {
                        px.subscribe({ name: f, onReceive: (v) => { try { handlers[f](v); } catch (e) { noteWatchError(iface + '.' + f + ': ' + e.message); } } });
                    } catch (e) { noteWatchError('subscribe ' + iface + '.' + f + ': ' + e.message); }
                    try {
                        if (cfg.fields && cfg.fields[f] && cfg.fields[f].getter) {
                            px.getValue(f, 3000).then((v) => { try { handlers[f](v); } catch (e) { noteWatchError(iface + '.' + f + ': ' + e.message); } }).catch(() => {});
                        }
                    } catch (e) {}
                });
                return px;
            }))
            .then((px) => {
                // TPMS is read-only (x_call): BMW's providers may never notify, so poll it.
                if (px && iface === 'de.bmw.infotainment.vehicle.TPMS') {
                    const timer = setInterval(() => {
                        Object.keys(handlers).forEach((f) => {
                            if (!(cfg.fields && cfg.fields[f] && cfg.fields[f].getter)) return;
                            nativeTick(() => px.getValue(f, 3000))
                                .then((v) => { try { handlers[f](v); } catch (e) {} })
                                .catch(() => {});
                        });
                    }, 10000);
                    timers.push(timer);
                }
                return px;
            })
            .catch((e) => {
                const message = 'watch ' + iface + ': ' + (e && e.message || e);
                noteWatchError(message);
                if (iface === 'de.bmw.infotainment.controlelements.FrontCCU') setKnobUnavailable(message);
                return null;
            });
    }

    const watches = [];
    if (someip && configsOk) {
        watches.push(watch('de.bmw.infotainment.vehicle.TPMS', '1', {
            statusTyrePressure: (v) => updateTpms('pressure', v),
            statusTyreTemperature: (v) => updateTpms('temp', v),
            statusTargetTyrePressure: (v) => updateTpms('target', v),
        }));
        watches.push(watch('de.bmw.infotainment.vehicle.CDS', '1', {
            statusEngineSpeed2: (v) => {
                const raw = v && v.actualValueRPMEngineCrankshaft;
                if (num(raw) !== null && raw < 65535) { ST.rpm = raw * 0.25; recomputePower(); }
            },
            statusEngineTemperature: (v) => {
                const cool = v && v.temperatureEngineDrive;
                const oil = v && v.temperatureEngineOilDrive;
                if (num(cool) !== null && cool !== 255) ST.coolantTempC = cool - 48;
                if (num(oil) !== null && oil !== 255) ST.oilTempC = oil - 48;
            },
            statusBattery2: (v) => {
                const s = decodeBattery2(v);
                if (s !== null) ST.soc12 = s;
            },
        }));
        watches.push(watch('de.bmw.infotainment.vehicle.CDS2', '1', {
            statusInjectionVolume: (v) => {
                if (v && num(v.injectionVolumeFuelEngine) !== null) ST.injVolumeRaw = v.injectionVolumeFuelEngine;
                if (v && ST.oilTempC === null && num(v.oilTemperature) !== null && v.oilTemperature !== 255) ST.oilTempC = v.oilTemperature - 48;
            },
            statusLongitudinalAccelerationMassCenter: (v) => {
                const raw = v && v.longitudinalAccelerationCentreOfGravity;
                const g = decodeAccelerationG(raw);
                if (g !== null) { ST.gLong = Math.round(g * 1000) / 1000; updateMaxG(Date.now()); }
            },
            statusLateralAccelerationMassCenter: (v) => {
                const raw = v && v.lateralAccelerationCentreOfGravity;
                const g = decodeAccelerationG(raw);
                if (g !== null) { ST.gLat = Math.round(g * 1000) / 1000; updateMaxG(Date.now()); }
            },
        }));
        watches.push(watch('de.bmw.infotainment.vehicle.Vehicle2', '1', {
            statusCarSpeed2: (v) => {
                const raw = v && v.speedVehicleCentreOfGravity;
                if (num(raw) !== null && raw < 65535) { ST.speedKmh = raw * 0.015625; recomputeFuel(); }
            },
        }));
        watches.push(watch('de.bmw.infotainment.drivingexcitement.FES', '1', {
            statusActualValueTorque2: (v) => {
                applyTorque(v && v.actualValueTorqueCrankshaft);
            },
            statusSwitchDriveDynamicSport2: (v) => {
                // FES displayBoostPressure is transmitted in 0.01 bar units.
                if (!v || num(v.displayBoostPressure) === null) return;
                const bar = Math.round(v.displayBoostPressure * 0.01 * 100) / 100;
                if (bar >= 0 && bar <= 10) ST.boostBar = bar;
            },
        }));
        watches.push(watch('de.bmw.infotainment.KombiIF', '1', {
            statusBordcomputerAverage: (v) => {
                if (!v || typeof v !== 'object') return;
                ST.unitsRaw = ST.unitsRaw || {};
                const prev = ST.unitsRaw.bc || {};
                ST.unitsRaw.bc = {
                    unitOfMeasurementConsumptionFuel: prev.unitOfMeasurementConsumptionFuel,
                    statusUnitOfMeasurementConsumptionBC: v.statusUnitOfMeasurementConsumptionBC,
                    statusUnitOfMeasurementSpeedBC: v.statusUnitOfMeasurementSpeedBC,
                };
                recomputeUnits();
                const c1 = v.consumptionAverage1BC1;
                const c2 = v.consumptionAverage2BC2;
                const raw = (num(c1) !== null && c1 > 0 && c1 < 4090) ? c1 : ((num(c2) !== null && c2 > 0 && c2 < 4090) ? c2 : null);
                if (raw === null) return;
                const l100 = bcToL100(raw * 0.1, v.statusUnitOfMeasurementConsumptionBC);
                if (num(l100) !== null && l100 > 0 && l100 <= 99.9) ST.avgFuelL100 = Math.round(l100 * 10) / 10;
            },
            statusBordcomputerTravelData: (v) => {
                if (!v || typeof v !== 'object') return;
                if (num(v.wayPassed) !== null && v.wayPassed < 65530) ST.tripKm = Math.round(v.wayPassed);
            },
            statusRangeTankStatus: (v) => {
                if (!v || typeof v !== 'object') return;
                if (num(v.mileageKilometre) !== null && v.mileageKilometre < 16777215) ST.odoKm = Math.round(v.mileageKilometre);
            },
            statusKombiSelection: (v) => feedKombiSelection(v, Date.now()),
        }));
        watches.push(watch('de.bmw.body.Light', '1', {
            IndicatorSteeringColumn: (v) => feedStalk(v, Date.now(), 'isc'),
            IndicatorSteeringColumnComplete: (v) => feedStalk(v, Date.now(), 'isc_complete'),
        }));
        watches.push(watch('de.bmw.infrastructure.analytics.BasicDataSet', '1', {
            basicDataSet: (v) => {
                if (!v || typeof v !== 'object') return;
                const raw = v.valueTemperatureTransmissionOil;
                if (num(raw) !== null && raw !== 255) {
                    const c = raw - 48;
                    if (c >= -40 && c <= 180) ST.gearboxOilC = c;
                }
            },
        }));
        watches.push(watch('de.bmw.infotainment.vehicle.Vehicle', '1', {
            statusNewCurrentUnitsStatusExt: (v) => {
                ST.unitsRaw = ST.unitsRaw || {};
                const prev = ST.unitsRaw.ext || {};
                // Keep any consumption/power fields that may be in the ext object;
                // the reference app decodes temperature, pressure, distance and fuel.
                ST.unitsRaw.ext = Object.assign({}, prev, v && typeof v === 'object' ? v : {});
                recomputeUnits();
            },
        }));
        watches.push(watch('de.bmw.infrastructure.EnvironmentalInformation', '1', {
            UnitBN2020: (v) => {
                ST.unitsRaw = ST.unitsRaw || {};
                ST.unitsRaw.bn = v && typeof v === 'object' ? v : null;
                recomputeUnits();
            },
        }));
        // Altitude shown by BMW xView: GPS receiver height (GPSData) plus the
        // navigation's matched position height as fallback.
        watches.push(watch('de.bmw.infotainment.GPSData', '1', {
            GPSPositionExtendedCAN: (v) => {
                if (!v) return;
                const m = decodeGpsHeight(v.statusHeightGPSCAN);
                if (m !== null) applyAltitude(m, 'gps');
                const h = decodeGpsHeading(v.statusHeadingGPSCAN);
                if (h !== null) applyHeading(h, 'gps');
            },
        }));
        watches.push(watch('de.bmw.infotainment.navigation.positioning.Positioning', 'Main_Instance', {
            currentLocation: (v) => {
                if (!v) return;
                const m = decodePositioningHeight(v);
                if (m !== null) applyAltitude(m, 'nav');
                const h = decodePositioningHeading(v);
                if (h !== null) applyHeading(h, 'nav');
            },
        }));
        // iDrive rotary knob for the OAP xView vertical-position adjustment.
        watches.push(watch('de.bmw.infotainment.controlelements.FrontCCU', '1', {
            statusRotaryEncoderState: (v) => feedKnob(v),
        }));
    }

    /* Read-only UDS over InternalTasu for values that SOME/IP fields do not
     * carry on this car: 12 V battery voltage, DME fuel rate (instant
     * consumption) and EGS transmission oil temperature. */
    let udsRetry = null;
    function startUds() {
        if (!someip || !configsOk) return;
        const tasuMod = require('./tasu_diag.js');
        const tasu = tasuMod.createTasu({
            nativeTick: nativeTick, someip: someip, loadConfig: loadConfig, log: log, noteWatchError: noteWatchError,
        });
        tasu.init().then(() => {
            ST.uds = true;
            ST.udsError = '';
            log('UDS/TASU ready; polling 12V, fuel rate and gearbox oil temperature');
            const picks = {};
            let busy = false;
            async function poll() {
                if (busy) return;
                busy = true;
                try {
                    const v12 = await tasuMod.readCandidates(tasu, tasuMod.DID_CONFIG.dme.ecu, tasuMod.DID_CONFIG.dme.v12, picks, 'v12');
                    if (v12 !== null) ST.v12 = Math.round(v12 * 100) / 100;
                    const rpm = num(ST.rpm) || 0;
                    if (rpm >= 250) {
                        const fuel = await tasuMod.readCandidates(tasu, tasuMod.DID_CONFIG.dme.ecu, tasuMod.DID_CONFIG.dme.fuelRate, picks, 'fuelRate');
                        if (fuel !== null) {
                            ST.fuelLh = Math.round(fuel * 100) / 100;
                            ST.udsFuel = true;
                            recomputeFuel(true);
                        }
                    } else if (ST.udsFuel) {
                        ST.fuelLh = 0;
                        recomputeFuel(true);
                    }
                    const gbx = await tasuMod.readCandidates(tasu, tasuMod.DID_CONFIG.egs.ecu, tasuMod.DID_CONFIG.egs.gearboxOil, picks, 'gearboxOil');
                    if (gbx !== null) ST.gearboxOilC = Math.round(gbx * 10) / 10;
                } catch (e) {
                    ST.udsError = String(e && e.message || e).slice(0, 160);
                } finally {
                    busy = false;
                }
            }
            const udsTimer = setInterval(poll, 5000);
            timers.push(udsTimer);
            setTimeout(poll, 1500);
        }).catch((error) => {
            ST.uds = false;
            ST.udsError = String(error && error.message || error).slice(0, 160);
            log('TASU/UDS unavailable: ' + ST.udsError);
            if (!udsRetry) {
                udsRetry = setTimeout(() => { udsRetry = null; startUds(); }, 60000);
            }
        });
    }

    Promise.all(watches).then(() => {
        log('someip ' + (someip ? 'loaded' : 'missing') + ', configs ' + (configsOk ? 'ok' : 'unavailable') + ', active interfaces: ' + watches.length);
        startUds();
    }).catch(() => {});

    const timer = setInterval(() => {
        readExtra(path.join(args.runtimeDir, 'vehicle-extra.json'));
        recomputePower();
        recomputeFuel();
        if (num(ST.gLong) !== null || num(ST.gLat) !== null) {
            updateMaxG(Date.now());
        } else {
            pruneGSamples(Date.now());
        }
        ST.updatedAt = Date.now();
        ST.error = ST.error || '';
        try { writeJsonAtomic(args.out, ST); } catch (e) { log('write failed: ' + e.message); }
    }, args.intervalMs);

    function stop() {
        clearInterval(timer);
        timers.forEach((t) => clearInterval(t));
        process.exit(0);
    }
    process.once('SIGTERM', stop);
    process.once('SIGINT', stop);
    ST.updatedAt = Date.now();
    try { writeJsonAtomic(args.out, ST); } catch (e) {}
}

if (require.main === module) main();

module.exports = {
    pressureToBar: pressureToBar,
    tempToC: tempToC,
    bcToL100: bcToL100,
    decodeBattery2: decodeBattery2,
    recomputeTpms: recomputeTpms,
    updateTpms: updateTpms,
    applyTorque: applyTorque,
    recomputePower: recomputePower,
    recomputeFuel: recomputeFuel,
    recomputeUnits: recomputeUnits,
    decodeAccelerationG: decodeAccelerationG,
    decodeGpsHeight: decodeGpsHeight,
    decodePositioningHeight: decodePositioningHeight,
    applyAltitude: applyAltitude,
    decodeGpsHeading: decodeGpsHeading,
    decodePositioningHeading: decodePositioningHeading,
    applyHeading: applyHeading,
    updateMaxG: updateMaxG,
    pruneGSamples: pruneGSamples,
    gSamples: gSamples,
    readExtra: readExtra,
    feedStalk: feedStalk,
    feedKombiSelection: feedKombiSelection,
    triggerBcClick: triggerBcClick,
    bc: BC,
    decodeKnobValue: decodeKnobValue,
    feedKnob: feedKnob,
    knob: KNOB,
    knobPayload: knobPayload,
    state: ST,
};

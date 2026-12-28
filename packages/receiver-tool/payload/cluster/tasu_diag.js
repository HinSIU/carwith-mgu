'use strict';

/**
 * Minimal read-only UDS over the head unit's InternalTasu SOME/IP interface.
 *
 * Used for the few BC-card values that the car does not publish over the
 * subscribed SOME/IP fields (12 V battery voltage, DME fuel rate for the
 * instant consumption, EGS transmission oil temperature).  Adapted from the
 * idrive7-cockpit-plus kit (GPL-3.0-only): diag.js / readonly-diag.js /
 * dids.js; see THIRD_PARTY_NOTICES.md.  Node 8 / ES2017 only.
 */

const TASU_IFACE = 'com.harman.infotainment.systemfunctions.tasu.tasu.InternalTasu';
const TASU_INSTANCE = 'SystemFunctionsInternalTasuInst1';
const TESTER = 0xF2;

function toBytes(value) {
    if (!value) return [];
    if (Buffer.isBuffer(value) || value instanceof Uint8Array) return Array.prototype.slice.call(value);
    if (Array.isArray(value)) return value.slice();
    if (value.data) return toBytes(value.data);
    if (typeof value === 'object' && typeof value.length === 'number') return Array.prototype.slice.call(value);
    return [];
}

/* Reply frame: 9-byte header; [2] 0x7F = transport reject, [6] = answering
 * ECU address, UDS reply starts at [9]. */
function parseTasuResponse(value) {
    if (!value || typeof value !== 'object') return null;
    const err = value.errorCode;
    if (err !== undefined && err !== null && err !== 'NO_ERROR' && err !== 0 && err !== '0') return null;
    const bytes = toBytes(value.udsResponse !== undefined ? value.udsResponse : value);
    if (bytes.length >= 5 && bytes[2] === 0x7F) return null;
    if (bytes.length < 10) return null;
    return { ecu: bytes[6], uds: bytes.slice(9) };
}

/* Turn a UDS positive reply into a number according to a candidate recipe:
 *   { ecu, did: 'F442', bytes: 2, at: 0, factor: 0.001, offset: 0, signed, min, max, timeoutMs }
 *   { ecu, obd: '42', ... }  -> OBD-II service 0x01 PID instead of UDS 0x22 DID. */
function parseDidValue(uds, candidate) {
    if (!uds || !uds.length || !candidate) return null;
    if (uds[0] === 0x7F) return null;
    const obd = candidate.obd !== undefined && candidate.obd !== null;
    if (obd) {
        const pid = parseInt(candidate.obd, 16);
        if (!(uds[0] === 0x41 && uds[1] === pid)) return null;
    } else {
        const did = parseInt(candidate.did, 16);
        if (!(uds[0] === 0x62 && ((uds[1] << 8) | uds[2]) === did)) return null;
    }
    const at = (obd ? 2 : 3) + (candidate.at || 0);
    const n = candidate.bytes || 1;
    if (uds.length < at + n) return null;
    let raw = 0;
    for (let i = 0; i < n; i++) raw = raw * 256 + uds[at + i];
    if (candidate.signed && raw >= Math.pow(2, 8 * n - 1)) raw -= Math.pow(2, 8 * n);
    const value = raw * (candidate.factor == null ? 1 : candidate.factor) + (candidate.offset || 0);
    if (!isFinite(value)) return null;
    if (candidate.min != null && value < candidate.min) return null;
    if (candidate.max != null && value > candidate.max) return null;
    return value;
}

function createTasu(hooks) {
    const nativeTick = hooks.nativeTick;
    const getSomeip = typeof hooks.someip === 'function' ? hooks.someip : function () { return hooks.someip; };
    const loadConfig = hooks.loadConfig;
    const log = hooks.log || function () {};
    const noteWatchError = hooks.noteWatchError || function () {};
    let proxy = null;
    let initPromise = null;
    let ready = false;
    const listeners = [];
    const misses = {};
    const silentUntil = {};
    const SILENT_AFTER = 5;
    const SILENT_FOR_MS = 60 * 1000;

    function onFrame(frame) {
        listeners.slice().forEach(function (fn) { try { fn(frame); } catch (e) {} });
    }

    function onResponse(value) {
        try {
            const frame = parseTasuResponse(value);
            if (frame) onFrame(frame);
        } catch (e) { /* ignore malformed event */ }
    }

    function init() {
        if (initPromise) return initPromise;
        initPromise = Promise.resolve().then(function () {
            const cfg = loadConfig(TASU_IFACE);
            return nativeTick(function () {
                return getSomeip().buildProxy(cfg, TASU_INSTANCE).then(function (px) {
                    return Promise.resolve(px.init()).then(function () { return px; });
                });
            }, true);
        }).then(function (px) {
            return nativeTick(function () {
                return Promise.resolve(px.subscribe({ name: 'sendTasuResponse', onReceive: onResponse })).then(function () { return px; });
            }, true);
        }).then(function (px) {
            proxy = px;
            ready = true;
            try {
                nativeTick(function () {
                    try { px.subscribeToAvailability(function (a) { ready = !!a; }); } catch (e) {}
                    if (typeof px.isAvailable === 'function') ready = !!px.isAvailable();
                    return null;
                }, true);
            } catch (e) {}
            log('UDS/TASU proxy ready');
            return px;
        }).catch(function (error) {
            noteWatchError('TASU init: ' + (error && error.message || error));
            throw error;
        });
        return initPromise;
    }

    function isSilent(ecu) {
        const until = silentUntil[ecu] || 0;
        if (until && Date.now() >= until) { delete silentUntil[ecu]; delete misses[ecu]; return false; }
        return until > Date.now();
    }

    function noteMiss(ecu) {
        misses[ecu] = (misses[ecu] || 0) + 1;
        if (misses[ecu] >= SILENT_AFTER) {
            silentUntil[ecu] = Date.now() + SILENT_FOR_MS;
            misses[ecu] = 0;
            log('TASU ECU 0x' + Number(ecu).toString(16).toUpperCase() + ': no answer ' + SILENT_AFTER + ' times, paused 60 s');
        }
    }

    function echoMatches(uds, sid, data) {
        if (!uds || !uds.length) return false;
        if (uds[0] === 0x7F && uds[1] === sid) return true;
        if (uds[0] !== sid + 0x40) return false;
        if (sid === 0x22) return uds[1] === data[0] && uds[2] === data[1];
        if (sid === 0x01) return uds[1] === data[0];
        return true;
    }

    function physical(target, sid, data, timeoutMs, accept) {
        if (!proxy || !ready) return Promise.resolve(null);
        if (isSilent(target)) return Promise.resolve(null);
        const bytes = Array.isArray(data) ? data.slice() : [];
        const timeout = timeoutMs || 1500;
        return new Promise(function (resolve) {
            let done = false;
            let timer = null;
            let hardTimer = null;
            function finish(value) {
                if (done) return;
                done = true;
                if (timer) clearTimeout(timer);
                if (hardTimer) clearTimeout(hardTimer);
                const at = listeners.indexOf(onFrameListener);
                if (at >= 0) listeners.splice(at, 1);
                resolve(value);
            }
            function onFrameListener(frame) {
                if (frame.ecu !== target) return;
                const uds = frame.uds;
                if (!uds || !uds.length) return;
                if (uds[0] === 0x7F && uds[2] === 0x78) {
                    if (uds[1] !== sid) return;
                    if (timer) clearTimeout(timer);
                    timer = setTimeout(function () { finish(null); }, 10000);
                    return;
                }
                if (accept ? !accept(uds) : !echoMatches(uds, sid, bytes)) return;
                finish(uds);
            }
            listeners.push(onFrameListener);
            hardTimer = setTimeout(function () { finish(null); }, timeout + 9000);
            const params = {
                sourceAddress: TESTER, targetAddress: target, serviceID: sid, subroutineID: 0,
                udsDataLength: bytes.length, udsData: Buffer.from(bytes), deadlockTime: 0,
            };
            function sendAttempt(retriesLeft) {
                if (done) return;
                let callPromise;
                try {
                    callPromise = nativeTick(function () {
                        return proxy.callMethod('sendTasuRequest', params, Math.max(3000, timeout + 2000));
                    }, true);
                } catch (e) {
                    finish(null);
                    return;
                }
                Promise.resolve(callPromise).then(function (reply) {
                    if (done) return;
                    let verdict = reply;
                    if (reply && typeof reply === 'object') {
                        if (reply.TasuErrorEnum !== undefined) verdict = reply.TasuErrorEnum;
                        else {
                            const keys = Object.keys(reply);
                            for (let i = 0; i < keys.length; i++) {
                                if (typeof reply[keys[i]] === 'string') { verdict = reply[keys[i]]; break; }
                            }
                        }
                    }
                    const text = verdict === undefined || verdict === null ? 'NO_ERROR' : String(verdict);
                    if (/TEMPORARILY_NOT_ACCEPTED|BUSY/i.test(text) && retriesLeft > 0) {
                        setTimeout(function () { sendAttempt(retriesLeft - 1); }, 300);
                        return;
                    }
                    if (text !== 'NO_ERROR' && text !== 'REQUEST_PENDING' && text !== '0' && text !== '1') {
                        finish(null);
                        return;
                    }
                    if (timer) clearTimeout(timer);
                    timer = setTimeout(function () { finish(null); }, timeout);
                }, function () { finish(null); });
            }
            sendAttempt(2);
        }).then(function (uds) {
            if (uds) {
                misses[target] = 0;
                return uds;
            }
            if (!isSilent(target)) noteMiss(target);
            return null;
        });
    }

    function reset() { proxy = null; ready = false; initPromise = null; }

    return { init: init, physical: physical, reset: reset, isReady: function () { return ready; } };
}

async function readCandidate(tasu, defaultEcu, candidate) {
    const obd = candidate.obd !== undefined && candidate.obd !== null;
    const did = obd ? null : parseInt(candidate.did, 16);
    const pid = obd ? parseInt(candidate.obd, 16) : null;
    const sid = obd ? 0x01 : 0x22;
    const data = obd ? [pid] : [did >> 8, did & 0xFF];
    const target = candidate.ecu != null ? candidate.ecu : defaultEcu;
    const accept = function (u) {
        if (u[0] === 0x7F && u[1] === sid) return true;
        return obd ? (u[0] === 0x41 && u[1] === pid) : (u[0] === 0x62 && ((u[1] << 8) | u[2]) === did);
    };
    const uds = await tasu.physical(target, sid, data, candidate.timeoutMs || 1000, accept);
    return parseDidValue(uds, candidate);
}

async function readCandidates(tasu, defaultEcu, list, picks, name) {
    const candidates = Array.isArray(list) ? list : [];
    const start = (picks && picks[name]) || 0;
    for (let k = 0; k < candidates.length; k++) {
        const index = (start + k) % candidates.length;
        const value = await readCandidate(tasu, defaultEcu, candidates[index]);
        if (value !== null) {
            if (picks) picks[name] = index;
            return value;
        }
    }
    return null;
}

/* Recipes from the iDrive 7 Cockpit+ app (read-only): DME 0x12, EGS 0x18, SME 0x07. */
const DID_CONFIG = {
    dme: {
        ecu: 18,
        fuelRate: [
            { did: '5656', bytes: 2, at: 0, factor: 0.00429153, min: 0, max: 150, timeoutMs: 900 },
            { obd: '5E', bytes: 2, at: 0, factor: 0.05, min: 0, max: 150, timeoutMs: 900 },
            { did: '4521', bytes: 2, at: 0, factor: 0.134228, min: 0, max: 150, timeoutMs: 900 },
        ],
        v12: [
            { did: 'F442', bytes: 2, at: 0, factor: 0.001, min: 5, max: 18, timeoutMs: 1000 },
            { ecu: 7, did: 'F442', bytes: 2, at: 0, factor: 0.001, min: 5, max: 18, timeoutMs: 1000 },
            { obd: '42', bytes: 2, at: 0, factor: 0.001, min: 5, max: 18, timeoutMs: 1000 },
        ],
    },
    egs: {
        ecu: 24,
        gearboxOil: [
            { did: '6000', bytes: 1, at: 0, factor: 1, offset: -40, min: -40, max: 160, timeoutMs: 1000 },
            { did: 'DA12', bytes: 1, at: 0, factor: 1, offset: -48, min: -40, max: 160, timeoutMs: 1000 },
        ],
    },
};

module.exports = {
    TASU_IFACE: TASU_IFACE,
    TASU_INSTANCE: TASU_INSTANCE,
    DID_CONFIG: DID_CONFIG,
    createTasu: createTasu,
    parseTasuResponse: parseTasuResponse,
    parseDidValue: parseDidValue,
    readCandidate: readCandidate,
    readCandidates: readCandidates,
};

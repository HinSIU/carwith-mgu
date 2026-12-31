'use strict';

// Automatically selects the connected phone's Bluetooth media source when
// CarWith music PCM is playing but the native CarLife music route is not
// taking the audio route. Node 8.16.2 / ES2017 compatible.

const fs = require('fs');
const {configs} = require('./native-menu-config.json');
const {create: createMediaSource} = require('./carlife_media_source');

const transportPath = process.env.CARWITH_TRANSPORT_JSON || '/run/carwith/transport.json';
const mediaConfigPath = process.env.CARWITH_MEDIA_CONFIG || '/var/opt/carwith/media-config.json';
const snapshotPath = process.env.CARWITH_MEDIASOURCE_JSON || '/run/carwith/mediasource.json';
const STALE_MS = 10000;
const FLOW_WINDOW_MS = 5000;
const MAX_PREVIOUS_SESSIONS = 4;

function log(message) {
    process.stderr.write('carwith-mediasource: ' + (message && message.message || message) + '\n');
}

let someip = null;
function loadSomeip() {
    if (someip) return someip;
    const modulePath = process.env.CARWITH_SOMEIP_MODULE || '/usr/lib/someip.node';
    try {
        someip = require(modulePath);
        return someip;
    } catch (error) {
        log('SOME/IP binding unavailable: ' + (error && error.message || error));
        process.exit(1);
    }
}

const proxies = new Map();
function proxy(key, instance) {
    const name = key + '/' + instance;
    if (!proxies.has(name)) {
        const pending = (async () => {
            if (!configs[key] || !/^[-a-zA-Z0-9_]+$/.test(instance)) throw Error('Invalid SOME/IP interface');
            const binding = loadSomeip();
            const client = await binding.buildProxy(configs[key], instance);
            await client.init();
            await new Promise((resolve, reject) => {
                // Keep this short enough that the first auto-selection window
                // still has time for retries if the HMI starts late.
                const timeout = setTimeout(() => reject(Error(instance + ' unavailable')), 8000);
                client.subscribeToAvailability(flag => {
                    if (flag) { clearTimeout(timeout); resolve(); }
                });
            });
            return client;
        })();
        proxies.set(name, pending);
        pending.catch(() => { if (proxies.get(name) === pending) proxies.delete(name); });
    }
    return proxies.get(name);
}

async function devices() {
    const device = await proxy('de.bmw.infotainment.devicemanager.devicepresentation.DevicePresentation', '1');
    return device.getValue('deviceList', 3500);
}

const now = Date.now;
let currentSession = null;
let lastSessionId = null;
let lastBridgeUpdates = -1;
const media = createMediaSource({
    proxy,
    devices,
    current: () => currentSession,
    log,
    now,
    config: readMediaConfig,
});

// Track growth of the bridge's forwarded PCM counter over a 5 s window. The
// old audioPackets counter also rises while packets are being dropped, which
// made flowing=true during silent playback.
function createFlowingTracker(clock) {
    const time = clock || now;
    let lastForwarded = null;
    let lastForwardedAt = 0;
    return {
        reset() {
            lastForwarded = null;
            lastForwardedAt = 0;
        },
        sample(bridge) {
            const forwarded = Number(bridge && bridge.audioForwarded);
            if (!isFinite(forwarded)) {
                return {forwardedGrowing: false, lastForwarded: lastForwarded == null ? 0 : lastForwarded,
                    lastForwardedAt};
            }
            const at = time();
            let grew = false;
            if (lastForwarded === null) {
                lastForwarded = forwarded;
            } else if (forwarded > lastForwarded) {
                lastForwarded = forwarded;
                lastForwardedAt = at;
                grew = true;
            } else if (forwarded < lastForwarded) {
                lastForwarded = forwarded;
                lastForwardedAt = 0;
            }
            const forwardedGrowing = grew ||
                (lastForwardedAt > 0 && at - lastForwardedAt <= FLOW_WINDOW_MS);
            return {
                forwardedGrowing,
                lastForwarded: lastForwarded == null ? 0 : lastForwarded,
                lastForwardedAt,
            };
        },
    };
}

const flowTracker = createFlowingTracker(now);

function createPreviousSessions(limit) {
    const cap = limit || MAX_PREVIOUS_SESSIONS;
    const items = [];
    return {
        push(session, at) {
            if (!session || !session.id) return items.slice();
            const summary = {
                session: session.id || '',
                targetReason: session.targetReason || '',
                selectedEntryId: session.selectedEntryId || '',
                desiredEntryId: session.desiredEntryId || '',
                sourceDone: session.sourceDone === true,
                reselects: session.reselects || 0,
                yielded: session.yielded === true,
                announceAt: session.announceAt || 0,
                attempts: session.attempts || 0,
                updatedAt: at !== undefined ? at : now(),
            };
            const filtered = items.filter(item => item.session !== summary.session);
            filtered.unshift(summary);
            items.length = 0;
            items.push.apply(items, filtered.slice(0, cap));
            return items.slice();
        },
        list() {
            return items.map(item => Object.assign({}, item));
        },
    };
}

const previousSessions = createPreviousSessions(MAX_PREVIOUS_SESSIONS);

function observePayload(bridge, forwardedGrowing) {
    const b = bridge || {};
    const announced = b.musicAnnounced === true;
    const routeState = b.musicRouteState !== undefined && isFinite(Number(b.musicRouteState))
        ? Number(b.musicRouteState) : -1;
    return {
        nativeMusic: announced,
        routeState,
        bridgeActive: announced === true && routeState === 4 && forwardedGrowing === true,
        paused: b.musicPaused === true,
        focus: b.musicFocusRequested === true,
        flowing: forwardedGrowing === true,
        forwardedGrowing: forwardedGrowing === true,
    };
}

function bridgeSummary(bridge, flow) {
    const b = bridge || {};
    const number = value => {
        const n = Number(value);
        return isFinite(n) ? n : 0;
    };
    const route = Number(b.musicRouteState);
    return {
        audioPackets: number(b.audioPackets),
        audioForwarded: number(b.audioForwarded),
        audioDropped: number(b.audioDropped),
        musicRouteState: isFinite(route) ? route : -1,
        musicAnnounced: b.musicAnnounced === true,
        musicConfigured: b.musicConfigured === true,
        musicFocusRequested: b.musicFocusRequested === true,
        musicLastDrop: b.musicLastDrop || '',
        forwardedGrowing: flow && flow.forwardedGrowing === true,
        lastForwarded: flow && flow.lastForwarded !== undefined ? flow.lastForwarded : 0,
        lastForwardedAt: flow && flow.lastForwardedAt ? flow.lastForwardedAt : 0,
    };
}

function readTransport() {
    try {
        return JSON.parse(fs.readFileSync(transportPath, 'utf8'));
    } catch (_) {
        return null;
    }
}

const CONFIG_BOOL = ['enabled', 'autoSelect', 'reselect', 'uniqueRowFallback', 'flowingGate'];
const CONFIG_NUM = ['maxReselects', 'verifyMs', 'announceSettleMs'];

function readMediaConfig() {
    let raw;
    try {
        raw = JSON.parse(fs.readFileSync(mediaConfigPath, 'utf8'));
    } catch (_) {
        return {};
    }
    if (!raw || typeof raw !== 'object') return {};
    const out = {};
    CONFIG_BOOL.forEach(key => { if (typeof raw[key] === 'boolean') out[key] = raw[key]; });
    CONFIG_NUM.forEach(key => {
        if (typeof raw[key] === 'number' && isFinite(raw[key])) out[key] = Math.max(0, Math.round(raw[key]));
    });
    return out;
}

function writeSnapshot(session, extra) {
    const data = media.snapshot(session, Object.assign({previousSessions: previousSessions.list()}, extra || {}));
    const temporary = snapshotPath + '.' + process.pid + '.tmp';
    try {
        fs.writeFileSync(temporary, JSON.stringify(data) + '\n', 'utf8');
        fs.renameSync(temporary, snapshotPath);
    } catch (error) {
        log('cannot write mediasource.json: ' + (error && error.message || error));
        try { fs.unlinkSync(temporary); } catch (_) {}
    }
}

async function tick() {
    const at = now();
    const transport = readTransport();
    const updatedAt = transport && Number(transport.updatedAt || 0);
    const stale = !updatedAt || at - updatedAt > STALE_MS;
    if (!transport || transport.state !== 'running' || !transport.session || stale) {
        if (currentSession) {
            log('CarWith session ended; media source tracking stopped');
            previousSessions.push(currentSession, at);
        }
        currentSession = null;
        lastSessionId = null;
        lastBridgeUpdates = -1;
        flowTracker.reset();
        writeSnapshot(null, {});
        return;
    }
    if (transport.session !== lastSessionId) {
        if (currentSession) previousSessions.push(currentSession, at);
        lastSessionId = transport.session;
        lastBridgeUpdates = -1;
        flowTracker.reset();
        currentSession = {
            id: transport.session,
            since: at,
            name: transport.phoneName || '',
            bluetoothAddress: transport.bluetoothAddress || '',
            focusReports: 0,
            sourceDone: false,
            failures: 0,
            nextTryAt: 0,
            desiredEntryId: '',
            desiredUniqueID: '',
            verifyAt: 0,
            reselects: 0,
            reselectStreak: 0,
            foreignEntryId: '',
            yielded: false,
            announceAt: 0,
            attempts: 0,
            targetReason: '',
            selectedEntryId: '',
            bridgeActive: false,
            routeState: -1,
            nativeMusic: false,
            routePaused: false,
            nativeRouteLogged: false,
            menuSummary: null,
            devicesSummary: [],
        };
        log('tracking CarWith session ' + transport.session);
    }
    if (!currentSession) return;
    const updates = Number(transport.bridgeUpdates || 0);
    const bridge = transport.bridge || {};
    const flow = flowTracker.sample(bridge);
    const payload = observePayload(bridge, flow.forwardedGrowing);
    const extra = bridgeSummary(bridge, flow);
    if (updates === lastBridgeUpdates) {
        // Periodic retry: the first HMI menu read can time out right after
        // session start, and the bridge may not send another status update.
        await media.retry(currentSession, payload);
        writeSnapshot(currentSession, extra);
        return;
    }
    lastBridgeUpdates = updates;
    await media.observe(currentSession, payload);
    writeSnapshot(currentSession, extra);
}

let running = false;
async function safeTick() {
    if (running) return;
    running = true;
    try { await tick(); }
    catch (error) { log(error); }
    finally { running = false; }
}

if (require.main === module) {
    log('starting media source selector');
    loadSomeip();
    setInterval(safeTick, 800);
    safeTick();
}

module.exports = {
    createFlowingTracker,
    createPreviousSessions,
    observePayload,
    bridgeSummary,
    tick,
    safeTick,
};

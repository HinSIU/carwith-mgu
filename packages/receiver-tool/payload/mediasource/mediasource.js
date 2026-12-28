'use strict';

// Automatically selects the connected phone's Bluetooth media source when
// CarWith music PCM is playing but the native CarLife music route is not
// taking the audio route. Node 8.16.2 / ES2017 compatible.

const fs = require('fs');
const {configs} = require('./native-menu-config.json');
const {create: createMediaSource} = require('./carlife_media_source');

const transportPath = process.env.CARWITH_TRANSPORT_JSON || '/run/carwith/transport.json';

function log(message) {
    process.stderr.write('carwith-mediasource: ' + (message && message.message || message) + '\n');
}

let someip;
try {
    someip = require('/usr/lib/someip.node');
} catch (error) {
    log('SOME/IP binding unavailable: ' + (error && error.message || error));
    process.exit(1);
}

const proxies = new Map();
function proxy(key, instance) {
    const name = key + '/' + instance;
    if (!proxies.has(name)) {
        const pending = (async () => {
            if (!configs[key] || !/^[-a-zA-Z0-9_]+$/.test(instance)) throw Error('Invalid SOME/IP interface');
            const client = await someip.buildProxy(configs[key], instance);
            await client.init();
            await new Promise((resolve, reject) => {
                // Keep this short enough that the 45 s auto-selection window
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

let currentSession = null;
let lastSessionId = null;
let lastBridgeUpdates = -1;
const media = createMediaSource({
    proxy,
    devices,
    current: () => currentSession,
    log,
});

function readTransport() {
    try {
        return JSON.parse(fs.readFileSync(transportPath, 'utf8'));
    } catch (_) {
        return null;
    }
}

async function tick() {
    const transport = readTransport();
    if (!transport || transport.state !== 'running' || !transport.session) {
        currentSession = null;
        lastSessionId = null;
        lastBridgeUpdates = -1;
        return;
    }
    if (transport.session !== lastSessionId) {
        lastSessionId = transport.session;
        lastBridgeUpdates = -1;
        currentSession = {
            since: Date.now(),
            name: transport.phoneName || '',
            bluetoothAddress: transport.bluetoothAddress || '',
            focusReports: 0,
            sourceDone: false,
            failures: 0,
            nextTryAt: 0,
        };
        log('tracking CarWith session ' + transport.session);
    }
    const updates = Number(transport.bridgeUpdates || 0);
    if (!currentSession || updates === lastBridgeUpdates && updates === 0) return;
    if (updates === lastBridgeUpdates) {
        // Periodic retry: the first HMI menu read can time out right after
        // session start, and the bridge may not send another status update.
        media.retry(currentSession);
        return;
    }
    lastBridgeUpdates = updates;
    const bridge = transport.bridge || {};
    media.observe(currentSession, {
        nativeMusic: bridge.musicRouteState === 4 && bridge.musicAnnounced === true,
        paused: bridge.musicPaused === true,
        focus: bridge.musicFocusRequested === true,
    });
}

let running = false;
async function safeTick() {
    if (running) return;
    running = true;
    try { await tick(); }
    catch (error) { log(error); }
    finally { running = false; }
}

log('starting media source selector');
setInterval(safeTick, 800);
safeTick();

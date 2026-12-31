'use strict';

// Adapted from the GPL-3.0-only carlife-media-source.js in
// JackieZ123430/mgu-carlife-plus. Switches the front media source to the
// connected phone's Bluetooth audio when CarLife PCM is not taking the route.

const menuKey = 'de.bmw.infotainment.hmi.hmimediastate.HmiMediaState';
const playerKey = 'de.bmw.infotainment.entertainment.mediaplayer.MediaPlayer';
const normalize = s => typeof s === 'string' ? s.toLowerCase().replace(/[\s_-]/g, '') : '';
const bluetooth = row => row && row.enabled === true && ['BLUETOOTH', 14].includes(row.iconKind) &&
    /^[1-9]\d{0,18}$/.test(String(row.id));

// Entries that belong to a projection / phone integration, not to the user's
// own media choice. If the bridge or a projection app re-selects one of these
// after we picked Bluetooth audio, treat it as a steal and reselect.
const PROJECTION_KINDS = ['SMARTPHONE', 13, 'CARPLAY', 16, 'MIRACAST', 15];
const RESELECT_DELAYS_MS = [3000, 8000, 20000];
const ANNOUNCE_GRACE_MS = 4000;
const MAX_MENU_ENTRIES = 24;
const MAX_DEVICES = 8;

const DEFAULT_SETTINGS = {
    enabled: true,
    autoSelect: true,
    reselect: true,
    maxReselects: 3,
    verifyMs: 3000,
    uniqueRowFallback: true,
    announceSettleMs: 1200,
    flowingGate: true,
};

function isProjectionKind(kind) {
    return PROJECTION_KINDS.includes(kind);
}

function entryById(menu, id) {
    if (!menu || !Array.isArray(menu.menuEntries)) return null;
    const wanted = String(id);
    return menu.menuEntries.filter(row => String(row && row.id) === wanted)[0] || null;
}

function nameMatch(entryName, friendly, phoneName) {
    const byFriendly = !!friendly && friendly === entryName;
    const bySession = !!phoneName && (phoneName === entryName || phoneName === friendly);
    if (byFriendly || bySession) return true;
    // CarWith's phone name may carry a model suffix (e.g. "vivo V2602A") while
    // the head-unit menu shows a marketing name. Accept a >=6 character token
    // that appears in the entry or friendly name.
    const tokens = String(phoneName || '').split(/[^a-z0-9]+/).filter(token => token.length >= 6);
    for (const token of tokens) {
        if ((entryName && entryName.indexOf(token) >= 0) || (friendly && friendly.indexOf(token) >= 0)) return true;
    }
    return false;
}

// With exactly one Bluetooth row and one connected BT phone the choice is
// unambiguous. Name matching and the CARLIFE role are only extra confirmation;
// once uniqueRowFallback is disabled, strict name matching is required again.
function uniqueCarlife(connected, settings) {
    if (!connected || connected.length !== 1) return false;
    if (settings && settings.uniqueRowFallback === false) return false;
    return true;
}

function target(menu, devices, manual, session, settings) {
    if (!menu || !['FRONT', 0].includes(menu.sink) || !Array.isArray(menu.menuEntries) ||
        !Array.isArray(devices) || devices.some(d => (d.active || []).some(
            role => ['CARPLAY', 'ANDROID_AUTO', 'MIRACAST'].includes(role)))) return;
    const rows = menu.menuEntries.filter(bluetooth);
    const connected = devices.filter(d => (d.connectedTechnologies || []).includes('BT') &&
        ((d.active || []).includes('BT_AUDIO') || (d.configured || []).includes('BT_AUDIO')));
    if (connected.length !== 1 || rows.length !== 1) return;
    const phone = connected[0], entry = rows[0];
    const phoneName = normalize(session && session.name);
    const friendly = normalize(phone.friendlyName);
    const entryName = normalize(entry.name);
    const byName = nameMatch(entryName, friendly, phoneName);
    const fallback = uniqueCarlife(connected, settings);
    if (!manual && !byName && !fallback) return;
    return {phone, entry, nameMatch: byName, uniqueRowFallback: fallback};
}

function targetReason(menu, devices, session, settings) {
    if (!menu) return 'menu missing';
    if (!['FRONT', 0].includes(menu.sink)) return 'sink=' + menu.sink;
    if (!Array.isArray(menu.menuEntries)) return 'no menuEntries';
    if (!Array.isArray(devices)) return 'no devices';
    if (devices.some(d => (d.active || []).some(role => ['CARPLAY', 'ANDROID_AUTO', 'MIRACAST'].includes(role)))) return 'other projection active';
    const rows = menu.menuEntries.filter(bluetooth);
    const connected = devices.filter(d => (d.connectedTechnologies || []).includes('BT') &&
        ((d.active || []).includes('BT_AUDIO') || (d.configured || []).includes('BT_AUDIO')));
    if (rows.length !== 1) return 'btRows=' + rows.length;
    if (connected.length !== 1) return 'btConnected=' + connected.length;
    const entryName = normalize(rows[0].name);
    const friendly = normalize(connected[0].friendlyName);
    const phoneName = normalize(session && session.name);
    if (nameMatch(entryName, friendly, phoneName)) return 'ok';
    if (uniqueCarlife(connected, settings)) return 'ok';
    // Generic menu labels such as "蓝牙音频" / "Bluetooth Audio" are expected on
    // some firmware; annotate them in the diagnostic reason.
    const generic = entryName === '蓝牙音频' || entryName === 'bluetoothaudio';
    return 'name mismatch menu=' + entryName + ' device=' + friendly +
        ' session=' + phoneName + (generic ? ' label=generic' : '');
}

function summarizeMenu(menu, limit) {
    if (!menu) return null;
    const cap = limit || MAX_MENU_ENTRIES;
    const rows = Array.isArray(menu.menuEntries) ? menu.menuEntries.slice(0, cap) : [];
    return {
        sink: menu.sink,
        selectedEntryId: menu.selectedEntryId != null ? String(menu.selectedEntryId) : '',
        entries: rows.filter(Boolean).map(row => {
            const item = {
                id: row.id != null ? String(row.id) : '',
                name: String(row.name != null ? row.name : '').slice(0, 80),
                iconKind: row.iconKind,
                enabled: row.enabled === true,
            };
            if (Array.isArray(row.subentries)) item.sub = row.subentries.length;
            else if (Array.isArray(row.sub)) item.sub = row.sub.length;
            return item;
        }),
    };
}

function summarizeDevices(devices, limit) {
    if (!Array.isArray(devices)) return [];
    const cap = limit || MAX_DEVICES;
    return devices.slice(0, cap).filter(Boolean).map(device => ({
        uniqueID: device.uniqueID,
        friendlyName: String(device.friendlyName != null ? device.friendlyName : '').slice(0, 80),
        active: Array.isArray(device.active) ? device.active.slice(0, 16) : [],
        configured: Array.isArray(device.configured) ? device.configured.slice(0, 16) : [],
        connected: device.connected === true,
        connectedTechnologies: Array.isArray(device.connectedTechnologies)
            ? device.connectedTechnologies.slice(0, 8) : [],
        present: device.present === true,
    }));
}

async function playing(proxy, instance, phone) {
    try {
        const player = await proxy(playerKey, instance);
        const values = await Promise.all([player.getValue('playerState', 900), player.getValue('deviceInfo', 900)]);
        const state = values[0], info = values[1];
        return ['PLAYER_STATE_PLAY', 1].includes(state) && info &&
            ((info.deviceId && info.deviceId === phone.uniqueID) ||
             (normalize(info.name) && normalize(info.name) === normalize(phone.friendlyName)));
    } catch (_) { return false; }
}

function unavailable() {
    const error = Error('CARLIFE_BT_SOURCE_UNAVAILABLE');
    error.userMessage = '请在原车媒体菜单中选择已连接手机的蓝牙音频';
    throw error;
}

// The head unit HMI and device presentation services can answer slowly right
// after the CarWith session starts (the first field run timed out at 1400 ms
// and never retried because no new bridge status arrived). Use a generous
// timeout and keep retrying until the 45 s session window closes.
const MENU_TIMEOUT_MS = 3500;
const SELECT_TIMEOUT_MS = 3000;
const RETRY_DELAY_MS = 1800;
const MAX_RETRY_DELAY_MS = 5000;
// Keep retrying for the whole session (not only the first 45 s) so a delayed
// HMI start or a transient route/module state change still gets audio.
const SESSION_WINDOW_MS = 1800000;
const START_DELAY_MS = 1800;

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }

function create({proxy, devices, current, peer, log, now = Date.now, config}) {
    const settings = typeof config === 'function'
        ? () => Object.assign({}, DEFAULT_SETTINGS, config() || {})
        : () => Object.assign({}, DEFAULT_SETTINGS, config || {});
    // `peer` is accepted for API compatibility only. The Bluetooth projection
    // link/AVRCP state is not authoritative for the media-source row on this
    // head unit (it can report connected while the front source stays on USB),
    // so the dead p2p link check was removed for v0.10.6.
    void peer;
    // Kept for the published playerKey/playing helper contract; automatic
    // selection now gates on CarLife music focus/announce instead of AVRCP.
    void playing;

    function note(session, message) {
        if (!session) return;
        if (!Array.isArray(session.history)) session.history = [];
        session.history.push({ at: now(), msg: String(message) });
        if (session.history.length > 16) session.history.shift();
    }

    function ensure(session) {
        if (!session) return session;
        if (session.desiredEntryId === undefined) session.desiredEntryId = '';
        if (session.desiredUniqueID === undefined) session.desiredUniqueID = '';
        if (session.selectedEntryId === undefined) session.selectedEntryId = '';
        if (session.verifyAt === undefined) session.verifyAt = 0;
        if (session.reselects === undefined) session.reselects = 0;
        if (session.reselectStreak === undefined) session.reselectStreak = 0;
        if (session.foreignEntryId === undefined) session.foreignEntryId = '';
        if (session.yielded === undefined) session.yielded = false;
        if (session.announceAt === undefined) session.announceAt = 0;
        if (session.attempts === undefined) session.attempts = 0;
        if (session.reselectExhausted === undefined) session.reselectExhausted = false;
        if (session.targetReason === undefined) session.targetReason = '';
        if (session.guardReason === undefined) session.guardReason = '';
        if (session.focusReports === undefined) session.focusReports = 0;
        if (session.nativeMusic === undefined) session.nativeMusic = false;
        if (session.bridgeActive === undefined) session.bridgeActive = false;
        if (session.routeState === undefined) session.routeState = -1;
        if (session.flowing === undefined) session.flowing = false;
        if (session.paused === undefined) session.paused = false;
        if (session.sourceDone === undefined) session.sourceDone = false;
        if (session.routePaused === undefined) session.routePaused = false;
        if (session.nativeRouteLogged === undefined) session.nativeRouteLogged = false;
        if (session.menuSummary === undefined) session.menuSummary = null;
        if (!Array.isArray(session.devicesSummary)) session.devicesSummary = [];
        if (!Array.isArray(session.history)) session.history = [];
        return session;
    }

    function retryDelay(session) {
        const failures = Math.max(1, Number(session && session.failures) || 1);
        return Math.min(MAX_RETRY_DELAY_MS, RETRY_DELAY_MS * Math.pow(2, failures - 1));
    }

    function eligible(session, manual) {
        if (!session || current() !== session) return false;
        const cfg = settings();
        if (cfg.enabled === false) return false;
        if (manual) return true;
        if (!cfg.autoSelect || session.yielded || session.sourceDone || session.paused) return false;
        const at = now();
        if (at - session.since < START_DELAY_MS || at - session.since >= SESSION_WINDOW_MS) return false;
        if (session.announceAt && at - session.announceAt < cfg.announceSettleMs) return false;
        return true;
    }

    function recordDiagnostics(session, menu, list) {
        if (!session) return;
        if (menu) session.menuSummary = summarizeMenu(menu);
        if (Array.isArray(list)) session.devicesSummary = summarizeDevices(list);
    }

    async function select(session, manual) {
        ensure(session);
        const cfg = settings();
        const valid = () => eligible(session, manual) &&
            (manual || (!session.sourceDone && !session.paused));
        if (!eligible(session, manual)) return manual ? unavailable() : undefined;
        const hmi = await proxy(menuKey, 'HMI_CID');
        const read = () => Promise.all([hmi.getValue('menu', MENU_TIMEOUT_MS), devices()]);
        const [menu, list] = await read();
        if (!valid()) return manual ? unavailable() : undefined;
        recordDiagnostics(session, menu, list);
        session.selectedEntryId = String(menu && menu.selectedEntryId != null ? menu.selectedEntryId : '');
        const found = target(menu, list, manual, session, cfg);
        if (!found) {
            if (!manual) {
                const reason = targetReason(menu, list, session, cfg);
                if (reason !== session.targetReason) {
                    session.targetReason = reason;
                    note(session, 'target: ' + reason);
                    log('Bluetooth target not ready: ' + reason);
                    if (reason === 'btRows=0' && session.bridgeActive && !session.routePaused) {
                        session.routePaused = true;
                        const pauseMessage = 'btRows=0 while CarLife route active; pausing source retries';
                        note(session, pauseMessage);
                        log(pauseMessage);
                    }
                }
            }
            return manual ? unavailable() : undefined;
        }
        if (session.targetReason) {
            session.targetReason = '';
            note(session, 'target ready');
        }
        const selected = String(menu.selectedEntryId);
        session.selectedEntryId = selected;
        if (selected === String(found.entry.id)) {
            session.desiredEntryId = String(found.entry.id);
            session.desiredUniqueID = found.phone.uniqueID;
            session.verifyAt = now() + cfg.verifyMs;
            session.sourceDone = true;
            session.reselectPending = false;
            log('factory Bluetooth source already selected (' + selected + ')');
            note(session, 'already selected ' + selected);
            return;
        }
        if (!manual) {
            // Only switch once CarLife has reported music focus or announced
            // its native music route. This avoids changing the user's source
            // while nothing is playing.
            const hasFocus = (session.focusReports || 0) >= 1 || session.nativeMusic === true;
            if (!hasFocus) {
                const guard = 'no-music-focus reports=' + (session.focusReports || 0);
                if (guard !== session.guardReason) {
                    session.guardReason = guard;
                    note(session, 'guard: ' + guard);
                    log('Bluetooth media source not ready yet: ' + guard + '; waiting and retrying');
                }
                session.nextTryAt = now() + retryDelay(session);
                return;
            }
            if (session.guardReason) {
                session.guardReason = '';
                note(session, 'guard cleared');
            }
        }
        const [fresh, phones] = await read();
        recordDiagnostics(session, fresh, phones);
        const latest = target(fresh, phones, manual, session, cfg);
        if (!valid() || !latest || String(fresh.selectedEntryId) !== selected ||
            String(latest.entry.id) !== String(found.entry.id) || latest.phone.uniqueID !== found.phone.uniqueID) {
            if (manual) unavailable();
            return;
        }
        await hmi.callMethod('selectMenuEntry', {id: latest.entry.id}, SELECT_TIMEOUT_MS);
        log('Requested factory Bluetooth media source ' + (manual ? 'manually' : 'automatically'));
        await sleep(550);
        if (current() !== session) return;
        const after = await hmi.getValue('menu', MENU_TIMEOUT_MS);
        const confirmed = !!(after && String(after.selectedEntryId) === String(latest.entry.id));
        if (confirmed) {
            session.desiredEntryId = String(latest.entry.id);
            session.desiredUniqueID = latest.phone.uniqueID;
            session.selectedEntryId = String(latest.entry.id);
            session.verifyAt = now() + cfg.verifyMs;
            session.sourceDone = true;
            session.reselectPending = false;
            session.failures = 0;
            log('Factory Bluetooth source selected');
            note(session, 'selected ' + latest.entry.id);
        } else {
            log('Factory Bluetooth source selection unconfirmed');
            note(session, 'selection unconfirmed');
            if (manual) unavailable();
            else {
                session.failures = (session.failures || 0) + 1;
                session.nextTryAt = now() + retryDelay(session);
            }
        }
    }

    function attempt(session) {
        ensure(session);
        const cfg = settings();
        if (!session || session.selecting || session.sourceDone || session.paused || session.yielded) return;
        if (cfg.enabled === false || cfg.autoSelect === false) return;
        if (session.bridgeActive && session.targetReason === 'btRows=0') {
            if (!session.routePaused) {
                session.routePaused = true;
                const message = 'btRows=0 while CarLife route active; pausing source retries';
                note(session, message);
                log(message);
            }
            return;
        }
        if (session.routePaused) session.routePaused = false;
        const at = now();
        if (at - session.since < START_DELAY_MS || at - session.since >= SESSION_WINDOW_MS) return;
        if (session.announceAt && at - session.announceAt < cfg.announceSettleMs) return;
        if (at < (session.nextTryAt || 0)) return;
        session.selecting = true;
        session.attempts = (session.attempts || 0) + 1;
        select(session, false).then(() => {
            if (!session.sourceDone && !session.paused) {
                // Guards were not met yet (focus reports, announce settle, etc.):
                // try again shortly instead of hammering the HMI every tick.
                session.nextTryAt = now() + retryDelay(session);
            } else {
                session.failures = 0;
            }
        }).catch((error) => {
            session.failures = (session.failures || 0) + 1;
            session.lastError = String(error && error.message || error).slice(0, 200);
            const delay = retryDelay(session);
            session.nextTryAt = now() + delay;
            note(session, 'attempt failed: ' + session.lastError);
            log('Bluetooth media source attempt ' + session.failures + ' failed: ' +
                session.lastError + '; retry in ' + delay + ' ms');
        }).then(() => {
            session.selecting = false;
        });
    }

    async function verify(session) {
        ensure(session);
        const cfg = settings();
        if (!session || current() !== session) return;
        if (cfg.enabled === false) return;
        const at = now();
        // The native CarLife route is the audible path on this head unit.
        // When it is active and forwarding audio, never treat the missing
        // Bluetooth row as a steal or a driver change.
        if (session.bridgeActive) {
            session.sourceDone = true;
            session.reselectPending = false;
            session.verifyAt = at + cfg.verifyMs;
            if (!session.nativeRouteLogged) {
                session.nativeRouteLogged = true;
                const routeMessage = 'native CarLife route active; stop reselecting';
                note(session, routeMessage);
                log(routeMessage);
            }
            return;
        }
        if (!session.desiredEntryId || session.yielded || session.verifying) return;
        if (session.reselectExhausted) return;
        if (!session.verifyAt || at < session.verifyAt) return;
        session.verifying = true;
        try {
            const hmi = await proxy(menuKey, 'HMI_CID');
            const menu = await hmi.getValue('menu', MENU_TIMEOUT_MS);
            if (current() !== session) return;
            recordDiagnostics(session, menu);
            const selected = String(menu && menu.selectedEntryId);
            session.selectedEntryId = selected;
            // During the native music announce window verification is
            // suspended (verifyAt=0); the next retry reschedules it.
            if (session.announceAt && at - session.announceAt < ANNOUNCE_GRACE_MS) {
                session.verifyAt = 0;
                return;
            }
            if (selected === String(session.desiredEntryId)) {
                session.reselectStreak = 0;
                session.verifyAt = at + cfg.verifyMs;
                return;
            }
            // If no PCM is flowing the source is still settling; only update
            // the snapshot instead of fighting the bridge/user.
            if (cfg.flowingGate !== false && !session.flowing) {
                session.verifyAt = at + cfg.verifyMs;
                note(session, 'verify paused: audio not flowing selected=' + selected);
                return;
            }
            const entry = entryById(menu, selected);
            const kind = entry ? entry.iconKind : '';
            const stolen = isProjectionKind(kind) ||
                (!!session.foreignEntryId && selected === String(session.foreignEntryId));
            if (stolen) {
                if (!cfg.reselect || session.reselects >= cfg.maxReselects) {
                    session.sourceDone = true;
                    session.reselectPending = false;
                    session.reselectExhausted = true;
                    session.verifyAt = at + cfg.verifyMs;
                    const message = 'media source verify failed: reselect limit reached (' +
                        cfg.maxReselects + ') selected=' + selected + ' kind=' + kind;
                    session.lastError = message;
                    note(session, message);
                    log(message);
                    return;
                }
                session.foreignEntryId = session.foreignEntryId || selected;
                session.reselects = (session.reselects || 0) + 1;
                session.reselectStreak = (session.reselectStreak || 0) + 1;
                const delay = RESELECT_DELAYS_MS[Math.min(session.reselects - 1, RESELECT_DELAYS_MS.length - 1)];
                session.nextTryAt = at + delay;
                session.sourceDone = false;
                session.reselectPending = true;
                session.verifyAt = at + cfg.verifyMs;
                const message = 'front media source stolen by bridge/projection (selected=' +
                    selected + ' kind=' + kind + ') reselect ' + session.reselects + '/' + cfg.maxReselects;
                note(session, message);
                log(message);
            } else {
                session.yielded = true;
                session.sourceDone = true;
                session.reselectPending = false;
                session.verifyAt = at + cfg.verifyMs;
                const message = 'front media source changed by driver (selected=' +
                    selected + ' kind=' + kind + ') stop reselecting';
                note(session, message);
                log(message);
            }
        } catch (error) {
            session.lastError = String(error && error.message || error).slice(0, 200);
            session.verifyAt = now() + cfg.verifyMs;
            const message = 'media source verify failed: ' + session.lastError;
            note(session, message);
            log(message);
        } finally {
            session.verifying = false;
        }
    }

    function applyBridgeState(session, payload, resetNative) {
        const wasNative = session.nativeMusic === true;
        if (payload.nativeMusic !== undefined) session.nativeMusic = payload.nativeMusic === true;
        else if (resetNative) session.nativeMusic = false;
        if (session.nativeMusic && !wasNative) {
            session.announceAt = now();
            session.verifyAt = 0;
            note(session, 'native music announced');
        }
        if (payload.routeState !== undefined) {
            const route = Number(payload.routeState);
            session.routeState = isFinite(route) ? route : -1;
        }
        if (payload.bridgeActive !== undefined) session.bridgeActive = payload.bridgeActive === true;
    }

    function observe(session, data) {
        ensure(session);
        if (!session || current() !== session) return;
        const payload = data || {};
        applyBridgeState(session, payload, true);
        session.flowing = payload.flowing === true;
        session.paused = payload.paused === true;
        session.focusReports = payload.focus && !payload.paused ? (session.focusReports || 0) + 1 : 0;
        if (session.desiredEntryId && !session.verifyAt && !session.yielded) {
            session.verifyAt = now() + settings().verifyMs;
        }
        attempt(session);
    }

    async function retry(session, data) {
        ensure(session);
        if (!session) return;
        if (data) {
            applyBridgeState(session, data, false);
            if (data.flowing !== undefined) session.flowing = data.flowing === true;
        }
        if (session.selecting || session.yielded) return;
        if (session.desiredEntryId) {
            if (session.reselectPending) {
                if (now() >= (session.nextTryAt || 0)) {
                    session.reselectPending = false;
                    attempt(session);
                }
                return;
            }
            if (!session.verifyAt && !session.verifying) {
                session.verifyAt = now() + settings().verifyMs;
            }
            await verify(session);
            return;
        }
        attempt(session);
    }

    function snapshot(session, extra) {
        const s = session || {};
        const x = extra || {};
        const number = value => {
            const n = Number(value);
            return isFinite(n) ? n : 0;
        };
        return {
            version: 1,
            session: s.id || '',
            desiredEntryId: s.desiredEntryId || '',
            selectedEntryId: s.selectedEntryId || '',
            sourceDone: s.sourceDone === true,
            reselects: s.reselects || 0,
            yielded: s.yielded === true,
            targetReason: s.targetReason || '',
            guardReason: s.guardReason || '',
            announceAt: s.announceAt || 0,
            focusReports: s.focusReports || 0,
            attempts: s.attempts || 0,
            lastError: s.lastError || '',
            flowing: s.flowing === true,
            bridgeActive: s.bridgeActive === true,
            routeState: s.routeState !== undefined ? s.routeState : -1,
            menuSummary: s.menuSummary || null,
            devicesSummary: Array.isArray(s.devicesSummary) ? s.devicesSummary : [],
            audioPackets: number(x.audioPackets),
            audioForwarded: number(x.audioForwarded),
            audioDropped: number(x.audioDropped),
            musicRouteState: x.musicRouteState !== undefined ? x.musicRouteState : -1,
            musicAnnounced: x.musicAnnounced === true,
            musicConfigured: x.musicConfigured === true,
            musicFocusRequested: x.musicFocusRequested === true,
            musicLastDrop: x.musicLastDrop || '',
            forwardedGrowing: x.forwardedGrowing === true,
            lastForwarded: x.lastForwarded !== undefined ? x.lastForwarded : 0,
            lastForwardedAt: x.lastForwardedAt || 0,
            previousSessions: Array.isArray(x.previousSessions) ? x.previousSessions : [],
            history: (s.history || []).slice(-8),
            updatedAt: now(),
        };
    }

    return {
        observe,
        retry,
        verify,
        snapshot,
        targetReason,
        manual: async () => {
            const session = ensure(current());
            if (!session || session.manualPending || settings().enabled === false) unavailable();
            session.manualPending = true;
            try { await select(session, true); }
            finally { session.manualPending = false; }
        }
    };
}

module.exports = {create, target, targetReason, summarizeMenu, summarizeDevices, DEFAULT_SETTINGS};

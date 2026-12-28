'use strict';

// Adapted from the GPL-3.0-only carlife-media-source.js in
// JackieZ123430/mgu-carlife-plus. Switches the front media source to the
// connected phone's Bluetooth audio when CarLife PCM is not taking the route.

const menuKey = 'de.bmw.infotainment.hmi.hmimediastate.HmiMediaState';
const playerKey = 'de.bmw.infotainment.entertainment.mediaplayer.MediaPlayer';
const normalize = s => typeof s === 'string' ? s.toLowerCase().replace(/[\s_-]/g, '') : '';
const bluetooth = row => row && row.enabled === true && ['BLUETOOTH', 14].includes(row.iconKind) &&
    /^[1-9]\d{0,18}$/.test(String(row.id));

function target(menu, devices, manual, session) {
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
    const byFriendly = !!friendly && friendly === entryName;
    // CarWith phone info can expose a marketing name that differs slightly
    // from the Bluetooth menu label, so accept a match with the CarWith phone
    // name when the menu has exactly one Bluetooth source and one BT phone.
    const bySession = !!phoneName && (phoneName === entryName || phoneName === friendly);
    if (!manual && !byFriendly && !bySession) return;
    return {phone, entry};
}

function targetReason(menu, devices, session) {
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
    return 'name mismatch menu=' + normalize(rows[0].name) + ' device=' + normalize(connected[0].friendlyName) +
        ' session=' + normalize(session && session.name);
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
// Keep retrying for the whole session (not only the first 45 s) so a delayed
// HMI start or a transient route/module state change still gets audio.
const SESSION_WINDOW_MS = 1800000;
const START_DELAY_MS = 1800;

function sleep(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }

function create({proxy, devices, current, peer, log, now = Date.now}) {
    function eligible(session, manual) {
        if (!session || current() !== session) return false;
        if (manual) return true;
        return !session.sourceDone && !session.paused &&
            now() - session.since >= START_DELAY_MS && now() - session.since < SESSION_WINDOW_MS;
    }

    async function select(session, manual) {
        const valid = () => eligible(session, manual) &&
            (manual || !session.sourceDone && !session.paused);
        if (!eligible(session, manual)) return manual ? unavailable() : undefined;
        if (manual) session.sourceDone = true;
        const hmi = await proxy(menuKey, 'HMI_CID');
        const read = () => Promise.all([hmi.getValue('menu', MENU_TIMEOUT_MS), devices()]);
        const [menu, list] = await read();
        if (!valid()) return manual ? unavailable() : undefined;
        const found = target(menu, list, manual, session);
        if (!found) {
            if (!manual && !session.targetNoted) {
                session.targetNoted = true;
                log('Bluetooth target not ready: ' + targetReason(menu, list, session));
            }
            return manual ? unavailable() : undefined;
        }
        session.targetNoted = false;
        const selected = String(menu.selectedEntryId);
        if (!manual && session.originalSource !== undefined && session.originalSource !== selected) {
            session.sourceDone = true;
            return;
        }
        session.originalSource = selected;
        if (selected === String(found.entry.id)) { session.sourceDone = true; return; }
        if (!manual) {
            let linked = false;
            if (session.bluetoothAddress && peer) {
                if (!session.btPeer) session.btPeer = await peer(session.bluetoothAddress);
                const info = session.btPeer;
                if (!valid() || !info || !info.connected) { session.btPeer = null; return; }
                linked = info.names.some(n => normalize(n) === normalize(found.phone.friendlyName));
                if (info.names.length && !linked && session.focusReports < 2) return;
            }
            // Some phones expose AVRCP only after the source is selected. In
            // that case two music-focus reports from CarLife are enough when
            // there is exactly one connected Bluetooth phone and one menu row.
            const results = await Promise.all(['ExternalDeviceBtA', 'ExternalDeviceBtB'].map(i => Promise.race([
                playing(proxy, i, found.phone),
                new Promise(resolve => setTimeout(() => resolve(false), 1100))
            ])));
            if (!valid() || (!results.some(Boolean) && session.focusReports < 2)) return;
        }
        const [fresh, phones] = await read();
        const latest = target(fresh, phones, manual, session);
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
        log(confirmed ? 'Factory Bluetooth source selected' : 'Factory Bluetooth source selection unconfirmed');
        if (confirmed) session.sourceDone = true;
        else if (manual) unavailable();
        else session.nextTryAt = now() + RETRY_DELAY_MS;
    }

    function attempt(session) {
        if (!session || session.selecting || session.sourceDone || session.paused) return;
        if (now() - session.since < START_DELAY_MS || now() - session.since >= SESSION_WINDOW_MS) return;
        if (now() < (session.nextTryAt || 0)) return;
        session.selecting = true;
        select(session, false).then(() => {
            if (!session.sourceDone && !session.paused) {
                // Guards were not met yet (focus reports, AVRCP link, etc.):
                // try again shortly instead of hammering the HMI every tick.
                if (!session.guardNoted) {
                    session.guardNoted = true;
                    log('Bluetooth media source not ready yet; waiting and retrying');
                }
                session.nextTryAt = now() + RETRY_DELAY_MS;
            } else {
                session.failures = 0;
            }
        }).catch((error) => {
            session.failures = (session.failures || 0) + 1;
            session.nextTryAt = now() + RETRY_DELAY_MS;
            log('Bluetooth media source attempt ' + session.failures + ' failed: ' +
                (error && error.message || error) + '; retry in ' + RETRY_DELAY_MS + ' ms');
        }).then(() => {
            session.selecting = false;
        });
    }

    function observe(session, data) {
        if (!session) return;
        // Track the bridge's CarLife music-route report for diagnostics only:
        // on this head unit route=4/announced can be reported while the OEM
        // mixer still routes no audible PCM, so it must never block the
        // Bluetooth media-source selection (real-car feedback v0.9.4).
        session.nativeMusic = data.nativeMusic === true;
        session.paused = data.paused === true;
        session.focusReports = data.focus && !data.paused ? (session.focusReports || 0) + 1 : 0;
        attempt(session);
    }

    function retry(session) {
        // Called periodically by the service tick so a transient HMI timeout
        // is retried even when no new bridge status event arrives.
        if (!session || session.selecting) return;
        attempt(session);
    }

    return {
        observe,
        retry,
        targetReason,
        manual: async () => {
            const session = current();
            if (!session || session.manualPending) unavailable();
            session.manualPending = true;
            try { await select(session, true); }
            finally { session.manualPending = false; }
        }
    };
}

module.exports = {create, target, targetReason};

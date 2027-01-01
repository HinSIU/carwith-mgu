'use strict';

// CarWith Bridge OAP app: simple Chinese ID7 RHMI UI (main / Wi-Fi / forget /
// phone debug). Node 8.16.2 / ES2017 compatible. No custom drawing, no
// animations; status is polled every second only while one of our pages is
// visible.

const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');
const model = require('./ui_model.js');
const speller = require('./speller.js');
const qrPng = require('./qr_png.js').qrPng;

// Best-effort log inside the app's own data folder (oap_<uid>/data) so the
// root carwith-ui service can include it in the debug page/bundle even when
// the app never opens its UI.
const APP_LOG_DIR = path.join(__dirname, '..', '..', 'data');
const APP_LOG_FILE = path.join(APP_LOG_DIR, 'carwith-ui.log');
let appLogCount = 0;
let appLogDirReady = false;

function appendAppLog(line) {
    if (!appLogDirReady && !fs.existsSync(APP_LOG_DIR)) {
        try { fs.mkdirSync(APP_LOG_DIR); } catch (_) {}
    }
    appLogDirReady = true;
    fs.appendFileSync(APP_LOG_FILE, line + '\n');
}

function log(message) {
    const line = '[' + new Date().toISOString() + '] CarWith UI: ' + String(message);
    console.log(line);
    try {
        appLogCount++;
        if (appLogCount % 50 === 0 && fs.existsSync(APP_LOG_FILE) && fs.statSync(APP_LOG_FILE).size > 131072) {
            try { fs.renameSync(APP_LOG_FILE, APP_LOG_FILE + '.1'); } catch (_) {}
        }
        appendAppLog(line);
    } catch (_) { /* not installed in an OAP app folder */ }
}

function report(error) {
    log((error && (error.stack || error.message)) || error);
}

function isTrue(value) {
    return value === true || value === 'true' || value === 1 || value === '1';
}

const UI_SOCKET = process.env.CARWITH_UI_SOCKET || '/run/carwith-ui.sock';
const POLL_MS = 1000;
const DISPLAY_ADJUST_POLL_MS = 300;
const HIDE_SETTLE_MS = 700;
const PRESS_DEDUPE_MS = 400;
const NOTE_MS = 6000;
const STATUS_TIMEOUT_MS = 2500;
const COMMAND_TIMEOUT_MS = 10000;
const DISPLAY_SET_TIMEOUT_MS = 8000;
const AUTO_SCAN_GAP_MS = 6000;
const ROW_KEY = 2;
// After a head-unit reboot the HMI/RHMI can be busy for a few seconds. Do
// not let a slow flush or resource load delay reporting ready / opening the
// page; entry-state retries below cover the remaining HMI readiness window.
const FLUSH_WAIT_MS = 1500;
const OPEN_RETRY_DELAYS_MS = [150, 300, 500, 800, 1200, 1600];

function settleWithin(promise, ms) {
    return new Promise(function (resolve) {
        let done = false;
        const timer = setTimeout(function () {
            if (!done) { done = true; resolve(); }
        }, ms);
        function finish() {
            if (done) return;
            done = true;
            clearTimeout(timer);
            resolve();
        }
        Promise.resolve(promise).then(finish, finish);
    });
}

const STATE_KEYS = ['main', 'wifi', 'forget', 'debug', 'display'];
const STATE_NAMES = {
    main: 'ST_CarWith_Main',
    wifi: 'ST_CarWith_Wifi',
    forget: 'ST_CarWith_Forget',
    debug: 'ST_CarWith_Debug',
    display: 'ST_CarWith_Display',
};
const COMPONENT_NAMES = [
    'homeStatus', 'homeSub', 'homePrimary', 'homeWifi', 'homeDebug', 'homeNote', 'homeDisplay',
    'wifiStatus', 'wifiNote', 'wifiPower', 'wifi5', 'wifiScan', 'wifiListHeader', 'wifiList', 'wifiEmpty', 'wifiForget',
    'forgetStatus', 'forgetNote', 'forgetList', 'forgetEmpty',
    'debugStatus', 'debugSub', 'debugNote', 'debugToggle', 'debugPort', 'debugAddress', 'debugQr',
    'debugApiHeader', 'debugApiStatus', 'debugApiDebug', 'debugApiLogs', 'debugHint',
    'displayStatus', 'displayNote', 'displayMedia', 'displayPanel', 'displayXviewY', 'displayXviewInput',
    'displayHud', 'displayHudShowLanes', 'displayHudGoalHint', 'displayEtaOnCluster', 'displayEtaShowEstimate',
    'displayHint',
];
const QR_MAX_PX = 240;

let OnlineApp;
try {
    OnlineApp = require('oap-sdk').OnlineApp;
} catch (error) {
    report(error);
    throw error;
}

function uiRequest(payload, timeoutMs) {
    return new Promise(function (resolve, reject) {
        let done = false;
        let buffer = '';
        const socket = net.connect(UI_SOCKET);
        const timer = setTimeout(function () {
            finish(new Error('ui socket timeout'));
        }, timeoutMs || STATUS_TIMEOUT_MS);
        function finish(error, value) {
            if (done) return;
            done = true;
            clearTimeout(timer);
            try { socket.destroy(); } catch (_) {}
            if (error) reject(error);
            else resolve(value);
        }
        socket.setEncoding('utf8');
        socket.on('connect', function () {
            try {
                socket.write(JSON.stringify(payload) + '\n');
            } catch (error) {
                finish(error);
            }
        });
        socket.on('data', function (chunk) {
            buffer += chunk;
            const index = buffer.indexOf('\n');
            if (index < 0) return;
            try {
                finish(null, JSON.parse(buffer.slice(0, index)));
            } catch (error) {
                finish(error);
            }
        });
        socket.on('error', function (error) { finish(error); });
        socket.on('close', function () { if (!done) finish(new Error('ui socket closed')); });
    });
}

function byNameLookup(rhmi) {
    const comps = rhmi.components;
    if (!comps || typeof comps !== 'object' || typeof rhmi.getById !== 'function') {
        return function (name) { return rhmi.getByName(name); };
    }
    const ids = new Map();
    Object.keys(comps).forEach(function (id) {
        const d = comps[id] && comps[id].uiDescription;
        if (d && d.name && !ids.has(d.name)) ids.set(d.name, id);
    });
    return function (name) {
        return (ids.has(name) && (rhmi.getById(ids.get(name)) || rhmi.getByName(name))) || rhmi.getByName(name);
    };
}

class CarWithApplication extends OnlineApp {
    constructor() {
        super();
        this._rhmi = null;
        this._states = {};
        this._stateNames = {};
        this._components = {};
        this._written = {};
        this._sizing = {};
        this._actionById = {};
        this._lastPress = {};
        this._visibleStates = new Set();
        this._hideTimer = null;
        this._pollTimer = null;
        this._pollRate = POLL_MS;
        this._pollBusy = false;
        this._status = null;
        this._connected = false;
        this._notes = { main: '', wifi: '', forget: '', debug: '', display: '' };
        this._adjust = { active: false, doneAt: 0, doneY: null };
        this._noteTimers = {};
        this._lastAutoScan = 0;
        this._entryUuid = null;
        this._ready = false;
        this._spellSeq = 0;
        this._seenHidden = false;
        this._qr = { key: null, file: null, chain: Promise.resolve() };
        this._stateValues = { main: false };
        this._pendingOpen = null;
        this._opening = null;
        this._mainResources = Promise.resolve();
        this._resourcesReady = false;
        this._initialized = false;
        this._visible = false;

        this.on('error', report);
        // OnlineApp's lifecycle (oap-sdk 24.10): start() sets up the RHMI
        // application and then emits 'initialized'. Only then do we map our
        // entry point and report initialized() to the app manager. Overriding
        // an initializeApp() method is never called by the SDK.
        this.on('initialized', () => {
            this._appInitialized().catch(report);
        });
        this.on('entryPointExecute', (uuid) => {
            this.openPanel(uuid).catch(report);
        });
        this.on('changeVisibility', (data) => {
            if (data && (data.visible === false || data.visible === 0)) {
                this._visibleStates.clear();
                this._scheduleHide();
            }
        });
        this.on('shutdown', () => {
            this._stopPolling();
            this._clearAllNoteTimers();
            Promise.resolve().then(() => this.destroyBundles()).catch(report).then(() => process.exit(0));
        });
    }

    _startedForeground() {
        const reasons = ['ENTRY_POINT', 'LUM', 'BOOKMARK', 'START_WIDGET', 'TRIGGER_HMI', 'SPEECH_COMMAND'];
        let reason = this.startReason;
        try {
            const data = this.getVisibilityData && this.getVisibilityData();
            if (data && data.reason) reason = data.reason;
        } catch (_) { /* default */ }
        if (!reason) return true;
        return reasons.indexOf(String(reason)) >= 0;
    }

    async _appInitialized() {
        const rhmi = this.rhmiApplication ||
            (this.getRhmiApplication ? await this.getRhmiApplication().catch(() => null) : null);
        if (rhmi) {
            try {
                // Start loading the main state's resources while resolving the
                // entry point and registering it with the HMI. Do not block
                // page opening on resource loading or a slow boot-time flush.
                this._setupRhmi(rhmi);
                const entries = await this.getEntryPoints();
                let entry = entries && entries[0];
                const descriptions = (this.appDescription && this.appDescription.application &&
                    this.appDescription.application.entryPoints) || [];
                if (entries && descriptions.length) {
                    const found = entries.filter((ep) => {
                        try {
                            const d = ep && ep.getDescription && ep.getDescription();
                            return !!(d && descriptions.some((x) => x && x.uuid === d.uuid));
                        } catch (_) { return false; }
                    })[0];
                    if (found) entry = found;
                }
                if (!entry) throw Error('The OAP manager did not supply the CarWith entry');
                const description = entry.getDescription ? entry.getDescription() : null;
                if (!description || !description.uuid) throw Error('The CarWith entry has no UUID');
                this._entryUuid = description.uuid;
                if (typeof entry.init === 'function') await entry.init();
                // The HMI only opens an entry point whose tile is mapped to a state.
                await rhmi.mapEntryState(this._entryUuid, this._states.main);
                if (typeof entry.setAvailability === 'function') {
                    try { await Promise.resolve(entry.setAvailability('ENABLED')); } catch (e) { log('setAvailability: ' + (e && e.message)); }
                }
                if (rhmi.flush) {
                    const flushing = Promise.resolve()
                        .then(() => rhmi.flush())
                        .catch((e) => log('flush: ' + (e && e.message || e)));
                    await settleWithin(flushing, FLUSH_WAIT_MS);
                }
                this._ready = true;
            } catch (error) {
                // Never leave the OAP app stuck before initialized(): log and
                // still report ready so the manager does not restart-loop it.
                report(error);
            }
        }
        const last = this.getLastExecutedEntryPointUuid && this.getLastExecutedEntryPointUuid();
        const target = this._pendingOpen || last;
        const foreground = this._startedForeground();
        if (foreground && this._entryUuid && target === this._entryUuid) {
            try { await Promise.resolve(this.registerActive()); } catch (e) { log('registerActive: ' + (e && e.message)); }
        }
        await this.initialized();
        this._initialized = true;
        this._pendingOpen = null;
        if (foreground) this._setVisible(true);
        // Poll once at startup even if the HMI has not delivered a state
        // visible event yet (entryPointExecute/HMI timing differs by unit), so
        // the app never stays stuck on the initial "not connected" labels.
        this._startPolling();
        this._pollOnce();
        if (target) await this.openPanel(target);
    }

    _setVisible(visible) {
        if (this._visible === visible) return;
        this._visible = visible;
        const reports = [];
        try {
            if (visible) {
                if (this.registerActive) reports.push(this.registerActive());
                if (this.registerHmiVisible) reports.push(this.registerHmiVisible());
            } else {
                if (this.unregisterHmiVisible) reports.push(this.unregisterHmiVisible());
                if (this.registerInactive) reports.push(this.registerInactive());
            }
        } catch (error) {
            log('app status: ' + (error && error.message));
        }
        reports.forEach((p) => Promise.resolve(p).catch((error) => log('app status: ' + (error && error.message))));
    }

    _setupRhmi(rhmi) {
        this._rhmi = rhmi;
        const byName = byNameLookup(rhmi);
        for (let i = 0; i < STATE_KEYS.length; i++) {
            const key = STATE_KEYS[i];
            const state = byName(STATE_NAMES[key]);
            if (!state) throw Error('uiDescription has no ' + STATE_NAMES[key]);
            this._states[key] = state;
            this._stateNames[STATE_NAMES[key]] = key;
            state.on('visible', (event) => this._onStateVisible(key, event));
        }
        for (let i = 0; i < COMPONENT_NAMES.length; i++) {
            const name = COMPONENT_NAMES[i];
            const comp = byName(name);
            if (comp) this._components[name] = comp;
            else log('component missing: ' + name);
        }
        this._bindActions(rhmi);
        rhmi.on('restoreHmi', () => {
            this._forgetWritten();
            this._stateValues = { main: false };
            this._resourcesReady = false;
            this._loadStateValues('main').then(() => {
                this._resourcesReady = true;
                if (this._visibleStates.size) this._pollOnce();
                this._render();
            }).catch((error) => log('restoreHmi: ' + (error && error.message)));
        });
        // Match the Store's start-up: only the entry state's starting values are
        // sent before the page opens; child states are loaded when first opened.
        this._mainResources = this._loadStateValues('main').then(() => {
            this._resourcesReady = true;
            if (this._ready) this._render();
        }, (error) => log('updateResources main: ' + (error && error.message)));
    }

    _loadStateValues(key) {
        const state = this._states[key];
        if (!state) return Promise.resolve();
        if (this._stateValues[key]) return Promise.resolve();
        return Promise.resolve(state.updateResources())
            .catch((error) => log('updateResources ' + key + ': ' + (error && error.message)))
            .then(() => { this._stateValues[key] = true; });
    }

    _forgetWritten() {
        this._written = {};
        this._sizing = {};
    }

    _onStateVisible(key, event) {
        if (isTrue(event && event.visible)) {
            this._visibleStates.add(key);
            this._seenHidden = false;
            if (this._hideTimer) {
                clearTimeout(this._hideTimer);
                this._hideTimer = null;
            }
            this._notes[key] = '';
            this._clearNoteTimer(key);
            if (this._initialized) this._setVisible(true);
            this._startPolling();
            this._maybeAutoScan();
            this._pollOnce();
            this._render();
        } else {
            this._visibleStates.delete(key);
            if (key === 'display') this._stopXviewAdjust();
            this._scheduleHide();
        }
    }

    _stopXviewAdjust() {
        const d = this._status && this._status.display;
        if (!d || d.adjusting !== true) return;
        d.adjusting = false;
        uiRequest({ cmd: 'xview-adjust', on: false }, 2500).then((response) => {
            if (response && response.status) {
                this._status = response.status;
                this._connected = true;
            }
            this._render();
        }, () => {});
    }

    _scheduleHide() {
        if (this._hideTimer) clearTimeout(this._hideTimer);
        this._hideTimer = setTimeout(() => {
            this._hideTimer = null;
            if (this._visibleStates.size === 0) {
                this._stopPolling();
                this._stopXviewAdjust();
                // Release any QR picture/resource when all app pages hide.
                if (this._qr.key) this._showQr('');
                if (this._initialized) this._setVisible(false);
            }
        }, HIDE_SETTLE_MS);
    }

    _startPolling() {
        if (this._pollTimer) return;
        this._pollRate = this._pollInterval();
        this._pollTimer = setInterval(() => this._pollOnce(), this._pollRate);
    }

    _pollInterval() {
        const d = this._status && this._status.display;
        return d && d.adjusting === true ? DISPLAY_ADJUST_POLL_MS : POLL_MS;
    }

    _syncPollRate() {
        if (!this._pollTimer) return;
        const rate = this._pollInterval();
        if (rate === this._pollRate) return;
        clearInterval(this._pollTimer);
        this._pollRate = rate;
        this._pollTimer = setInterval(() => this._pollOnce(), rate);
    }

    _stopPolling() {
        if (this._pollTimer) {
            clearInterval(this._pollTimer);
            this._pollTimer = null;
        }
    }

    _pollOnce() {
        if (this._pollBusy) return;
        this._pollBusy = true;
        uiRequest({ cmd: 'status' }, STATUS_TIMEOUT_MS).then((response) => {
            if (response && response.ok && response.status) {
                this._status = response.status;
                this._connected = true;
            } else {
                this._connected = false;
            }
            this._pollBusy = false;
            this._render();
            this._syncPollRate();
            this._maybeAutoScan();
        }, (error) => {
            this._pollBusy = false;
            this._connected = false;
            if (this._connected) log('status: ' + (error && error.message));
            this._render();
        });
    }

    async openPanel(uuid) {
        if (!uuid) return;
        if (!this._entryUuid || !this._ready) {
            // The HMI can deliver entryPointExecute before the app has resolved
            // its entry point or loaded RHMI resources; open it once ready.
            this._pendingOpen = uuid;
            return;
        }
        if (uuid !== this._entryUuid) return;
        const rhmi = this._rhmi;
        if (!rhmi || typeof rhmi.openEntryState !== 'function') {
            this._pendingOpen = uuid;
            return;
        }
        this._setVisible(true);
        this._startPolling();
        this._pollOnce();
        // Coalesce repeated taps / entry events into one retry loop so parallel
        // loops do not flood the HMI with openEntryState requests.
        if (this._opening) return this._opening;
        const opening = this._openEntryWithRetry(rhmi, uuid);
        this._opening = opening;
        const clear = () => { if (this._opening === opening) this._opening = null; };
        opening.then(clear, clear);
        return opening;
    }

    async _openEntryWithRetry(rhmi, uuid) {
        let lastError = null;
        const delays = OPEN_RETRY_DELAYS_MS;
        for (let attempt = 0; attempt <= delays.length; attempt++) {
            try {
                await Promise.resolve(rhmi.openEntryState(uuid));
                if (attempt > 0) log('openEntryState ok after ' + (attempt + 1) + ' tries');
                return;
            } catch (error) {
                lastError = error;
                const msg = String((error && (error.message || error)) || error);
                if (attempt === 0) log('openEntryState retrying: ' + msg);
                if (!/INVALID/i.test(msg) || attempt === delays.length) break;
                await new Promise((resolve) => setTimeout(resolve, delays[attempt]));
            }
        }
        if (lastError) report(lastError);
    }

    _bindActions(rhmi) {
        this._bind('homePrimary', () => {
            const view = model.homeView(this._status, '');
            this._setNote('main', '');
            if (view.primary.action === 'disconnect') {
                this._command('disconnect', {}, 'main', '已发送断开请求');
            } else {
                this._command('connect', {}, 'main', '正在查找手机…');
            }
        });
        this._bind('homeWifi', () => this._openState('wifi'));
        this._bind('homeDebug', () => this._openState('debug'));
        this._bind('homeDisplay', () => this._openState('display'));
        this._bind('displayMedia', () => {
            const view = model.displayView(this._status, '');
            this._command('display-set', { key: 'media', on: !view.media.on }, 'display',
                view.media.on ? '中央媒体区已关闭，恢复原厂显示' : '中央媒体区已开启');
        });
        this._bind('displayPanel', () => {
            const view = model.displayView(this._status, '');
            this._command('display-set', { key: 'panel', on: !view.panel.on }, 'display',
                view.panel.on ? '扩展区已关闭，原厂 BC 卡片将恢复' : '扩展区已开启');
        });
        this._bind('displayHud', () => {
            const view = model.displayView(this._status, '');
            this._command('display-set', { key: 'hud', on: !view.hud.on }, 'display',
                view.hud.on ? 'HUD 导航已关闭，恢复原厂 HUD' : 'HUD 导航已开启');
        });
        this._bind('displayHudShowLanes', () => {
            const view = model.displayView(this._status, '');
            this._command('display-set', { key: 'hudShowLanes', on: !view.hudShowLanes.on }, 'display',
                view.hudShowLanes.on ? 'HUD 车道已关闭' : 'HUD 车道已开启');
        });
        this._bind('displayHudGoalHint', () => {
            const view = model.displayView(this._status, '');
            this._command('display-set', { key: 'hudGoalHint', on: !view.hudGoalHint.on }, 'display',
                view.hudGoalHint.on ? '目标预告已关闭' : '目标预告已开启');
        });
        this._bind('displayEtaOnCluster', () => {
            const view = model.displayView(this._status, '');
            this._command('display-set', { key: 'etaOnCluster', on: !view.etaOnCluster.on }, 'display',
                view.etaOnCluster.on ? '底部 ETA 已关闭' : '底部 ETA 已开启');
        });
        this._bind('displayEtaShowEstimate', () => {
            const view = model.displayView(this._status, '');
            this._command('display-set', { key: 'etaShowEstimate', on: !view.etaShowEstimate.on }, 'display',
                view.etaShowEstimate.on ? 'ETA 估算已关闭' : 'ETA 估算已开启');
        });
        this._bind('displayXviewY', () => {
            const view = model.displayView(this._status, '');
            this._commandsXviewAdjust(!view.adjusting);
        });
        this._bind('displayXviewInput', () => this._editXviewY());
        this._bind('wifiPower', () => {
            const w = this._wifi();
            if (!w || !w.available) {
                this._setNote('wifi', 'Wi-Fi 不可用，请检查无线网络');
                this._render();
                return;
            }
            this._command('wifi-enable', { on: !w.enabled }, 'wifi', w.enabled ? 'Wi-Fi 已关闭' : 'Wi-Fi 已开启');
        });
        this._bind('wifi5', () => {
            const w = this._wifi();
            if (!w || !w.available) {
                this._setNote('wifi', 'Wi-Fi 不可用，请检查无线网络');
                this._render();
                return;
            }
            this._command('wifi-5ghz', { on: !w.allow5ghz }, 'wifi', w.allow5ghz ? '已关闭 5 GHz' : '已允许 5 GHz');
        });
        this._bind('wifiScan', () => {
            this._lastAutoScan = Date.now();
            this._command('wifi-scan', {}, 'wifi', '正在扫描…');
        });
        this._bind('wifiList', (row) => {
            const view = model.wifiView(this._status, '');
            const item = view.rows[row];
            if (item) this._onNetworkTap(item.ssid);
        });
        this._bind('wifiForget', () => this._openState('forget'));
        this._bind('forgetList', (row) => {
            const view = model.forgetView(this._status, '');
            const item = view.rows[row];
            if (item) this._command('wifi-forget', { ssid: item.ssid }, 'forget', '已忘记 ' + item.ssid);
        });
        this._bind('debugToggle', () => {
            const view = model.debugView(this._status, '');
            const target = !view.on;
            this._command('debug-enable', { on: target }, 'debug', target ? '调试接口已开启' : '调试接口已关闭');
        });
        this._bind('debugPort', () => this._editPort());
        this._bind('debugAddress', () => this._apiHelp('/api/status'));
        this._bind('debugApiStatus', () => this._apiHelp('/api/status'));
        this._bind('debugApiDebug', () => this._apiHelp('/api/debug'));
        this._bind('debugApiLogs', () => this._apiHelp('/api/logs?lines=100'));
        rhmi.on('userEvent', (event) => {
            if (!event || event.eventType !== 'ACTION') return;
            const entry = this._actionById[Number(event.sourceId)];
            if (!entry) return;
            const row = Number((event.parameterMap || {})[ROW_KEY]) || 0;
            this._press(entry.name, entry.handler, row);
        });
    }

    _bind(name, handler) {
        const comp = this._components[name];
        if (!comp) return;
        let id = null;
        try { id = comp.getId(); } catch (_) { id = null; }
        if (id !== null) this._actionById[Number(id)] = { name: name, handler: handler };
        comp.on('action', (event) => {
            this._press(name, handler, Number(event && event.row) || 0);
        });
    }

    _press(name, handler, row) {
        const now = Date.now();
        const key = name + '.' + row;
        if (now - (this._lastPress[key] || 0) < PRESS_DEDUPE_MS) return;
        this._lastPress[key] = now;
        try {
            handler(row);
        } catch (error) {
            report(error);
        }
    }

    _openState(key) {
        const state = this._states[key];
        if (!state || !this._rhmi) return;
        this._notes[key] = '';
        if (key === 'display') {
            this._adjust.active = false;
            this._adjust.doneAt = 0;
        }
        this._render(key);
        this._loadStateValues(key).then(() => {
            this._render(key);
            return Promise.resolve(this._rhmi.openState(state)).catch((error) => log('openState ' + key + ': ' + error));
        }).catch((error) => log('openState ' + key + ': ' + error));
    }

    _command(cmd, extra, page, okNote) {
        const req = Object.assign({ cmd: cmd }, extra || {});
        const timeout = /^wifi-/.test(cmd) || cmd === 'debug-enable' || cmd === 'debug-port'
            ? COMMAND_TIMEOUT_MS : (cmd === 'display-set' ? DISPLAY_SET_TIMEOUT_MS : 5000);
        return uiRequest(req, timeout).then((response) => {
            if (response && response.status) {
                this._status = response.status;
                this._connected = true;
            }
            if (response && response.ok) {
                this._setNote(page, okNote || response.message || '操作完成');
            } else {
                this._setNote(page, (response && response.error) || '操作失败，请稍后重试');
            }
            this._render();
            if (this._visibleStates.size) this._pollOnce();
            return response;
        }, (error) => {
            log(cmd + ' failed: ' + (error && error.message));
            this._setNote(page, '服务暂不可用，请稍后重试');
            this._render();
            return null;
        });
    }

    _commandsXviewAdjust(on) {
        return uiRequest({ cmd: 'xview-adjust', on: on }, 5000).then((response) => {
            if (response && response.status) {
                this._status = response.status;
                this._connected = true;
            }
            if (response && response.ok) {
                this._setNote('display', '');
            } else {
                this._setNote('display', (response && response.error) || '操作失败，请稍后重试');
            }
            this._render();
            this._syncPollRate();
            if (this._visibleStates.size) this._pollOnce();
            return response;
        }, (error) => {
            log('xview-adjust failed: ' + (error && error.message));
            this._setNote('display', '服务暂不可用，请稍后重试');
            this._render();
            return null;
        });
    }

    _wifi() {
        return (this._status && this._status.uplink && this._status.uplink.wifi) || {};
    }

    _spell(title, page) {
        const seq = ++this._spellSeq;
        return speller.spell(this, title).then((text) => {
            return seq === this._spellSeq ? text : null;
        }, (error) => {
            log('speller: ' + (error && error.message));
            if (seq === this._spellSeq) {
                this._setNote(page, '无法打开输入键盘，请重试');
                this._render();
            }
            return null;
        });
    }

    _onNetworkTap(ssid) {
        const view = model.wifiView(this._status, '');
        const item = view.rows.filter((row) => row.ssid === ssid)[0];
        if (!item) return;
        if (item.current) {
            this._setNote('wifi', '已连接 ' + ssid);
            this._render();
            return;
        }
        if (item.secure && !item.saved) {
            const title = 'Wi-Fi 密码：' + String(ssid).slice(0, 12);
            this._setNote('wifi', '');
            this._render();
            this._spell(title, 'wifi').then((text) => {
                if (text === null) return;
                if (!model.validPsk(text)) {
                    this._setNote('wifi', '密码长度应为 8-63 位');
                    this._render();
                    return;
                }
                this._command('wifi-connect', { ssid: ssid, psk: text }, 'wifi', '正在连接 ' + ssid + '…');
            });
            return;
        }
        this._command('wifi-connect', { ssid: ssid }, 'wifi', '正在连接 ' + ssid + '…');
    }

    _editXviewY() {
        this._setNote('display', '');
        this._render();
        this._spell('xView 垂直位置', 'display').then((text) => {
            if (text === null) return;
            const y = model.parseXviewY(text);
            if (y === null) {
                this._setNote('display', '垂直位置范围应为 8-120');
                this._render();
                return;
            }
            this._command('xview-y', { y: y }, 'display', 'xView 垂直位置已设为 ' + y);
        });
    }

    _editPort() {
        const view = model.debugView(this._status, '');
        this._setNote('debug', '');
        this._render();
        this._spell('设置端口', 'debug').then((text) => {
            if (text === null) return;
            const port = model.parsePort(text);
            if (port === null) {
                this._setNote('debug', '端口范围应为 1024-65535');
                this._render();
                return;
            }
            this._command('debug-port', { port: port }, 'debug', '端口已修改为 ' + port);
        });
    }

    _apiHelp(path) {
        const view = model.debugView(this._status, '');
        if (!view.address.right || view.address.right === '--') {
            this._setNote('debug', '请先开启调试接口');
        } else {
            this._setNote('debug', '电脑访问：' + view.address.right + path);
        }
        this._render();
    }

    _qrDir() {
        const uid = typeof process.getuid === 'function' ? process.getuid() : 'x';
        const base = fs.existsSync('/dev/shm') ? '/dev/shm' : os.tmpdir();
        const dir = path.join(base, 'carwith_ui_qr_' + uid);
        try {
            if (!fs.existsSync(dir)) fs.mkdirSync(dir);
            fs.chmodSync(dir, 0o755);
        } catch (_) { /* best effort */ }
        return dir;
    }

    _retireQr(bundle, file) {
        if (!file) return Promise.resolve();
        let p;
        try {
            p = bundle && bundle.destroyResourceHandles
                ? Promise.resolve(bundle.destroyResourceHandles([file]))
                : Promise.resolve();
        } catch (_) {
            p = Promise.resolve();
        }
        return p.catch((error) => log('QR cleanup: ' + (error && error.message))).then(() => {
            try { fs.unlinkSync(file); } catch (_) {}
        });
    }

    _showQr(text) {
        const value = text ? String(text) : '';
        this._show('debugQr', !!value);
        if (this._qr.key === value) return;
        this._qr.key = value;
        this._qr.chain = this._qr.chain.then(() => {
            const rhmi = this._rhmi;
            const comp = this._components.debugQr;
            if (!rhmi || !comp || !rhmi.getResourceBundle) return undefined;
            const bundle = rhmi.getResourceBundle();
            const old = this._qr.file;
            if (!value) {
                this._qr.file = null;
                return this._retireQr(bundle, old);
            }
            let file = null;
            try {
                const dir = this._qrDir();
                const image = qrPng(value, QR_MAX_PX);
                file = path.join(dir, 'qr_debug_' + Date.now() + '.png');
                fs.writeFileSync(file, image.png);
                try { fs.chmodSync(file, 0o644); } catch (_) {}
            } catch (error) {
                log('QR generate failed: ' + (error && error.message));
                this._qr.key = null;
                this._show('debugQr', false);
                return undefined;
            }
            return Promise.resolve(bundle.createResourceHandles([file]))
                .then(() => comp.setValue(0, 'Graphic', file, 'ResourceId'))
                .then(() => (rhmi.flush ? rhmi.flush() : undefined))
                .then(() => {
                    this._qr.file = file;
                    return this._retireQr(bundle, old);
                }, (error) => this._retireQr(bundle, file).then(() => { throw error; }));
        }).catch((error) => {
            log('QR display failed: ' + (error && error.message));
            this._qr.key = null;
            this._show('debugQr', false);
        });
    }

    _maybeAutoScan() {
        if (!this._visibleStates.has('wifi')) return;
        const wifi = this._wifi();
        if (!wifi || !wifi.available || !wifi.enabled) return;
        if (wifi.scanning || wifi.link === 'scanning' || wifi.link === 'unavailable' || wifi.link === 'failed') return;
        const now = Date.now();
        if (now - this._lastAutoScan < AUTO_SCAN_GAP_MS) return;
        this._lastAutoScan = now;
        uiRequest({ cmd: 'wifi-scan' }, 2500).then((response) => {
            if (response && response.status) {
                this._status = response.status;
                this._connected = true;
                this._render();
            }
        }, () => {});
    }

    _setNote(page, text) {
        this._notes[page] = String(text || '');
        this._clearNoteTimer(page);
        if (this._notes[page]) {
            const value = this._notes[page];
            this._noteTimers[page] = setTimeout(() => {
                this._noteTimers[page] = null;
                if (this._notes[page] === value) {
                    this._notes[page] = '';
                    this._render();
                }
            }, NOTE_MS);
            if (this._noteTimers[page].unref) this._noteTimers[page].unref();
        }
    }

    _clearNoteTimer(page) {
        if (this._noteTimers[page]) {
            clearTimeout(this._noteTimers[page]);
            this._noteTimers[page] = null;
        }
    }

    _clearAllNoteTimers() {
        STATE_KEYS.forEach((key) => this._clearNoteTimer(key));
    }

    _set(name, cell, value, type, row) {
        const comp = this._components[name];
        if (!comp) return;
        const r = row || 0;
        const key = name + '.' + r + '.' + cell;
        if (this._written[key] === value) return;
        this._written[key] = value;
        Promise.resolve(comp.setValue(r, cell, value, type))
            .catch((error) => log('setValue ' + key + ': ' + (error && error.message)));
    }

    _text(name, value) {
        this._set(name, 'Text', String(value == null ? '' : value), 'Text', 0);
    }

    _pair(name, left, right) {
        this._set(name, 'Text1stCol', String(left == null ? '' : left), 'Text', 0);
        this._set(name, 'Text2ndCol', String(right == null ? '' : right), 'Text', 0);
    }

    _show(name, visible) {
        const comp = this._components[name];
        if (!comp) return;
        const key = name + '.visible';
        const value = visible ? 1 : 0;
        if (this._written[key] === value) return;
        this._written[key] = value;
        Promise.resolve(comp.setProperty('Visible', value, 'UInt'))
            .catch((error) => log('visible ' + name + ': ' + (error && error.message)));
    }

    _enable(name, enabled) {
        const comp = this._components[name];
        if (!comp) return;
        const key = name + '.enabled';
        const value = enabled ? 1 : 0;
        if (this._written[key] === value) return;
        this._written[key] = value;
        Promise.resolve(comp.setProperty('Enabled', value, 'UInt'))
            .catch((error) => log('enabled ' + name + ': ' + (error && error.message)));
    }

    _renderList(name, rows) {
        const comp = this._components[name];
        if (!comp) return;
        this._show(name, rows.length > 0);
        if (this._sizing[name]) return;
        const countKey = name + '.rows';
        if (this._written[countKey] !== rows.length) {
            Object.keys(this._written).forEach((key) => {
                if (key.indexOf(name + '.') === 0) delete this._written[key];
            });
            this._written[countKey] = rows.length;
            this._sizing[name] = true;
            Promise.resolve(comp.setRowCount(rows.length))
                .catch((error) => log('setRowCount ' + name + ': ' + (error && error.message)))
                .then(() => {
                    this._sizing[name] = false;
                    this._render();
                });
            return;
        }
        rows.forEach((row, index) => {
            this._set(name, 'Text1stCol', row.left, 'Text', index);
            this._set(name, 'Text2ndCol', row.right, 'Text', index);
        });
    }

    _refresh() {
        this._render();
    }

    _render(forceKey) {
        if (!this._ready || !this._resourcesReady) return;
        const serviceDown = !this._connected;
        const noteText = function (page, viewNote) {
            if (serviceDown && page !== 'home') return '服务暂不可用，请稍后重试';
            return viewNote || '';
        };
        const include = (key) => key === 'main' || key === forceKey || this._visibleStates.has(key);

        const home = model.homeView(this._status, this._notes.main);
        this._text('homeStatus', home.status);
        this._text('homeSub', home.sub);
        this._pair('homePrimary', home.primary.left, home.primary.right);
        this._pair('homeWifi', 'Wi-Fi 设置', home.wifiRight);
        this._pair('homeDebug', '手机调试', home.debugRight);
        this._pair('homeDisplay', '显示设置', home.displayRight || model.displayLabel(this._status && this._status.display) + ' ›');
        this._text('homeNote', serviceDown && !this._status ? '服务暂不可用，请稍后重试' : home.note);

        if (include('wifi')) {
            const wifi = model.wifiView(this._status, this._notes.wifi);
            this._text('wifiStatus', serviceDown && !this._status ? 'Wi-Fi 不可用' : wifi.status);
            this._text('wifiNote', noteText('wifi', wifi.note));
            this._pair('wifiPower', wifi.power.left, wifi.power.right);
            this._pair('wifi5', wifi.five.left, wifi.five.right);
            this._show('wifi5', wifi.five.visible);
            this._text('wifiScan', wifi.scanText);
            this._enable('wifiScan', wifi.scanEnabled);
            this._show('wifiEmpty', !wifi.listVisible);
            this._text('wifiEmpty', wifi.emptyText);
            this._renderList('wifiList', wifi.rows);
            this._pair('wifiForget', '忘记已保存网络', '管理 ›');
        }

        if (include('forget')) {
            const forget = model.forgetView(this._status, this._notes.forget);
            this._text('forgetStatus', forget.status);
            this._text('forgetNote', noteText('forget', forget.note));
            this._show('forgetEmpty', !forget.listVisible);
            this._text('forgetEmpty', forget.emptyText);
            this._renderList('forgetList', forget.rows);
        }

        if (include('debug')) {
            const debug = model.debugView(this._status, this._notes.debug);
            this._text('debugStatus', debug.status);
            this._text('debugSub', debug.sub);
            this._text('debugNote', noteText('debug', debug.note));
            this._pair('debugToggle', debug.toggle.left, debug.toggle.right);
            this._pair('debugPort', debug.port.left, debug.port.right);
            this._pair('debugAddress', debug.address.left, debug.address.right);
            if (this._visibleStates.has('debug')) this._showQr(debug.qrText);
            else if (this._qr.key) this._showQr('');
        } else if (this._qr.key) {
            this._showQr('');
        }

        if (include('display')) {
            const d = (this._status && this._status.display) || {};
            const adjusting = d.adjusting === true;
            let localNote = '';
            if (adjusting) {
                this._adjust.active = true;
                this._adjust.doneAt = 0;
                if (d.adjustLimit === 'min') localNote = '已到下限 8';
                else if (d.adjustLimit === 'max') localNote = '已到上限 120';
            } else {
                if (this._adjust.active) {
                    this._adjust.active = false;
                    this._adjust.doneAt = Date.now();
                    this._adjust.doneY = model.xviewYValue(d);
                }
                if (this._adjust.doneAt) {
                    localNote = 'xView 垂直位置已设为 ' + this._adjust.doneY;
                }
            }
            const display = model.displayView(this._status, this._notes.display,
                this._notes.display ? '' : localNote);
            this._text('displayStatus', serviceDown && !this._status ? '显示设置不可用' : display.status);
            this._text('displayNote', noteText('display', display.note));
            this._pair('displayMedia', display.media.left, display.media.right);
            this._pair('displayPanel', display.panel.left, display.panel.right);
            this._pair('displayXviewY', display.xviewY.left, display.xviewY.right);
            this._pair('displayXviewInput', display.xviewInput.left, display.xviewInput.right);
            this._pair('displayHud', display.hud.left, display.hud.right);
            this._pair('displayHudShowLanes', display.hudShowLanes.left, display.hudShowLanes.right);
            this._pair('displayHudGoalHint', display.hudGoalHint.left, display.hudGoalHint.right);
            this._pair('displayEtaOnCluster', display.etaOnCluster.left, display.etaOnCluster.right);
            this._pair('displayEtaShowEstimate', display.etaShowEstimate.left, display.etaShowEstimate.right);
            this._text('displayHint', '扩展区（顶部 xView 与 BC 功能卡）共用同一 panel 区域；xView 固定在仪表顶部，可调 8-120（默认 22），用旋钮调整或精确输入；HUD 导航/底部 ETA 默认关闭，hudProfile 与 etaClusterY 为配置文件项（不经 UI）');
        }
    }
}

const app = new CarWithApplication();
app.start().catch(report);

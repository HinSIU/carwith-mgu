'use strict';

// Runs the real projection-app app.js against a fake oap-sdk/RHMI and a fake
// /run/carwith-ui.sock server. Covers page navigation, button actions, the
// system speller, debug-port errors, and polling only while visible.

const assert = require('assert');
const EventEmitter = require('events');
const fs = require('fs');
const Module = require('module');
const net = require('net');
const os = require('os');
const path = require('path');

const APP_PATH = path.join(__dirname, '..', '..', 'packages', 'projection-app', 'src', 'app.js');
const STATE_NAMES = {
    main: 'ST_CarWith_Main', wifi: 'ST_CarWith_Wifi', forget: 'ST_CarWith_Forget', debug: 'ST_CarWith_Debug',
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

function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

async function waitFor(fn, timeoutMs, label) {
    const start = Date.now();
    while (Date.now() - start <= timeoutMs) {
        let value;
        try { value = fn(); } catch (e) { value = false; }
        if (value) return value;
        await sleep(25);
    }
    throw new Error('timeout waiting for ' + label);
}

function clone(value) { return JSON.parse(JSON.stringify(value)); }

async function main() {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-app-ui-'));
    const socketPath = process.platform === 'win32'
        ? '\\\\.\\pipe\\carwith-app-ui-' + process.pid + '-' + Date.now()
        : path.join(tmp, 'ui.sock');

    // --- fake ui.sock service ---
    const state = {
        version: '0.7.0',
        uplink: {
            available: true, state: 'online', online: true, kind: 'wifi', name: 'PhoneAP', ip: '172.20.10.2',
            wifi: {
                available: true, enabled: true, link: 'online', ssid: 'PhoneAP', ip: '172.20.10.2',
                signal: -45, scanning: false, allow5ghz: false, error: '',
                networks: [
                    { ssid: 'PhoneAP', signal: -40, secure: true, saved: true, current: true },
                    { ssid: 'Coffee', signal: -70, secure: true, saved: false, current: false },
                ],
                saved: ['PhoneAP', 'OldNet'],
            },
        },
        transport: {
            available: true, state: 'idle', message: '', session: '', active: false, peer: '', phoneName: '',
            source: '', manualHold: false, manualSearching: false, lastAction: '', lastError: '', videoFrames: 0, bridge: {},
        },
        debug: { requested: false, listening: false, port: 8787, ip: '', url: '', error: '' },
        display: {
            media: true, panel: true, xviewY: 22, hud: false, hudShowLanes: true, hudGoalHint: true,
            etaOnCluster: false, etaShowEstimate: false, adjusting: false, adjustLimit: '',
        },
    };
    const requests = [];
    let occupiedPort = 8787;
    const counts = {};
    function refreshDebug() {
        const d = state.debug;
        const ip = state.uplink.online ? state.uplink.ip : '';
        if (d.requested && d.listening) {
            d.ip = ip;
            d.url = ip ? 'http://' + ip + ':' + d.port : '';
            if (!ip) { d.listening = false; d.url = ''; }
        } else {
            d.ip = '';
            d.url = '';
        }
    }
    function reply(req) {
        const cmd = req.cmd;
        requests.push(req);
        counts[cmd] = (counts[cmd] || 0) + 1;
        let response = { ok: true };
        if (cmd === 'connect') {
            state.transport.state = 'searching';
            state.transport.active = false;
            state.transport.manualHold = false;
            state.transport.manualSearching = true;
            state.transport.lastAction = 'connect_requested';
            response.message = '正在查找手机';
        } else if (cmd === 'disconnect') {
            state.transport.state = 'idle';
            state.transport.active = false;
            state.transport.manualHold = true;
            state.transport.manualSearching = false;
            state.transport.lastAction = 'disconnected';
            response.message = '正在断开';
        } else if (cmd === 'wifi-enable') {
            const w = state.uplink.wifi;
            w.enabled = !!req.on;
            w.link = w.enabled ? 'online' : 'off';
            state.uplink.online = w.enabled;
            refreshDebug();
            response.message = w.enabled ? 'Wi-Fi 已开启' : 'Wi-Fi 已关闭';
        } else if (cmd === 'wifi-5ghz') {
            state.uplink.wifi.allow5ghz = !!req.on;
            response.message = req.on ? '已允许 5 GHz' : '已关闭 5 GHz';
        } else if (cmd === 'wifi-scan') {
            state.uplink.wifi.scanning = true;
            state.uplink.wifi.link = 'scanning';
            response.message = '正在扫描…';
        } else if (cmd === 'wifi-connect') {
            if (req.psk && req.psk !== 'goodpass1') {
                response = { ok: false, error: '密码错误，请重新输入' };
            } else {
                const w = state.uplink.wifi;
                w.ssid = req.ssid;
                w.link = 'online';
                w.scanning = false;
                response.message = '正在连接 ' + req.ssid + '…';
            }
        } else if (cmd === 'wifi-forget') {
            state.uplink.wifi.saved = state.uplink.wifi.saved.filter((s) => s !== req.ssid);
            for (const n of state.uplink.wifi.networks) {
                if (n.ssid === req.ssid) n.saved = false;
            }
            response.message = '已忘记 ' + req.ssid;
        } else if (cmd === 'debug-enable') {
            const d = state.debug;
            if (req.on) {
                if (!state.uplink.online) {
                    response = { ok: false, error: '请先连接手机热点' };
                } else if (occupiedPort === d.port) {
                    d.requested = false;
                    d.listening = false;
                    d.error = '端口 ' + d.port + ' 已被占用，请更换端口';
                    response = { ok: false, error: d.error };
                } else {
                    d.requested = true;
                    d.listening = true;
                    d.error = '';
                    refreshDebug();
                    response.message = '调试接口已开启';
                }
            } else {
                d.requested = false;
                d.listening = false;
                d.error = '';
                d.url = '';
                response.message = '调试接口已关闭';
            }
        } else if (cmd === 'display-set') {
            if (!state.display) {
                state.display = {
                    media: true, panel: true, xviewY: 22, hud: false, hudShowLanes: true, hudGoalHint: true,
                    etaOnCluster: false, etaShowEstimate: false, adjusting: false, adjustLimit: '',
                };
            }
            if (['media', 'panel', 'hud', 'hudShowLanes', 'hudGoalHint', 'etaOnCluster', 'etaShowEstimate'].indexOf(req.key) < 0) {
                response = { ok: false, error: '未知显示项目' };
            } else {
                state.display[req.key] = !!req.on;
                response.message = '显示设置已更新';
            }
        } else if (cmd === 'xview-y') {
            if (!(req.y >= 8 && req.y <= 120)) {
                response = { ok: false, error: '垂直位置范围应为 8-120' };
            } else {
                state.display.xviewY = req.y;
                response.message = 'xView 垂直位置已设为 ' + req.y;
            }
        } else if (cmd === 'xview-adjust') {
            state.display.adjusting = !!req.on;
            if (req.on) {
                state.display.adjustLimit = '';
                response.message = 'xView 调整模式已开启';
            } else {
                response.message = 'xView 调整模式已结束';
            }
        } else if (cmd === 'debug-port') {
            const d = state.debug;
            const wasOn = d.requested || d.listening;
            d.port = req.port;
            d.error = '';
            if (wasOn) {
                if (occupiedPort === d.port) {
                    d.requested = false;
                    d.listening = false;
                    d.error = '端口 ' + d.port + ' 已被占用，请更换端口';
                    response = { ok: false, error: d.error };
                } else {
                    d.requested = true;
                    d.listening = true;
                    refreshDebug();
                    response.message = '端口已修改为 ' + d.port;
                }
            } else {
                response.message = '端口已修改为 ' + d.port;
            }
        }
        response.status = clone(state);
        return response;
    }
    const server = net.createServer((sock) => {
        let buf = '';
        sock.setEncoding('utf8');
        sock.on('data', (chunk) => {
            buf += chunk;
            let idx;
            while ((idx = buf.indexOf('\n')) >= 0) {
                const line = buf.slice(0, idx);
                buf = buf.slice(idx + 1);
                if (!line.trim()) continue;
                const response = reply(JSON.parse(line));
                sock.write(JSON.stringify(response) + '\n');
            }
        });
        sock.on('error', () => {});
    });
    await new Promise((resolve, reject) => {
        server.once('error', reject);
        server.listen(socketPath, resolve);
    });

    // --- fake RHMI + OAP sdk ---
    let quantity = 100;
    const components = {};
    const compsByName = {};
    const rhmi = new EventEmitter();
    rhmi.components = {};
    for (const name of COMPONENT_NAMES) {
        const id = ++quantity;
        const comp = new EventEmitter();
        comp.name = name;
        comp.values = {};
        comp.props = {};
        comp.rowCount = null;
        comp.calls = [];
        comp.getId = () => id;
        comp.setValue = (row, cell, value, type) => {
            comp.values[row + '.' + cell] = value;
            comp.calls.push(['value', row, cell, value, type]);
            return Promise.resolve();
        };
        comp.setProperty = (prop, value, type) => {
            comp.props[prop] = value;
            comp.calls.push(['property', prop, value, type]);
            return Promise.resolve();
        };
        comp.setRowCount = (count) => {
            comp.rowCount = count;
            comp.calls.push(['rows', count]);
            return Promise.resolve();
        };
        comp.trigger = (row) => comp.emit('action', { row: row || 0 });
        components[name] = comp;
        compsByName[name] = comp;
        rhmi.components[id] = { uiDescription: { name: name } };
    }
    rhmi.getById = (id) => {
        const entry = rhmi.components[id];
        return entry ? compsByName[entry.uiDescription.name] : null;
    };
    const states = {};
    const statesByName = {};
    for (const key of Object.keys(STATE_NAMES)) {
        const st = new EventEmitter();
        st.key = key;
        st.name = STATE_NAMES[key];
        st.calls = [];
        st.updateResources = () => { st.calls.push('updateResources'); return Promise.resolve(); };
        states[key] = st;
        statesByName[st.name] = st;
    }
    rhmi.getByName = (name) => compsByName[name] || statesByName[name] || null;
    rhmi._show = (key) => {
        for (const other of Object.keys(states)) {
            if (other !== key && states[other].visible) {
                states[other].visible = false;
                states[other].emit('visible', { visible: false });
            }
        }
        states[key].visible = true;
        states[key].emit('visible', { visible: true });
    };
    rhmi.openState = (st) => { rhmi._show(st.key); return Promise.resolve(); };
    rhmi.openEntryState = (uuid) => { rhmi._show('main'); rhmi.openEntryCalls = (rhmi.openEntryCalls || []).concat([uuid]); return Promise.resolve(); };
    rhmi.mapEntryCalls = [];
    rhmi.mapEntryState = (uuid, state) => { rhmi.mapEntryCalls.push([uuid, state]); return Promise.resolve(); };
    rhmi.flush = () => Promise.resolve();
    const resourceCalls = [];
    rhmi.getResourceBundle = () => ({
        createResourceHandles: (files) => { resourceCalls.push(['create', files.slice()]); return Promise.resolve(); },
        destroyResourceHandles: (files) => { resourceCalls.push(['destroy', files.slice()]); return Promise.resolve(); },
    });
    rhmi.componentValues = function () {
        const out = {};
        for (const name of Object.keys(components)) out[name] = Object.assign({ values: components[name].values, props: components[name].props, rowCount: components[name].rowCount }, {});
        return out;
    };
    function text(name) { return components[name].values['0.Text']; }
    function col(name, index) { return components[name].values['0.' + index]; }

    // Fake ID7 speller: confirms with the text set by the test.
    let spellerText = 'goodpass1';
    let lastSpellerTitle = null;
    let notifyCb = null;
    const fakeUseCase = {
        token: 'tok',
        proxy: {
            init: () => Promise.resolve(),
            waitUntilAvailable: () => Promise.resolve(),
            notify: {
                subscribe: (cb) => { notifyCb = cb; return 9; },
                unsubscribe: () => Promise.resolve(),
            },
            interactionState: { getValue: () => Promise.resolve('READY') },
            start: (options) => {
                lastSpellerTitle = options.startParameters.get(4);
                setTimeout(() => {
                    if (notifyCb) notifyCb({ interactionParameters: new Map([[102, spellerText], [105, true]]) });
                }, 5);
                return Promise.resolve();
            },
        },
    };

    class FakeOnlineApp extends EventEmitter {
        constructor() {
            super();
            this.rhmiApplication = rhmi;
            FakeOnlineApp.instances.push(this);
        }
        start() {
            // Like oap-sdk 24.10: start() creates the RHMI application and then
            // emits 'initialized'; the app maps its entry point and reports
            // initialized() from that event.
            this.started = true;
            setTimeout(() => this.emit('initialized'), 5);
            return Promise.resolve();
        }
        async getEntryPoints() {
            this.getEntryPointsCalls = (this.getEntryPointsCalls || 0) + 1;
            // Simulate the HMI delivering entryPointExecute before the app has
            // resolved its entry UUID / finished loading RHMI resources.
            await sleep(30);
            this.emit('entryPointExecute', 'entry-1');
            return [{
                init: async () => { this.entryInitCalled = true; },
                getDescription: () => ({ uuid: 'entry-1' }),
                setAvailability: async (value) => { this.entryAvailability = value; },
            }];
        }
        getLastExecutedEntryPointUuid() { return null; }
        async registerActive() { this.registered = true; this.activeCalls = (this.activeCalls || 0) + 1; }
        async registerHmiVisible() { this.hmiVisible = true; }
        async unregisterHmiVisible() { this.hmiVisible = false; }
        async registerInactive() { this.registered = false; this.inactiveCalls = (this.inactiveCalls || 0) + 1; }
        async initialized() { this.didInitialize = true; }
        async destroyBundles() {}
        getUseCaseFactory() { return Promise.resolve({ create: () => Promise.resolve(fakeUseCase) }); }
    }
    FakeOnlineApp.instances = [];

    const origLoad = Module._load;
    const origSocket = process.env.CARWITH_UI_SOCKET;
    process.env.CARWITH_UI_SOCKET = socketPath;
    Module._load = function (request, parent, isMain) {
        if (request === 'oap-sdk') return { OnlineApp: FakeOnlineApp };
        return origLoad.apply(this, arguments);
    };
    let app = null;
    try {
        delete require.cache[require.resolve(APP_PATH)];
        require(APP_PATH);
        app = FakeOnlineApp.instances[0];
        assert.ok(app, 'app instance created');
        await waitFor(() => app.didInitialize && counts.status >= 1, 4000, 'app init and first status poll');
        assert.strictEqual(app.entryInitCalled, true, 'entry.init() called from the initialized event');
        assert.strictEqual(app.entryAvailability, 'ENABLED', 'entry point enabled');
        assert.deepStrictEqual(rhmi.mapEntryCalls, [['entry-1', states.main]], 'entry point mapped to the main state');
        assert.strictEqual(app.activeCalls >= 1, true, 'foreground start registers active before/after initialized');
        assert.strictEqual(app.hmiVisible, true, 'foreground start reports HMI visible');

        // Home page
        assert.strictEqual(states.main.visible, true);
        await waitFor(() => text('homeStatus') === 'CarWith 未连接', 3000, 'home status');
        // Startup renders only the main page; hidden pages stay untouched until opened.
        assert.strictEqual(components.wifiStatus.calls.length, 0, 'hidden Wi-Fi page not rendered before opening');
        assert.strictEqual(components.displayStatus.calls.length, 0, 'hidden display page not rendered before opening');
        assert.strictEqual(text('homeSub'), '手机热点：已连接 PhoneAP');
        assert.strictEqual(col('homePrimary', 'Text1stCol'), '连接 CarWith');
        assert.strictEqual(col('homePrimary', 'Text2ndCol'), '手机热点内发现并连接');
        assert.strictEqual(col('homeWifi', 'Text2ndCol'), 'PhoneAP · 已连接 ›');
        assert.strictEqual(col('homeDebug', 'Text2ndCol'), '接口已关闭 ›');
        assert.strictEqual(col('homeDisplay', 'Text2ndCol'), '媒体开 · 扩展区开 · HUD关 ›');

        // Manual connect -> searching / cancel label
        components.homePrimary.trigger(0);
        await waitFor(() => counts.connect === 1 && text('homeStatus') === 'CarWith 连接中…', 3000, 'manual connect');
        assert.strictEqual(col('homePrimary', 'Text1stCol'), '取消连接');
        // Cancel/disconnect pauses auto connect
        await sleep(450);
        components.homePrimary.trigger(0);
        await waitFor(() => counts.disconnect === 1 && text('homeStatus') === 'CarWith 已断开', 3000, 'manual disconnect');
        assert.ok(text('homeSub').indexOf('自动连接已暂停') >= 0);
        assert.strictEqual(col('homePrimary', 'Text1stCol'), '连接 CarWith');

        // Open Wi-Fi page, auto scan, render list
        components.homeWifi.trigger(0);
        await waitFor(() => states.wifi.visible && counts['wifi-scan'] >= 1, 3000, 'wifi page and auto scan');
        await waitFor(() => components.wifiList.rowCount === 2, 3000, 'wifi list rows');
        await waitFor(() => text('wifiStatus').indexOf('Wi-Fi 已开启') === 0, 3000, 'wifi status');
        assert.strictEqual(components.wifiList.values['0.Text1stCol'], 'PhoneAP');
        assert.strictEqual(components.wifiList.values['0.Text2ndCol'], '已连接');
        assert.strictEqual(components.wifiList.values['1.Text1stCol'], 'Coffee');
        assert.strictEqual(components.wifiList.values['1.Text2ndCol'], '加密');

        // Wi-Fi power off / 5 GHz toggle
        await sleep(450);
        components.wifiPower.trigger(0);
        await waitFor(() => counts['wifi-enable'] === 1, 3000, 'wifi disable command');
        const enableReq = requests.filter((r) => r.cmd === 'wifi-enable').pop();
        assert.strictEqual(enableReq.on, false);
        await waitFor(() => col('wifiPower', 'Text2ndCol') === '关', 3000, 'wifi power off label');
        await sleep(450);
        components.wifi5.trigger(0);
        await waitFor(() => col('wifi5', 'Text2ndCol') === '开', 3000, '5ghz toggle on');
        assert.strictEqual(requests.filter((r) => r.cmd === 'wifi-5ghz').pop().on, true);
        // Turn back on so Coffee can connect.
        await sleep(450);
        components.wifiPower.trigger(0);
        await waitFor(() => col('wifiPower', 'Text2ndCol') === '开', 3000, 'wifi power on label');

        // Encrypted new network -> system speller -> connect with psk
        spellerText = 'goodpass1';
        await sleep(450);
        components.wifiList.trigger(1);
        await waitFor(() => counts['wifi-connect'] === 1, 3000, 'wifi connect after speller');
        assert.strictEqual(lastSpellerTitle, 'Wi-Fi 密码：Coffee');
        const connectReq = requests.filter((r) => r.cmd === 'wifi-connect').pop();
        assert.deepStrictEqual(connectReq, { cmd: 'wifi-connect', ssid: 'Coffee', psk: 'goodpass1' });
        await waitFor(() => text('wifiNote') === '正在连接 Coffee…', 3000, 'wifi connect note');

        // Forget saved network page
        await sleep(450);
        components.wifiForget.trigger(0);
        await waitFor(() => states.forget.visible && components.forgetList.rowCount === 2, 3000, 'forget list rows');
        await waitFor(() => text('forgetStatus') === '已保存网络 共 2 个', 3000, 'forget status');
        assert.strictEqual(components.forgetList.values['0.Text2ndCol'], '点击忘记');
        await sleep(450);
        components.forgetList.trigger(1);
        await waitFor(() => counts['wifi-forget'] === 1 && text('forgetStatus') === '已保存网络 共 1 个', 3000, 'forget action');
        assert.deepStrictEqual(requests.filter((r) => r.cmd === 'wifi-forget').pop(), { cmd: 'wifi-forget', ssid: 'OldNet' });
        await waitFor(() => text('forgetNote') === '已忘记 OldNet', 3000, 'forget note');

        // Display settings page: media and unified panel (top xView + BC card)
        rhmi._show('main');
        await waitFor(() => states.main.visible, 2000, 'back to main for display');
        await sleep(450);
        components.homeDisplay.trigger(0);
        await waitFor(() => states.display.visible, 2000, 'display page');
        await waitFor(() => text('displayStatus') === '显示区域 2/2 已开启', 3000, 'display status');
        assert.strictEqual(col('displayMedia', 'Text2ndCol'), '开');
        assert.strictEqual(col('displayPanel', 'Text2ndCol'), '开');
        assert.strictEqual(col('displayXviewY', 'Text2ndCol'), '22 · 旋钮调整');
        assert.strictEqual(col('displayXviewInput', 'Text2ndCol'), '22 · 输入');
        assert.strictEqual(col('displayHud', 'Text2ndCol'), '关');
        assert.strictEqual(col('displayHudShowLanes', 'Text2ndCol'), '开');
        assert.strictEqual(col('displayHudGoalHint', 'Text2ndCol'), '开');
        assert.strictEqual(col('displayEtaOnCluster', 'Text2ndCol'), '关');
        assert.strictEqual(col('displayEtaShowEstimate', 'Text2ndCol'), '关');
        assert.strictEqual(col('displayHud', 'Text1stCol'), 'HUD 导航');
        assert.strictEqual(col('displayHudShowLanes', 'Text1stCol'), 'HUD 车道');
        assert.strictEqual(col('displayHudGoalHint', 'Text1stCol'), '目标预告');
        assert.strictEqual(col('displayEtaOnCluster', 'Text1stCol'), '底部 ETA');
        assert.strictEqual(col('displayEtaShowEstimate', 'Text1stCol'), 'ETA 估算');
        assert.ok(text('displayHint').indexOf('hudProfile') >= 0 && text('displayHint').indexOf('etaClusterY') >= 0,
            'displayHint notes hudProfile/etaClusterY are config-file items');
        assert.strictEqual(components.displayEtaY, undefined, 'legacy ETA y row is not on the display page');
        await sleep(450);
        components.displayMedia.trigger(0);
        await waitFor(() => counts['display-set'] === 1, 3000, 'display media toggle request');
        assert.deepStrictEqual(requests.filter((r) => r.cmd === 'display-set').pop(),
            { cmd: 'display-set', key: 'media', on: false });
        await waitFor(() => text('displayStatus') === '显示区域 1/2 已开启' && col('displayMedia', 'Text2ndCol') === '关',
            3000, 'display media off');
        await sleep(450);
        components.displayPanel.trigger(0);
        await waitFor(() => counts['display-set'] === 2, 3000, 'display panel toggle request');
        assert.deepStrictEqual(requests.filter((r) => r.cmd === 'display-set').pop(),
            { cmd: 'display-set', key: 'panel', on: false });
        await waitFor(() => text('displayStatus') === '显示区域 0/2 已开启' && col('displayPanel', 'Text2ndCol') === '关',
            3000, 'display panel off');
        assert.strictEqual(state.display.media, false);
        assert.strictEqual(state.display.panel, false);

        // New HUD / ETA boolean switches send display-set with their own keys.
        const newToggles = [
            ['displayHud', 'hud', true, '开'],
            ['displayHudShowLanes', 'hudShowLanes', false, '关'],
            ['displayHudGoalHint', 'hudGoalHint', false, '关'],
            ['displayEtaOnCluster', 'etaOnCluster', true, '开'],
            ['displayEtaShowEstimate', 'etaShowEstimate', true, '开'],
        ];
        for (let ti = 0; ti < newToggles.length; ti++) {
            const item = newToggles[ti];
            await sleep(450);
            const before = counts['display-set'] || 0;
            components[item[0]].trigger(0);
            await waitFor(() => counts['display-set'] === before + 1, 3000, item[0] + ' request');
            assert.deepStrictEqual(requests.filter((r) => r.cmd === 'display-set').pop(),
                { cmd: 'display-set', key: item[1], on: item[2] });
            await waitFor(() => col(item[0], 'Text2ndCol') === item[3], 3000, item[0] + ' label');
            assert.strictEqual(state.display[item[1]], item[2]);
        }
        await sleep(450);
        const beforeEstimateOff = counts['display-set'] || 0;
        components.displayEtaShowEstimate.trigger(0);
        await waitFor(() => counts['display-set'] === beforeEstimateOff + 1, 3000, 'etaShowEstimate off request');
        assert.deepStrictEqual(requests.filter((r) => r.cmd === 'display-set').pop(),
            { cmd: 'display-set', key: 'etaShowEstimate', on: false });
        await waitFor(() => col('displayEtaShowEstimate', 'Text2ndCol') === '关', 3000, 'etaShowEstimate off label');
        assert.strictEqual(state.display.etaShowEstimate, false);
        assert.strictEqual(state.display.hud, true);

        // xView vertical position: the row toggles the iDrive knob adjust mode.
        await sleep(450);
        components.displayXviewY.trigger(0);
        await waitFor(() => counts['xview-adjust'] === 1, 3000, 'xview-adjust on request');
        assert.deepStrictEqual(requests.filter((r) => r.cmd === 'xview-adjust').pop(), { cmd: 'xview-adjust', on: true });
        await waitFor(() => col('displayXviewY', 'Text2ndCol') === '调整中 22', 3000, 'adjusting label');
        await waitFor(() => text('displayNote') === '调整模式：左旋降低、右旋升高；再次按下或 10 秒后结束', 3000, 'adjusting note');
        // Adjust mode polls faster (300 ms) so knob changes are visible quickly.
        const statusBeforeAdjustPoll = counts.status;
        await sleep(750);
        assert.ok(counts.status >= statusBeforeAdjustPoll + 2, 'adjust mode polls around 300 ms');
        await sleep(450);
        components.displayXviewY.trigger(0);
        await waitFor(() => counts['xview-adjust'] === 2, 3000, 'xview-adjust off request');
        assert.deepStrictEqual(requests.filter((r) => r.cmd === 'xview-adjust').pop(), { cmd: 'xview-adjust', on: false });
        await waitFor(() => col('displayXviewY', 'Text2ndCol') === '22 · 旋钮调整', 3000, 'adjust mode exit label');
        await waitFor(() => text('displayNote') === 'xView 垂直位置已设为 22', 3000, 'adjust mode exit note');
        assert.strictEqual(counts['xview-y'] || 0, 0, 'knob adjustment does not send xview-y');

        // Precise input via the dedicated row and the system speller.
        spellerText = '60';
        await sleep(450);
        components.displayXviewInput.trigger(0);
        await waitFor(() => counts['xview-y'] === 1, 3000, 'xview-y request');
        assert.deepStrictEqual(requests.filter((r) => r.cmd === 'xview-y').pop(), { cmd: 'xview-y', y: 60 });
        await waitFor(() => col('displayXviewY', 'Text2ndCol') === '60 · 旋钮调整', 3000, 'xview-y label');
        assert.strictEqual(col('displayXviewInput', 'Text2ndCol'), '60 · 输入');
        spellerText = '7';
        await sleep(450);
        components.displayXviewInput.trigger(0);
        await waitFor(() => text('displayNote') === '垂直位置范围应为 8-120', 3000, 'xview-y range note');
        assert.strictEqual(counts['xview-y'], 1, 'out-of-range xview-y is not sent');
        spellerText = '600';
        await sleep(450);
        components.displayXviewInput.trigger(0);
        await waitFor(() => text('displayNote') === '垂直位置范围应为 8-120', 3000, 'old bottom-slot xview-y rejected');
        assert.strictEqual(counts['xview-y'], 1, 'old 520-642 value is not sent');
        assert.strictEqual(counts['eta-y'] || 0, 0, 'legacy eta-y command is never sent');

        // Back to main then open debug page
        rhmi._show('main');
        await waitFor(() => states.main.visible, 2000, 'back to main');
        await waitFor(() => col('homeDisplay', 'Text2ndCol') === '媒体关 · 扩展区关 · HUD开 ›', 3000, 'home display label');
        await sleep(450);
        components.homeDebug.trigger(0);
        await waitFor(() => states.debug.visible, 2000, 'debug page');
        await waitFor(() => text('debugStatus') === '调试接口 已关闭', 3000, 'debug off status');
        assert.strictEqual(col('debugPort', 'Text2ndCol'), '8787 · 修改');
        assert.strictEqual(col('debugAddress', 'Text2ndCol'), '--');

        // Port 8787 occupied on first enable -> stays off + explicit error
        await sleep(450);
        components.debugToggle.trigger(0);
        await waitFor(() => counts['debug-enable'] === 1, 3000, 'debug enable request');
        await waitFor(() => text('debugNote').indexOf('已被占用') >= 0, 3000, 'port occupied note');
        assert.strictEqual(text('debugNote'), '端口 8787 已被占用，请更换端口');
        assert.strictEqual(col('debugToggle', 'Text2ndCol'), '关');

        // Change port through speller to 9000
        spellerText = '9000';
        await sleep(450);
        components.debugPort.trigger(0);
        await waitFor(() => counts['debug-port'] === 1, 3000, 'debug port request');
        assert.strictEqual(lastSpellerTitle, '设置端口');
        await waitFor(() => col('debugPort', 'Text2ndCol') === '9000 · 修改', 3000, 'port label');
        assert.strictEqual(text('debugNote'), '端口已修改为 9000');

        // Invalid port is rejected locally without sending debug-port
        spellerText = '80';
        await sleep(450);
        components.debugPort.trigger(0);
        await waitFor(() => text('debugNote') === '端口范围应为 1024-65535', 3000, 'invalid port note');
        assert.strictEqual(counts['debug-port'], 1);

        // Enable on free port succeeds and shows URL
        await sleep(450);
        components.debugToggle.trigger(0);
        await waitFor(() => text('debugStatus') === '调试接口 已开启', 3000, 'debug enabled status');
        assert.strictEqual(col('debugToggle', 'Text2ndCol'), '开');
        assert.strictEqual(col('debugAddress', 'Text2ndCol'), 'http://172.20.10.2:9000');
        // The debug URL is shown as a QR picture via the RHMI resource bundle.
        await waitFor(() => components.debugQr.values['0.Graphic'] && components.debugQr.props.Visible === 1, 4000, 'QR code graphic');
        const qrFile = components.debugQr.values['0.Graphic'];
        assert.ok(fs.existsSync(qrFile), 'QR PNG file exists');
        const qrBytes = fs.readFileSync(qrFile);
        assert.deepStrictEqual(Array.from(qrBytes.slice(0, 4)), [0x89, 0x50, 0x4e, 0x47]);
        assert.strictEqual(qrBytes.readUInt32BE(16), qrBytes.readUInt32BE(20), 'QR is square');
        assert.ok(qrBytes.readUInt32BE(16) >= 120 && qrBytes.readUInt32BE(16) <= 240, 'QR size within picture limit');
        assert.ok(resourceCalls.some((c) => c[0] === 'create' && c[1][0] === qrFile), 'resource handle created for QR');
        // API row help note
        await sleep(450);
        components.debugApiDebug.trigger(0);
        await waitFor(() => text('debugNote') === '电脑访问：http://172.20.10.2:9000/api/debug', 3000, 'api help note');

        // Disable debug again
        await sleep(450);
        components.debugToggle.trigger(0);
        await waitFor(() => text('debugStatus') === '调试接口 已关闭', 3000, 'debug disabled status');
        assert.strictEqual(col('debugAddress', 'Text2ndCol'), '--');
        await waitFor(() => components.debugQr.props.Visible === 0, 3000, 'QR hidden when debug off');
        await waitFor(() => !fs.existsSync(qrFile), 3000, 'QR file removed when debug off');
        assert.ok(resourceCalls.some((c) => c[0] === 'destroy' && c[1][0] === qrFile), 'resource handle destroyed');

        // Concurrent entry taps share one openEntryState retry loop instead of
        // spawning parallel loops that flood the HMI.
        const realOpenEntryState = rhmi.openEntryState;
        let retryCalls = 0;
        rhmi.openEntryState = () => {
            retryCalls++;
            if (retryCalls <= 2) return Promise.reject(new Error("RemoteError: 'INVALID_UUID'"));
            rhmi._show('main');
            return Promise.resolve();
        };
        await Promise.all([app.openPanel('entry-1'), app.openPanel('entry-1'), app.openPanel('entry-1')]);
        assert.strictEqual(retryCalls, 3, 'concurrent opens coalesce into one retry loop');
        rhmi.openEntryState = realOpenEntryState;

        // Leaving all pages stops polling (no status requests while hidden).
        rhmi._show('wifi');
        const wifiState = states.wifi;
        states.wifi.visible = false;
        states[wifiState.key].emit('visible', { visible: false });
        await sleep(900);
        const before = counts.status;
        await sleep(1500);
        assert.strictEqual(counts.status, before, 'status polling must stop while pages are hidden');
        assert.strictEqual(app.inactiveCalls >= 1, true, 'hiding all pages reports inactive');

        console.log('PASS: CarWith app UI runtime with fake RHMI and ui.sock');
    } finally {
        Module._load = origLoad;
        if (origSocket === undefined) delete process.env.CARWITH_UI_SOCKET;
        else process.env.CARWITH_UI_SOCKET = origSocket;
        delete require.cache[require.resolve(APP_PATH)];
        server.close();
        await sleep(100);
        try { fs.rmSync ? fs.rmSync(tmp, { recursive: true, force: true }) : null; } catch (e) {}
    }
}

main().catch((error) => { console.error(error && error.stack || error); process.exit(1); });

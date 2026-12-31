'use strict';

const assert = require('assert');
const path = require('path');
const model = require(path.join(__dirname, '..', '..', 'packages', 'projection-app', 'src', 'ui_model.js'));

function baseStatus(overrides) {
    const status = {
        version: '0.7.0',
        uplink: {
            available: true, state: 'online', online: true, kind: 'wifi', name: 'PhoneAP', ip: '172.20.10.2',
            wifi: {
                available: true, enabled: true, link: 'online', ssid: 'PhoneAP', ip: '172.20.10.2',
                signal: -45, scanning: false, allow5ghz: false, error: '',
                networks: [
                    { ssid: 'PhoneAP', signal: -40, secure: true, saved: true, current: true },
                    { ssid: 'OldNet', signal: -60, secure: true, saved: true, current: false },
                    { ssid: 'Coffee', signal: -70, secure: true, saved: false, current: false },
                    { ssid: 'Open', signal: -80, secure: false, saved: false, current: false },
                ],
                saved: ['PhoneAP', 'OldNet'],
            },
        },
        transport: {
            available: true, state: 'idle', message: '', session: '', active: false, peer: '', phoneName: '',
            source: '', manualHold: false, manualSearching: false, lastAction: '', lastError: '', videoFrames: 0, bridge: {},
        },
        debug: { requested: false, listening: false, port: 8787, ip: '', url: '', error: '' },
    };
    if (overrides) {
        Object.keys(overrides).forEach(function (key) {
            if (key === 'uplink' || key === 'transport' || key === 'debug') {
                status[key] = Object.assign({}, status[key], overrides[key]);
            } else {
                status[key] = overrides[key];
            }
        });
    }
    return status;
}

// --- home / manual connection states ---
let home = model.homeView(baseStatus(), '');
assert.strictEqual(home.status, 'CarWith 未连接');
assert.strictEqual(home.sub, '手机热点：已连接 PhoneAP');
assert.strictEqual(home.primary.action, 'connect');
assert.strictEqual(home.primary.left, '连接 CarWith');
assert.strictEqual(home.wifiRight, 'PhoneAP · 已连接 ›');
assert.strictEqual(home.debugRight, '接口已关闭 ›');
assert.strictEqual(home.note, '');

home = model.homeView(baseStatus({ transport: { state: 'searching', manualSearching: true, lastAction: 'connect_requested' } }), '');
assert.strictEqual(home.status, 'CarWith 连接中…');
assert.strictEqual(home.primary.action, 'disconnect');
assert.strictEqual(home.primary.left, '取消连接');
assert.ok(home.note.indexOf('正在查找手机') >= 0);

home = model.homeView(baseStatus({
    transport: { state: 'running', active: true, session: 's1', peer: '172.20.10.9', phoneName: 'Xiaomi 15', videoFrames: 12 },
}), '');
assert.strictEqual(home.status, 'CarWith 已连接 · Xiaomi 15');
assert.strictEqual(home.primary.action, 'disconnect');
assert.strictEqual(home.primary.left, '断开 CarWith');
assert.strictEqual(home.primary.right, '手机：Xiaomi 15');

// Explicit connected flag from carwith-ui snapshot overrides a zero counter.
home = model.homeView(baseStatus({
    transport: { state: 'running', active: true, session: 's1', peer: '172.20.10.9', phoneName: 'Xiaomi 15',
        videoFrames: 0, connected: true, bridge: {} },
}), '');
assert.strictEqual(home.status, 'CarWith 已连接 · Xiaomi 15');
assert.strictEqual(home.primary.action, 'disconnect');
assert.strictEqual(model.transportState(baseStatus({
    uplink: { online: false, wifi: { link: 'online', ssid: 'PhoneAP' } },
})).t.state === 'idle', true);
assert.strictEqual(model.homeView(baseStatus({
    uplink: { online: false, wifi: { link: 'online', ssid: 'PhoneAP', ip: '172.20.10.2' } },
})).sub, '手机热点：已连接 PhoneAP');

// Display settings page defaults and unified media / panel switches.
let display = model.displayView(baseStatus(), '');
assert.strictEqual(display.status, '显示区域 2/2 已开启');
assert.deepStrictEqual([display.media.right, display.panel.right], ['开', '开']);
display = model.displayView(baseStatus({ display: { media: false, panel: false } }), '');
assert.strictEqual(display.status, '显示区域 0/2 已开启');
assert.strictEqual(display.media.right, '关');
assert.strictEqual(display.panel.right, '关');
assert.strictEqual(display.label, '媒体关 · 扩展区关 · HUD关');
// Five HUD / ETA boolean rows (defaults: HUD off, lanes on, goal hint on, ETA off, estimate off).
assert.strictEqual(display.hud.right, '关');
assert.strictEqual(display.hudShowLanes.right, '开');
assert.strictEqual(display.hudGoalHint.right, '开');
assert.strictEqual(display.etaOnCluster.right, '关');
assert.strictEqual(display.etaShowEstimate.right, '关');
assert.strictEqual(display.hud.on, false);
assert.strictEqual(display.hudShowLanes.on, true);
assert.strictEqual(display.hudGoalHint.on, true);
assert.strictEqual(display.etaOnCluster.on, false);
assert.strictEqual(display.etaShowEstimate.on, false);
display = model.displayView(baseStatus({ display: {
    media: true, panel: true, hud: true, hudShowLanes: false, hudGoalHint: false,
    etaOnCluster: true, etaShowEstimate: true, hudProfile: 'half', etaClusterY: 620,
} }), '');
assert.strictEqual(display.hud.right, '开');
assert.strictEqual(display.hudShowLanes.right, '关');
assert.strictEqual(display.hudGoalHint.right, '关');
assert.strictEqual(display.etaOnCluster.right, '开');
assert.strictEqual(display.etaShowEstimate.right, '开');
assert.strictEqual(display.label, '媒体开 · 扩展区开 · HUD开');
assert.strictEqual(display.hud.on, true);
assert.strictEqual(display.etaOnCluster.on, true);
// Legacy top/bc display objects still map to the unified panel switch.
display = model.displayView(baseStatus({ display: { media: true, top: true, bc: false } }), '');
assert.strictEqual(display.status, '显示区域 1/2 已开启');
assert.strictEqual(display.panel.right, '关');
assert.strictEqual(display.xviewY.right, '22 · 旋钮调整');
assert.strictEqual(display.xviewInput.right, '22 · 输入');
display = model.displayView(baseStatus({ display: { media: true, panel: true, xviewY: 60 } }), '');
assert.strictEqual(display.xviewY.right, '60 · 旋钮调整');
assert.strictEqual(display.xviewInput.right, '60 · 输入');
// Old bottom-slot values fall back to the default 22 instead of clamping to 120.
display = model.displayView(baseStatus({ display: { media: true, panel: true, xviewY: 600 } }), '');
assert.strictEqual(display.xviewY.y, 22);
assert.strictEqual(display.xviewY.right, '22 · 旋钮调整');
// Knob adjustment mode is derived from status.display.adjusting.
display = model.displayView(baseStatus({ display: { media: true, panel: true, xviewY: 60, adjusting: true } }), '');
assert.strictEqual(display.xviewY.right, '调整中 60');
assert.strictEqual(display.adjusting, true);
assert.strictEqual(display.note, '调整模式：左旋降低、右旋升高；再次按下或 10 秒后结束');
display = model.displayView(baseStatus({ display: { media: true, panel: true, xviewY: 60, adjusting: true, adjustLimit: 'max' } }), '', '已到上限 120');
assert.strictEqual(display.note, '已到上限 120');
assert.strictEqual(model.parseXviewY('8'), 8);
assert.strictEqual(model.parseXviewY('120'), 120);
assert.strictEqual(model.parseXviewY('7'), null);
assert.strictEqual(model.parseXviewY('121'), null);
assert.strictEqual(model.parseXviewY('520'), null);
assert.strictEqual(model.parseXviewY('abc'), null);
assert.strictEqual(model.XVIEW_STEP, 8);
assert.strictEqual(model.stepXviewY(22, 'right'), 30);
assert.strictEqual(model.stepXviewY(22, 'left'), 14);
assert.strictEqual(model.stepXviewY(116, 'right'), 120);
assert.strictEqual(model.stepXviewY(12, 'left'), 8);
assert.strictEqual(model.stepXviewY(8, 'left'), 8);
assert.strictEqual(model.stepXviewY(120, 'right'), 120);

// Handshake before first video or bridge active is still "connecting".
home = model.homeView(baseStatus({
    transport: { state: 'running', active: true, session: 's1', peer: '172.20.10.9', videoFrames: 0, bridge: {} },
}), '');
assert.strictEqual(home.status, 'CarWith 连接中…');
assert.strictEqual(home.primary.left, '取消连接');

home = model.homeView(baseStatus({
    transport: { state: 'idle', active: false, manualHold: true, lastAction: 'disconnected' },
}), '');
assert.strictEqual(home.status, 'CarWith 已断开');
assert.ok(home.sub.indexOf('自动连接已暂停') >= 0);
assert.strictEqual(home.primary.left, '连接 CarWith');

home = model.homeView(baseStatus({
    transport: { state: 'idle', active: false, manualHold: true, lastAction: 'disconnected' },
    debug: { requested: true, listening: true, port: 9000, ip: '172.20.10.2', url: 'http://172.20.10.2:9000' },
}), '本地提示');
assert.strictEqual(home.note, '本地提示');
assert.strictEqual(home.debugRight, '接口已开启 :9000 ›');

home = model.homeView(baseStatus({ transport: { state: 'idle', active: false, lastAction: 'no_phone' } }), '');
assert.ok(home.note.indexOf('未发现手机') >= 0);

// --- Wi-Fi page ---
let wifi = model.wifiView(baseStatus(), '');
assert.strictEqual(wifi.status, 'Wi-Fi 已开启 · 已连接 PhoneAP');
assert.strictEqual(wifi.power.right, '开');
assert.strictEqual(wifi.five.right, '关');
assert.strictEqual(wifi.five.visible, true);
assert.strictEqual(wifi.scanText, '扫描网络');
assert.strictEqual(wifi.scanEnabled, true);
assert.deepStrictEqual(wifi.rows.map(function (r) { return r.right; }), ['已连接', '已保存', '加密', '开放']);
assert.strictEqual(wifi.listVisible, true);

wifi = model.wifiView(baseStatus({
    uplink: { online: false, wifi: { available: true, enabled: true, link: 'scanning', ssid: '', scanning: true, allow5ghz: true, error: '', networks: [], saved: [] } },
}), '');
assert.strictEqual(wifi.status, 'Wi-Fi 已开启 · 正在扫描…');
assert.strictEqual(wifi.scanText, '正在扫描…');
assert.strictEqual(wifi.scanEnabled, false);
assert.strictEqual(wifi.five.right, '开');
assert.strictEqual(wifi.listVisible, false);
assert.strictEqual(wifi.emptyText, '正在扫描…');

wifi = model.wifiView(baseStatus({
    uplink: { online: false, wifi: { available: true, enabled: false, link: 'off', ssid: '', scanning: false, allow5ghz: false, error: '', networks: [], saved: [] } },
}), '');
assert.strictEqual(wifi.status, 'Wi-Fi 已关闭');
assert.strictEqual(wifi.power.right, '关');
assert.strictEqual(wifi.scanEnabled, false);
assert.strictEqual(wifi.emptyText, '请先开启 Wi-Fi');

wifi = model.wifiView(baseStatus({
    uplink: { online: false, wifi: { available: true, enabled: true, link: 'idle', ssid: '', scanning: false, allow5ghz: false, error: '密码错误，请重新输入', networks: [], saved: [] } },
}), '');
assert.strictEqual(wifi.note, '密码错误，请重新输入');
assert.strictEqual(wifi.emptyText, '未发现网络，请点击“扫描网络”');

wifi = model.wifiView(baseStatus(), '本地错误');
assert.strictEqual(wifi.note, '本地错误');

// --- forget saved networks ---
let forget = model.forgetView(baseStatus(), '');
assert.strictEqual(forget.status, '已保存网络 共 2 个');
assert.strictEqual(forget.rows.length, 2);
assert.strictEqual(forget.rows[0].right, '当前已连接 · 点击忘记');
assert.strictEqual(forget.rows[1].right, '点击忘记');
assert.strictEqual(forget.listVisible, true);
forget = model.forgetView(baseStatus({ uplink: { wifi: { saved: [] } } }), '已忘记 OldNet');
assert.strictEqual(forget.status, '已保存网络 共 0 个');
assert.strictEqual(forget.emptyText, '暂无已保存网络');
assert.strictEqual(forget.note, '已忘记 OldNet');

// --- phone debug page ---
let debug = model.debugView(baseStatus(), '');
assert.strictEqual(debug.status, '调试接口 已关闭');
assert.strictEqual(debug.toggle.right, '关');
assert.strictEqual(debug.port.right, '8787 · 修改');
assert.strictEqual(debug.address.right, '--');
assert.strictEqual(debug.qrText, '');
assert.strictEqual(debug.apiRows.length, 3);
assert.ok(debug.sub.indexOf('PhoneAP') >= 0 && debug.sub.indexOf('172.20.10.2') >= 0);

debug = model.debugView(baseStatus({
    uplink: { online: true, ip: '172.20.10.2', wifi: { ssid: 'PhoneAP' } },
    debug: { requested: true, listening: true, port: 9000, ip: '172.20.10.2', url: 'http://172.20.10.2:9000', error: '' },
}), '');
assert.strictEqual(debug.status, '调试接口 已开启');
assert.strictEqual(debug.toggle.right, '开');
assert.strictEqual(debug.port.right, '9000 · 修改');
assert.strictEqual(debug.address.right, 'http://172.20.10.2:9000');
assert.strictEqual(debug.qrText, 'http://172.20.10.2:9000/');

// Waiting for the hotspot after it dropped: switch stays on, url is empty.
debug = model.debugView(baseStatus({
    uplink: { online: false, ip: '', wifi: { ssid: '', enabled: true, link: 'idle' } },
    debug: { requested: true, listening: false, port: 8787, ip: '', url: '', error: '' },
}), '');
assert.strictEqual(debug.status, '调试接口 等待手机热点');
assert.strictEqual(debug.toggle.right, '开');
assert.strictEqual(debug.address.right, '--');
assert.strictEqual(debug.qrText, '');
assert.ok(debug.note.indexOf('等待手机热点恢复') >= 0);

// Port occupied error is surfaced off/port-in-use.
debug = model.debugView(baseStatus({
    debug: { requested: false, listening: false, port: 8787, ip: '', url: '', error: '端口 8787 已被占用，请更换端口' },
}), '');
assert.strictEqual(debug.status, '调试接口 已关闭');
assert.strictEqual(debug.toggle.right, '关');
assert.strictEqual(debug.note, '端口 8787 已被占用，请更换端口');

// A failed nft inbound rule is surfaced even though the local API is listening.
debug = model.debugView(baseStatus({
    debug: { requested: true, listening: true, port: 8787, ip: '172.20.10.2', url: 'http://172.20.10.2:8787', error: '', firewall: 'table-missing' },
}), '');
assert.strictEqual(debug.status, '调试接口 已开启');
assert.ok(debug.note.indexOf('入站放行规则未生效') >= 0);
debug = model.debugView(baseStatus({
    debug: { requested: true, listening: true, port: 8787, ip: '172.20.10.2', url: 'http://172.20.10.2:8787', error: '', firewall: 'active' },
}), '');
assert.strictEqual(debug.note, '');

assert.strictEqual(model.parsePort('8787'), 8787);
assert.strictEqual(model.parsePort(' 1024 '), 1024);
assert.strictEqual(model.parsePort('65535'), 65535);
assert.strictEqual(model.parsePort('1023'), null);
assert.strictEqual(model.parsePort('65536'), null);
assert.strictEqual(model.parsePort('abc'), null);
assert.strictEqual(model.parsePort(''), null);
assert.strictEqual(model.validPsk('12345678'), true);
assert.strictEqual(model.validPsk('1234567'), false);
assert.strictEqual(model.validPsk('a'.repeat(64)), false);
assert.strictEqual(model.validPsk('密码123456'), false);

console.log('PASS: CarWith app UI view model');

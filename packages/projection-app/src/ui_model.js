'use strict';

// Pure view model for the CarWith Bridge MGU app UI (Node 8 / ES2017).
// Keeps all Chinese copy and state-to-screen mapping testable without oap-sdk.

function isConnectedTransport(t) {
    if (!t) return false;
    if (t.connected === true) return true;
    if (!t.active && !t.session) return false;
    if (t.videoFrames > 0) return true;
    const b = t.bridge || {};
    return !!(b.active || b.nativeReady || b.videoFrames > 0);
}

function transportState(status) {
    const t = (status && status.transport) || {};
    const active = !!(t.active || t.session || t.connected);
    const connected = isConnectedTransport(t);
    const searching = !!t.manualSearching || (!active && t.state === 'searching');
    const connecting = !connected && (active || searching || t.state === 'connecting');
    return {
        t: t,
        active: active,
        connected: connected,
        connecting: connecting,
        searching: searching,
        manualHold: !!t.manualHold && !active,
    };
}

function displayPanelOn(display) {
    const d = display && typeof display === 'object' ? display : {};
    if (d.panel !== undefined) return d.panel !== false;
    return d.top !== false && d.bc !== false;
}

const XVIEW_Y_MIN = 8;
const XVIEW_Y_MAX = 120;
const XVIEW_Y_DEFAULT = 22;
const XVIEW_STEP = 8;

function positionValue(display, key, low, high, fallback) {
    const d = display && typeof display === 'object' ? display : {};
    const n = Number(d[key]);
    if (!isFinite(n)) return fallback;
    const rounded = Math.round(n);
    // Out-of-range values (including the old 520-642 bottom-slot config) fall
    // back to the default; they are not clamped to the nearest limit.
    return rounded >= low && rounded <= high ? rounded : fallback;
}

function xviewYValue(display) {
    return positionValue(display, 'xviewY', XVIEW_Y_MIN, XVIEW_Y_MAX, XVIEW_Y_DEFAULT);
}

function stepXviewY(y, dir) {
    const value = Number(y);
    const base = isFinite(value) ? Math.round(value) : XVIEW_Y_DEFAULT;
    const delta = dir === 'left' || dir === 'down' || dir === -1 ? -XVIEW_STEP : XVIEW_STEP;
    return Math.max(XVIEW_Y_MIN, Math.min(XVIEW_Y_MAX, base + delta));
}

function parsePosition(text, low, high) {
    const value = String(text == null ? '' : text).trim();
    if (!/^[0-9]{1,3}$/.test(value)) return null;
    const y = Number(value);
    return y >= low && y <= high ? y : null;
}

function parseXviewY(text) {
    return parsePosition(text, XVIEW_Y_MIN, XVIEW_Y_MAX);
}

function displayLabel(display) {
    const d = display && typeof display === 'object' ? display : {};
    const items = [['媒体', d.media !== false], ['扩展区', displayPanelOn(d)], ['HUD', d.hud === true]];
    return items.map(function (item) { return item[0] + (item[1] ? '开' : '关'); }).join(' · ');
}

function displayView(status, note, local) {
    const d = (status && status.display && typeof status.display === 'object') ? status.display : {};
    const media = d.media !== false;
    const panel = displayPanelOn(d);
    const xviewY = xviewYValue(d);
    const adjusting = d.adjusting === true;
    const hud = d.hud === true;
    const hudShowLanes = d.hudShowLanes !== false;
    const hudGoalHint = d.hudGoalHint !== false;
    const etaOnCluster = d.etaOnCluster === true;
    const etaShowEstimate = d.etaShowEstimate === true;
    const count = (media ? 1 : 0) + (panel ? 1 : 0);
    const row = function (on) { return on ? '开' : '关'; };
    let viewNote = note ? String(note) : '关闭后对应区域恢复原厂显示；设置会保存到车机配置';
    if (local) viewNote = String(local);
    else if (adjusting) viewNote = '调整模式：左旋降低、右旋升高；再次按下或 10 秒后结束';
    const xviewRight = adjusting ? '调整中 ' + xviewY : String(xviewY) + ' · 旋钮调整';
    return {
        status: '显示区域 ' + count + '/2 已开启',
        note: viewNote,
        adjusting: adjusting,
        media: { left: '中央媒体区', right: row(media), on: media },
        panel: { left: '扩展区', right: row(panel), on: panel },
        xviewY: { left: 'xView 垂直位置', right: xviewRight, y: xviewY, adjusting: adjusting },
        xviewInput: { left: 'xView 精确输入', right: String(xviewY) + ' · 输入', y: xviewY },
        hud: { left: 'HUD 导航', right: row(hud), on: hud },
        hudShowLanes: { left: 'HUD 车道', right: row(hudShowLanes), on: hudShowLanes },
        hudGoalHint: { left: '目标预告', right: row(hudGoalHint), on: hudGoalHint },
        etaOnCluster: { left: '底部 ETA', right: row(etaOnCluster), on: etaOnCluster },
        etaShowEstimate: { left: 'ETA 估算', right: row(etaShowEstimate), on: etaShowEstimate },
        label: displayLabel(d),
    };
}

function uplinkSubtitle(status) {
    const u = (status && status.uplink) || {};
    const wifi = u.wifi || {};
    if (u.online || wifi.link === 'online' || wifi.link === 'connected') {
        const name = wifi.ssid || u.name || '手机热点';
        return '手机热点：已连接 ' + name;
    }
    return '手机热点：未连接';
}

function homeView(status, note) {
    const s = transportState(status);
    const t = s.t;
    const u = (status && status.uplink) || {};
    const wifi = u.wifi || {};
    const debug = (status && status.debug) || {};
    let main;
    let sub = uplinkSubtitle(status);

    if (s.connected) {
        const phone = t.phoneName || t.peer || '';
        main = 'CarWith 已连接' + (phone ? ' · ' + phone : '');
    } else if (s.connecting) {
        main = 'CarWith 连接中…';
    } else if (s.manualHold) {
        main = 'CarWith 已断开';
        sub += ' · 自动连接已暂停';
    } else {
        main = 'CarWith 未连接';
    }

    let primary;
    if (s.connected) {
        primary = { action: 'disconnect', left: '断开 CarWith', right: t.phoneName ? '手机：' + t.phoneName : '点击断开连接' };
    } else if (s.connecting) {
        primary = { action: 'disconnect', left: '取消连接', right: s.searching ? '正在查找手机…' : '正在连接…' };
    } else {
        primary = { action: 'connect', left: '连接 CarWith', right: '手机热点内发现并连接' };
    }

    const uplinkOnline = !!(u.online || wifi.link === 'online' || wifi.link === 'connected');
    let wifiRight = '未连接';
    if (uplinkOnline) wifiRight = (wifi.ssid || u.name || '已连接') + ' · 已连接';
    else if (wifi.ssid) wifiRight = wifi.ssid;

    let debugRight = '接口已关闭';
    if (debug.listening) debugRight = '接口已开启 :' + debug.port;
    else if (debug.requested) debugRight = '等待手机热点';

    let autoNote = '';
    if (t.lastAction === 'no_phone' && !s.connected && !s.connecting && !s.manualHold) {
        autoNote = '未发现手机，请确认手机已开启 CarWith 并连接同一热点';
    } else if (s.connecting) {
        autoNote = '正在查找手机，请确认手机已开启 CarWith 并连接同一热点';
    }
    const shownNote = note ? String(note) : autoNote;

    return {
        status: main,
        sub: sub,
        primary: primary,
        wifiRight: wifiRight + ' ›',
        debugRight: debugRight + ' ›',
        displayRight: displayLabel(status && status.display) + ' ›',
        note: shownNote,
        state: s,
    };
}

function wifiStatusLine(wifi) {
    if (!wifi || !wifi.available) return 'Wi-Fi 不可用';
    if (!wifi.enabled) return 'Wi-Fi 已关闭';
    if (wifi.link === 'online' || wifi.link === 'connected') return 'Wi-Fi 已开启 · 已连接 ' + (wifi.ssid || '');
    if (wifi.link === 'scanning') return 'Wi-Fi 已开启 · 正在扫描…';
    if (wifi.link === 'connecting') return 'Wi-Fi 已开启 · 正在连接 ' + (wifi.ssid || '');
    return 'Wi-Fi 已开启 · 未连接';
}

function networkLabel(n) {
    if (!n) return '';
    if (n.current) return '已连接';
    if (n.saved) return '已保存';
    return n.secure ? '加密' : '开放';
}

function wifiView(status, note) {
    const u = (status && status.uplink) || {};
    const wifi = u.wifi || {};
    const networks = Array.isArray(wifi.networks) ? wifi.networks : [];
    const saved = Array.isArray(wifi.saved) ? wifi.saved : [];
    const enabled = !!wifi.enabled;
    const scanning = !!(wifi.scanning || wifi.link === 'scanning');
    const unavailable = !wifi.available || wifi.link === 'unavailable' || wifi.link === 'failed';
    let autoNote = '';
    if (wifi.error) autoNote = wifi.error;
    else if (!wifi.available) autoNote = 'Wi-Fi 不可用，请检查无线网络';
    return {
        status: wifiStatusLine(wifi),
        note: note ? String(note) : autoNote,
        power: { left: 'Wi-Fi', right: enabled ? '开' : '关' },
        five: { left: '允许 5 GHz', right: wifi.allow5ghz ? '开' : '关', visible: !!wifi.available },
        scanText: scanning ? '正在扫描…' : '扫描网络',
        scanEnabled: enabled && !unavailable && !scanning,
        listVisible: networks.length > 0,
        emptyText: scanning ? '正在扫描…' : (enabled ? '未发现网络，请点击“扫描网络”' : '请先开启 Wi-Fi'),
        rows: networks.map(function (n) {
            return { ssid: n.ssid, left: n.ssid, right: networkLabel(n), current: !!n.current, saved: !!n.saved, secure: !!n.secure };
        }),
        savedCount: saved.length,
    };
}

function forgetView(status, note) {
    const u = (status && status.uplink) || {};
    const wifi = u.wifi || {};
    const saved = Array.isArray(wifi.saved) ? wifi.saved : [];
    const currentSsid = (wifi.link === 'online' || wifi.link === 'connected' || wifi.link === 'connecting') ? (wifi.ssid || '') : '';
    return {
        status: '已保存网络 共 ' + saved.length + ' 个',
        note: note ? String(note) : '点击网络即可忘记其保存的配置',
        rows: saved.map(function (ssid) {
            return { ssid: ssid, left: ssid, right: ssid === currentSsid ? '当前已连接 · 点击忘记' : '点击忘记' };
        }),
        emptyText: saved.length ? '' : '暂无已保存网络',
        listVisible: saved.length > 0,
    };
}

function debugView(status, note) {
    const u = (status && status.uplink) || {};
    const wifi = u.wifi || {};
    const d = (status && status.debug) || {};
    const on = !!(d.requested || d.listening);
    let statusText = '调试接口 已关闭';
    if (d.listening) statusText = '调试接口 已开启';
    else if (d.requested) statusText = '调试接口 等待手机热点';
    const uplinkOnline = !!(u.online || wifi.link === 'online' || wifi.link === 'connected');
    const sub = uplinkOnline
        ? '手机热点：已连接 ' + (wifi.ssid || u.name || '') + (u.ip ? ' · ' + u.ip : '')
        : '手机热点：未连接，请先连接手机热点';
    let autoNote = '';
    if (d.error) autoNote = d.error;
    else if (d.requested && !d.listening) autoNote = '等待手机热点恢复…';
    else if (d.listening && d.firewall && d.firewall !== 'active') autoNote = '入站放行规则未生效，同热点电脑可能无法访问，请检查系统防火墙';
    return {
        status: statusText,
        sub: sub,
        note: note ? String(note) : autoNote,
        toggle: { left: '调试接口', right: on ? '开' : '关' },
        on: on,
        port: { left: '端口', right: String(d.port || 8787) + ' · 修改' },
        address: { left: '访问地址', right: d.listening && d.url ? d.url : '--' },
        qrText: d.listening && d.url ? d.url + '/' : '',
        apiRows: [
            { path: '/api/status', left: '/api/status', right: '服务与连接状态' },
            { path: '/api/debug', left: '/api/debug', right: '调试数据汇总' },
            { path: '/api/logs?lines=100', left: '/api/logs?lines=100', right: '最近服务日志' }
        ],
    };
}

function parsePort(text) {
    const value = String(text == null ? '' : text).trim();
    if (!/^[0-9]{4,5}$/.test(value)) return null;
    const port = Number(value);
    if (!(port >= 1024 && port <= 65535)) return null;
    return port;
}

function validPsk(text) {
    const value = String(text == null ? '' : text);
    return value.length >= 8 && value.length <= 63 && /^[\x20-\x7e]+$/.test(value);
}

module.exports = {
    homeView: homeView,
    wifiView: wifiView,
    forgetView: forgetView,
    debugView: debugView,
    displayView: displayView,
    displayPanelOn: displayPanelOn,
    xviewYValue: xviewYValue,
    stepXviewY: stepXviewY,
    parseXviewY: parseXviewY,
    XVIEW_Y_MIN: XVIEW_Y_MIN,
    XVIEW_Y_MAX: XVIEW_Y_MAX,
    XVIEW_Y_DEFAULT: XVIEW_Y_DEFAULT,
    XVIEW_STEP: XVIEW_STEP,
    displayLabel: displayLabel,
    transportState: transportState,
    networkLabel: networkLabel,
    parsePort: parsePort,
    validPsk: validPsk,
    isConnectedTransport: isConnectedTransport,
};

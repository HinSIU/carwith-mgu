'use strict';

// SPDX-License-Identifier: GPL-3.0-only
// Root activation hook for mgu-deploy. Node 8.16.2 / ES2017 compatible.
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const cp = require('child_process');

const root = process.env.CARWITH_TEST_ROOT || '';
const target = p => path.join(root, p);
const configPath = '/var/opt/carwith/config.json';
const pythonPath = '/var/opt/mgu-python/current/bin/python3';
const displayDropIn = '/etc/systemd/system/carlife.service.d/99-carwith-display.conf';
const displayStatePath = '/var/opt/carwith/display-state.json';
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
const displayDropInBytes = Buffer.from(
    '[Service]\n' +
    'ExecStartPre=\n' +
    'ExecStartPre=-!/var/opt/mgu-python/current/bin/python3 ' +
        '/var/opt/carwith-receiver/current/payload/display/prepare.py\n' +
    'ExecStart=\n' +
    'ExecStart=/usr/bin/env LD_PRELOAD=/usr/lib/libschedconfig.so.1:' +
        '/var/opt/carwith-receiver/current/payload/display/factory-bridge.so /usr/bin/carlife\n' +
    'ExecStartPost=\n', 'utf8');
let phase = 'package';

function read(p) {
    try {
        return fs.readFileSync(p);
    } catch (error) {
        if (error.code !== 'ENOENT') throw error;
        return null;
    }
}

function mkdir(p) {
    if (fs.existsSync(p)) {
        if (!fs.lstatSync(p).isDirectory()) throw Error('Not a directory: ' + p);
        return;
    }
    mkdir(path.dirname(p));
    fs.mkdirSync(p, 0o755);
}

function write(p, data, mode) {
    mkdir(path.dirname(p));
    if (fs.existsSync(p) && !fs.lstatSync(p).isFile()) throw Error('Unexpected target: ' + p);
    const temporary = p + '.' + crypto.randomBytes(6).toString('hex');
    try {
        fs.writeFileSync(temporary, data, {flag: 'wx', mode: mode || 0o644});
        fs.renameSync(temporary, p);
    } finally {
        if (fs.existsSync(temporary)) fs.unlinkSync(temporary);
    }
}

function systemctl(args) {
    if (!root) cp.execFileSync('/bin/systemctl', args, {stdio: 'pipe'});
}

function rootWrite(action) {
    if (root) return action();
    const row = fs.readFileSync('/proc/mounts', 'utf8').split('\n').find(x => x.split(' ')[1] === '/');
    const ro = row && row.split(' ')[3].split(',').includes('ro');
    if (ro) cp.execFileSync('/bin/mount', ['-o', 'remount,rw', '/']);
    try {
        return action();
    } finally {
        if (ro) cp.execFileSync('/bin/mount', ['-o', 'remount,ro', '/']);
    }
}

function safeManifestName(name) {
    if (typeof name !== 'string' || !name || name.indexOf('\\') >= 0 || name.indexOf('\0') >= 0) return false;
    if (name.charAt(0) === '/' || name.split('/').some(part => !part || part === '.' || part === '..')) return false;
    return true;
}

function verifyPayload() {
    phase = 'payload';
    const manifest = require('./payload-manifest.json');
    const names = Object.keys(manifest);
    if (!names.length) throw Error('Empty payload manifest');
    names.forEach(name => {
        if (!safeManifestName(name)) throw Error('Invalid payload name: ' + name);
        const file = path.join(__dirname, 'payload', name);
        const data = fs.readFileSync(file);
        if (sha(data) !== manifest[name]) throw Error('Receiver payload checksum mismatch: ' + name);
    });
    const defaults = require('./payload/config-default.json');
    if (!defaults || defaults.version !== 1) throw Error('Invalid default config payload');
    return defaults;
}

function verifyFirmware() {
    phase = 'firmware';
    const baseline = require('./payload/display/firmware-baseline.json');
    if (!baseline || !baseline.files) throw Error('Missing OEM firmware baseline');
    Object.keys(baseline.files).forEach(name => {
        const data = read(name);
        if (!data) throw Error('Missing OEM CarLife file: ' + name);
        if (sha(data) !== baseline.files[name]) {
            throw Error('Unsupported OEM CarLife firmware: ' + name);
        }
    });
    if (!read('/usr/lib/libschedconfig.so.1')) throw Error('Missing /usr/lib/libschedconfig.so.1');
    const userLine = cp.execFileSync('/bin/systemctl', ['show', 'carlife.service', '-p', 'User'],
        {encoding: 'utf8'}).trim().replace(/^User=/, '');
    const account = fs.readFileSync('/etc/passwd', 'utf8').split('\n')
        .find(line => line.split(':')[0] === userLine);
    if (userLine !== '13005' && (!account || account.split(':')[2] !== '13005')) {
        throw Error('Unsupported CarLife service identity: ' + userLine);
    }
}

function preflight() {
    const defaults = verifyPayload();
    phase = 'python';
    if (!read(target(pythonPath))) throw Error('mgu-python dependency is not installed');
    phase = 'platform';
    if (!root) {
        if (process.getuid() !== 0) throw Error('Receiver installer requires root');
        if (process.arch !== 'x64' || process.platform !== 'linux') throw Error('Requires x86-64 MGU Linux');
        if (!read('/bin/systemctl')) throw Error('Missing /bin/systemctl');
        verifyFirmware();
    }
    phase = 'config';
    const existing = read(target(configPath));
    if (existing) {
        try {
            JSON.parse(existing.toString('utf8'));
        } catch (_) {
            throw Error('Existing config is not valid JSON: ' + configPath);
        }
    }
    return defaults;
}

function readDisplayState() {
    const data = read(target(displayStatePath));
    if (!data) return null;
    try {
        const value = JSON.parse(data.toString('utf8'));
        if (!value || value.schema !== 1 || value.path !== displayDropIn) throw Error('bad schema');
        return value;
    } catch (_) {
        throw Error('Invalid display state: ' + displayStatePath);
    }
}

function writeDisplayState(state) {
    write(target(displayStatePath), Buffer.from(JSON.stringify(state) + '\n'), 0o600);
}

function restoreDisplayDropIn(record) {
    const targetPath = target(displayDropIn);
    if (record.before === null) {
        if (fs.existsSync(targetPath)) fs.unlinkSync(targetPath);
    } else {
        write(targetPath, Buffer.from(record.before, 'base64'), record.mode || 0o644);
    }
}

function activateDisplay() {
    const dropTarget = target(displayDropIn);
    const current = read(dropTarget);
    const previousStateBytes = read(target(displayStatePath));
    const state = readDisplayState();
    if (state && current && sha(current) !== state.installed) {
        throw Error('Display drop-in was modified: ' + displayDropIn);
    }
    const installedSha = sha(displayDropInBytes);
    const before = state ? state.before : (current ? current.toString('base64') : null);
    const mode = state ? state.mode : (current ? fs.lstatSync(dropTarget).mode & 0o777 : 0o644);
    const record = {schema: 1, path: displayDropIn, installed: installedSha, before, mode};
    writeDisplayState(record);
    try {
        rootWrite(() => write(dropTarget, displayDropInBytes, 0o644));
        systemctl(['daemon-reload']);
        // Do not restart carlife.service or the head unit here: the new
        // drop-in and receiver services take effect after the user restarts
        // the head unit, so a pending Store update is never interrupted.
    } catch (error) {
        try {
            rootWrite(() => restoreDisplayDropIn(record));
            if (previousStateBytes === null) {
                if (fs.existsSync(target(displayStatePath))) fs.unlinkSync(target(displayStatePath));
            } else {
                write(target(displayStatePath), previousStateBytes, 0o600);
            }
            systemctl(['daemon-reload']);
        } catch (_) {}
        throw error;
    }
}

function checkDisplayState() {
    const state = readDisplayState();
    if (!state) return;
    const current = read(target(displayDropIn));
    if (!current || sha(current) !== state.installed) {
        throw Error('Display drop-in is missing or modified: ' + displayDropIn);
    }
}

function parseConfig(data) {
    let value;
    try {
        value = JSON.parse(data.toString('utf8'));
    } catch (_) {
        throw Error('Existing config is not valid JSON: ' + configPath);
    }
    if (!value || typeof value !== 'object' || Array.isArray(value)) {
        throw Error('Existing config is not a JSON object: ' + configPath);
    }
    return value;
}

function migratedConfig(current) {
    const value = parseConfig(current);
    let changed = false;
    // Legacy installs kept the v0.4-era auto/direct mode, which repeatedly
    // wakes the factory Bluetooth adapter and can trigger the phone CarWith
    // app to enable its hotspot/Wi-Fi Direct automatically. Current baseline
    // is phone_hotspot with WLAN Direct paused.
    if (value.mode === 'auto' || value.mode === 'direct') {
        value.mode = 'phone_hotspot';
        changed = true;
    }
    if (!value.direct || typeof value.direct !== 'object' || Array.isArray(value.direct)) {
        value.direct = {};
        changed = true;
    }
    if (value.direct.enabled !== false) {
        value.direct.enabled = false;
        changed = true;
    }
    if (!value.hotspot || typeof value.hotspot !== 'object' || Array.isArray(value.hotspot)) {
        value.hotspot = {};
        changed = true;
    }
    if (value.hotspot.requireDirect !== false) {
        value.hotspot.requireDirect = false;
        changed = true;
    }
    if (!changed) return null;
    return { value: value, text: JSON.stringify(value, null, 2) + '\n' };
}

function activate() {
    const defaults = preflight();
    phase = 'activate';
    const current = read(target(configPath));
    if (!current) {
        write(target(configPath), Buffer.from(JSON.stringify(defaults, null, 2) + '\n'), 0o600);
    } else if (!fs.lstatSync(target(configPath)).isFile()) {
        throw Error('Unexpected config target: ' + configPath);
    } else {
        const migrated = migratedConfig(current);
        if (migrated) {
            write(target(configPath), Buffer.from(migrated.text), 0o600);
        }
    }
    phase = 'display';
    activateDisplay();
    console.log(JSON.stringify({
        status: 'CarWith receiver activated; restart the head unit to apply',
        reboot: 'restart the head unit to apply the CarWith display adapter and receiver services',
    }));
}

function deactivate() {
    phase = 'deactivate';
    if (!root && process.getuid() !== 0) throw Error('Receiver installer requires root');
    const saved = readDisplayState();
    if (saved) {
        const current = read(target(displayDropIn));
        if (current && sha(current) !== saved.installed) {
            throw Error('Display drop-in was modified: ' + displayDropIn);
        }
        phase = 'restore';
        rootWrite(() => restoreDisplayDropIn(saved));
        try {
            fs.unlinkSync(target(displayStatePath));
        } catch (error) {
            if (error.code !== 'ENOENT') throw error;
        }
        systemctl(['daemon-reload']);
        // The restored drop-in takes effect after the next head-unit restart.
    }
    console.log(JSON.stringify({status: 'CarWith receiver deactivated; restart the head unit to apply'}));
}

try {
    const command = process.argv[2];
    if (command === 'activate') activate();
    else if (command === 'deactivate') deactivate();
    else if (command === 'check') {
        preflight();
        checkDisplayState();
    } else throw Error('Expected activate, deactivate or check');
} catch (error) {
    const message = String(error.message || error).split(/[\r\n]/)[0].slice(0, 160);
    console.error('CW_' + phase.toUpperCase() + ' ' + message);
    process.exitCode = 1;
}

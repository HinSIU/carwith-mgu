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
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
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

function preflight() {
    const defaults = verifyPayload();
    phase = 'python';
    if (!read(target(pythonPath))) throw Error('mgu-python dependency is not installed');
    phase = 'platform';
    if (!root) {
        if (process.getuid() !== 0) throw Error('Receiver installer requires root');
        if (process.arch !== 'x64' || process.platform !== 'linux') throw Error('Requires x86-64 MGU Linux');
        if (!read('/bin/systemctl')) throw Error('Missing /bin/systemctl');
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

function activate() {
    const defaults = preflight();
    phase = 'activate';
    const current = read(target(configPath));
    if (!current) {
        write(target(configPath), Buffer.from(JSON.stringify(defaults, null, 2) + '\n'), 0o600);
    } else if (!fs.lstatSync(target(configPath)).isFile()) {
        throw Error('Unexpected config target: ' + configPath);
    }
    if (!root) cp.execFileSync('/bin/systemctl', ['daemon-reload'], {stdio: 'pipe'});
    console.log(JSON.stringify({status: 'CarWith receiver activated; config preserved or initialized'}));
}

function deactivate() {
    phase = 'deactivate';
    // The receiver only owns files under its version directory plus its
    // config. mgu-deploy removes unit files and versions; keep user config.
    if (!root && process.getuid() !== 0) throw Error('Receiver installer requires root');
    console.log(JSON.stringify({status: 'CarWith receiver deactivated; user config preserved'}));
}

try {
    const command = process.argv[2];
    if (command === 'activate') activate();
    else if (command === 'deactivate') deactivate();
    else if (command === 'check') preflight();
    else throw Error('Expected activate, deactivate or check');
} catch (error) {
    const message = String(error.message || error).split(/[\r\n]/)[0].slice(0, 160);
    console.error('CW_' + phase.toUpperCase() + ' ' + message);
    process.exitCode = 1;
}

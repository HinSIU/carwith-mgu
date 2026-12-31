'use strict';

// Phase 2: yield helpers (status.txt parsing, claims directory, priority).

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const y = require(path.join(CLUSTER, 'hud_yield.js'));

/* ---------- parseStatus ---------- */
for (const code of ['0x01000200', '0x01000201', '0x01000210', '0x01000211', '01000201']) {
    const r = y.parseStatus('slot 0x323 state 1 content ' + code + ' map 2\n');
    assert.strictEqual(r.available, true);
    assert.strictEqual(r.guidance, true, code + ' guidance');
    assert.strictEqual(r.popup, false);
    assert.strictEqual(r.panelFallback, false);
}
for (const code of ['0x321', '0x322', '0x00000321']) {
    const r = y.parseStatus('target hud alert ' + code + ' lock\n');
    assert.strictEqual(r.popup, true, code + ' popup');
    assert.strictEqual(r.guidance, false);
}
{
    const r = y.parseStatus('target panel fallback to 0x01000400');
    assert.strictEqual(r.panelFallback, true);
    assert.strictEqual(r.guidance, false);
    assert.strictEqual(r.popup, false);
}
{
    const r = y.parseStatus('target panel: fallback scene');
    assert.strictEqual(r.panelFallback, true, 'panel fallback keyword');
}
{
    const r = y.parseStatus('target hud state=shown holder=carwith_hud size=800x480');
    assert.strictEqual(r.available, true);
    assert.strictEqual(r.guidance, false);
    assert.strictEqual(r.popup, false);
    assert.strictEqual(r.panelFallback, false);
}
{
    const r = y.parseStatus('some 0x01000300 and 0xdeadbeef and 12345678');
    assert.strictEqual(r.guidance, false);
    assert.strictEqual(r.popup, false);
    assert.strictEqual(r.panelFallback, false);
}
assert.strictEqual(y.parseStatus('').available, false);
assert.strictEqual(y.parseStatus(null).available, false);
assert.strictEqual(y.parseStatus(undefined).available, false);

/* ---------- readClaims ---------- */
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'hud-claims-'));
try {
    const dir = path.join(tmp, 'mgu-hud');
    fs.mkdirSync(dir);
    const now = 1700000000000;
    const writeClaim = function (name, doc, ageMs) {
        const f = path.join(dir, name);
        fs.writeFileSync(f, JSON.stringify(doc));
        const t = new Date(now - ageMs);
        fs.utimesSync(f, t, t);
    };
    // empty dir: no other claim
    let r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, false);
    assert.strictEqual(r.failed, false);
    // self file ignored (even fresh held)
    writeClaim('carwith_hud', { held: true, at: now }, 100);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, false);
    assert.deepStrictEqual(r.names, []);
    // another fresh held claim -> other
    writeClaim('hud_claim', { held: true, at: now }, 1000);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, true);
    assert.deepStrictEqual(r.names, ['hud_claim']);
    // stale (>6000 ms) no longer counts
    writeClaim('hud_claim', { held: true, at: now }, 6500);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, false);
    // exactly 5999 still fresh
    writeClaim('hud_claim', { held: true, at: now }, 5999);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, true);
    // held false does not count
    writeClaim('hud_claim', { held: false, at: now }, 100);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, false);
    // .tmp and dot files ignored even with held true
    writeClaim('x.tmp', { held: true, at: now }, 10);
    writeClaim('.hidden', { held: true, at: now }, 10);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, false);
    // *.standing with on===true -> other + standingOn (regardless of age)
    writeClaim('radio.standing', { on: true }, 60000);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, true);
    assert.strictEqual(r.standingOn, true);
    assert.deepStrictEqual(r.names, ['radio.standing']);
    // own standing file is ignored
    fs.unlinkSync(path.join(dir, 'radio.standing'));
    writeClaim('carwith_hud.standing', { on: true }, 10);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.standingOn, false);
    assert.strictEqual(r.other, false);
    // standing on===false ignored
    writeClaim('media.standing', { on: false }, 10);
    r = y.readClaims(dir, 'carwith_hud', now);
    assert.strictEqual(r.other, false);
    // missing dir is not a failure
    r = y.readClaims(path.join(tmp, 'nope'), 'carwith_hud', now);
    assert.strictEqual(r.other, false);
    assert.strictEqual(r.failed, false);
    // readdir error marks failed
    const fakeFs = {
        readdirSync: function () { const e = new Error('denied'); e.code = 'EACCES'; throw e; },
    };
    r = y.readClaims(dir, 'carwith_hud', now, fakeFs);
    assert.strictEqual(r.failed, true);
    assert.strictEqual(r.other, false);
} finally {
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) {}
}

/* ---------- yieldReason priority ---------- */
const statusGuidance = { available: true, guidance: true, popup: false, panelFallback: false };
const statusPopup = { available: true, guidance: false, popup: true, panelFallback: false };
const statusPanel = { available: true, guidance: false, popup: false, panelFallback: true };
const statusOk = { available: true, guidance: false, popup: false, panelFallback: false };

assert.strictEqual(y.yieldReason({}), '');
assert.strictEqual(y.yieldReason({ otherClaim: true, status: statusGuidance, statusAvailable: true }), 'other_app_claim');
assert.strictEqual(y.yieldReason({ standingOn: true }), 'other_app_claim');
assert.strictEqual(y.yieldReason({ status: statusGuidance, statusAvailable: true }), 'stock_guidance');
assert.strictEqual(y.yieldReason({ status: statusPopup, statusAvailable: true }), 'stock_popup');
assert.strictEqual(y.yieldReason({ status: statusPanel, statusAvailable: true }), 'panel_fallback');
assert.strictEqual(y.yieldReason({ status: statusOk, statusAvailable: true }), '');
// status missing/unparseable: requireStatus default true, only > 5000 ms
assert.strictEqual(y.yieldReason({ status: { available: false }, statusAvailable: false, statusUnavailableMs: 5000 }), '');
assert.strictEqual(y.yieldReason({ status: { available: false }, statusAvailable: false, statusUnavailableMs: 5001 }), 'status_unavailable');
assert.strictEqual(y.yieldReason({ status: { available: false }, statusAvailable: false, statusUnavailableMs: 9999, requireStatus: false }), '');
// status present beats missing status rule
assert.strictEqual(y.yieldReason({ status: statusOk, statusAvailable: true, statusUnavailableMs: 99999 }), '');
// priority: other claim > guidance > popup > panel > status
assert.strictEqual(y.yieldReason({ otherClaim: true, status: statusGuidance, statusAvailable: true }), 'other_app_claim');
assert.strictEqual(y.yieldReason({ status: { available: true, guidance: true, popup: true, panelFallback: true }, statusAvailable: true }), 'stock_guidance');
assert.strictEqual(y.yieldReason({ status: { available: true, guidance: false, popup: true, panelFallback: true }, statusAvailable: true }), 'stock_popup');
assert.strictEqual(y.yieldReason({ status: { available: true, guidance: false, popup: false, panelFallback: true }, statusAvailable: true }), 'panel_fallback');
assert.strictEqual(y.yieldReason({ status: { available: false }, statusAvailable: false, statusUnavailableMs: 6000, otherClaim: false }), 'status_unavailable');

console.log('PASS: hud-yield (status parser, claim directory, yield priority)');

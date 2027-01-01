'use strict';

// Phase 2: yield helpers (status.txt parsing, claims directory, priority).

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const y = require(path.join(CLUSTER, 'hud_yield.js'));

/* ---------- parseStatus (strict default) ---------- */
// Real guidance positives: slot + state + content + map on the same line.
for (const code of ['0x01000200', '0x01000201', '0x01000210', '0x01000211', '01000201']) {
    const r = y.parseStatus('slot 0x323 state 1 content ' + code + ' map 2\n');
    assert.strictEqual(r.available, true);
    assert.strictEqual(r.parseMode, 'strict');
    assert.strictEqual(r.guidance, true, code + ' guidance');
    assert.strictEqual(r.popup, false);
    assert.strictEqual(r.panelFallback, false);
    assert.strictEqual(r.matches.guidance.length, 1);
    const m = r.matches.guidance[0];
    assert.strictEqual(m.slot, '0x323');
    assert.strictEqual(m.state, '1');
    assert.strictEqual(m.map, 2);
    assert.ok(m.content.length > 2);
    assert.ok(m.raw.length <= 160);
    assert.strictEqual(r.reason, 'stock_guidance');
}
// Active state variants and state 2.
for (const state of ['2', 'shown', 'mapped', 'active']) {
    const r = y.parseStatus('slot 0x310 state ' + state + ' content 0x01000210 map 1');
    assert.strictEqual(r.guidance, true, 'state ' + state);
}
for (const mapv of [1, 2, 3]) {
    const r = y.parseStatus('slot 0x323 state 1 content 0x01000201 map ' + mapv);
    assert.strictEqual(r.guidance, true, 'map ' + mapv);
}
// False positives: bare code / non-active state / map 0 / missing context.
{
    const r = y.parseStatus('scene list: 0x01000200 parked\n');
    assert.strictEqual(r.guidance, false, 'parked scene list must not yield');
    assert.strictEqual(r.parseMode, 'strict');
    assert.ok(r.mentions.length >= 1, 'code without context recorded in mentions');
}
{
    const r = y.parseStatus('content 0x01000200 map 0 state 0\n');
    assert.strictEqual(r.guidance, false, 'map 0 / state 0 must not yield');
    assert.ok(r.mentions.length >= 1);
}
for (const bad of [
    'slot 0x323 state parked content 0x01000200 map 2',
    'slot 0x323 state idle content 0x01000200 map 2',
    'slot 0x323 state hidden content 0x01000200 map 2',
    'slot 0x323 state free content 0x01000200 map 2',
    'slot 0x323 state 3 content 0x01000200 map 2',
    'slot 0x323 state 1 content 0x01000200 map 0',
    'slot 0x323 state 1 content 0x01000200 map 4',
    'slot 0x323 state 1 content 0x01000200',
    'content 0x01000200 state 1 map 2',
    'scene list: 0x01000200 state shown',
]) {
    const r = y.parseStatus(bad);
    assert.strictEqual(r.guidance, false, bad);
    assert.ok(r.mentions.length >= 1, 'mention for ' + bad);
}
// Popup strict: slot + active state + alert/content popup code.
for (const code of ['0x321', '0x322', '0x00000321']) {
    const r = y.parseStatus('slot 0x323 state 1 alert ' + code + '\n');
    assert.strictEqual(r.popup, true, code + ' popup');
    assert.strictEqual(r.guidance, false);
    assert.strictEqual(r.matches.popup.length, 1);
    assert.strictEqual(r.matches.popup[0].slot, '0x323');
}
{
    const r = y.parseStatus('slot 0x323 state shown content 0x322');
    assert.strictEqual(r.popup, true, 'content popup code with slot/state');
}
{
    const r = y.parseStatus('target hud alert 0x321 lock\n');
    assert.strictEqual(r.popup, false, 'bare alert without slot/state does not yield in strict mode');
    assert.ok(r.mentions.length >= 1);
}
{
    const r = y.parseStatus('slot 0x323 state parked alert 0x321');
    assert.strictEqual(r.popup, false, 'parked popup does not yield');
}
// Panel fallback strict.
{
    const r = y.parseStatus('target panel fallback to 0x01000400');
    assert.strictEqual(r.panelFallback, true);
    assert.strictEqual(r.guidance, false);
    assert.strictEqual(r.popup, false);
    assert.strictEqual(r.reason, 'panel_fallback');
}
{
    const r = y.parseStatus('target panel state shown fallback 0x01000400');
    assert.strictEqual(r.panelFallback, true, 'running-state target panel fallback');
}
{
    const r = y.parseStatus('target panel: fallback scene');
    assert.strictEqual(r.panelFallback, true, 'panel fallback keyword');
}
{
    const r = y.parseStatus('panel_fallback_scene_id=0x01000400');
    assert.strictEqual(r.panelFallback, false, 'config key must not trigger panel fallback');
    assert.strictEqual(r.guidance, false);
    assert.ok(r.mentions.length >= 1);
}
{
    const r = y.parseStatus('panel-fallback-id=0x01000400\npanelFallbackSceneId=0x01000400');
    assert.strictEqual(r.panelFallback, false);
}
{
    const r = y.parseStatus('target panel state=shown');
    assert.strictEqual(r.panelFallback, false);
}
{
    const r = y.parseStatus('target panel state=shown fallback=0x01000400');
    assert.strictEqual(r.panelFallback, true, 'target panel with fallback code');
}
{
    // Mixed file: only the structured line triggers, the parked mention stays harmless.
    const r = y.parseStatus('scene list: 0x01000200 parked\npanel_fallback_scene_id=0x01000400\nslot 0x323 state 1 content 0x01000201 map 2\n');
    assert.strictEqual(r.guidance, true);
    assert.strictEqual(r.panelFallback, false);
    assert.ok(r.mentions.length >= 2);
}
{
    const r = y.parseStatus('target hud state=shown holder=carwith_hud size=800x480');
    assert.strictEqual(r.available, true);
    assert.strictEqual(r.parseMode, 'strict');
    assert.strictEqual(r.guidance, false);
    assert.strictEqual(r.popup, false);
    assert.strictEqual(r.panelFallback, false);
}
// Unrecognized text: fail-open, mentions/raw recorded.
{
    const r = y.parseStatus('some 0x01000300 and 0xdeadbeef and 12345678');
    assert.strictEqual(r.available, true);
    assert.strictEqual(r.parseMode, 'unrecognized');
    assert.strictEqual(r.guidance, false);
    assert.strictEqual(r.popup, false);
    assert.strictEqual(r.panelFallback, false);
    assert.ok(r.mentions.length >= 1);
    assert.strictEqual(r.reason, 'unrecognized');
}
// raw is truncated to <= 160 chars in mentions.
{
    const long = 'scene list: 0x01000200 ' + 'x'.repeat(500);
    const r = y.parseStatus(long);
    assert.strictEqual(r.guidance, false);
    assert.ok(r.mentions[0].raw.length <= 160);
}
// legacy mode restores the old whole-file token scan.
{
    const r = y.parseStatus('scene list: 0x01000200 parked', 'legacy');
    assert.strictEqual(r.parseMode, 'legacy');
    assert.strictEqual(r.guidance, true, 'legacy token scan');
}
{
    const r = y.parseStatus('target hud alert 0x321 lock\n', { statusParse: 'legacy' });
    assert.strictEqual(r.popup, true, 'legacy popup token');
}
{
    const r = y.parseStatus('panel_fallback_scene_id=0x01000400', { statusParse: 'legacy' });
    assert.strictEqual(r.panelFallback, true, 'legacy panel fallback token false positive');
}
{
    const r = y.parseStatus('slot 0x323 state 1 content 0x01000201 map 2\n', 'legacy');
    assert.strictEqual(r.guidance, true);
    assert.strictEqual(r.matches.guidance[0].content, '0x01000201');
}
// Invalid statusParse falls back to strict.
{
    const r = y.parseStatus('scene list: 0x01000200 parked', { statusParse: 'weird' });
    assert.strictEqual(r.parseMode, 'strict');
    assert.strictEqual(r.guidance, false);
}
assert.strictEqual(y.normalizeStatusParse('legacy'), 'legacy');
assert.strictEqual(y.normalizeStatusParse('strict'), 'strict');
assert.strictEqual(y.normalizeStatusParse(undefined), 'strict');
// JSON status documents.
{
    const r = y.parseStatus(JSON.stringify({ slot: '0x323', state: 1, content: '0x01000200', map: 2 }));
    assert.strictEqual(r.parseMode, 'json');
    assert.strictEqual(r.guidance, true);
    assert.strictEqual(r.matches.guidance[0].slot, '0x323');
    assert.strictEqual(r.matches.guidance[0].map, 2);
}
{
    const r = y.parseStatus(JSON.stringify({ slot: '0x323', state: 'active', content: '0x01000201', map: 1 }));
    assert.strictEqual(r.parseMode, 'json');
    assert.strictEqual(r.guidance, true);
}
{
    const r = y.parseStatus(JSON.stringify({ content: '0x01000200', map: 0, state: 0 }));
    assert.strictEqual(r.parseMode, 'json');
    assert.strictEqual(r.guidance, false);
}
{
    const r = y.parseStatus(JSON.stringify({ target: 'panel', state: 'shown', fallback: '0x01000400' }));
    assert.strictEqual(r.parseMode, 'json');
    assert.strictEqual(r.panelFallback, true);
}
{
    const r = y.parseStatus(JSON.stringify({ slot: 0x323, state: 1, alert: '0x321' }));
    assert.strictEqual(r.parseMode, 'json');
    assert.strictEqual(r.popup, true);
}
{
    const r = y.parseStatus(JSON.stringify({ lines: ['slot 0x323 state 1 content 0x01000201 map 2'] }));
    assert.strictEqual(r.parseMode, 'json');
    assert.strictEqual(r.guidance, true);
}
{
    // JSON parse failure falls back to text parsing.
    const r = y.parseStatus('{"slot": "0x323", content 0x01000201 map 2 state 1');
    assert.strictEqual(r.parseMode, 'strict');
    assert.strictEqual(r.guidance, true);
}
assert.strictEqual(y.parseStatus('').available, false);
assert.strictEqual(y.parseStatus('').parseMode, 'unrecognized');
assert.strictEqual(y.parseStatus(null).available, false);
assert.strictEqual(y.parseStatus(undefined).available, false);

/* ---------- statusFormat: strict slot diagnostics vs v2 structured status ---------- */
const STATUS_075232 = [
    'target hud: slot 0x323 scene 0x1000400 800x480: idle; scene published',
    'slot 0x321 status 1: 0x0 class 0 map 0',
    'slot 0x322 status 1: 0x0 class 0 map 0',
    'slot 0x323 status 1: 0x1000400 class 0 map 0',
    'slot 0x330 status 2: 0x1000210 class 0 map 1',
].join('\n') + '\n';
const STATUS_063309 = [
    'slot 0x321 status 1: 0x1000600 class 0 map 0',
    'slot 0x322 status 1: 0x0 class 0 map 0',
    'slot 0x323 status 2: 0x1000400 class 0 map 1',
    'slot 0x330 status 0: 0x1000210 class 0 map 0',
].join('\n') + '\n';
{
    assert.strictEqual(y.normalizeStatusFormat('v2'), 'v2');
    assert.strictEqual(y.normalizeStatusFormat('bogus'), 'strict');
    assert.strictEqual(y.normalizeStatusFormat(undefined), 'strict');
    const strict = y.parseStatus(STATUS_075232, { statusParse: 'strict', statusFormat: 'strict' });
    assert.strictEqual(strict.available, true);
    assert.strictEqual(strict.parseMode, 'strict');
    assert.strictEqual(strict.guidance, false, 'strict keeps real status lines non-triggering');
    assert.strictEqual(strict.popup, false);
    assert.strictEqual(strict.slotScenes.length, 4);
    assert.strictEqual(strict.slotScenes[3].slot, '0x330');
    assert.strictEqual(strict.slotScenes[3].status, 2);
    assert.strictEqual(strict.slotScenes[3].class, 0);
    assert.strictEqual(strict.slotScenes[3].map, 1);
    assert.strictEqual(strict.slotScenes[3].scene, '0x1000210');
    assert.ok(strict.slotScenes[3].raw.length <= 160);
    assert.strictEqual(strict.guidanceCandidates.length, 1);
    assert.strictEqual(strict.guidanceCandidates[0].slot, '0x330');
    assert.strictEqual(strict.guidanceCandidates[0].scene, '0x01000210');
    // 063309 with 0x330 status 0/map 0 is not even a candidate
    const strict063 = y.parseStatus(STATUS_063309, { statusParse: 'strict', statusFormat: 'strict' });
    assert.strictEqual(strict063.guidance, false);
    assert.strictEqual(strict063.guidanceCandidates.length, 0);
    // v2: 075232 slot 0x330 status 2 -> active + scene 0x01000210 + map 1 -> guidance
    const v2 = y.parseStatus(STATUS_075232, { statusParse: 'strict', statusFormat: 'v2' });
    assert.strictEqual(v2.statusFormat, 'v2');
    assert.strictEqual(v2.guidance, true);
    assert.strictEqual(v2.matches.guidance.length, 1);
    assert.strictEqual(v2.matches.guidance[0].slot, '0x330');
    assert.strictEqual(v2.matches.guidance[0].status, 2);
    assert.strictEqual(v2.matches.guidance[0].state, 'shown');
    assert.strictEqual(v2.matches.guidance[0].map, 1);
    assert.strictEqual(v2.matches.guidance[0].content, '0x01000210');
    assert.strictEqual(v2.guidanceCandidates.length, 0, 'triggered line is not repeated as candidate');
    // v2: 063309 slot 0x330 status 0 (off) / map 0 -> no guidance; 0x323 scene 0x1000400 not guidance
    const v2b = y.parseStatus(STATUS_063309, { statusParse: 'strict', statusFormat: 'v2' });
    assert.strictEqual(v2b.guidance, false);
    assert.strictEqual(v2b.popup, false);
    assert.strictEqual(v2b.panelFallback, false);
    assert.ok(v2b.slotScenes.some(function (s) { return s.slot === '0x323' && s.status === 2 && s.scene === '0x1000400'; }));
    assert.ok(v2b.slotScenes.some(function (s) { return s.slot === '0x330' && s.status === 0 && s.map === 0; }));
    // v2: status 2 + map 0 -> not guidance; status 1 (idle) -> not guidance
    assert.strictEqual(y.parseStatus('slot 0x330 status 2: 0x1000210 class 0 map 0\n', { statusFormat: 'v2' }).guidance, false);
    assert.strictEqual(y.parseStatus('slot 0x330 status 1: 0x1000210 class 0 map 1\n', { statusFormat: 'v2' }).guidance, false);
    assert.strictEqual(y.parseStatus('slot 0x330 status 2: 0x1000210 class 0 map 2\n', { statusFormat: 'v2' }).guidance, true);
    // v2 popup: active popup slot (0x321/0x322) with map 1..3
    const vp = y.parseStatus('slot 0x321 status 2: 0x0 class 0 map 1\n', { statusFormat: 'v2' });
    assert.strictEqual(vp.popup, true);
    assert.strictEqual(vp.guidance, false);
    assert.strictEqual(y.parseStatus('slot 0x321 status 1: 0x0 class 0 map 1\n', { statusFormat: 'v2' }).popup, false);
    // v2 keeps panel fallback original rule
    const vfb = y.parseStatus('target panel fallback scene 0x01000400\n', { statusFormat: 'v2' });
    assert.strictEqual(vfb.panelFallback, true);
    // legacy ignores statusFormat and still scans bare tokens
    const legacy = y.parseStatus('slot 0x330 status 0: 0x1000210 class 0 map 0\n', { statusParse: 'legacy', statusFormat: 'v2' });
    assert.strictEqual(legacy.parseMode, 'legacy');
    assert.strictEqual(legacy.guidance, true, 'legacy bare-token scan unchanged');
    // yieldReason maps v2 guidance to stock_guidance
    assert.strictEqual(y.yieldReason({ status: v2, statusAvailable: true, requireStatus: true }), 'stock_guidance');
}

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

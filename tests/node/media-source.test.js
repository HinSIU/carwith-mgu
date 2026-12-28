'use strict';
const assert = require('assert');
const {create} = require('../../packages/receiver-tool/payload/mediasource/carlife_media_source');
const config = require('../../packages/receiver-tool/payload/mediasource/native-menu-config.json').configs;
const idle = () => new Promise(resolve => setImmediate(resolve));

function fixture() {
    const phone = {uniqueID: 9, friendlyName: 'vivo X500 Pro Max', connectedTechnologies: ['BT'], active: ['BT_AUDIO']};
    const entry = {iconKind: 'BLUETOOTH', id: '89912345678912123', name: phone.friendlyName, enabled: true};
    const menu = {sink: 'FRONT', selectedEntryId: '71', menuEntries: [
        {id: '71', iconKind: 'USB', enabled: true},
        {id: '75', iconKind: 'MIRACAST', enabled: true},
        entry,
    ]};
    const session = {since: 0, name: 'vivo V2602A'};
    const f = {session, menu, entry, phone, devices: [phone], calls: [], now: 2200, state: 'PLAYER_STATE_PLAY',
        current: session, count: 0, failMenu: 0, logs: []};
    const proxy = async (key, instance) => {
        assert(config[key].instances[instance]);
        return {
            async getValue(field) {
                assert(config[key].fields[field]);
                if (field === 'menu') {
                    if (f.failMenu > 0) {
                        f.failMenu -= 1;
                        throw new Error('method call get:menu() with session 15 timed out after 3500ms');
                    }
                    if (++f.count === 2 && f.onRead) f.onRead();
                    return menu;
                }
                if (field === 'playerState') return instance === 'ExternalDeviceBtB' ? f.state : 'PLAYER_STATE_UNKNOWN';
                return {deviceId: 9, name: 'vivo X500 Pro Max'};
            },
            async callMethod(method, args) {
                assert(config[key].methods[method]);
                f.calls.push([instance, method, args.id]);
                menu.selectedEntryId = args.id;
            },
        };
    };
    const media = create({proxy, peer: async () => f.peer, devices: async () => f.devices,
        current: () => f.current, now: () => f.now, log: (m) => { f.logs.push(String(m && m.message || m)); }});
    f.tick = async (data = {}) => { media.observe(session, data); await idle(); };
    f.retry = async () => { media.retry(session); await idle(); };
    f.manual = media.manual;
    return f;
}

(async () => {
    const f = fixture();
    await f.tick(); await f.tick();
    assert.deepStrictEqual(f.calls, [['HMI_CID', 'selectMenuEntry', f.entry.id]]);
    for (const change of [
        x => x.menu.sink = 'FOND_LEFT',
        x => x.menu.selectedEntryId = x.entry.id,
        x => x.entry.enabled = false,
        x => x.entry.name = 'another phone',
        x => x.devices.push(x.phone),
        x => x.menu.menuEntries.push(x.entry),
        x => x.phone.active.push('CARPLAY'),
        x => x.now = 2000000,
        x => x.now = 100,
        x => x.onRead = () => { x.current = null; },
        x => x.onRead = () => { x.menu.selectedEntryId = '88'; },
        x => x.onRead = () => { x.entry.enabled = false; },
        x => x.state = 'PLAYER_STATE_PAUSE',
    ]) {
        const x = fixture();
        change(x);
        await x.tick();
        assert.equal(x.calls.length, 0, String(change));
    }
    // Bridge route=4/announced=true can still produce no audible PCM on this
    // head unit; it must not block automatic Bluetooth media-source selection.
    const pcm = fixture();
    await pcm.tick({nativeMusic: true});
    await pcm.tick();
    assert.equal(pcm.calls.length, 1, 'native route report does not block Bluetooth source selection');
    // CarWith phone name can match the menu entry when friendlyName differs.
    const sessionName = fixture();
    sessionName.session.name = sessionName.entry.name;
    sessionName.phone.friendlyName = 'Bluetooth Marketing Name';
    await sessionName.tick();
    assert.equal(sessionName.calls.length, 1, 'session phone name fallback matches');
    const paused = fixture();
    await paused.tick({paused: true});
    assert(!paused.calls.length);
    const focus = fixture();
    focus.state = 'PLAYER_STATE_UNKNOWN';
    await focus.tick({focus: true});
    assert(!focus.calls.length);
    focus.now += 1800; // next music-focus report arrives after the retry delay
    await focus.tick({focus: true});
    assert.equal(focus.calls.length, 1);
    const manual = fixture();
    manual.state = 'PLAYER_STATE_UNKNOWN';
    await manual.tick();
    await manual.manual();
    assert.equal(manual.calls.length, 1);
    const ambiguous = fixture();
    ambiguous.devices.push(ambiguous.phone);
    await assert.rejects(ambiguous.manual(), /BT_SOURCE_UNAVAILABLE/);
    assert(!ambiguous.calls.length);
    // Transient HMI menu timeout: automatic selection schedules a retry and
    // succeeds once the HMI answers, without needing a new bridge update.
    const flaky = fixture();
    flaky.failMenu = 1;
    await flaky.tick();
    assert.strictEqual(flaky.calls.length, 0, 'first menu read timed out');
    assert(flaky.logs.some((m) => /attempt 1 failed/.test(m) && /retry in 1800 ms/.test(m)), 'retry logged');
    await flaky.retry();
    assert.strictEqual(flaky.calls.length, 0, 'retry waits for the backoff delay');
    flaky.now += 1800;
    await flaky.retry();
    assert.deepStrictEqual(flaky.calls, [['HMI_CID', 'selectMenuEntry', flaky.entry.id]], 'retry selected the Bluetooth source');
    await new Promise((resolve) => setTimeout(resolve, 600));
    assert.strictEqual(flaky.session.sourceDone, true);
    console.log('PASS: automatic Bluetooth media source selection, guards and manual fallback');
})().catch(error => { console.error(error); process.exitCode = 1; });

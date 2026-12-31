'use strict';
const assert = require('assert');
const {create, target, targetReason} = require('../../packages/receiver-tool/payload/mediasource/carlife_media_source');
const mediasource = require('../../packages/receiver-tool/payload/mediasource/mediasource');
const config = require('../../packages/receiver-tool/payload/mediasource/native-menu-config.json').configs;
const idle = () => new Promise(resolve => setImmediate(resolve));
const settle = () => new Promise(resolve => setTimeout(resolve, 20));
const sleep = (ms) => new Promise(resolve => setTimeout(resolve, ms));

function fixture() {
    const phone = {uniqueID: 9, friendlyName: 'vivo X500 Pro Max', connectedTechnologies: ['BT'], active: ['BT_AUDIO'],
        configured: [], connected: true, present: true};
    const entry = {iconKind: 'BLUETOOTH', id: '89912345678912123', name: phone.friendlyName, enabled: true};
    const menu = {sink: 'FRONT', selectedEntryId: '71', menuEntries: [
        {id: '71', iconKind: 'USB', enabled: true},
        {id: '75', iconKind: 'MIRACAST', enabled: true},
        entry,
    ]};
    const session = {since: 0, name: 'vivo V2602A'};
    const f = {session, menu, entry, phone, devices: [phone], calls: [], now: 2200, state: 'PLAYER_STATE_PLAY',
        current: session, count: 0, failMenu: 0, logs: [], peerCalls: 0, config: {}, focus: true};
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
    const media = create({proxy, peer: async () => { f.peerCalls += 1; throw Error('peer must not be used'); },
        devices: async () => f.devices,
        current: () => f.current, now: () => f.now, config: f.config,
        log: (m) => { f.logs.push(String(m && m.message || m)); }});
    f.media = media;
    f.tick = async (data = {}) => {
        media.observe(session, Object.assign({flowing: true, focus: f.focus}, data));
        await idle();
    };
    f.retry = async (data) => { await media.retry(session, data); await idle(); };
    f.select = async () => {
        await f.tick();
        await f.tick();
        await settle();
        await sleep(650);
        assert.strictEqual(String(f.session.desiredEntryId), String(f.entry.id), 'session tracks the selected source');
    };
    f.manual = media.manual;
    return f;
}

(async () => {
    const f = fixture();
    await f.tick(); await f.tick();
    await settle();
    assert.deepStrictEqual(f.calls, [['HMI_CID', 'selectMenuEntry', f.entry.id]]);
    assert.strictEqual(f.peerCalls, 0, 'dead p2p peer check is not called');
    for (const change of [
        x => x.menu.sink = 'FOND_LEFT',
        x => x.menu.selectedEntryId = x.entry.id,
        x => x.entry.enabled = false,
        x => x.devices.push(x.phone),
        x => x.menu.menuEntries.push(x.entry),
        x => x.phone.active.push('CARPLAY'),
        x => x.now = 2000000,
        x => x.now = 100,
        x => x.onRead = () => { x.current = null; },
        x => x.onRead = () => { x.menu.selectedEntryId = '88'; },
        x => x.onRead = () => { x.entry.enabled = false; },
        x => { x.focus = false; },
    ]) {
        const x = fixture();
        change(x);
        await x.tick();
        await settle();
        assert.equal(x.calls.length, 0, String(change));
    }
    // Bridge route=4/announced=true alone can still produce no audible PCM on
    // this head unit; announce sets the settle window but bridgeActive stays
    // false unless forwarded audio is actually growing, so selection resumes.
    const pcm = fixture();
    await pcm.tick({nativeMusic: true});
    await pcm.tick();
    assert.equal(pcm.calls.length, 0, 'announce settle window postpones selection');
    pcm.now += 1300;
    await pcm.tick();
    await settle();
    assert.equal(pcm.calls.length, 1, 'selection resumes after the announce settle window');

    // v0.10.7: one BT row + one connected BT phone selects without any name
    // match and without the CARLIFE role (generic menu label "蓝牙音频").
    const unique = fixture();
    unique.session.name = 'xiaomi23116pn5bc';
    unique.entry.name = '蓝牙音频';
    unique.phone.friendlyName = '5555';
    assert.strictEqual(targetReason(unique.menu, unique.devices, unique.session, {}), 'ok');
    assert.ok(target(unique.menu, unique.devices, false, unique.session, {}), 'target allows unique row fallback');
    await unique.tick();
    await settle();
    assert.equal(unique.calls.length, 1, 'unique BT row + unique connected device selects despite name mismatch');
    assert.strictEqual(unique.session.targetReason, '');
    assert.ok(unique.logs.some(m => /Factory Bluetooth source|Requested factory Bluetooth media source/.test(m)));

    // uniqueRowFallback:false restores strict name matching and annotates
    // generic menu labels in targetReason.
    const strict = fixture();
    strict.session.name = 'xiaomi23116pn5bc';
    strict.entry.name = '蓝牙音频';
    strict.phone.friendlyName = '5555';
    strict.config.uniqueRowFallback = false;
    const reason = targetReason(strict.menu, strict.devices, strict.session, strict.config);
    assert(/^name mismatch menu=蓝牙音频 device=5555 session=xiaomi23116pn5bc/.test(reason), reason);
    assert(/label=generic/.test(reason), 'generic menu label annotated: ' + reason);
    assert.strictEqual(target(strict.menu, strict.devices, false, strict.session, strict.config), undefined);
    await strict.tick();
    await settle();
    assert.equal(strict.calls.length, 0, 'uniqueRowFallback=false rejects a name mismatch');
    assert.ok(strict.logs.some(m => /label=generic/.test(m)));

    // No music focus / native announce yet -> do not switch the source.
    const noFocus = fixture();
    noFocus.focus = false;
    await noFocus.tick();
    await noFocus.tick();
    await settle();
    assert.equal(noFocus.calls.length, 0, 'no focus report and no native announce does not select');
    assert(/no-music-focus/.test(noFocus.session.guardReason || ''), noFocus.session.guardReason);
    assert.ok(noFocus.logs.some(m => /no-music-focus/.test(m)));

    // CarWith phone name / model token can match the menu entry when
    // friendlyName differs.
    const sessionName = fixture();
    sessionName.session.name = sessionName.entry.name;
    sessionName.phone.friendlyName = 'Bluetooth Marketing Name';
    await sessionName.tick();
    await settle();
    assert.equal(sessionName.calls.length, 1, 'session phone name fallback matches');
    const tokenName = fixture();
    tokenName.session.name = 'vivo V2602A';
    tokenName.entry.name = 'vivo V2602A phone';
    tokenName.phone.friendlyName = 'Something Else';
    await tokenName.tick();
    await settle();
    assert.equal(tokenName.calls.length, 1, '>=6 character session token matches');
    const paused = fixture();
    await paused.tick({paused: true});
    await settle();
    assert(!paused.calls.length);
    const focus = fixture();
    focus.state = 'PLAYER_STATE_UNKNOWN';
    await focus.tick({focus: true});
    await settle();
    assert.equal(focus.calls.length, 1, 'one music-focus report is enough');
    const manual = fixture();
    manual.state = 'PLAYER_STATE_UNKNOWN';
    await manual.tick({focus: false});
    await settle();
    await manual.manual();
    assert.equal(manual.calls.length, 1);
    assert.strictEqual(String(manual.session.sourceDone), 'true');
    const ambiguous = fixture();
    ambiguous.devices.push(ambiguous.phone);
    await assert.rejects(ambiguous.manual(), /BT_SOURCE_UNAVAILABLE/);
    assert(!ambiguous.calls.length);
    // Unique row fallback also covers CARLIFE-role phones (existing behavior).
    const carlife = fixture();
    carlife.session.name = 'unknown phone';
    carlife.entry.name = 'another label';
    carlife.phone.friendlyName = 'Different Label';
    carlife.phone.active.push('CARLIFE');
    await carlife.tick();
    await settle();
    assert.equal(carlife.calls.length, 1, 'unique CARLIFE device allows selection without a name match');
    const carlife50 = fixture();
    carlife50.session.name = 'unknown phone';
    carlife50.entry.name = 'another label';
    carlife50.phone.friendlyName = 'Different Label';
    carlife50.phone.active.push(50);
    await carlife50.tick();
    await settle();
    assert.equal(carlife50.calls.length, 1, 'numeric CARLIFE role 50 allows selection without a name match');
    const weak = fixture();
    weak.session.name = 'unknown phone';
    weak.entry.name = 'another label';
    weak.phone.friendlyName = 'Different Label';
    weak.devices.push(Object.assign({}, weak.phone, {uniqueID: 10}));
    weak.devices.forEach(d => d.active.push('CARLIFE'));
    await weak.tick();
    await settle();
    assert(!weak.calls.length, 'two connected devices are not a unique fallback');

    // Diagnostic summaries and selectedEntryId are recorded even when target()
    // fails before selecting anything.
    const diagFail = fixture();
    diagFail.menu.sink = 'FOND_LEFT';
    diagFail.entry.subentries = [{id: '1', name: 'A'}, {id: '2', name: 'B'}];
    await diagFail.tick();
    await settle();
    assert.strictEqual(diagFail.calls.length, 0);
    assert.strictEqual(diagFail.session.selectedEntryId, '71', 'selectedEntryId recorded before target()');
    assert.strictEqual(diagFail.session.menuSummary.sink, 'FOND_LEFT');
    assert.strictEqual(diagFail.session.menuSummary.selectedEntryId, '71');
    assert.strictEqual(diagFail.session.menuSummary.entries.length, 3);
    const btSummary = diagFail.session.menuSummary.entries.find(e => e.id === diagFail.entry.id);
    assert.strictEqual(btSummary.sub, 2, 'subentry count recorded');
    assert.strictEqual(diagFail.session.devicesSummary[0].uniqueID, 9);
    assert.deepStrictEqual(diagFail.session.devicesSummary[0].connectedTechnologies, ['BT']);
    assert.strictEqual(diagFail.session.devicesSummary[0].connected, true);
    assert.strictEqual(diagFail.session.devicesSummary[0].present, true);
    assert.ok(Array.isArray(diagFail.session.devicesSummary[0].active));
    assert.ok(Array.isArray(diagFail.session.devicesSummary[0].configured));
    const failSnap = diagFail.media.snapshot(diagFail.session);
    assert.strictEqual(failSnap.selectedEntryId, '71', 'snapshot keeps selectedEntryId on failure');
    assert.strictEqual(failSnap.menuSummary.sink, 'FOND_LEFT');
    assert.strictEqual(failSnap.devicesSummary.length, 1);

    // Transient HMI menu timeout: automatic selection schedules a retry and
    // succeeds once the HMI answers, without needing a new bridge update.
    const flaky = fixture();
    flaky.failMenu = 1;
    await flaky.tick();
    await settle();
    assert.strictEqual(flaky.calls.length, 0, 'first menu read timed out');
    assert(flaky.logs.some((m) => /attempt 1 failed/.test(m) && /retry in 1800 ms/.test(m)), 'retry logged');
    await flaky.retry();
    assert.strictEqual(flaky.calls.length, 0, 'retry waits for the backoff delay');
    flaky.now += 1800;
    await flaky.retry();
    await settle();
    assert.deepStrictEqual(flaky.calls, [['HMI_CID', 'selectMenuEntry', flaky.entry.id]], 'retry selected the Bluetooth source');
    await sleep(600);
    assert.strictEqual(flaky.session.sourceDone, true);

    // Bridge/projection steals the source -> reselect with backoff; the third
    // reselect is allowed, the fourth is refused.
    const steal = fixture();
    await steal.select();
    assert.strictEqual(steal.calls.length, 1);
    for (let n = 1; n <= 3; n++) {
        steal.menu.selectedEntryId = '75';
        steal.now = steal.session.verifyAt;
        await steal.retry();
        assert.strictEqual(steal.session.reselects, n, 'reselect counted ' + n);
        assert.strictEqual(steal.calls.length, n, 'backoff postpones the actual reselect');
        steal.now = steal.session.nextTryAt;
        await steal.retry();
        await settle();
        await sleep(650);
        assert.strictEqual(steal.calls.length, n + 1, 'reselect ' + n + ' issued selectMenuEntry');
    }
    steal.menu.selectedEntryId = '75';
    steal.now = steal.session.verifyAt;
    await steal.retry();
    assert.strictEqual(steal.calls.length, 4, 'reselect limit prevents a fourth call');
    assert(steal.logs.some((m) => /reselect limit reached \(3\)/.test(m)), 'reselect limit logged');

    // Driver manually changes the source -> permanent yield.
    const driver = fixture();
    await driver.select();
    driver.menu.selectedEntryId = '71';
    driver.now = driver.session.verifyAt;
    await driver.retry();
    assert.strictEqual(driver.session.yielded, true, 'driver change yields');
    assert.strictEqual(driver.calls.length, 1, 'no reselect after driver change');
    assert(driver.logs.some((m) => /changed by driver/.test(m)), 'driver change logged');
    driver.menu.selectedEntryId = '75';
    driver.now += 60000;
    await driver.retry();
    assert.strictEqual(driver.calls.length, 1, 'yielded session stays stopped');

    // flowing=false only updates the snapshot and never fights the source.
    const flow = fixture();
    await flow.select();
    flow.menu.selectedEntryId = '75';
    flow.now = flow.session.verifyAt;
    await flow.retry({flowing: false});
    assert.strictEqual(flow.calls.length, 1, 'no reselect while audio is not flowing');
    assert.strictEqual(flow.session.reselects, 0, 'flow gate does not count a reselect');
    assert.strictEqual(flow.session.selectedEntryId, '75', 'snapshot records the selected id');
    flow.now = flow.session.verifyAt;
    await flow.retry({flowing: true});
    assert.strictEqual(flow.session.reselects, 1, 'reselect resumes once audio flows');
    assert(flow.logs.some((m) => /stolen by bridge\/projection/.test(m)), 'steal logged');

    // v0.10.7: native CarLife route active wins over stolen/driver
    // classification; verify stops reselecting and marks sourceDone.
    const native = fixture();
    await native.select();
    native.session.nativeMusic = true;
    native.menu.selectedEntryId = '75';
    await native.tick({nativeMusic: true, routeState: 4, bridgeActive: true, forwardedGrowing: true});
    await settle();
    native.now = native.session.verifyAt;
    await native.retry({flowing: true, nativeMusic: true, routeState: 4, bridgeActive: true, forwardedGrowing: true});
    assert.strictEqual(native.calls.length, 1, 'no reselect once native CarLife route is active');
    assert.strictEqual(native.session.sourceDone, true);
    assert.strictEqual(native.session.yielded, false, 'not misclassified as driver change');
    assert.strictEqual(native.session.reselects, 0);
    assert(native.logs.some(m => /native CarLife route active; stop reselecting/.test(m)));
    assert(native.session.history.some(h => /native CarLife route active; stop reselecting/.test(h.msg)));

    // v0.10.7: btRows=0 while the CarLife route is active pauses retries and
    // logs only once; dropping bridgeActive resumes retries automatically.
    const btrows = fixture();
    btrows.menu.menuEntries = btrows.menu.menuEntries.filter(row => row.id !== btrows.entry.id);
    await btrows.tick();
    await settle();
    assert.strictEqual(btrows.session.targetReason, 'btRows=0');
    assert.strictEqual(btrows.session.attempts, 1);
    await btrows.tick({nativeMusic: true, routeState: 4, bridgeActive: true, forwardedGrowing: true});
    await settle();
    assert.strictEqual(btrows.calls.length, 0);
    assert.strictEqual(btrows.session.attempts, 1, 'attempt skipped while btRows=0 and bridge active');
    const pauseLogs = () => btrows.logs.filter(m => /btRows=0 while CarLife route active; pausing source retries/.test(m));
    assert.strictEqual(pauseLogs().length, 1, 'pause reason logged once');
    await btrows.tick({nativeMusic: true, routeState: 4, bridgeActive: true, forwardedGrowing: true});
    await settle();
    assert.strictEqual(pauseLogs().length, 1, 'no repeated pause log while condition persists');
    assert.strictEqual(btrows.session.attempts, 1);
    btrows.now += 4000;
    await btrows.tick({nativeMusic: false, routeState: 1, bridgeActive: false, forwardedGrowing: false});
    await settle();
    assert.strictEqual(btrows.session.attempts, 2, 'retry resumes when native route is no longer active');

    // Snapshot contract consumed by mediasource.js.
    const snap = steal.media.snapshot(steal.session);
    for (const key of ['version', 'session', 'desiredEntryId', 'selectedEntryId', 'sourceDone', 'reselects',
        'yielded', 'targetReason', 'guardReason', 'announceAt', 'focusReports', 'attempts', 'lastError',
        'flowing', 'bridgeActive', 'routeState', 'menuSummary', 'devicesSummary', 'audioPackets',
        'audioForwarded', 'audioDropped', 'musicRouteState', 'musicAnnounced', 'musicConfigured',
        'musicFocusRequested', 'previousSessions', 'history', 'updatedAt']) {
        assert.ok(Object.prototype.hasOwnProperty.call(snap, key), 'snapshot has ' + key);
    }
    assert(Array.isArray(snap.history) && snap.history.length <= 8, 'history keeps the latest eight entries');

    // mediasource.js helpers: flowing uses audioForwarded (not audioPackets),
    // bridgeActive requires announce + route 4 + forwarded growth, nativeMusic
    // uses musicAnnounced, and previousSessions keeps the latest four.
    let clock = 1000;
    const tracker = mediasource.createFlowingTracker(() => clock);
    let sample = tracker.sample({audioPackets: 100, audioForwarded: 0, audioDropped: 10});
    assert.strictEqual(sample.forwardedGrowing, false, 'first sample establishes baseline');
    clock += 1000;
    sample = tracker.sample({audioPackets: 200, audioForwarded: 0, audioDropped: 20});
    assert.strictEqual(sample.forwardedGrowing, false, 'audioPackets growth alone is not flowing');
    clock += 1000;
    sample = tracker.sample({audioPackets: 300, audioForwarded: 50, audioDropped: 20});
    assert.strictEqual(sample.forwardedGrowing, true, 'audioForwarded growth makes flowing true');
    assert.strictEqual(sample.lastForwarded, 50);
    assert.strictEqual(sample.lastForwardedAt, 3000);
    clock += 2000;
    sample = tracker.sample({audioPackets: 400, audioForwarded: 50, audioDropped: 20});
    assert.strictEqual(sample.forwardedGrowing, true, 'growth stays inside the 5s window');
    clock += 4000;
    sample = tracker.sample({audioPackets: 500, audioForwarded: 50, audioDropped: 20});
    assert.strictEqual(sample.forwardedGrowing, false, 'no forwarded growth for over 5s stops flowing');
    clock += 1000;
    sample = tracker.sample({audioPackets: 600, audioForwarded: 70, audioDropped: 20});
    assert.strictEqual(sample.forwardedGrowing, true, 'new forwarded growth resumes flowing');

    const announcedOnly = mediasource.observePayload({musicAnnounced: true, musicRouteState: 1}, false);
    assert.strictEqual(announcedOnly.nativeMusic, true, 'nativeMusic follows musicAnnounced without route=4');
    assert.strictEqual(announcedOnly.routeState, 1);
    assert.strictEqual(announcedOnly.bridgeActive, false, 'bridgeActive requires route=4 and forwarded growth');
    const activeRoute = mediasource.observePayload({musicAnnounced: true, musicRouteState: 4}, true);
    assert.strictEqual(activeRoute.nativeMusic, true);
    assert.strictEqual(activeRoute.bridgeActive, true);
    const notAnnounced = mediasource.observePayload({musicAnnounced: false, musicRouteState: 4}, true);
    assert.strictEqual(notAnnounced.bridgeActive, false);
    const summary = mediasource.bridgeSummary(
        {audioPackets: 1881, audioForwarded: 12, audioDropped: 1284, musicRouteState: 4,
            musicAnnounced: true, musicConfigured: true, musicFocusRequested: true, musicLastDrop: 'busy'},
        {forwardedGrowing: true, lastForwarded: 12, lastForwardedAt: 5000});
    assert.strictEqual(summary.audioPackets, 1881);
    assert.strictEqual(summary.audioForwarded, 12);
    assert.strictEqual(summary.audioDropped, 1284);
    assert.strictEqual(summary.musicRouteState, 4);
    assert.strictEqual(summary.musicAnnounced, true);
    assert.strictEqual(summary.musicConfigured, true);
    assert.strictEqual(summary.musicFocusRequested, true);

    const prev = mediasource.createPreviousSessions(4);
    for (let i = 1; i <= 6; i++) {
        prev.push({id: 's' + i, targetReason: 'btRows=' + i, selectedEntryId: String(i),
            desiredEntryId: String(i), sourceDone: i % 2 === 0, reselects: i, yielded: false,
            announceAt: 1000 + i, attempts: i}, 2000 + i);
    }
    const kept = prev.list();
    assert.strictEqual(kept.length, 4, 'previousSessions keeps only the latest four');
    assert.deepStrictEqual(kept.map(item => item.session), ['s6', 's5', 's4', 's3']);
    for (const key of ['session', 'targetReason', 'selectedEntryId', 'desiredEntryId', 'sourceDone',
        'reselects', 'yielded', 'announceAt', 'attempts', 'updatedAt']) {
        assert.ok(Object.prototype.hasOwnProperty.call(kept[0], key), 'previous session has ' + key);
    }
    assert.strictEqual(kept[0].updatedAt, 2006);
    const withPrev = steal.media.snapshot(steal.session, {previousSessions: kept, audioPackets: 7,
        audioForwarded: 3, audioDropped: 2, musicRouteState: 4, musicAnnounced: true,
        musicConfigured: true, musicFocusRequested: true});
    assert.strictEqual(withPrev.previousSessions.length, 4);
    assert.strictEqual(withPrev.audioPackets, 7);
    assert.strictEqual(withPrev.musicRouteState, 4);

    console.log('PASS: automatic Bluetooth media source selection, verify/reselect, native route, summaries and manual fallback');
})().catch(error => { console.error(error); process.exitCode = 1; });

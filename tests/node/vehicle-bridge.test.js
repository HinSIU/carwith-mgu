'use strict';

const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');

const bridge = require(path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster', 'vehicle_bridge.js'));

function almost(actual, expected, eps) {
    assert.ok(typeof actual === 'number' && isFinite(actual), 'expected number, got ' + actual);
    assert.ok(Math.abs(actual - expected) <= (eps || 1e-6), actual + ' != ' + expected);
}

// --- TPMS decoding (raw * 0.1 in the car's configured unit) ---
bridge.state.rawTpms.psiSeen = false;
almost(bridge.pressureToBar(24), 2.4);          // bar
assert.strictEqual(bridge.pressureToBar(0), null);
assert.strictEqual(bridge.pressureToBar(65532), null);
assert.strictEqual(bridge.pressureToBar(7000), null); // outside bar/PSI/kPa ranges
almost(bridge.pressureToBar(2400), 2.4, 0.001); // kPa
assert.strictEqual(bridge.state.rawTpms.psiSeen, false);
almost(bridge.pressureToBar(350), 2.4132, 0.001); // PSI -> bar
assert.strictEqual(bridge.state.rawTpms.psiSeen, true);
almost(bridge.tempToC(72), 0, 0.001);           // 32 F when PSI units were detected
bridge.state.rawTpms.psiSeen = false;
almost(bridge.tempToC(72), 32);                 // 32 C for metric units
assert.strictEqual(bridge.tempToC(65532), null);

bridge.updateTpms('pressure', {
    actualValuePressureTyreFLH: 24, actualValuePressureTyreFRH: 25,
});
bridge.updateTpms('temp', {
    actualValueTemperatureTyreFLH: 72, actualValueTemperatureTyreFRH: 73,
});
almost(bridge.state.tpms.FL.pressureBar, 2.4);
almost(bridge.state.tpms.FR.pressureBar, 2.5);
almost(bridge.state.tpms.FL.tempC, 32);
almost(bridge.state.tpms.FR.tempC, 33);

// --- battery SoC, average consumption unit conversion ---
assert.strictEqual(bridge.decodeBattery2({ conditionBatteryChargingCondition: 64 }), 64);
assert.strictEqual(bridge.decodeBattery2(55), 55);
assert.strictEqual(bridge.decodeBattery2({ conditionBatteryChargingCondition: 255 }), null);
assert.strictEqual(bridge.decodeBattery2(null), null);
almost(bridge.bcToL100(86, 1), 86);             // L/100km
almost(bridge.bcToL100(86, 4), 100 / 86);       // km/l
almost(bridge.bcToL100(33.5, 3), 235.214583 / 33.5);
assert.strictEqual(bridge.bcToL100(86, 7), null);
assert.strictEqual(bridge.bcToL100(0, 1), null);
assert.strictEqual(bridge.bcToL100(86, 'SIGNAL_UNGUELTIG'), null);
assert.strictEqual(bridge.bcToL100(86, 'VERBRAUCH_IN_MPG_US'), 235.214583 / 86);

// --- power from torque and rpm ---
bridge.state.torqueNm = 320;
bridge.state.rpm = 2000;
bridge.recomputePower();
almost(bridge.state.powerKw, 67.0, 0.1);
bridge.state.rpm = null;
bridge.recomputePower();
assert.strictEqual(bridge.state.powerKw, null);

// --- signed crankshaft torque: negative drag/engine-off values clamp to 0 ---
bridge.state.rpm = 2000;
bridge.applyTorque(0);
assert.strictEqual(bridge.state.torqueRawNm, -1023.5);
assert.strictEqual(bridge.state.torqueNm, 0);
assert.strictEqual(bridge.state.powerKw, 0);
bridge.applyTorque(2000);
almost(bridge.state.torqueRawNm, -23.5, 0.1);
assert.strictEqual(bridge.state.torqueNm, 0);
assert.strictEqual(bridge.state.powerKw, 0);
bridge.applyTorque(2847);
almost(bridge.state.torqueRawNm, 400, 0.1);
almost(bridge.state.torqueNm, 400, 0.1);
almost(bridge.state.powerKw, 400 * 2000 * Math.PI * 2 / 60 / 1000, 0.11);
bridge.applyTorque(4095); // invalid, ignored
almost(bridge.state.torqueNm, 400, 0.1);

// --- instant fuel: DME fuel rate (L/h) and vehicle speed -> L/100 km ---
bridge.state.udsFuel = true;
bridge.state.fuelLh = 8;
bridge.state.speedKmh = 80;
bridge.recomputeFuel(true);
almost(bridge.state.instFuelL100, 10.0, 0.01);
bridge.state.speedKmh = 0;
bridge.recomputeFuel(true);
assert.strictEqual(bridge.state.instFuelL100, null, 'standstill has no L/100km value');
bridge.state.speedKmh = 100;
bridge.state.fuelLh = 0;
bridge.recomputeFuel(true);
assert.strictEqual(bridge.state.instFuelL100, 0);
bridge.state.udsFuel = false;

// --- G-force decode and rolling Max G window ---
almost(bridge.decodeAccelerationG(33235), (33235 * 0.002 - 65) / 9.80665, 1e-6);
assert.strictEqual(bridge.decodeAccelerationG(65535), null);
bridge.gSamples.length = 0;
bridge.state.gLong = 0.15;
bridge.state.gLat = 0.39;
bridge.updateMaxG(1000);
almost(bridge.state.maxG, Math.sqrt(0.15 * 0.15 + 0.39 * 0.39), 1e-3);
bridge.state.gLong = 0.05;
bridge.state.gLat = 0.10;
bridge.updateMaxG(2000);
almost(bridge.state.maxG, Math.sqrt(0.15 * 0.15 + 0.39 * 0.39), 1e-3, 'max keeps the earlier peak');
bridge.updateMaxG(62000); // > 60 s later: old peak falls out of the window
almost(bridge.state.maxG, Math.sqrt(0.05 * 0.05 + 0.10 * 0.10), 1e-3);
bridge.state.gLong = null;
bridge.state.gLat = null;
bridge.state.maxG = null;

// --- xView / GPS altitude ---
assert.strictEqual(bridge.decodeGpsHeight(32813), 45);
assert.strictEqual(bridge.decodeGpsHeight(32768), 0);
assert.strictEqual(bridge.decodeGpsHeight(32268), -500);
assert.strictEqual(bridge.decodeGpsHeight(65535), null);
assert.strictEqual(bridge.decodeGpsHeight(undefined), null);
assert.strictEqual(bridge.decodePositioningHeight({ coordinatesValid: true, heightValid: true, height: { rawLengthMeter: 52.4 } }), 52);
assert.strictEqual(bridge.decodePositioningHeight({ coordinatesValid: true, heightValid: false, height: { rawLengthMeter: 52.4 } }), null);
assert.strictEqual(bridge.decodePositioningHeight({ coordinatesValid: false, height: { rawLengthMeter: 52.4 } }), null);
bridge.state.altitudeSource = '';
bridge.state.altitudeAt = 0;
bridge.applyAltitude(45, 'gps');
assert.strictEqual(bridge.state.altitudeM, 45);
assert.strictEqual(bridge.state.altitudeSource, 'gps');
bridge.applyAltitude(60, 'nav');
assert.strictEqual(bridge.state.altitudeM, 45, 'fresh GPS height wins over navigation fallback');
bridge.state.altitudeSource = '';
bridge.state.altitudeAt = 0;
bridge.applyAltitude(60, 'nav');
assert.strictEqual(bridge.state.altitudeM, 60);
assert.strictEqual(bridge.state.altitudeSource, 'nav');
// GPS extended heading byte: 48 * 1.40625 = 67.5 -> 292.5 deg counter-clockwise -> 293 deg compass.
assert.strictEqual(bridge.decodeGpsHeading(48), 293);
assert.strictEqual(bridge.decodeGpsHeading(0), 0);
assert.strictEqual(bridge.decodeGpsHeading(64), 270);
assert.strictEqual(bridge.decodeGpsHeading(128), 180);
assert.strictEqual(bridge.decodeGpsHeading(255), null);
assert.strictEqual(bridge.decodeGpsHeading(undefined), null);
assert.strictEqual(bridge.decodePositioningHeading({ coordinatesValid: true, heading: { heading: 92.4 } }), 92);
assert.strictEqual(bridge.decodePositioningHeading({ coordinatesValid: false, heading: { heading: 92.4 } }), null);
bridge.state.headingSource = '';
bridge.state.headingAt = 0;
bridge.applyHeading(293, 'gps');
assert.strictEqual(bridge.state.headingDeg, 293);
assert.strictEqual(bridge.state.headingSource, 'gps');
bridge.applyHeading(10, 'nav');
assert.strictEqual(bridge.state.headingDeg, 293, 'fresh GPS heading wins over navigation fallback');
bridge.state.headingSource = '';
bridge.state.headingAt = 0;
bridge.applyHeading(-10, 'nav');
assert.strictEqual(bridge.state.headingDeg, 350);

// --- head-unit unit settings decoded into display units ---
bridge.state.unitsRaw = {
    ext: { unitOfMeasurementTemperature: 2, unitOfMeasurementAirPressure: 3, unitOfMeasurementDistance: 2, unitOfMeasurementConsumptionFuel: 3 },
};
bridge.recomputeUnits();
assert.strictEqual(bridge.state.units.tempUnit, 'F');
assert.strictEqual(bridge.state.units.pressUnit, 'psi');
assert.strictEqual(bridge.state.units.distUnit, 'mi');
assert.strictEqual(bridge.state.units.fuelUnit, 'mpg_us');
bridge.state.unitsRaw = {};
bridge.recomputeUnits();
assert.strictEqual(bridge.state.units.tempUnit, 'C');
assert.strictEqual(bridge.state.units.fuelUnit, 'l_100km');

// --- read-only UDS/TASU parsing (12V voltage, fuel rate, gearbox oil) ---
const tasu = require(path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster', 'tasu_diag.js'));
function tasuFrame(ecu, uds) {
    const bytes = [0, 0, 0, 0, 0, 0, ecu, 0, 0].concat(uds);
    return { errorCode: 'NO_ERROR', udsResponse: Buffer.from(bytes) };
}
assert.deepStrictEqual(tasu.parseTasuResponse(tasuFrame(0x12, [0x62, 0xF4, 0x42, 0x04, 0xEA])),
    { ecu: 0x12, uds: [0x62, 0xF4, 0x42, 0x04, 0xEA] });
assert.strictEqual(tasu.parseTasuResponse({ errorCode: 'REQUEST_PENDING', udsResponse: Buffer.alloc(12) }), null);
assert.strictEqual(tasu.parseTasuResponse({ errorCode: 'NO_ERROR', udsResponse: Buffer.from([1, 2, 0x7F, 9, 0, 0, 0, 0, 0, 1]) }), null);
const dme = tasu.DID_CONFIG.dme;
const egs = tasu.DID_CONFIG.egs;
almost(tasu.parseDidValue([0x62, 0xF4, 0x42, 0x31, 0x2A], dme.v12[0]), 12.586, 0.001);
assert.strictEqual(tasu.parseDidValue([0x62, 0xF4, 0x42, 0x00, 0x10], dme.v12[0]), null, 'out of plausible range');
almost(tasu.parseDidValue([0x41, 0x42, 0x31, 0x2A], dme.v12[2]), 12.586, 0.001);
assert.strictEqual(tasu.parseDidValue([0x7F, 0x22, 0x31], dme.v12[0]), null);
almost(tasu.parseDidValue([0x62, 0x60, 0x00, 0x88], egs.gearboxOil[0]), 96);
almost(tasu.parseDidValue([0x62, 0xDA, 0x12, 0x88], egs.gearboxOil[1]), 88);
almost(tasu.parseDidValue([0x62, 0x56, 0x56, 0x04, 0x00], dme.fuelRate[0]), 1024 * 0.00429153, 1e-6);
assert.strictEqual(tasu.parseDidValue([0x62, 0x56, 0x56, 0x04], dme.fuelRate[0]), null, 'short reply');

// --- optional vehicle-extra.json injection ---
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-vehicle-'));
try {
    const extra = path.join(tmp, 'vehicle-extra.json');
    fs.writeFileSync(extra, JSON.stringify({ v12: 12.4, instFuelL100: 7.8, fuelLh: 0.8 }));
    bridge.readExtra(extra);
    assert.strictEqual(bridge.state.v12, 12.4);
    assert.strictEqual(bridge.state.instFuelL100, 7.8);
    assert.strictEqual(bridge.state.fuelLh, 0.8);
} finally {
    fs.rmSync ? fs.rmSync(tmp, { recursive: true, force: true }) : null;
}

// --- SOME/IP generator: fake firmware bundle + fake interface catalog ---
const someipDir = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const tmpGen = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-someip-'));
try {
    const fakeBundle = [
        '(function(modules){',
        '  function req(id){ var m = {exports:{}}; modules[id](req, m, m.exports); return m.exports; }',
        '  return req;',
        '})({',
        '  "someip-interfaces-generator/IFConfigGenerator.js":11,',
        '  "someip-interfaces-generator/AclGenerator.js":12,',
        '  11: function(require, module, exports){',
        '    exports.generate = function(db, manifest){',
        '      var out = {};',
        '      Object.keys(manifest.signals || {}).forEach(function(iface){',
        '        if (!db.interfaces || !db.interfaces[iface]) throw new Error("unknown interface " + iface);',
        '        out[iface] = { iface: iface, fields: manifest.signals[iface], user: manifest.user || "" };',
        '      });',
        '      return out;',
        '    };',
        '  },',
        '  12: function(require, module, exports){',
        '    exports.generate = function(db, manifest){ return { offers: [], requests: Object.keys(manifest.signals || {}) }; };',
        '  }',
        '},{},[99]);',
    ].join('\n');
    const bundlePath = path.join(tmpGen, 'AppManagement.js');
    fs.writeFileSync(bundlePath, fakeBundle);
    const db = { interfaces: {} };
    const manifest = JSON.parse(fs.readFileSync(path.join(someipDir, 'vehicle_manifest.json'), 'utf8'));
    Object.keys(manifest.signals).forEach(function (iface) { db.interfaces[iface] = {}; });
    const dbPath = path.join(tmpGen, 'someip-interfaces.json');
    fs.writeFileSync(dbPath, JSON.stringify(db));

    process.env.OAP_APPMGMT = bundlePath;
    const someipGenPath = path.join(someipDir, 'someip_gen.js');
    delete require.cache[require.resolve(someipGenPath)];
    const someipGen = require(someipGenPath);
    const outDir = path.join(tmpGen, 'out', 'nested');
    assert.strictEqual(someipGen.main([dbPath, path.join(someipDir, 'vehicle_manifest.json'), '61010', outDir]), 0);
    assert.ok(fs.existsSync(path.join(outDir, 'acl.json')));
    const tpmsCfg = JSON.parse(fs.readFileSync(path.join(outDir, 'de_bmw_infotainment_vehicle_TPMS.json'), 'utf8'));
    assert.deepStrictEqual(tpmsCfg.fields, manifest.signals['de.bmw.infotainment.vehicle.TPMS']);
    assert.strictEqual(tpmsCfg.iface, 'de.bmw.infotainment.vehicle.TPMS');
    assert.strictEqual(someipGen.main([]), 2);
} finally {
    delete process.env.OAP_APPMGMT;
    fs.rmSync ? fs.rmSync(tmpGen, { recursive: true, force: true }) : null;
}

// --- SOME/IP generator fallback: build proxy configs directly from the catalog ---
const tmpDirect = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-someip-direct-'));
try {
    const iface = 'de.bmw.infotainment.vehicle.TPMS';
    const directDb = {
        datatypes: {
            TyreSet: { type: 'struct', members: [{ name: 'actualValuePressureTyreFLH', dataRef: 'UInt16' }] },
            UInt16: { type: 'uint16' },
        },
        interfaces: {
            [iface]: {
                name: iface, serviceId: 4660, version: 1,
                fields: {
                    statusTyrePressure: { dataRef: 'TyreSet', getter: { id: 1 }, notifier: { id: 2, eventgroups: [1] } },
                    statusTyreTemperature: { dataRef: 'UInt16', getter: { id: 3 }, notifier: { id: 4, eventgroups: [1] } },
                },
                methods: {}, events: {},
            },
        },
        instanceIDs: { [iface]: { '1': '1' } },
    };
    const directManifest = { signals: { [iface]: { statusTyrePressure: 'rs', statusTyreTemperature: 'rs' } } };
    const directDbPath = path.join(tmpDirect, 'someip-interfaces.json');
    const directManifestPath = path.join(tmpDirect, 'manifest.json');
    fs.writeFileSync(directDbPath, JSON.stringify(directDb));
    fs.writeFileSync(directManifestPath, JSON.stringify(directManifest));
    process.env.OAP_APPMGMT = path.join(tmpDirect, 'missing-AppManagement.js');
    const someipGenPath = path.join(someipDir, 'someip_gen.js');
    delete require.cache[require.resolve(someipGenPath)];
    const someipGen = require(someipGenPath);
    const directOut = path.join(tmpDirect, 'configs');
    assert.strictEqual(someipGen.main([directDbPath, directManifestPath, '61010', directOut]), 0);
    const cfg = JSON.parse(fs.readFileSync(path.join(directOut, 'de_bmw_infotainment_vehicle_TPMS.json'), 'utf8'));
    assert.strictEqual(cfg.name, iface);
    assert.strictEqual(cfg.serviceId, 4660);
    assert.strictEqual(cfg.fields.statusTyrePressure.getter.id, 1);
    assert.strictEqual(cfg.fields.statusTyrePressure.schema.t, 'Struct');
    assert.strictEqual(cfg.fields.statusTyrePressure.schema.e[0].n, 'actualValuePressureTyreFLH');
    assert.strictEqual(cfg.fields.statusTyreTemperature.getter.id, 3);
    assert.deepStrictEqual(cfg.eventGroups.fields['2'], [1]);
    assert.strictEqual(JSON.parse(fs.readFileSync(path.join(directOut, 'generator.json'), 'utf8')).mode, 'direct-schema');
    assert.deepStrictEqual(JSON.parse(fs.readFileSync(path.join(directOut, 'acl.json'), 'utf8')), { offers: [], requests: [] });
} finally {
    delete process.env.OAP_APPMGMT;
    fs.rmSync ? fs.rmSync(tmpDirect, { recursive: true, force: true }) : null;
}

// --- left-stalk BC button: bit 0x40, short press on release; long press ignored ---
function resetBc() {
    bridge.state.bcClicks = 0;
    bridge.state.lastBcAt = 0;
    bridge.state.lastBcSource = '';
    Object.keys(bridge.bc.stalk).forEach(function (k) { delete bridge.bc.stalk[k]; });
    bridge.bc.kombiSeen = false;
    bridge.bc.kombiBcBase = null;
    bridge.bc.kombiSelBase = null;
    bridge.bc.rawStalk = null;
    bridge.bc.rawKombi = '';
}
resetBc();
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 0 }, 1000, 'isc'), false); // initial baseline
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 64 }, 1100, 'isc'), false); // press
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 64 }, 1200, 'isc'), false); // still held
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 0 }, 1300, 'isc'), true); // release 200ms
assert.strictEqual(bridge.state.bcClicks, 1);
assert.strictEqual(bridge.state.lastBcSource, 'stalk_isc');
// Same press echoed on the second signal within the cross-channel guard is deduped.
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 64 }, 1310, 'isc_complete'), false);
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 0 }, 1360, 'isc_complete'), false);
assert.strictEqual(bridge.state.bcClicks, 1);
// A long press (>1200 ms) does not count as a BC page click.
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 64 }, 3000, 'isc'), false);
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 0 }, 4300, 'isc'), false);
assert.strictEqual(bridge.state.bcClicks, 1);
// HBA pressed together with 0x40 is ignored.
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 64 }, 5000, 'isc'), false);
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 64, statusPushButtonMainBeamAssistant: 'GEDRUECKT' }, 5100, 'isc'), false);
assert.strictEqual(bridge.feedStalk({ operationColumnStalks: 0 }, 5200, 'isc'), false);
assert.strictEqual(bridge.state.bcClicks, 1);
// KombiBC counter fallback: base sample, then change -> click; deduped near a stalk click.
assert.strictEqual(bridge.feedKombiSelection({ statusActivationInstrumentPackContent: 1, statusActivationInstrumentPackBC: 5 }, 7000), false);
assert.strictEqual(bridge.feedKombiSelection({ statusActivationInstrumentPackContent: 1, statusActivationInstrumentPackBC: 5 }, 7100), false);
assert.strictEqual(bridge.feedKombiSelection({ statusActivationInstrumentPackContent: 1, statusActivationInstrumentPackBC: 6 }, 7200), true);
assert.strictEqual(bridge.state.bcClicks, 2);
assert.strictEqual(bridge.state.lastBcSource, 'kombi_sel');
assert.strictEqual(bridge.feedKombiSelection({ statusActivationInstrumentPackContent: 1, statusActivationInstrumentPackBC: 7 }, 7300), false);
// Content fallback applies only before a BC counter was ever seen.
resetBc();
assert.strictEqual(bridge.feedKombiSelection({ statusActivationInstrumentPackContent: 10 }, 8000), false);
assert.strictEqual(bridge.feedKombiSelection({ statusActivationInstrumentPackContent: 11 }, 8200), true);
assert.strictEqual(bridge.state.bcClicks, 1);

// --- UDS candidate fallback via a fake TASU transport ---
(async function () {
    const calls = [];
    const fakeTasu = {
        physical: async function (target, sid, data, timeoutMs, accept) {
            calls.push([target, sid, data.join(','), timeoutMs]);
            if (sid === 0x22 && data[0] === 0xF4 && data[1] === 0x42) {
                const uds = [0x62, 0xF4, 0x42, 0x31, 0x2A];
                return accept && !accept(uds) ? null : uds;
            }
            if (sid === 0x01 && data[0] === 0x5E) {
                const uds = [0x41, 0x5E, 0x00, 0x80]; // 128 * 0.05 = 6.4 L/h
                return accept && !accept(uds) ? null : uds;
            }
            if (sid === 0x22 && data[0] === 0x60) {
                const uds = [0x62, 0x60, 0x00, 0x88];
                return accept && !accept(uds) ? null : uds;
            }
            return null;
        },
    };
    const picks = {};
    const v12 = await tasu.readCandidates(fakeTasu, dme.ecu, dme.v12, picks, 'v12');
    almost(v12, 12.586, 0.001);
    assert.strictEqual(picks.v12, 0);
    const fuel = await tasu.readCandidates(fakeTasu, dme.ecu, dme.fuelRate, picks, 'fuelRate');
    almost(fuel, 6.4, 0.001);
    assert.strictEqual(picks.fuelRate, 1, 'fallback candidate remembered');
    const gbx = await tasu.readCandidates(fakeTasu, egs.ecu, egs.gearboxOil, picks, 'gearboxOil');
    almost(gbx, 96, 0.01);
    assert.ok(calls.some(function (c) { return c[0] === 18 && c[1] === 0x01; }), 'OBD fuel PID requested on DME');

    // createTasu accepts the someip module either as a function or directly
    // (the field bug passed the module object and failed with "getSomeip is not a function").
    let subscribed = false, called = false;
    const fakeSomeip = {
        buildProxy: function (cfg, instance) {
            assert.strictEqual(instance, tasu.TASU_INSTANCE);
            return Promise.resolve({
                init: function () { return Promise.resolve(); },
                subscribe: function (opts) { subscribed = opts.name === 'sendTasuResponse'; return Promise.resolve(); },
                subscribeToAvailability: function (cb) { cb(true); },
                isAvailable: function () { return true; },
                callMethod: function (method, params) {
                    called = method === 'sendTasuRequest' && params.targetAddress === 0x12;
                    return Promise.resolve('NO_ERROR');
                },
            });
        },
    };
    const instance = tasu.createTasu({
        nativeTick: function (fn) { return Promise.resolve().then(fn); },
        someip: fakeSomeip,
        loadConfig: function (iface) { assert.strictEqual(iface, tasu.TASU_IFACE); return { name: iface }; },
        log: function () {}, noteWatchError: function () {},
    });
    await instance.init();
    assert.strictEqual(subscribed, true, 'TASU response event subscribed');
    assert.strictEqual(instance.isReady(), true);
    const pending = instance.physical(0x12, 0x22, [0xF4, 0x42], 300, function () { return true; });
    await new Promise(function (resolve) { setTimeout(resolve, 20); });
    assert.strictEqual(called, true, 'sendTasuRequest called through the someip module object');
    // Event frame resolves the pending request.
    assert.ok(pending);
    // FrontCCU rotary decoding: wrapping counter -> delta, push rising edge,
    // and 15/15 empty packet only updates the baseline.
    bridge.decodeKnobValue({frontRotaryEncoderOperation: 1000, frontRotaryEncoderPushButton: 0, frontRotaryEncoderDeflection: 0});
    const right = bridge.decodeKnobValue({frontRotaryEncoderOperation: 1001, frontRotaryEncoderPushButton: 0, frontRotaryEncoderDeflection: 0});
    assert.strictEqual(right.delta, 1);
    assert.strictEqual(right.dir, 'right');
    const left = bridge.decodeKnobValue({frontRotaryEncoderOperation: 999, frontRotaryEncoderPushButton: 0, frontRotaryEncoderDeflection: 0});
    assert.strictEqual(left.delta, -2);
    assert.strictEqual(left.dir, 'left');
    bridge.decodeKnobValue({frontRotaryEncoderOperation: 65535, frontRotaryEncoderPushButton: 0, frontRotaryEncoderDeflection: 0});
    const wrap = bridge.decodeKnobValue({frontRotaryEncoderOperation: 0, frontRotaryEncoderPushButton: 0, frontRotaryEncoderDeflection: 0});
    assert.strictEqual(wrap.delta, 1, '16-bit counter wrap is signed');
    const push = bridge.decodeKnobValue({frontRotaryEncoderOperation: 0, frontRotaryEncoderPushButton: 1, frontRotaryEncoderDeflection: 0});
    assert.strictEqual(push.pressed, true);
    const held = bridge.decodeKnobValue({frontRotaryEncoderOperation: 0, frontRotaryEncoderPushButton: 1, frontRotaryEncoderDeflection: 0});
    assert.strictEqual(held.pressed, false, 'push is a rising edge, not every packet');
    const empty = bridge.decodeKnobValue({frontRotaryEncoderOperation: 0, frontRotaryEncoderPushButton: 15, frontRotaryEncoderDeflection: 15});
    assert.strictEqual(empty.empty, true, '15/15 is the empty packet');
    assert.strictEqual(empty.delta, 0);
    console.log('PASS: vehicle SOME/IP data bridge decoding and config generator');
})().catch(function (error) { console.error(error && error.stack || error); process.exit(1); });

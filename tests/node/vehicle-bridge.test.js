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

console.log('PASS: vehicle SOME/IP data bridge decoding and config generator');

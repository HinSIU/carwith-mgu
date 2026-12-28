'use strict';

// End-to-end test for vehicle_bridge.js with a fake SOME/IP native module and
// a fake firmware generator bundle. Verifies config generation, signal
// decoding, extra-file injection and the /run/carwith/vehicle.json snapshot.

const assert = require('assert');
const cp = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const CLUSTER_DIR = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const BRIDGE_SCRIPT = path.join(CLUSTER_DIR, 'vehicle_bridge.js');
const MANIFEST = path.join(CLUSTER_DIR, 'vehicle_manifest.json');

function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

async function waitFor(fn, timeoutMs, label) {
    const started = Date.now();
    while (Date.now() - started <= timeoutMs) {
        let value;
        try { value = fn(); } catch (e) { value = false; }
        if (value) return value;
        await sleep(50);
    }
    throw new Error('timeout waiting for ' + label);
}

async function main() {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-vehicle-svc-'));
    const runtimeDir = path.join(tmp, 'run');
    const outPath = path.join(runtimeDir, 'vehicle.json');
    const appMgmt = path.join(tmp, 'AppManagement.js');
    const fakeSomeip = path.join(tmp, 'fake-someip.js');
    const dbPath = path.join(tmp, 'someip-interfaces.json');
    let stderr = '';
    let child = null;

    try {
        const manifest = JSON.parse(fs.readFileSync(MANIFEST, 'utf8'));
        const db = { interfaces: {} };
        Object.keys(manifest.signals).forEach((iface) => { db.interfaces[iface] = {}; });
        fs.writeFileSync(dbPath, JSON.stringify(db));

        fs.writeFileSync(appMgmt, [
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
            '        if (!db.interfaces[iface]) throw new Error("unknown interface " + iface);',
            '        out[iface] = { iface: iface, fields: manifest.signals[iface] };',
            '      });',
            '      return out;',
            '    };',
            '  },',
            '  12: function(require, module, exports){',
            '    exports.generate = function(){ return { offers: [], requests: [] }; };',
            '  }',
            '},{},[99]);',
        ].join('\n'));

        fs.writeFileSync(fakeSomeip, [
            "'use strict';",
            'var VALUES = {',
            "  'de.bmw.infotainment.vehicle.TPMS': {",
            "    statusTyrePressure: { actualValuePressureTyreFLH: 24, actualValuePressureTyreFRH: 24, actualValuePressureTyreRLH: 25, actualValuePressureTyreRRH: 25 },",
            "    statusTyreTemperature: { actualValueTemperatureTyreFLH: 72, actualValueTemperatureTyreFRH: 73, actualValueTemperatureTyreRLH: 71, actualValueTemperatureTyreRRH: 72 },",
            "    statusTargetTyrePressure: { targetPressureTyreFLH: 25 }",
            '  },',
            "  'de.bmw.infotainment.vehicle.CDS': {",
            "    statusEngineSpeed2: { actualValueRPMEngineCrankshaft: 9600 },",
            "    statusEngineTemperature: { temperatureEngineDrive: 128, temperatureEngineOilDrive: 140 },",
            "    statusBattery2: { conditionBatteryChargingCondition: 64 }",
            '  },',
            "  'de.bmw.infotainment.vehicle.CDS2': { statusInjectionVolume: { injectionVolumeFuelEngine: 123 } },",
            "  'de.bmw.infotainment.vehicle.Vehicle2': { statusCarSpeed2: { speedVehicleCentreOfGravity: 3200 } },",
            "  'de.bmw.infotainment.drivingexcitement.FES': {",
            "    statusActualValueTorque2: { actualValueTorqueCrankshaft: 2687 },",
            "    statusSwitchDriveDynamicSport2: { displayBoostPressure: 110 }",
            '  },',
            "  'de.bmw.infotainment.KombiIF': { statusBordcomputerAverage: { consumptionAverage1BC1: 86, consumptionAverage2BC2: 0, statusUnitOfMeasurementConsumptionBC: 1 } },",
            "  'de.bmw.infrastructure.analytics.BasicDataSet': { basicDataSet: { valueTemperatureTransmissionOil: 126 } },",
            "  'de.bmw.infotainment.vehicle.Vehicle': { statusNewCurrentUnitsStatusExt: { unit: 1 } },",
            "  'de.bmw.infrastructure.EnvironmentalInformation': { UnitBN2020: { unit: 1 } },",
            "  'de.bmw.infotainment.GPSData': { GPSPositionExtendedCAN: { statusHeadingGPSCAN: 48, statusHeightGPSCAN: 32813, statusQualityPositionGPSCAN: 1, speedGPSCAN: 32768 } },",
            "  'de.bmw.infotainment.navigation.positioning.Positioning': { currentLocation: { latitude: 31.2, longitude: 121.4, coordinatesValid: true, heightValid: true, heading: { heading: 100 }, height: { rawLengthMeter: 52 } } }",
            '};',
            'function val(iface, field) { return VALUES[iface] && VALUES[iface][field]; }',
            'function clone(v) { return JSON.parse(JSON.stringify(v)); }',
            'exports.buildProxy = function(cfg, instance) {',
            '  var px = {',
            '    init: function(){ return Promise.resolve(); },',
            '    subscribeToAvailability: function(cb){ setTimeout(function(){ cb(true); }, 1); },',
            '    subscribe: function(o){',
            '      var v = val(cfg.iface, o.name);',
            '      if (v !== undefined) setTimeout(function(){ o.onReceive(clone(v)); }, 2);',
            '    },',
            '    getValue: function(field, timeout){',
            '      var v = val(cfg.iface, field);',
            '      return v === undefined ? Promise.reject(new Error("no value")) : Promise.resolve(clone(v));',
            '    },',
            '  };',
            '  return Promise.resolve(px);',
            '};',
        ].join('\n'));

        fs.mkdirSync(runtimeDir, { recursive: true });
        fs.writeFileSync(path.join(runtimeDir, 'vehicle-extra.json'), JSON.stringify({ v12: 12.4, instFuelL100: 7.8 }));

        const env = Object.assign({}, process.env, { OAP_APPMGMT: appMgmt });
        child = cp.spawn(process.execPath, [
            BRIDGE_SCRIPT,
            '--out', outPath, '--runtime-dir', runtimeDir,
            '--db', dbPath, '--manifest', MANIFEST,
            '--someip-module', fakeSomeip, '--interval-ms', '200',
        ], { env: env, stdio: ['ignore', 'ignore', 'pipe'] });
        child.stderr.on('data', (d) => { stderr += d.toString('utf8'); });

        const snapshot = await waitFor(() => {
            if (!fs.existsSync(outPath)) return null;
            let data;
            try { data = JSON.parse(fs.readFileSync(outPath, 'utf8')); } catch (e) { return null; }
            if (!data || data.torqueNm === null || data.avgFuelL100 === null) return null;
            return data;
        }, 8000, 'vehicle snapshot with decoded signals');

        assert.strictEqual(snapshot.error, '', 'unexpected bridge error: ' + snapshot.error);
        assert.strictEqual(snapshot.someip, true);
        assert.ok(Math.abs(snapshot.tpms.FL.pressureBar - 2.4) < 1e-6, 'FL pressure');
        assert.ok(Math.abs(snapshot.tpms.FL.tempC - 32) < 1e-6, 'FL temperature');
        assert.ok(Math.abs(snapshot.tpms.FR.tempC - 33) < 1e-6, 'FR temperature');
        assert.ok(Math.abs(snapshot.tpms.RL.pressureBar - 2.5) < 1e-6, 'RL pressure');
        assert.ok(Math.abs(snapshot.tpms.RR.tempC - 32) < 1e-6, 'RR temperature');
        assert.strictEqual(snapshot.soc12, 64);
        assert.strictEqual(snapshot.oilTempC, 92);
        assert.strictEqual(snapshot.coolantTempC, 80);
        assert.strictEqual(snapshot.gearboxOilC, 78);
        assert.strictEqual(snapshot.rpm, 2400);
        assert.strictEqual(snapshot.speedKmh, 50);
        assert.strictEqual(snapshot.torqueNm, 320);
        assert.ok(Math.abs(snapshot.powerKw - 80.4) < 0.1, 'powerKw: ' + snapshot.powerKw);
        assert.strictEqual(snapshot.avgFuelL100, 8.6);
        assert.strictEqual(snapshot.instFuelL100, 7.8);
        assert.strictEqual(snapshot.boostBar, 1.1, 'FES displayBoostPressure is 0.01 bar units');
        assert.strictEqual(snapshot.v12, 12.4);
        assert.strictEqual(snapshot.altitudeM, 45, 'GPS height decoded from xView/GPS extended data');
        assert.strictEqual(snapshot.altitudeSource, 'gps');
        if (snapshot.headingDeg !== 293 && snapshot.headingDeg !== 100) {
            assert.fail('headingDeg should decode from GPS/Positioning: ' + snapshot.headingDeg);
        }
        assert.ok(snapshot.headingSource === 'gps' || snapshot.headingSource === 'nav');
        assert.ok(fs.existsSync(path.join(runtimeDir, 'someip', 'acl.json')), 'generated acl.json');
        assert.ok(fs.existsSync(path.join(runtimeDir, 'someip', 'de_bmw_infotainment_vehicle_TPMS.json')), 'generated TPMS config');

        // Extra file changes are picked up on the next interval.
        fs.writeFileSync(path.join(runtimeDir, 'vehicle-extra.json'), JSON.stringify({ v12: 11.9, instFuelL100: 6.5 }));
        await waitFor(() => {
            try {
                const d = JSON.parse(fs.readFileSync(outPath, 'utf8'));
                return d.v12 === 11.9 && d.instFuelL100 === 6.5;
            } catch (e) { return false; }
        }, 3000, 'updated vehicle-extra.json');

        console.log('PASS: vehicle bridge service with fake SOME/IP module');
    } catch (error) {
        if (stderr) process.stderr.write(stderr);
        throw error;
    } finally {
        if (child) { try { child.kill(); } catch (e) {} }
        await sleep(80);
        try { fs.rmSync ? fs.rmSync(tmp, { recursive: true, force: true }) : null; } catch (e) {}
    }
}

main().catch((error) => { console.error(error && error.stack || error); process.exit(1); });

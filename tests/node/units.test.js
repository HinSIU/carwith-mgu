'use strict';

const assert = require('assert');
const path = require('path');
const units = require(path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster', 'units.js'));

function almost(actual, expected, eps) {
    assert.ok(typeof actual === 'number' && isFinite(actual), 'expected number, got ' + actual);
    assert.ok(Math.abs(actual - expected) <= (eps || 1e-6), actual + ' != ' + expected);
}

// --- decode car settings (Vehicle.statusNewCurrentUnitsStatusExt / UnitBN2020 / KombiIF) ---
const metric = units.decodeUnits({
    unitOfMeasurementTemperature: 1,
    unitOfMeasurementAirPressure: 1,
    unitOfMeasurementDistance: 1,
    unitOfMeasurementConsumptionFuel: 1,
});
assert.deepStrictEqual(metric, {
    tempUnit: 'C', pressUnit: 'bar', distUnit: 'km', fuelUnit: 'l_100km', powerUnit: 'kw', torqueUnit: 'nm',
});
const imperial = units.decodeUnits({
    unitOfMeasurementTemperature: 2,
    unitOfMeasurementAirPressure: 3,
    unitOfMeasurementDistance: 2,
    unitOfMeasurementConsumptionFuel: 3,
});
assert.deepStrictEqual(imperial, {
    tempUnit: 'F', pressUnit: 'psi', distUnit: 'mi', fuelUnit: 'mpg_us', powerUnit: 'kw', torqueUnit: 'nm',
});
const uk = units.decodeUnits({
    unitOfMeasurementTemperature: 1,
    unitOfMeasurementAirPressure: 3,
    unitOfMeasurementDistance: 2,
    unitOfMeasurementConsumptionFuel: 2,
});
assert.strictEqual(uk.tempUnit, 'C');
assert.strictEqual(uk.pressUnit, 'psi');
assert.strictEqual(uk.distUnit, 'mi');
assert.strictEqual(uk.fuelUnit, 'mpg_uk');
// Fuel unit from KombiIF (string enum) and inferred distance.
const fromBc = units.decodeUnits(null, null, { statusUnitOfMeasurementConsumptionBC: 'VERBRAUCH_IN_MPG_US' });
assert.strictEqual(fromBc.fuelUnit, 'mpg_us');
assert.strictEqual(fromBc.distUnit, 'mi');
assert.strictEqual(fromBc.pressUnit, 'psi');
assert.strictEqual(fromBc.tempUnit, 'F');
// Bytes/enums as strings and kPa pressure.
assert.strictEqual(units.decodeUnits({ unitOfMeasurementAirPressure: 2 }).pressUnit, 'kpa');
assert.strictEqual(units.decodeUnits({ unitOfMeasurementConsumptionFuel: 'KM_L' }).fuelUnit, 'km_l');
// Real P18 strings (from vehicle.json unitsRaw in the field debug bundle).
const p18 = units.decodeUnits({
    language: 'CHINESISCH_SIMPLE',
    unitOfMeasurementTemperature: 'C',
    unitOfMeasurementSpeedometerDigital: 'KILOMETER',
    unitOfMeasurementConsumption: 'L_S_100KM',
    unitOfMeasurementAirPressure: 'BAR',
    unitOfMeasurementPowerSportMode: 'KW',
    unitOfMeasurementTorqueSportMode: 'NM',
}, { unitOfMeasurementMileage: 'KILOMETER' }, {
    statusUnitOfMeasurementConsumptionBC: 'VERBRAUCH_IN_L_S_100KM',
    statusUnitOfMeasurementSpeedBC: 'KM_S_H__KM',
});
assert.deepStrictEqual(p18, {
    tempUnit: 'C', pressUnit: 'bar', distUnit: 'km', fuelUnit: 'l_100km', powerUnit: 'kw', torqueUnit: 'nm',
});
const p18us = units.decodeUnits({
    unitOfMeasurementTemperature: 'FAHRENHEIT',
    unitOfMeasurementSpeedometerDigital: 'MILE',
    unitOfMeasurementConsumption: 'MPG_US',
    unitOfMeasurementAirPressure: 'PSI',
    unitOfMeasurementPowerSportMode: 'PS',
    unitOfMeasurementTorqueSportMode: 'LB_FT',
}, { unitOfMeasurementMileage: 'MILE' }, null);
assert.deepStrictEqual(p18us, {
    tempUnit: 'F', pressUnit: 'psi', distUnit: 'mi', fuelUnit: 'mpg_us', powerUnit: 'ps', torqueUnit: 'lbft',
});
assert.deepStrictEqual(units.decodeUnits(null, null, null), {
    tempUnit: 'C', pressUnit: 'bar', distUnit: 'km', fuelUnit: 'l_100km', powerUnit: 'kw', torqueUnit: 'nm',
});

// --- conversions / formatting ---
assert.deepStrictEqual(units.formatTemp(88, metric), { number: '88', unit: '\u00b0C', text: '88\u00b0C' });
assert.deepStrictEqual(units.formatTemp(88, imperial), { number: '190', unit: '\u00b0F', text: '190\u00b0F' });
assert.strictEqual(units.formatTemp(null, metric).number, '--');
assert.strictEqual(units.formatPressure(2.4, metric, 1).number, '2.4');
assert.strictEqual(units.formatPressure(2.4, metric, 1).unit, 'bar');
assert.strictEqual(units.formatPressure(2.4, imperial, 1).number, '34.8');
assert.strictEqual(units.formatPressure(2.4, imperial, 1).unit, 'psi');
assert.strictEqual(units.formatPressure(2.4, { pressUnit: 'kpa' }, 1).number, '240');
assert.strictEqual(units.formatPressure(2.4, { pressUnit: 'kpa' }, 1).unit, 'kPa');
assert.strictEqual(units.formatPressure(0.58, metric, 2).number, '0.58');
assert.strictEqual(units.formatDistance(58326, metric).number, '58,326');
assert.strictEqual(units.formatDistance(58326, metric).unit, 'km');
assert.strictEqual(units.formatDistance(58326, imperial).number, '36,242');
assert.strictEqual(units.formatDistance(58326, imperial).unit, 'mi');
assert.strictEqual(units.formatDistance(126, imperial).number, '78');
assert.strictEqual(units.formatFuel(7.8, metric).number, '7.8');
assert.strictEqual(units.formatFuel(7.8, metric).unit, 'L/100km');
assert.strictEqual(units.formatFuel(7.8, { fuelUnit: 'mpg_us' }).number, '30.2');
assert.strictEqual(units.formatFuel(7.8, { fuelUnit: 'mpg_us' }).unit, 'MPG');
assert.strictEqual(units.formatFuel(7.8, { fuelUnit: 'mpg_uk' }).number, '36.2');
assert.strictEqual(units.formatFuel(7.8, { fuelUnit: 'mpg_uk' }).unit, 'MPG UK');
assert.strictEqual(units.formatFuel(7.8, { fuelUnit: 'km_l' }).number, '12.8');
assert.strictEqual(units.formatFuel(7.8, { fuelUnit: 'km_l' }).unit, 'km/L');
assert.strictEqual(units.formatFuel(null, metric).number, '--');
assert.strictEqual(units.formatFuel(0, metric).number, '--');
assert.strictEqual(units.formatPower(135, metric).number, '135');
assert.strictEqual(units.formatPower(135, metric).unit, 'kW');
assert.strictEqual(units.formatPower(135, { powerUnit: 'ps' }).number, '184');
assert.strictEqual(units.formatPower(135, { powerUnit: 'hp' }).number, '181');
assert.strictEqual(units.formatTorque(320, metric).number, '320');
assert.strictEqual(units.formatTorque(320, metric).unit, 'N\u00b7m');
assert.strictEqual(units.formatTorque(320, { torqueUnit: 'lbft' }).number, '236');
assert.strictEqual(units.formatTorque(320, { torqueUnit: 'lbft' }).unit, 'lb-ft');
assert.strictEqual(units.formatPower(-20, metric).number, '0');
assert.strictEqual(units.formatTorque(-50, metric).number, '0');
assert.strictEqual(units.formatG(0.15, true), '+0.15');
assert.strictEqual(units.formatG(-0.39, true), '-0.39');
assert.strictEqual(units.formatG(0.001, true), '0.00');
assert.strictEqual(units.formatG(null, true), '--');
assert.strictEqual(units.formatMaxG(0.62), '0.62');
assert.strictEqual(units.formatMaxG(null), '--');

console.log('PASS: head-unit unit decoding and conversions');

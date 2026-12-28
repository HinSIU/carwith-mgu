'use strict';

/**
 * Head-unit unit settings decoding and value formatting for the BC cards.
 *
 * Raw vehicle values are stored in metric units in vehicle.json (degC, bar,
 * km, L/100km, kW, N.m). This module decodes the unit settings published by
 * Vehicle.statusNewCurrentUnitsStatusExt / EnvironmentalInformation.UnitBN2020
 * / KombiIF.statusBordcomputerAverage and converts values for display, so all
 * numbers follow the car's unit settings. Adapted from idrive7-cockpit-plus
 * units.js (GPL-3.0-only); see THIRD_PARTY_NOTICES.md. Node 8 / ES2017.
 */

const KM_PER_MI = 1.609344;
const MI_PER_KM = 0.6213711922;
const PSI_PER_BAR = 14.5037738;
const US_MPG_FACTOR = 235.214583;
const UK_MPG_FACTOR = 282.480936;

const DEFAULTS = {
    tempUnit: 'C',
    pressUnit: 'bar',
    distUnit: 'km',
    fuelUnit: 'l_100km',
    powerUnit: 'kw',
    torqueUnit: 'nm',
};

function norm(value) {
    return value === undefined || value === null ? '' : String(value).trim().toUpperCase();
}

function pick(obj, names) {
    if (!obj || typeof obj !== 'object') return undefined;
    for (let i = 0; i < names.length; i++) {
        if (Object.prototype.hasOwnProperty.call(obj, names[i]) && obj[names[i]] !== undefined && obj[names[i]] !== null) {
            return obj[names[i]];
        }
    }
    return undefined;
}

function applyUnitSource(out, source) {
    if (!source || typeof source !== 'object') return;

    const t = pick(source, ['unitOfMeasurementTemperature', 'temperature']);
    const ts = norm(t);
    if (t === 1 || ts === '1' || /CELSIUS|DEG_?C|^C$/.test(ts)) out.tempUnit = 'C';
    else if (t === 2 || ts === '2' || /FAHRENHEIT|DEG_?F|^F$/.test(ts)) out.tempUnit = 'F';

    const p = pick(source, ['unitOfMeasurementAirPressure', 'pressure', 'unitOfMeasurementPressure']);
    const ps = norm(p);
    if (p === 1 || ps === '1' || /^BAR$/.test(ps)) out.pressUnit = 'bar';
    else if (p === 2 || ps === '2' || /^KPA$/.test(ps)) out.pressUnit = 'kpa';
    else if (p === 3 || ps === '3' || /^PSI$/.test(ps)) out.pressUnit = 'psi';

    // Real P18 signal: unitOfMeasurementSpeedometerDigital ("KILOMETER" /
    // "MILE") and UnitBN2020.unitOfMeasurementMileage ("KILOMETER").
    const d = pick(source, ['unitOfMeasurementDistance', 'distance',
        'statusUnitOfMeasurementDistance', 'distanceUnit',
        'unitOfMeasurementSpeedometerDigital', 'unitOfMeasurementSpeedometerAnalog',
        'unitOfMeasurementSpeedometer', 'unitOfMeasurementMileage']);
    const ds = norm(d);
    if (d === 1 || ds === '1' || /^KM$|KILOMET|^KMH$|KM_?H|KM\/H/.test(ds)) { out.distUnit = 'km'; out.speedUnit = 'kmh'; }
    else if (d === 2 || ds === '2' || /^MI$|MILE|MEILE|MPH/.test(ds)) { out.distUnit = 'mi'; out.speedUnit = 'mph'; }

    const sp = pick(source, ['statusUnitOfMeasurementSpeedBC', 'statusUnitOfMeasurementSpeed', 'speedUnit']);
    const sps = norm(sp);
    if (sps) {
        if (/KM.*H|KPH/.test(sps)) out.speedUnit = 'kmh';
        else if (/MI.*H|MPH/.test(sps)) out.speedUnit = 'mph';
    }

    // P18 strings: unitOfMeasurementConsumption "L_S_100KM" (or
    // "VERBRAUCH_IN_L_S_100KM" from KombiIF.statusBordcomputerAverage).
    const fc = pick(source, ['unitOfMeasurementConsumptionFuel', 'unitOfMeasurementConsumption',
        'statusUnitOfMeasurementConsumptionBC', 'fuelEffUnit']);
    const fcs = norm(fc);
    if (fc === 1 || fcs === '1' || /L[_\s\/-]*S?[_\s\/-]*100|L\/100|L_100KM/.test(fcs)) out.fuelUnit = 'l_100km';
    else if (fc === 2 || fcs === '2' || /MPG[_\s]*UK|VERBRAUCH.*MPG.*UK/.test(fcs)) out.fuelUnit = 'mpg_uk';
    else if (fc === 3 || fcs === '3' || /MPG[_\s]*US|^MPG$|VERBRAUCH.*MPG/.test(fcs)) out.fuelUnit = 'mpg_us';
    else if (fc === 4 || fcs === '4' || /KM[_\s\/]*S?[_\s\/]*L|KM_L|KM\/L/.test(fcs)) out.fuelUnit = 'km_l';

    const pw = pick(source, ['unitOfMeasurementPower', 'unitOfMeasurementPowerOutput', 'powerUnit',
        'unitOfMeasurementPowerSportMode']);
    const pws = norm(pw);
    if (pws) {
        if (/^PS$|PFERDE|^PS_/.test(pws)) out.powerUnit = 'ps';
        else if (/^HP$|HORSEPOWER/.test(pws)) out.powerUnit = 'hp';
        else if (/^KW$|KILOWATT/.test(pws)) out.powerUnit = 'kw';
    }

    const tq = pick(source, ['unitOfMeasurementTorque', 'torqueUnit', 'unitOfMeasurementTorqueSportMode']);
    const tqs = norm(tq);
    if (tqs) {
        if (/LB.*FT|FT.*LB/.test(tqs)) out.torqueUnit = 'lbft';
        else if (/NM|N_?M|NEWTON/.test(tqs)) out.torqueUnit = 'nm';
    }
}

/* Decode car unit settings (raw ext / bn / bc signal objects) into display
 * units. Unknown fields are inferred from the known ones, defaulting metric. */
function decodeUnits(rawExt, rawBn, rawBc) {
    const out = {};
    applyUnitSource(out, rawBn);
    applyUnitSource(out, rawExt);
    applyUnitSource(out, rawBc);

    if (!out.distUnit) {
        if (out.fuelUnit === 'l_100km' || out.fuelUnit === 'km_l' || out.pressUnit === 'bar' ||
            (out.tempUnit === 'C' && out.fuelUnit !== 'mpg_uk')) {
            out.distUnit = 'km';
        } else if (out.fuelUnit === 'mpg_us' || out.fuelUnit === 'mpg_uk' || out.tempUnit === 'F' ||
            out.pressUnit === 'psi' || out.pressUnit === 'kpa') {
            out.distUnit = 'mi';
        }
    }
    if (out.distUnit === 'mi') {
        if (!out.fuelUnit) out.fuelUnit = out.tempUnit === 'C' ? 'mpg_uk' : 'mpg_us';
        if (!out.pressUnit) out.pressUnit = 'psi';
        if (!out.tempUnit) out.tempUnit = out.fuelUnit === 'mpg_uk' ? 'C' : 'F';
    } else {
        if (!out.fuelUnit) out.fuelUnit = 'l_100km';
        if (!out.pressUnit) out.pressUnit = 'bar';
        if (!out.tempUnit) out.tempUnit = 'C';
        out.distUnit = 'km';
    }
    if (!out.powerUnit) out.powerUnit = 'kw';
    if (!out.torqueUnit) out.torqueUnit = 'nm';
    return {
        tempUnit: out.tempUnit,
        pressUnit: out.pressUnit,
        distUnit: out.distUnit,
        fuelUnit: out.fuelUnit,
        powerUnit: out.powerUnit,
        torqueUnit: out.torqueUnit,
    };
}

function normalizeUnits(units) {
    const u = units && typeof units === 'object' ? units : {};
    return {
        tempUnit: u.tempUnit === 'F' ? 'F' : 'C',
        pressUnit: /^(bar|psi|kpa)$/.test(String(u.pressUnit || '')) ? u.pressUnit : 'bar',
        distUnit: u.distUnit === 'mi' ? 'mi' : 'km',
        fuelUnit: /^(l_100km|mpg_us|mpg_uk|km_l)$/.test(String(u.fuelUnit || '')) ? u.fuelUnit : 'l_100km',
        powerUnit: /^(kw|ps|hp)$/.test(String(u.powerUnit || '')) ? u.powerUnit : 'kw',
        torqueUnit: u.torqueUnit === 'lbft' ? 'lbft' : 'nm',
    };
}

function finite(v) {
    return typeof v === 'number' && isFinite(v) ? v : null;
}

function withCommas(text) {
    const parts = String(text).split('.');
    parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return parts.join('.');
}

function formatTemp(degC, units) {
    const u = normalizeUnits(units);
    const c = finite(degC);
    const unit = '\u00b0' + u.tempUnit;
    if (c === null) return { number: '--', unit: unit, text: '--' };
    const value = u.tempUnit === 'F' ? c * 9 / 5 + 32 : c;
    const text = String(Math.round(value));
    return { number: text, unit: unit, text: text + unit };
}

function formatPressure(bar, units, decimals) {
    const u = normalizeUnits(units);
    const d = decimals === undefined ? 1 : decimals;
    const unit = u.pressUnit === 'psi' ? 'psi' : (u.pressUnit === 'kpa' ? 'kPa' : 'bar');
    const v = finite(bar);
    if (v === null) return { number: '--', unit: unit, fraction: 0 };
    let display;
    if (u.pressUnit === 'psi') display = v * PSI_PER_BAR;
    else if (u.pressUnit === 'kpa') display = v * 100;
    else display = v;
    const digits = u.pressUnit === 'kpa' ? 0 : d;
    return { number: display.toFixed(digits), unit: unit, fraction: clamp(v / 6.5, 0, 1) };
}

function formatDistance(km, units) {
    const u = normalizeUnits(units);
    const v = finite(km);
    const unit = u.distUnit === 'mi' ? 'mi' : 'km';
    if (v === null) return { number: '--', unit: unit };
    const display = u.distUnit === 'mi' ? v * MI_PER_KM : v;
    return { number: withCommas(String(Math.round(display))), unit: unit };
}

function formatFuel(l100, units) {
    const u = normalizeUnits(units);
    const labels = { l_100km: 'L/100km', mpg_us: 'MPG', mpg_uk: 'MPG UK', km_l: 'km/L' };
    const unit = labels[u.fuelUnit];
    const v = finite(l100);
    if (v === null || v <= 0) return { number: '--', unit: unit, fraction: 0 };
    let number;
    if (u.fuelUnit === 'km_l') number = (100 / v).toFixed(1);
    else if (u.fuelUnit === 'mpg_us' || u.fuelUnit === 'mpg_uk') {
        const mpg = (u.fuelUnit === 'mpg_uk' ? UK_MPG_FACTOR : US_MPG_FACTOR) / v;
        number = mpg >= 99.5 ? '99+' : mpg.toFixed(1);
    } else number = Math.min(99.9, v).toFixed(1);
    return { number: number, unit: unit, fraction: clamp(v / 20, 0, 1) };
}

function formatPower(kw, units) {
    const u = normalizeUnits(units);
    const v = finite(kw);
    const unit = u.powerUnit === 'ps' ? 'PS' : (u.powerUnit === 'hp' ? 'hp' : 'kW');
    if (v === null) return { number: '--', unit: unit, fraction: 0 };
    const display = u.powerUnit === 'ps' ? v * 1.35962 : (u.powerUnit === 'hp' ? v * 1.34102 : v);
    return { number: String(Math.round(Math.max(0, display))), unit: unit, fraction: clamp(v / 200, 0, 1) };
}

function formatTorque(nm, units) {
    const u = normalizeUnits(units);
    const v = finite(nm);
    const unit = u.torqueUnit === 'lbft' ? 'lb-ft' : 'N\u00b7m';
    if (v === null) return { number: '--', unit: unit, fraction: 0 };
    const display = u.torqueUnit === 'lbft' ? v * 0.737562 : v;
    return { number: String(Math.round(Math.max(0, display))), unit: unit, fraction: clamp(v / 450, 0, 1) };
}

function formatG(value, signed) {
    const v = finite(value);
    if (v === null) return '--';
    if (Math.abs(v) < 0.005) return signed ? '0.00' : '0.00';
    if (signed && v > 0) return '+' + v.toFixed(2);
    return v.toFixed(2);
}

function formatMaxG(value) {
    const v = finite(value);
    return v === null || v < 0 ? '--' : v.toFixed(2);
}

function clamp(v, lo, hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

module.exports = {
    DEFAULTS: DEFAULTS,
    KM_PER_MI: KM_PER_MI,
    MI_PER_KM: MI_PER_KM,
    PSI_PER_BAR: PSI_PER_BAR,
    US_MPG_FACTOR: US_MPG_FACTOR,
    UK_MPG_FACTOR: UK_MPG_FACTOR,
    decodeUnits: decodeUnits,
    normalizeUnits: normalizeUnits,
    formatTemp: formatTemp,
    formatPressure: formatPressure,
    formatDistance: formatDistance,
    formatFuel: formatFuel,
    formatPower: formatPower,
    formatTorque: formatTorque,
    formatG: formatG,
    formatMaxG: formatMaxG,
};

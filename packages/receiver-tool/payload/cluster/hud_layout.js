'use strict';

/**
 * HUD layout constants and pure geometry helpers (world 800x480).
 * Navigation-only in this release: L1/L2/L3 (full) and L1h/L2h/L3h (half).
 * Node 8.16.2 / ES2017 only.
 */

const util = require('./hud_util.js');

const WORLD_W = 800;
const WORLD_H = 480;
const SAFE_BOX = { x: 132, y: 100, w: 544, h: 280 };

// v0.11.4: the full-width road-name banner layer (z=20, 544x38) is removed;
// road name is shown as the unknown-action main copy / 闅忓悗 sub copy instead.
// `then` stays defined (not rendered in this release).
const FULL_LAYERS = {
    main: { x: 408, y: 140, w: 268, h: 240, z: 21 },
    then: { x: 132, y: 140, w: 272, h: 60, z: 22 },
};
const HALF_LAYERS = {
    main_h: { x: 440, y: 212, w: 208, h: 170, z: 21 },
};

const LANE_FULL = {
    x: 14, y: 160, w: 240, h: 50,
    cellW: 40, cellH: 50, maxCells: 6, sepW: 2,
    capsuleW: 36, capsuleH: 48, capsuleR: 10,
};
const LANE_HALF = {
    x: 19, y: 112, w: 170, h: 50,
    cellW: 34, cellH: 50, maxCells: 5, sepW: 1.5,
    capsuleW: 30, capsuleH: 46, capsuleR: 8,
};

const SPECS = {
    'full:L1': {
        profile: 'full', layout: 'L1', layer: 'main', then: true, lanes: LANE_FULL,
        main: { x: 4, y: 4, size: 96 },
        sub: { x: 4, y: 102, size: 48 },
        distance: { x: 260, baseline: 72, size: 52, unitSize: 20, right: 260 },
        action: { x: 134, baseline: 104, size: 22 },
        progress: { x: 134, y: 114, w: 120, h: 4 },
        subCopy: { x: 60, baseline: 146, maxRight: 228 },
    },
    'full:L2': {
        profile: 'full', layout: 'L2', layer: 'main', then: true, lanes: null,
        main: { x: 4, y: 42, size: 104 },
        sub: { x: 4, y: 150, size: 52 },
        distance: { x: 260, baseline: 122, size: 60, unitSize: 22, right: 260 },
        action: { x: 134, baseline: 158, size: 24 },
        progress: { x: 134, y: 170, w: 126, h: 4 },
        subCopy: { x: 64, baseline: 218, maxRight: 240 },
    },
    'full:L3': {
        profile: 'full', layout: 'L3', layer: 'main', then: false, lanes: null,
        main: { x: 4, y: 52, size: 128 },
        sub: null,
        distance: { x: 260, baseline: 118, size: 64, unitSize: 24, right: 260 },
        action: null,
        progress: null,
        subCopy: null,
    },
    'half:L1h': {
        profile: 'half', layout: 'L1h', layer: 'main_h', then: false, lanes: LANE_HALF,
        header: { x: 4, baseline: 16, size: 16 },
        main: { x: 4, y: 20, size: 84 },
        sub: null,
        distance: { x: 204, baseline: 62, size: 44, unitSize: 18, right: 204 },
        action: { x: 96, baseline: 88, size: 20 },
        progress: { x: 96, y: 96, w: 100, h: 4 },
        subCopy: null,
    },
    'half:L2h': {
        profile: 'half', layout: 'L2h', layer: 'main_h', then: false, lanes: null,
        header: { x: 4, baseline: 16, size: 16 },
        main: { x: 8, y: 34, size: 92 },
        sub: null,
        distance: { x: 204, baseline: 76, size: 48, unitSize: 20, right: 204 },
        action: { x: 104, baseline: 104, size: 22 },
        progress: { x: 104, y: 112, w: 100, h: 4 },
        subCopy: null,
    },
    'half:L3h': {
        profile: 'half', layout: 'L3h', layer: 'main_h', then: false, lanes: null,
        header: null,
        main: { x: 8, y: 40, size: 96 },
        sub: null,
        distance: { x: 196, baseline: 76, size: 48, unitSize: 20, right: 196 },
        action: null,
        progress: null,
        subCopy: null,
    },
};

function resolveProfile(displayProfile) {
    if (displayProfile === 'full') return 'full';
    if (displayProfile === 'half') return 'half';
    return 'full'; // auto -> full
}

function profileSource(displayProfile) {
    if (displayProfile === 'full') return 'manual-full';
    if (displayProfile === 'half') return 'manual-half';
    return 'auto-full';
}

function specFor(profile, layout) {
    return SPECS[profile + ':' + layout] || null;
}

/**
 * Choose L1/L2/L3 (full) or L1h/L2h/L3h (half).
 * lanesValid -> L1/L1h; otherwise roadName or hint -> L2/L2h; else L3/L3h.
 */
function selectLayout(profile, lanesValid, hasRoadOrHint) {
    if (profile === 'half') return lanesValid ? 'L1h' : (hasRoadOrHint ? 'L2h' : 'L3h');
    return lanesValid ? 'L1' : (hasRoadOrHint ? 'L2' : 'L3');
}

function layerRect(profile, layerName) {
    const set = profile === 'half' ? HALF_LAYERS : FULL_LAYERS;
    return set[layerName] || null;
}

/**
 * Format a distance in metres:
 *   >=10000 -> integer km; 1000..9999 -> one decimal km; 100..999 -> 10 m steps
 *   (1..99 -> integer m; 0 -> '0 m'). 999<->1000 hysteresis: once displaying km,
 *   fall back to metres only when the distance drops below 990.
 * prevInfo is the previous returned object (or {km:true/false}). Returns
 * {number, unit, text, km, meters} or null.
 */
function formatDistance(meters, prevInfo) {
    if (meters === null || meters === undefined || typeof meters === 'boolean') return null;
    const m = Number(meters);
    if (!isFinite(m) || m < 0) return null;
    let km = !!(prevInfo && prevInfo.km);
    if (km && m < 990) km = false;
    if (!km && m >= 1000) km = true;
    if (km) {
        const number = m >= 10000 ? String(Math.round(m / 1000)) : (m / 1000).toFixed(1);
        return { number: number, unit: 'km', text: number + ' km', km: true, meters: m };
    }
    let val;
    if (m >= 100) val = Math.min(990, Math.round(m / 10) * 10);
    else if (m >= 1) val = Math.round(m);
    else val = 0;
    const number = String(val);
    return { number: number, unit: 'm', text: number + ' m', km: false, meters: m };
}

/* Progress quantised to 1/64: returns integer 0..64. */
function progressQ(distanceMeters, totalMeters) {
    if (distanceMeters === null || distanceMeters === undefined || totalMeters === null || totalMeters === undefined) return 0;
    const d = Number(distanceMeters), t = Number(totalMeters);
    if (!isFinite(d) || !isFinite(t) || d < 0 || t <= 0) return 0;
    return Math.round(util.clamp(d / t, 0, 1) * 64);
}

function progressFraction(q) {
    const v = Number(q);
    if (!isFinite(v)) return 0;
    return util.clamp(Math.round(v), 0, 64) / 64;
}

module.exports = {
    WORLD_W: WORLD_W,
    WORLD_H: WORLD_H,
    SAFE_BOX: SAFE_BOX,
    FULL_LAYERS: FULL_LAYERS,
    HALF_LAYERS: HALF_LAYERS,
    LANE_FULL: LANE_FULL,
    LANE_HALF: LANE_HALF,
    SPECS: SPECS,
    resolveProfile: resolveProfile,
    profileSource: profileSource,
    specFor: specFor,
    selectLayout: selectLayout,
    layerRect: layerRect,
    formatDistance: formatDistance,
    progressQ: progressQ,
    progressFraction: progressFraction,
};

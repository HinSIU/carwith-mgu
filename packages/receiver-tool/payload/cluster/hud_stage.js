'use strict';

/**
 * HUD maneuver stage machine (pure functions, no file I/O).
 *
 * Split kinds start in `approach` (straight preview + goal hint) and latch to
 * `action` once distance <= threshold; they revert to approach only after two
 * consecutive new samples above threshold+hysteresis and dwell has elapsed.
 * Non-split kinds (straight, keep_*, destination, unknown) are single-stage
 * (`action`). The evaluation only runs when nav.timestamp changes.
 *
 * Node 8.16.2 / ES2017 only.
 */

const util = require('./hud_util.js');
const layout = require('./hud_layout.js');

const DEFAULT_TUNING = {
    T: 18,
    MIN: 300,
    MAX: 800,
    fallback: 500,
    hysteresis: 50,
    dwell: 150,
    transition: 0,
    speedFresh: 3000,
    speedCacheMs: 3000,
    splitUnknown: true,
    unknownApproachText: '前往',
};

const KIND_WHITELIST = [
    'straight', 'slight_left', 'slight_right', 'left', 'right', 'sharp_left', 'sharp_right',
    'uturn_left', 'uturn_right', 'keep_left', 'keep_right', 'roundabout', 'ramp_right', 'ramp_left',
    'merge', 'fork', 'fork_left', 'destination', 'unknown',
];

// v0.11.5 built-in code mappings. Only modifier 1 (straight) is mapped; unknown
// codes (2/3/11...) keep the unknown-split behaviour and must not be guessed.
const DEFAULT_CODES = {
    '1': { kind: 'straight', label: '直行' },
};

const DEFAULT_KINDS = {
    straight: { label: '直行', split: false },
    slight_left: { label: '稍左', split: true },
    slight_right: { label: '稍右', split: true },
    left: { label: '左转', split: true },
    right: { label: '右转', split: true },
    sharp_left: { label: '急左', split: true },
    sharp_right: { label: '急右', split: true },
    uturn_left: { label: '掉头', split: true },
    uturn_right: { label: '掉头右', split: true },
    keep_left: { label: '靠左', split: false },
    keep_right: { label: '靠右', split: false },
    roundabout: { label: '环岛', split: true },
    ramp_right: { label: '驶出匝道(右)', split: true },
    ramp_left: { label: '驶出匝道(左)', split: true },
    merge: { label: '合流', split: true },
    fork: { label: '分叉', split: true },
    fork_left: { label: '分叉(左)', split: true },
    destination: { label: '到达目的地', split: false },
    unknown: { label: '前方路口', split: false },
};

function clone(v) { return JSON.parse(JSON.stringify(v)); }

function normalizeMap(raw) {
    const map = {
        version: 1,
        defaultKind: 'unknown',
        kinds: clone(DEFAULT_KINDS),
        codes: clone(DEFAULT_CODES),
    };
    if (raw && typeof raw === 'object') {
        if (typeof raw.defaultKind === 'string' && KIND_WHITELIST.indexOf(raw.defaultKind) >= 0) map.defaultKind = raw.defaultKind;
        if (raw.kinds && typeof raw.kinds === 'object') {
            const keys = Object.keys(raw.kinds);
            for (let i = 0; i < keys.length; i++) {
                const k = keys[i];
                if (KIND_WHITELIST.indexOf(k) < 0) continue;
                const item = raw.kinds[k];
                if (!item || typeof item !== 'object') continue;
                const label = typeof item.label === 'string' && item.label.length > 0 && item.label.length <= 8 ? item.label : map.kinds[k].label;
                const split = typeof item.split === 'boolean' ? item.split : map.kinds[k].split;
                map.kinds[k] = { label: label, split: split };
            }
        }
        if (raw.codes && typeof raw.codes === 'object' && !Array.isArray(raw.codes)) {
            // Built-in DEFAULT_CODES is the base; map/override codes win.
            const keys = Object.keys(raw.codes);
            for (let i = 0; i < keys.length; i++) map.codes[keys[i]] = clone(raw.codes[keys[i]]);
        }
    }
    // modifier 1 -> straight is always present (merged when missing).
    if (!map.codes['1']) map.codes['1'] = clone(DEFAULT_CODES['1']);
    return map;
}

const DEFAULT_MAP = normalizeMap(null);

/* Validate an override object; any invalid entry rejects the whole override. */
function mergeManeuverMap(base, override) {
    const map = normalizeMap(base);
    if (override === null || override === undefined) return map;
    if (typeof override !== 'object' || Array.isArray(override)) return map;
    let valid = true;
    const out = clone(map);
    if (override.codes !== undefined) {
        if (!override.codes || typeof override.codes !== 'object' || Array.isArray(override.codes)) {
            valid = false;
        } else {
            const keys = Object.keys(override.codes);
            for (let i = 0; i < keys.length; i++) {
                const raw = override.codes[keys[i]];
                let entry;
                if (typeof raw === 'string') {
                    entry = { kind: raw };
                } else if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
                    entry = raw;
                } else {
                    valid = false; break;
                }
                if (typeof entry.kind !== 'string' || KIND_WHITELIST.indexOf(entry.kind) < 0) { valid = false; break; }
                if (entry.label !== undefined && (typeof entry.label !== 'string' || entry.label.length < 1 || entry.label.length > 8)) { valid = false; break; }
                if (entry.split !== undefined && typeof entry.split !== 'boolean') { valid = false; break; }
                out.codes[keys[i]] = { kind: entry.kind };
                if (entry.label !== undefined) out.codes[keys[i]].label = entry.label;
                if (entry.split !== undefined) out.codes[keys[i]].split = entry.split;
            }
        }
    }
    if (valid && override.kinds !== undefined) {
        if (!override.kinds || typeof override.kinds !== 'object' || Array.isArray(override.kinds)) {
            valid = false;
        } else {
            const keys = Object.keys(override.kinds);
            for (let i = 0; i < keys.length; i++) {
                const k = keys[i];
                const item = override.kinds[k];
                if (KIND_WHITELIST.indexOf(k) < 0 || !item || typeof item !== 'object' || Array.isArray(item)) { valid = false; break; }
                let next = out.kinds[k];
                if (item.label !== undefined) {
                    if (typeof item.label !== 'string' || item.label.length < 1 || item.label.length > 8) { valid = false; break; }
                    next = { label: item.label, split: next.split };
                }
                if (item.split !== undefined) {
                    if (typeof item.split !== 'boolean') { valid = false; break; }
                    next = { label: next.label, split: item.split };
                }
                out.kinds[k] = next;
            }
        }
    }
    if (!valid) return map; // illegal override: ignore whole, keep built-in
    return out;
}

function normalizeTuning(raw) {
    const t = Object.assign({}, DEFAULT_TUNING);
    if (!raw || typeof raw !== 'object') return t;
    const num = function (key, lo, hi) {
        const v = raw[key];
        if (typeof v === 'number' && isFinite(v)) t[key] = util.clamp(v, lo, hi);
    };
    num('T', 8, 30);
    num('MIN', 100, 1000);
    num('MAX', 300, 1500);
    if (t.MAX < t.MIN) t.MAX = t.MIN;
    num('fallback', 100, 1500);
    num('hysteresis', 0, 150);
    num('dwell', 0, 2000);
    num('speedFresh', 1000, 10000);
    // speedCacheMs defaults to speedFresh (not the old 10 s window)
    if (typeof raw.speedCacheMs === 'number' && isFinite(raw.speedCacheMs)) {
        t.speedCacheMs = util.clamp(raw.speedCacheMs, 0, 10000);
    } else {
        t.speedCacheMs = t.speedFresh;
    }
    if (typeof raw.splitUnknown === 'boolean') t.splitUnknown = raw.splitUnknown;
    if (typeof raw.unknownApproachText === 'string' && raw.unknownApproachText.length >= 1 && raw.unknownApproachText.length <= 4) {
        t.unknownApproachText = raw.unknownApproachText;
    }
    if (raw.transition === 0 || (typeof raw.transition === 'number' && raw.transition >= 150 && raw.transition <= 300)) {
        t.transition = raw.transition;
    }
    return t;
}

function kindEntry(map, code) {
    const m = map && map.kinds ? map : DEFAULT_MAP;
    if (code === null || code === undefined) return { kind: m.defaultKind || 'unknown', override: null };
    const raw = m.codes ? m.codes[String(code)] : null;
    if (!raw) return { kind: m.defaultKind || 'unknown', override: null };
    if (typeof raw === 'string') return { kind: KIND_WHITELIST.indexOf(raw) >= 0 ? raw : (m.defaultKind || 'unknown'), override: null };
    if (typeof raw === 'object' && KIND_WHITELIST.indexOf(raw.kind) >= 0) return { kind: raw.kind, override: raw };
    return { kind: m.defaultKind || 'unknown', override: null };
}

function kindForCode(code, map) {
    return kindEntry(map, code).kind;
}

function labelForKind(kind, map, code) {
    const m = map && map.kinds ? map : DEFAULT_MAP;
    const entry = code !== undefined ? kindEntry(m, code) : { kind: kind, override: null };
    if (entry.override && typeof entry.override.label === 'string' && entry.override.label.length > 0) return entry.override.label;
    const item = m.kinds[kind];
    return item && item.label ? item.label : '前方路口';
}

function isSplitKind(kind, map) {
    const m = map && map.kinds ? map : DEFAULT_MAP;
    const item = m.kinds[kind];
    return !!(item && item.split);
}

function splitForCode(code, kind, map) {
    const entry = kindEntry(map, code);
    if (entry.override && typeof entry.override.split === 'boolean') return entry.override.split;
    return isSplitKind(kind, map);
}

function computeThreshold(speedKmh, tuning) {
    const t = tuning || DEFAULT_TUNING;
    const raw = speedKmh / 3.6 * t.T;
    const clamped = util.clamp(raw, t.MIN, t.MAX);
    const threshold = Math.round(clamped / 10) * 10;
    return { raw: raw, clamped: clamped, threshold: threshold };
}

function resolveSpeed(state, vehicle, now, tuning) {
    const v = vehicle && typeof vehicle === 'object' ? vehicle : null;
    const speed = v ? Number(v.speedKmh) : NaN;
    const updated = v ? Number(v.updatedAt) : NaN;
    const fresh = v && typeof v.speedKmh === 'number' && isFinite(speed) && speed >= 0 &&
        isFinite(updated) && now - updated >= 0 && now - updated <= tuning.speedFresh;
    if (fresh) {
        state.speedCache = { value: speed, at: now };
        return { speedKmh: speed, source: 'vehicle' };
    }
    const cache = state.speedCache;
    const cacheMs = typeof tuning.speedCacheMs === 'number' && isFinite(tuning.speedCacheMs)
        ? tuning.speedCacheMs : tuning.speedFresh;
    if (cache && cacheMs > 0 && typeof cache.value === 'number' && isFinite(cache.value) &&
        now - cache.at >= 0 && now - cache.at <= cacheMs) {
        return { speedKmh: cache.value, source: 'cache' };
    }
    return { speedKmh: null, source: 'fallback' };
}

// Road-name placeholders emitted by the navigation source that must never be
// shown as a real road name (v0.11.4: 主文案改为有效路名，“无名道路/目的地”不显示).
const ROAD_PLACEHOLDERS = ['无名道路', '目的地'];
const ROAD_NAME_MAX_CHARS = 16;

/* Return the displayable road name, or '' when empty / placeholder; >16 chars truncated. */
function validRoadName(name) {
    if (typeof name !== 'string') return '';
    const trimmed = name.trim();
    if (!trimmed) return '';
    if (ROAD_PLACEHOLDERS.indexOf(trimmed) >= 0) return '';
    const chars = Array.from(trimmed);
    if (chars.length > ROAD_NAME_MAX_CHARS) return chars.slice(0, ROAD_NAME_MAX_CHARS).join('');
    return trimmed;
}

function createStageState() {
    return {
        initialized: false,
        lastNavTimestamp: null,
        maneuverKey: '',
        stage: 'approach',
        kind: 'unknown',
        split: false,
        label: '前方路口',
        displayLabel: '',
        roadNameValid: '',
        latched: false,
        aboveCount: 0,
        lastStageChangeAt: 0,
        stageChangedAt: 0,
        stageReason: '',
        distanceAtSwitchM: null,
        thresholdM: DEFAULT_TUNING.fallback,
        thresholdRawM: 0,
        speedKmh: null,
        speedSource: 'fallback',
        speedCache: null,
        distanceInfo: null,
        goalHint: null,
        goalHintEnabled: true,
        then: null,
        hintSource: '',
        hintText: '',
        displayKind: 'unknown',
        variant: 'action',
        tuning: Object.assign({}, DEFAULT_TUNING),
        splitSource: '',
        unknownSplit: false,
        rawSegmentTotal: null,
        rawRoadName: '',
        roadNameEffective: '',
        roadCand: '',
        roadCandCount: 0,
        effectiveTotal: null,
        keyBase: '',
    };
}

function isBlankRoadName(name) {
    if (!name) return true;
    const trimmed = typeof name === 'string' ? name.trim() : '';
    return !trimmed || ROAD_PLACEHOLDERS.indexOf(trimmed) >= 0;
}

function validMeters(v) {
    return typeof v === 'number' && isFinite(v) && v >= 0;
}

function resetStageState(state) {
    const fresh = createStageState();
    // Speed cache may survive across nav sessions (vehicle speed is global).
    if (state && state.speedCache) fresh.speedCache = { value: state.speedCache.value, at: state.speedCache.at };
    return fresh;
}

function stepStage(prevState, input, nowMs) {
    const now = Number(nowMs) || 0;
    const inputObj = input || {};
    const tuning = normalizeTuning(inputObj.tuning);
    const map = normalizeMap(inputObj.map);
    const nav = inputObj.nav;
    const st = prevState ? clone(prevState) : createStageState();
    if (!st.speedCache) st.speedCache = null;
    st.tuning = tuning;
    const speed = resolveSpeed(st, inputObj.vehicle, now, tuning);
    st.speedKmh = speed.speedKmh;
    st.speedSource = speed.source;
    if (speed.source === 'fallback') {
        st.thresholdM = tuning.fallback;
        st.thresholdRawM = tuning.fallback;
    } else {
        const th = computeThreshold(speed.speedKmh, tuning);
        st.thresholdRawM = Math.round(th.clamped);
        st.thresholdM = th.threshold;
    }

    if (!nav || nav.active !== true || !nav.maneuver) {
        const fresh = resetStageState(st);
        fresh.tuning = tuning;
        fresh.speedKmh = st.speedKmh;
        fresh.speedSource = st.speedSource;
        fresh.thresholdM = st.thresholdM;
        fresh.thresholdRawM = st.thresholdRawM;
        return Object.assign(fresh, {
            distanceMeters: null, distanceText: null, distanceUnit: '', progressQ: 0,
            goalHint: null, then: null, hintSource: '', hintText: '', navTimestamp: 0,
        });
    }

    const actionCode = Number(nav.maneuver.actionCode);
    const modifierCode = nav.maneuver.modifierCode === undefined ? null : nav.maneuver.modifierCode;
    const rawRoadName = typeof nav.roadName === 'string' ? nav.roadName : '';
    const rawSegmentTotal = nav.segmentTotalMeters === undefined ? null : nav.segmentTotalMeters;
    const navTimestamp = Number(nav.timestamp);
    const hudGoalHint = inputObj.hudGoalHint === false ? false : true;
    st.goalHintEnabled = hudGoalHint;
    st.rawRoadName = rawRoadName;
    st.rawSegmentTotal = rawSegmentTotal;

    // ---- stabilization (roadName + segmentTotal smoothing) ----
    // Raw jitter (无名道路 / empty roadName, total 0<->N) must not change the
    // maneuverKey and re-initialise the stage machine.
    const newSample = !st.initialized || navTimestamp !== st.lastNavTimestamp;
    let effectiveRoad = typeof st.roadNameEffective === 'string' ? st.roadNameEffective : '';
    let effectiveTotal = st.effectiveTotal === undefined ? null : st.effectiveTotal;
    if (!st.initialized) {
        effectiveRoad = isBlankRoadName(rawRoadName) ? '' : rawRoadName;
        effectiveTotal = validMeters(rawSegmentTotal) ? rawSegmentTotal : null;
        st.roadCand = '';
        st.roadCandCount = 0;
    } else if (newSample) {
        if (validMeters(rawSegmentTotal)) {
            if (rawSegmentTotal === 0 && validMeters(effectiveTotal) && effectiveTotal > 0) {
                // keep previous non-zero total (0 is a transient CarWith glitch)
            } else {
                effectiveTotal = rawSegmentTotal;
            }
        }
    }
    const normalizedTotal = validMeters(effectiveTotal) ? String(effectiveTotal) : '';
    const baseKey = (actionCode === 1) ? 'new' : [modifierCode, normalizedTotal].join(':');
    const newManeuver = !st.initialized || baseKey !== (st.keyBase || '');
    if (!st.initialized) {
        // already initialised above
    } else if (newManeuver) {
        // modifier/total/action changed -> new maneuver: take raw road as-is
        effectiveRoad = isBlankRoadName(rawRoadName) ? '' : rawRoadName;
        st.roadCand = '';
        st.roadCandCount = 0;
    } else if (newSample) {
        if (isBlankRoadName(rawRoadName)) {
            // blank / 无名道路 never overwrites a concrete accepted road name
            if (st.roadCand) { st.roadCand = ''; st.roadCandCount = 0; }
        } else if (rawRoadName === effectiveRoad) {
            st.roadCand = '';
            st.roadCandCount = 0;
        } else if (!effectiveRoad) {
            effectiveRoad = rawRoadName;
            st.roadCand = '';
            st.roadCandCount = 0;
        } else {
            if (st.roadCand === rawRoadName) st.roadCandCount = (st.roadCandCount || 0) + 1;
            else { st.roadCand = rawRoadName; st.roadCandCount = 1; }
            if (st.roadCandCount >= 2) {
                effectiveRoad = rawRoadName;
                st.roadCand = '';
                st.roadCandCount = 0;
            }
        }
    }
    st.roadNameEffective = effectiveRoad;
    // stabilized value wins; raw value only as fallback when the stabilized one
    // is empty/invalid (first sample already flows through effectiveRoad).
    const roadNameValid = validRoadName(effectiveRoad) || validRoadName(rawRoadName);
    st.roadNameValid = roadNameValid;
    st.effectiveTotal = effectiveTotal;
    st.keyBase = baseKey;
    const maneuverKey = (actionCode === 1)
        ? 'new'
        : [modifierCode, normalizedTotal, effectiveRoad].join(':');

    if (!st.initialized || st.maneuverKey !== maneuverKey) {
        const rawMapping = map && map.codes ? map.codes[String(modifierCode)] : null;
        const mapped = rawMapping !== null && rawMapping !== undefined;
        const entry = kindEntry(map, modifierCode);
        const kind = entry.kind;
        let split = splitForCode(modifierCode, kind, map);
        let splitSource = 'mapped';
        let unknownSplit = false;
        if (!mapped || kind === 'unknown') {
            if (tuning.splitUnknown && modifierCode !== null && modifierCode !== undefined &&
                (actionCode === 1 || actionCode === 2)) {
                split = true;
                unknownSplit = true;
                splitSource = 'unknown_split';
            } else {
                split = false;
                splitSource = 'unknown_no_split';
            }
        }
        st.initialized = true;
        st.maneuverKey = maneuverKey;
        st.lastNavTimestamp = navTimestamp;
        st.kind = kind;
        st.split = split;
        st.splitSource = splitSource;
        st.unknownSplit = unknownSplit;
        st.label = labelForKind(kind, map, modifierCode);
        st.stage = split ? 'approach' : 'action';
        st.latched = false;
        st.aboveCount = 0;
        st.lastStageChangeAt = -1e15; // initialisation is not a stage switch (no dwell on the first evaluation)
        st.stageChangedAt = now;
        st.distanceAtSwitchM = null;
        if (split) {
            st.stageReason = unknownSplit ? 'unknown_split_init_approach' : 'init_approach';
        } else {
            st.stageReason = kind === 'unknown' ? 'unknown_no_split' : 'no_split_action';
        }
        st.distanceInfo = null;
        if (split) {
            const rawInitD = nav.distanceToManeuverMeters;
            const initD = (typeof rawInitD === 'number' && isFinite(rawInitD) && rawInitD >= 0) ? rawInitD : null;
            if (initD !== null && initD <= st.thresholdM) {
                st.stage = 'action';
                st.latched = true;
                st.lastStageChangeAt = now;
                st.distanceAtSwitchM = initD;
                st.stageReason = unknownSplit ? 'unknown_split_init_action' : 'init_action';
            }
        }
    } else if (navTimestamp !== st.lastNavTimestamp) {
        st.lastNavTimestamp = navTimestamp;
        const rawD = nav.distanceToManeuverMeters;
        const d = (typeof rawD === 'number' && isFinite(rawD) && rawD >= 0) ? rawD : null;
        if (st.split) {
            if (d === null) {
                st.stageReason = 'distance_null';
            } else if (st.stage === 'approach') {
                if (d <= st.thresholdM) {
                    if (now - st.lastStageChangeAt >= tuning.dwell) {
                        st.stage = 'action';
                        st.latched = true;
                        st.aboveCount = 0;
                        st.lastStageChangeAt = now;
                        st.stageChangedAt = now;
                        st.distanceAtSwitchM = d;
                        st.stageReason = 'approach_to_action';
                    } else {
                        st.stageReason = 'dwell_hold';
                    }
                } else {
                    st.stageReason = 'approach_wait';
                }
            } else {
                if (d > st.thresholdM + tuning.hysteresis) {
                    st.aboveCount++;
                    if (st.aboveCount >= 2 && now - st.lastStageChangeAt >= tuning.dwell) {
                        st.stage = 'approach';
                        st.latched = false;
                        st.aboveCount = 0;
                        st.lastStageChangeAt = now;
                        st.stageChangedAt = now;
                        st.distanceAtSwitchM = d;
                        st.stageReason = 'action_to_approach';
                    } else if (st.aboveCount >= 2) {
                        st.stageReason = 'dwell_hold';
                    } else {
                        st.stageReason = 'revert_pending';
                    }
                } else {
                    st.aboveCount = 0;
                    st.stageReason = 'action_latched';
                }
            }
        } else {
            st.stage = 'action';
            st.stageReason = st.kind === 'unknown' ? 'unknown_no_split' : 'no_split_action';
        }
    }

    // Derived outputs for the current navigation sample.
    const rawD = nav.distanceToManeuverMeters;
    const distanceMeters = (typeof rawD === 'number' && isFinite(rawD) && rawD >= 0) ? rawD : null;
    if (distanceMeters === null) {
        st.distanceInfo = null;
    } else {
        st.distanceInfo = layout.formatDistance(distanceMeters, st.distanceInfo);
    }
    st.displayKind = st.stage === 'approach' ? 'straight' : st.kind;
    st.variant = st.stage === 'approach' ? 'approach' : 'action';
    st.then = null;
    // v0.11.4 display label: approach -> 直行; known action -> kind label;
    // unknown action -> valid road name, else fallback 前方路口.
    if (st.stage === 'approach') {
        st.displayLabel = labelForKind('straight', map);
    } else if (st.kind !== 'unknown') {
        st.displayLabel = st.label || '';
    } else {
        st.displayLabel = roadNameValid || labelForKind('unknown', map);
    }
    if (st.stage === 'approach' && hudGoalHint && (st.kind !== 'unknown' || st.unknownSplit)) {
        const hintLabel = st.kind === 'unknown' ? tuning.unknownApproachText : st.label;
        st.goalHint = {
            kind: st.kind,
            l0: st.kind === 'unknown',
            actionCode: actionCode,
            modifierCode: modifierCode,
            text: hintLabel,
            distanceMeters: distanceMeters,
            roadName: roadNameValid || '',
        };
    } else {
        st.goalHint = null;
    }
    if (st.then) {
        st.hintSource = 'then';
        st.hintText = st.then.text || '';
    } else if (st.goalHint) {
        st.hintSource = 'goalHint';
        // 随后 副文案优先显示路名（不显示距离）；路名无效才回退原距离逻辑。
        const goalRoad = validRoadName(st.goalHint.roadName);
        if (goalRoad) {
            st.hintText = ('随后 ' + st.goalHint.text + ' ' + goalRoad).trim();
        } else {
            const distText = st.distanceInfo ? st.distanceInfo.text : '';
            st.hintText = ('随后 ' + st.goalHint.text + (distText ? ' ' + distText : '')).trim();
        }
    } else if (st.roadNameValid) {
        st.hintSource = 'roadName';
        st.hintText = st.roadNameValid;
    } else {
        st.hintSource = '';
        st.hintText = '';
    }
    st.distanceMeters = distanceMeters;
    st.distanceText = st.distanceInfo ? st.distanceInfo.number : null;
    st.distanceUnit = st.distanceInfo ? st.distanceInfo.unit : '';
    st.progressQ = layout.progressQ(distanceMeters, effectiveTotal);
    st.navTimestamp = navTimestamp;
    return st;
}

module.exports = {
    DEFAULT_TUNING: DEFAULT_TUNING,
    KIND_WHITELIST: KIND_WHITELIST,
    DEFAULT_KINDS: DEFAULT_KINDS,
    DEFAULT_CODES: DEFAULT_CODES,
    ROAD_PLACEHOLDERS: ROAD_PLACEHOLDERS,
    ROAD_NAME_MAX_CHARS: ROAD_NAME_MAX_CHARS,
    validRoadName: validRoadName,
    normalizeMap: normalizeMap,
    mergeManeuverMap: mergeManeuverMap,
    normalizeTuning: normalizeTuning,
    kindForCode: kindForCode,
    labelForKind: labelForKind,
    isSplitKind: isSplitKind,
    splitForCode: splitForCode,
    computeThreshold: computeThreshold,
    createStageState: createStageState,
    resetStageState: resetStageState,
    stepStage: stepStage,
};

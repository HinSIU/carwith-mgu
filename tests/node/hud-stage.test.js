'use strict';

// Phase 2: pure stage machine tests (no file I/O, deterministic clock).

const assert = require('assert');
const fs = require('fs');
const path = require('path');

const CLUSTER = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster');
const stageMod = require(path.join(CLUSTER, 'hud_stage.js'));
const baseMap = JSON.parse(fs.readFileSync(path.join(CLUSTER, 'hud_maneuver_map.json'), 'utf8'));
const map = stageMod.mergeManeuverMap(baseMap, { codes: { '1': 'straight', '5': 'left', '6': 'right', '10': 'keep_left', '12': 'roundabout', '16': 'destination' } });

function navOf(o) {
    return Object.assign({
        active: true, stale: false, timestamp: 1000,
        maneuver: { actionCode: 2, modifierCode: 5, roundaboutExit: 0 },
        distanceToManeuverMeters: 2000,
        segmentTotalMeters: 3700,
        roadName: '东平大道',
    }, o || {});
}

function veh(speed, updatedAt) {
    return { speedKmh: speed, updatedAt: updatedAt };
}

/* ---------- tuning / map ---------- */
assert.deepStrictEqual(stageMod.DEFAULT_TUNING, {
    T: 18, MIN: 300, MAX: 800, fallback: 500, hysteresis: 50, dwell: 150, transition: 0, speedFresh: 3000,
    speedCacheMs: 3000, splitUnknown: true, unknownApproachText: '前往',
});
assert.deepStrictEqual(stageMod.normalizeTuning(null), stageMod.DEFAULT_TUNING);
const tuned = stageMod.normalizeTuning({ T: 20, MIN: 100, MAX: 900, fallback: 450, hysteresis: 30, dwell: 200, transition: 150, speedFresh: 5000, requireStatus: false, unknown: 1 });
assert.strictEqual(tuned.T, 20);
assert.strictEqual(tuned.MAX, 900);
assert.strictEqual(tuned.fallback, 450);
assert.strictEqual(tuned.transition, 150);
assert.strictEqual(tuned.speedFresh, 5000);
assert.strictEqual(tuned.speedCacheMs, 5000, 'speedCacheMs defaults to speedFresh');
assert.strictEqual(tuned.splitUnknown, true, 'splitUnknown defaults true');
assert.strictEqual(tuned.unknownApproachText, '前往');
const tuned2 = stageMod.normalizeTuning({ splitUnknown: false, unknownApproachText: '前往前方路口', speedCacheMs: 99999 });
assert.strictEqual(tuned2.splitUnknown, false);
assert.strictEqual(tuned2.unknownApproachText, '前往', 'unknownApproachText >4 chars ignored -> default');
assert.strictEqual(tuned2.speedCacheMs, 10000, 'speedCacheMs clamped 0..10000');
assert.strictEqual(stageMod.normalizeTuning({ unknownApproachText: '直行', speedCacheMs: 0 }).unknownApproachText, '直行');
assert.strictEqual(stageMod.normalizeTuning({ speedCacheMs: 0 }).speedCacheMs, 0);
// default split is capped by MIN/MAX and speed thresholds (0->300, 120->600, 160->800, missing->500)
assert.strictEqual(stageMod.computeThreshold(0, stageMod.DEFAULT_TUNING).threshold, 300);
assert.strictEqual(stageMod.computeThreshold(120, stageMod.DEFAULT_TUNING).threshold, 600);
assert.strictEqual(stageMod.computeThreshold(160, stageMod.DEFAULT_TUNING).threshold, 800);
assert.strictEqual(stageMod.normalizeTuning({ MAX: 200 }).MAX, 300, 'MAX clamped to >=300');
assert.strictEqual(stageMod.normalizeTuning({ T: 999 }).T, 30, 'T clamped');
assert.strictEqual(stageMod.normalizeTuning({ MIN: 800, MAX: 500 }).MAX >= stageMod.normalizeTuning({ MIN: 800, MAX: 500 }).MIN, true);
assert.strictEqual(stageMod.normalizeTuning({ transition: 100 }).transition, 0, 'transition only 0 or 150..300');

// v0.11.5 default map: only modifier 1 (straight) is built in; 3/11 stay unknown
assert.deepStrictEqual(Object.keys(stageMod.normalizeMap(baseMap).codes), ['1']);
assert.deepStrictEqual(stageMod.normalizeMap(null).codes, { '1': { kind: 'straight', label: '直行' } });
assert.deepStrictEqual(stageMod.DEFAULT_CODES, { '1': { kind: 'straight', label: '直行' } });
assert.strictEqual(stageMod.kindForCode(1, baseMap), 'straight');
assert.strictEqual(stageMod.labelForKind('straight', baseMap), '直行');
assert.strictEqual(stageMod.splitForCode(1, 'straight', baseMap), false);
assert.strictEqual(stageMod.kindForCode(3, baseMap), 'unknown');
assert.strictEqual(stageMod.kindForCode(11, baseMap), 'unknown');
assert.strictEqual(stageMod.kindForCode(null, baseMap), 'unknown');
assert.strictEqual(stageMod.labelForKind('unknown', baseMap), '前方路口');
// map codes missing '1' are merged with the built-in default
assert.strictEqual(stageMod.kindForCode(1, stageMod.mergeManeuverMap({ codes: {} }, null)), 'straight');
assert.strictEqual(stageMod.kindForCode(1, stageMod.mergeManeuverMap({ codes: { '5': 'left' } }, null)), 'straight');
// override may override '1' while still keeping the mapping
const oneOverride = stageMod.mergeManeuverMap(baseMap, { codes: { '1': { kind: 'straight', label: '直行路', split: false } } });
assert.strictEqual(stageMod.labelForKind('straight', oneOverride, 1), '直行路');
assert.strictEqual(stageMod.kindForCode(1, oneOverride), 'straight');
// override may not remove '1'
assert.strictEqual(stageMod.kindForCode(1, stageMod.mergeManeuverMap(baseMap, { codes: { '5': 'left' } })), 'straight');
// 2/3/11 are not guessed: still unknown
for (const code of [2, 3, 11]) {
    assert.strictEqual(stageMod.kindForCode(code, baseMap), 'unknown', 'code ' + code + ' stays unknown');
    assert.strictEqual(stageMod.splitForCode(code, 'unknown', baseMap), false);
}
assert.strictEqual(stageMod.kindForCode(5, map), 'left');
assert.strictEqual(stageMod.labelForKind('left', map, 5), '左转');
assert.strictEqual(stageMod.isSplitKind('left', baseMap), true);
assert.strictEqual(stageMod.isSplitKind('keep_left', baseMap), false);
assert.strictEqual(stageMod.isSplitKind('destination', baseMap), false);

// override validation: valid codes/kinds
const merged = stageMod.mergeManeuverMap(baseMap, {
    codes: { '7': { kind: 'sharp_left', label: '急左转', split: false } },
    kinds: { left: { label: '向左转', split: false } },
});
assert.strictEqual(stageMod.kindForCode(7, merged), 'sharp_left');
assert.strictEqual(stageMod.labelForKind('sharp_left', merged, 7), '急左转');
assert.strictEqual(stageMod.splitForCode(7, 'sharp_left', merged), false);
assert.strictEqual(stageMod.labelForKind('left', merged), '向左转');
assert.strictEqual(stageMod.isSplitKind('left', merged), false);
// illegal override -> whole override ignored, built-in kept
for (const bad of [
    { codes: { '5': 'not_a_kind' } },
    { codes: { '5': { kind: 'left', label: '123456789' } } },
    { codes: { '5': { kind: 'left', split: 'yes' } } },
    { codes: { '5': 'left', '6': 'bogus' } },
    { codes: [] },
    { kinds: { left: { split: 1 } } },
    { kinds: { bogus: { label: 'x' } } },
]) {
    const m = stageMod.mergeManeuverMap(baseMap, bad);
    assert.deepStrictEqual(Object.keys(m.codes), ['1'], 'illegal override ignored: ' + JSON.stringify(bad));
    assert.strictEqual(stageMod.kindForCode(1, m), 'straight');
    assert.strictEqual(stageMod.isSplitKind('left', m), true);
    assert.strictEqual(stageMod.labelForKind('left', m), '左转');
}

/* ---------- threshold computation ---------- */
assert.strictEqual(stageMod.computeThreshold(60, stageMod.DEFAULT_TUNING).threshold, 300);
assert.strictEqual(stageMod.computeThreshold(10, stageMod.DEFAULT_TUNING).threshold, 300); // MIN clamp
assert.strictEqual(stageMod.computeThreshold(200, stageMod.DEFAULT_TUNING).threshold, 800); // MAX clamp
assert.strictEqual(stageMod.computeThreshold(61, stageMod.DEFAULT_TUNING).threshold, 310); // 305 -> round 10
assert.strictEqual(stageMod.computeThreshold(100, stageMod.DEFAULT_TUNING).threshold, 500);

/* ---------- non-split kinds ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ maneuver: { actionCode: 2, modifierCode: 1 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.kind, 'straight');
    assert.strictEqual(st.split, false);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.variant, 'action');
    assert.strictEqual(st.displayKind, 'straight');
    assert.strictEqual(st.goalHint, null, 'no goalHint for non-split');
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.hintText, '东平大道');
    assert.strictEqual(st.stageReason, 'no_split_action');
}
{
    // v0.11.5 modifier 1 built-in straight with the bare base map (no override):
    // mapped straight action, no goalHint / 随后, road name as sub copy, straight icon
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 1000, roadName: '环城西路', segmentTotalMeters: 24600,
                     maneuver: { actionCode: 2, modifierCode: 1 }, distanceToManeuverMeters: 19000 }),
        vehicle: veh(60, 950), map: baseMap,
    }, 1000);
    assert.strictEqual(st.kind, 'straight');
    assert.strictEqual(st.split, false);
    assert.strictEqual(st.splitSource, 'mapped');
    assert.strictEqual(st.unknownSplit, false);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.variant, 'action');
    assert.strictEqual(st.displayKind, 'straight');
    assert.strictEqual(st.displayLabel, '直行');
    assert.strictEqual(st.label, '直行');
    assert.strictEqual(st.goalHint, null);
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.hintText, '环城西路');
    assert.strictEqual(st.stageReason, 'no_split_action');
    assert.strictEqual(st.roadNameValid, '环城西路');
    // straight action never reverts to approach on later samples (no split)
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 2000, roadName: '环城西路', segmentTotalMeters: 24600,
                     maneuver: { actionCode: 2, modifierCode: 1 }, distanceToManeuverMeters: 500 }),
        vehicle: veh(60, 1950), map: baseMap,
    }, 2000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.variant, 'action');
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.hintText, '环城西路');
    // modifier 1 -> 3 (unmapped) goes back to unknown_split approach (not straight action)
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 3000, roadName: '环城西路', segmentTotalMeters: 24600,
                     maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 500 }),
        vehicle: veh(60, 2950), map: baseMap,
    }, 3000);
    assert.strictEqual(st.kind, 'unknown');
    assert.strictEqual(st.split, true, 'modifier 3 stays unknown split');
    assert.strictEqual(st.unknownSplit, true);
    assert.strictEqual(st.splitSource, 'unknown_split');
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.variant, 'approach');
    assert.strictEqual(st.displayKind, 'straight');
    assert.strictEqual(st.goalHint.kind, 'unknown');
    assert.strictEqual(st.goalHint.l0, true);
    assert.strictEqual(st.hintSource, 'goalHint');
    assert.strictEqual(st.hintText, '随后 前往 环城西路');
    assert.strictEqual(st.displayLabel, '直行');
    // and back to 1 -> straight action again
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 4000, roadName: '环城西路', segmentTotalMeters: 24600,
                     maneuver: { actionCode: 2, modifierCode: 1 }, distanceToManeuverMeters: 500 }),
        vehicle: veh(60, 3950), map: baseMap,
    }, 4000);
    assert.strictEqual(st.kind, 'straight');
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.goalHint, null);
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.hintText, '环城西路');
}
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ maneuver: { actionCode: 2, modifierCode: 10 } }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.kind, 'keep_left');
    assert.strictEqual(st.split, false);
    assert.strictEqual(st.stage, 'action');
}
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ maneuver: { actionCode: 2, modifierCode: 16 } }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.kind, 'destination');
    assert.strictEqual(st.stage, 'action');
}
{
    // unmapped modifier -> unknown; with default splitUnknown=true it splits:
    // approach (straight icon + 随后 前往) until threshold, then action (L0/前方路口).
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 950), map: baseMap }, 1000);
    assert.strictEqual(st.kind, 'unknown');
    assert.strictEqual(st.label, '前方路口');
    assert.strictEqual(st.split, true, 'splitUnknown default splits unknown modifiers');
    assert.strictEqual(st.unknownSplit, true);
    assert.strictEqual(st.splitSource, 'unknown_split');
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.variant, 'approach');
    assert.strictEqual(st.displayKind, 'straight', 'unknown approach previews straight');
    assert.strictEqual(st.stageReason, 'unknown_split_init_approach');
    assert.deepStrictEqual(st.goalHint, {
        kind: 'unknown', l0: true, actionCode: 2, modifierCode: 3, text: '前往', distanceMeters: 2000,
        roadName: '东平大道',
    });
    assert.strictEqual(st.hintSource, 'goalHint');
    assert.strictEqual(st.hintText, '随后 前往 东平大道', '随后 副文案显示路名（不显示距离）');
    assert.strictEqual(st.displayLabel, '直行', 'approach display label');
    assert.strictEqual(st.roadNameValid, '东平大道');
    // threshold switch -> action keeps unknown kind and label 前方路口
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 2000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 300 }), vehicle: veh(60, 1950), map: baseMap }, 2000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.variant, 'action');
    assert.strictEqual(st.kind, 'unknown');
    assert.strictEqual(st.displayKind, 'unknown');
    assert.strictEqual(st.label, '前方路口');
    assert.strictEqual(st.displayLabel, '东平大道', 'unknown action shows valid road name');
    assert.strictEqual(st.goalHint, null);
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.stageReason, 'approach_to_action');
    // new unknown maneuver already inside threshold starts latched as action
    st = stageMod.stepStage(stageMod.createStageState(), { nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 100 }), vehicle: veh(60, 950), map: baseMap }, 1000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.stageReason, 'unknown_split_init_action');
    // splitUnknown=false keeps old behavior: no split, action, no goalHint
    st = stageMod.stepStage(stageMod.createStageState(), { nav: navOf({ maneuver: { actionCode: 2, modifierCode: 3 } }), vehicle: veh(60, 950), map: baseMap, tuning: { splitUnknown: false } }, 1000);
    assert.strictEqual(st.kind, 'unknown');
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.split, false);
    assert.strictEqual(st.goalHint, null);
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.stageReason, 'unknown_no_split');
    // configurable unknown approach text
    st = stageMod.stepStage(stageMod.createStageState(), { nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 950), map: baseMap, tuning: { unknownApproachText: '直行' } }, 1000);
    assert.strictEqual(st.goalHint.text, '直行');
    assert.strictEqual(st.hintText, '随后 直行 东平大道');
}

/* ---------- split kind: approach -> action latch -> hysteresis revert ---------- */
{
    let st = stageMod.createStageState();
    let nav = navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.kind, 'left');
    assert.strictEqual(st.split, true);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.variant, 'approach');
    assert.strictEqual(st.displayKind, 'straight', 'approach always previews straight');
    assert.strictEqual(st.distanceText, '2.0');
    assert.strictEqual(st.distanceUnit, 'km');
    assert.deepStrictEqual(st.goalHint, { kind: 'left', l0: false, actionCode: 2, modifierCode: 5, text: '左转', distanceMeters: 2000, roadName: '东平大道' });
    assert.strictEqual(st.hintSource, 'goalHint');
    assert.strictEqual(st.hintText, '随后 左转 东平大道');
    assert.strictEqual(st.displayLabel, '直行');
    assert.strictEqual(st.thresholdM, 300);
    assert.strictEqual(st.progressQ, 35); // 2000/3700*64 = 34.59 -> 35
    assert.strictEqual(st.speedSource, 'vehicle');

    // threshold boundary: d=300 switches to action (dwell not applied to init)
    nav = navOf({ timestamp: 2000, distanceToManeuverMeters: 300 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 1950), map: map }, 2000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.displayKind, 'left');
    assert.strictEqual(st.variant, 'action');
    assert.strictEqual(st.label, '左转');
    assert.strictEqual(st.displayLabel, '左转', 'known action display label is the kind label');
    assert.strictEqual(st.goalHint, null);
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.hintText, '东平大道');
    assert.strictEqual(st.latched, true);
    assert.strictEqual(st.stageReason, 'approach_to_action');
    assert.strictEqual(st.distanceAtSwitchM, 300);

    // action latched: d in (threshold, threshold+hysteresis] keeps action, resets count
    nav = navOf({ timestamp: 3000, distanceToManeuverMeters: 340 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 2950), map: map }, 3000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.aboveCount, 0);
    // above hysteresis once: still action
    nav = navOf({ timestamp: 4000, distanceToManeuverMeters: 400 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 3950), map: map }, 4000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.aboveCount, 1);
    assert.strictEqual(st.stageReason, 'revert_pending');
    // second consecutive new sample above threshold+hyst -> approach
    nav = navOf({ timestamp: 5000, distanceToManeuverMeters: 420 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 4950), map: map }, 5000);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.displayKind, 'straight');
    assert.strictEqual(st.latched, false);
    assert.strictEqual(st.stageReason, 'action_to_approach');
    assert.ok(st.goalHint && st.goalHint.kind === 'left');
    assert.strictEqual(st.hintSource, 'goalHint');
}

/* ---------- hysteresis: 2 samples must be consecutive new samples ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 200 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.stage, 'action');
    let nav = navOf({ timestamp: 2000, distanceToManeuverMeters: 400 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 1950), map: map }, 2000);
    assert.strictEqual(st.aboveCount, 1);
    // drops back to 300 -> count reset, stays action
    nav = navOf({ timestamp: 3000, distanceToManeuverMeters: 300 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 2950), map: map }, 3000);
    assert.strictEqual(st.aboveCount, 0);
    assert.strictEqual(st.stage, 'action');
    // only one above again -> still action
    nav = navOf({ timestamp: 4000, distanceToManeuverMeters: 400 });
    st = stageMod.stepStage(st, { nav: nav, vehicle: veh(60, 3950), map: map }, 4000);
    assert.strictEqual(st.stage, 'action');
}

/* ---------- dwell 150 ms between switches ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 300 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.lastStageChangeAt, 1000);
    // two new samples above hysteresis within the 150 ms dwell -> still action
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1010, distanceToManeuverMeters: 900 }), vehicle: veh(60, 1000), map: map }, 1010);
    assert.strictEqual(st.stage, 'action');
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1020, distanceToManeuverMeters: 900 }), vehicle: veh(60, 1010), map: map }, 1020);
    assert.strictEqual(st.stage, 'action', 'dwell blocks the switch');
    assert.strictEqual(st.stageReason, 'dwell_hold');
    // after dwell elapses on a new sample -> reverts
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1030, distanceToManeuverMeters: 900 }), vehicle: veh(60, 1020), map: map }, 1160);
    assert.strictEqual(st.stage, 'approach');
}

/* ---------- d=null keeps current stage ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: null }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.distanceMeters, null);
    assert.strictEqual(st.distanceInfo, null);
    assert.strictEqual(st.goalHint.distanceMeters, null);
    assert.strictEqual(st.goalHint.roadName, '东平大道');
    assert.strictEqual(st.hintText, '随后 左转 东平大道');
    assert.strictEqual(st.progressQ, 0);
    // null distance in action stays action
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 2000, distanceToManeuverMeters: 200 }), vehicle: veh(60, 1950), map: map }, 2000);
    assert.strictEqual(st.stage, 'action');
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 3000, distanceToManeuverMeters: null }), vehicle: veh(60, 2950), map: map }, 3000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.stageReason, 'distance_null');
}

/* ---------- only nav.timestamp change triggers evaluation ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.stage, 'approach');
    // same timestamp, distance changed: no stage evaluation
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 100 }), vehicle: veh(60, 950), map: map }, 1100);
    assert.strictEqual(st.stage, 'approach', 'same timestamp does not evaluate');
    // new timestamp -> evaluates
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1200, distanceToManeuverMeters: 100 }), vehicle: veh(60, 1150), map: map }, 1200);
    assert.strictEqual(st.stage, 'action');
}

/* ---------- maneuverKey change reinitialises ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 200 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.kind, 'left');
    // modifier changes -> right approach (distance far)
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 2000, maneuver: { actionCode: 2, modifierCode: 6 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 1950), map: map }, 2000);
    assert.strictEqual(st.kind, 'right');
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.goalHint.kind, 'right');
    assert.strictEqual(st.hintText, '随后 右转 东平大道');
    // closer sample latches right to action
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 2500, maneuver: { actionCode: 2, modifierCode: 6 }, distanceToManeuverMeters: 100 }), vehicle: veh(60, 2450), map: map }, 2500);
    assert.strictEqual(st.stage, 'action');
    // roadName change needs 2 consecutive samples before it is accepted and re-inits
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 3000, roadName: '新路', maneuver: { actionCode: 2, modifierCode: 6 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 2950), map: map }, 3000);
    assert.strictEqual(st.stage, 'action', 'single roadName change is pending (no re-init yet)');
    assert.strictEqual(st.roadNameEffective, '东平大道');
    assert.strictEqual(st.rawRoadName, '新路');
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 3100, roadName: '新路', maneuver: { actionCode: 2, modifierCode: 6 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 3050), map: map }, 3100);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.stageReason, 'init_approach');
    assert.strictEqual(st.roadNameEffective, '新路');
    // segmentTotalMeters change also reinitialises
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 3500, roadName: '新路', segmentTotalMeters: 5000, maneuver: { actionCode: 2, modifierCode: 6 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 3450), map: map }, 3500);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.stageReason, 'init_approach');
    // actionCode change 2 -> 1 reinitialises with key 'new'
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 4000, roadName: '新路', segmentTotalMeters: 5000, maneuver: { actionCode: 1, modifierCode: 6 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 3950), map: map }, 4000);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.stageReason, 'init_approach');
    assert.strictEqual(st.maneuverKey, 'new');
    // a new maneuver that is already inside the threshold starts latched as action
    st = stageMod.stepStage(stageMod.createStageState(), { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 100 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.stageReason, 'init_action');
    assert.strictEqual(st.latched, true);
}

/* ---------- 075232/063309 jitter: 竹园路<->无名道路 and total 0<->N do not re-init ---------- */
{
    let st = stageMod.createStageState();
    // 063309-like: modifier 3 unmapped (unknown split), total 63, road 竹园路
    const unknownManeuver = { actionCode: 2, modifierCode: 3 };
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 31, segmentTotalMeters: 63, roadName: '竹园路', maneuver: unknownManeuver }),
        vehicle: veh(0, 950), map: baseMap,
    }, 1000);
    assert.strictEqual(st.initialized, true);
    const key0 = st.maneuverKey;
    const changed0 = st.stageChangedAt;
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.effectiveTotal, 63);
    assert.strictEqual(st.roadNameEffective, '竹园路');
    // 075232-like jitter: total 0, road 无名道路 -> keep effective total/road and key
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 2000, distanceToManeuverMeters: 103, segmentTotalMeters: 0, roadName: '无名道路', maneuver: unknownManeuver }),
        vehicle: veh(18, 1950), map: baseMap,
    }, 2000);
    assert.strictEqual(st.maneuverKey, key0, 'total 0 / 无名道路 does not change key');
    assert.strictEqual(st.stageChangedAt, changed0, 'no re-init');
    assert.strictEqual(st.effectiveTotal, 63);
    assert.strictEqual(st.rawSegmentTotal, 0);
    assert.strictEqual(st.roadNameEffective, '竹园路');
    assert.strictEqual(st.rawRoadName, '无名道路');
    // empty roadName also ignored
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 3000, distanceToManeuverMeters: 90, segmentTotalMeters: 0, roadName: '', maneuver: unknownManeuver }),
        vehicle: veh(18, 2950), map: baseMap,
    }, 3000);
    assert.strictEqual(st.maneuverKey, key0);
    assert.strictEqual(st.roadNameEffective, '竹园路');
    // back to concrete road + total: still same key
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 4000, distanceToManeuverMeters: 60, segmentTotalMeters: 63, roadName: '竹园路', maneuver: unknownManeuver }),
        vehicle: veh(18, 3950), map: baseMap,
    }, 4000);
    assert.strictEqual(st.maneuverKey, key0);
    assert.strictEqual(st.stageChangedAt, changed0);
    // modifier change still re-inits
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 5000, distanceToManeuverMeters: 2000, segmentTotalMeters: 63, roadName: '竹园路', maneuver: { actionCode: 2, modifierCode: 5 } }),
        vehicle: veh(18, 4950), map: map,
    }, 5000);
    assert.notStrictEqual(st.maneuverKey, key0);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.stageReason, 'init_approach');
}

/* ---------- goalHint switch ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 950), map: map, hudGoalHint: false }, 1000);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.goalHint, null);
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.hintText, '东平大道');
    assert.strictEqual(st.goalHintEnabled, false);
    // kind unknown approach? non-split unknown is action; no goalHint anyway
    // empty roadName and no goalHint -> empty hint
    st = stageMod.stepStage(stageMod.createStageState(), {
        nav: navOf({ timestamp: 1000, roadName: '', distanceToManeuverMeters: 2000 }),
        vehicle: veh(60, 950), map: map, hudGoalHint: false,
    }, 1000);
    assert.strictEqual(st.hintSource, '');
    assert.strictEqual(st.hintText, '');
}

/* ---------- speed sources: vehicle / cache <=speedCacheMs (default 3s) / fallback ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(80, 1000), map: map }, 1000);
    assert.strictEqual(st.speedSource, 'vehicle');
    assert.strictEqual(st.speedKmh, 80);
    assert.strictEqual(st.thresholdM, 400); // 80/3.6*18 = 400
    // t=3500: vehicle updatedAt 1000 is still fresh (age 2500 <= 3000) -> vehicle, cache refreshed at 3500
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(80, 1000), map: map }, 3500);
    assert.strictEqual(st.speedSource, 'vehicle');
    // t=4500: vehicle age 3500 > 3000 stale; cache from 3500 is 1 s old -> cache
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(80, 1000), map: map }, 4500);
    assert.strictEqual(st.speedSource, 'cache');
    assert.strictEqual(st.speedKmh, 80);
    assert.strictEqual(st.thresholdM, 400);
    // t=6501: cache age 3001 > speedCacheMs 3000 -> fallback 500
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(80, 1000), map: map }, 6501);
    assert.strictEqual(st.speedSource, 'fallback');
    assert.strictEqual(st.speedKmh, null);
    assert.strictEqual(st.thresholdM, 500);
    assert.strictEqual(st.thresholdRawM, 500);
    // speedCacheMs is configurable: 8000 keeps the cached speed at 4.5 s/5.5 s
    let stCache = stageMod.stepStage(stageMod.createStageState(), { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(80, 1000), map: map, tuning: { speedCacheMs: 8000 } }, 1000);
    stCache = stageMod.stepStage(stCache, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(80, 1000), map: map, tuning: { speedCacheMs: 8000 } }, 4500);
    assert.strictEqual(stCache.speedSource, 'cache');
    assert.strictEqual(stCache.thresholdM, 400);
    // fresh vehicle again overrides cache
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(120, 6400), map: map }, 6501);
    assert.strictEqual(st.speedSource, 'vehicle');
    assert.strictEqual(st.thresholdM, 600);
    // invalid speed (null / negative / NaN) -> fallback (cache still recent? no cache updated only on fresh valid)
    st = stageMod.stepStage(stageMod.createStageState(), { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: { speedKmh: null, updatedAt: 1000 }, map: map }, 1000);
    assert.strictEqual(st.speedSource, 'fallback');
    assert.strictEqual(st.thresholdM, 500);
    const fresh = stageMod.stepStage(stageMod.createStageState(), { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 2000 }), vehicle: veh(50, 1000), map: map }, 1000);
    assert.strictEqual(fresh.thresholdM, 300, '50 km/h -> 250 clamped to MIN 300');
}

/* ---------- inactive nav resets stage ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, distanceToManeuverMeters: 200 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.stage, 'action');
    const inactive = stageMod.stepStage(st, { nav: { active: false, stale: false, timestamp: 2000 }, vehicle: veh(60, 1950), map: map }, 2000);
    assert.strictEqual(inactive.initialized, false);
    assert.strictEqual(inactive.maneuverKey, '');
    assert.strictEqual(inactive.goalHint, null);
    assert.strictEqual(stageMod.stepStage(st, { nav: null, vehicle: veh(60, 1950), map: map }, 2000).initialized, false);
    const nullStage = stageMod.stepStage(st, { nav: navOf({ timestamp: 2000, maneuver: null, distanceToManeuverMeters: 200 }), vehicle: veh(60, 1950), map: map }, 2000);
    assert.strictEqual(nullStage.initialized, false);
}

/* ---------- roundabout split + roundaboutExit carried by nav ---------- */
{
    let st = stageMod.createStageState();
    st = stageMod.stepStage(st, { nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 12, roundaboutExit: 2 }, distanceToManeuverMeters: 2000 }), vehicle: veh(60, 950), map: map }, 1000);
    assert.strictEqual(st.kind, 'roundabout');
    assert.strictEqual(st.split, true);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.variant, 'approach');
    assert.strictEqual(st.goalHint.kind, 'roundabout');
    assert.strictEqual(st.label, '环岛');
    assert.strictEqual(st.hintText, '随后 环岛 东平大道');
}

/* ---------- v0.11.4: validRoadName / displayLabel / road placeholders ---------- */
{
    // validRoadName helper
    assert.deepStrictEqual(stageMod.ROAD_PLACEHOLDERS, ['无名道路', '目的地']);
    assert.strictEqual(stageMod.validRoadName(''), '');
    assert.strictEqual(stageMod.validRoadName(null), '');
    assert.strictEqual(stageMod.validRoadName(undefined), '');
    assert.strictEqual(stageMod.validRoadName(123), '');
    assert.strictEqual(stageMod.validRoadName('   '), '');
    assert.strictEqual(stageMod.validRoadName('无名道路'), '');
    assert.strictEqual(stageMod.validRoadName(' 无名道路 '), '');
    assert.strictEqual(stageMod.validRoadName('目的地'), '');
    assert.strictEqual(stageMod.validRoadName(' 湖畔北路 '), '湖畔北路');
    assert.strictEqual(stageMod.validRoadName('东平大道'), '东平大道');
    // > 16 chars truncated to 16
    const longName = '湖畔北路东路南路西路北路东路南路东路西路';
    assert.strictEqual(longName.length > 16, true);
    assert.strictEqual(stageMod.validRoadName(longName), longName.slice(0, 16));
    assert.strictEqual(Array.from(stageMod.validRoadName(longName)).length, 16);

    // first sample raw valid road name is usable immediately (unknown action)
    let st = stageMod.stepStage(stageMod.createStageState(), {
        nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 200, roadName: '湖畔北路' }),
        vehicle: veh(0, 950), map: baseMap,
    }, 1000);
    assert.strictEqual(st.kind, 'unknown');
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.roadNameValid, '湖畔北路');
    assert.strictEqual(st.displayLabel, '湖畔北路', 'unknown action main copy = road name');
    assert.strictEqual(st.hintSource, 'roadName');
    assert.strictEqual(st.hintText, '湖畔北路');
    assert.strictEqual(st.goalHint, null);
    // jitter raw 无名道路 does not overwrite the display label or hint
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 2000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 180, roadName: '无名道路' }),
        vehicle: veh(0, 1950), map: baseMap,
    }, 2000);
    assert.strictEqual(st.roadNameEffective, '湖畔北路');
    assert.strictEqual(st.roadNameValid, '湖畔北路');
    assert.strictEqual(st.displayLabel, '湖畔北路');
    assert.strictEqual(st.hintText, '湖畔北路');

    // placeholder-only road: unknown action falls back to 前方路口, no road hint
    st = stageMod.stepStage(stageMod.createStageState(), {
        nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 200, roadName: '目的地' }),
        vehicle: veh(0, 950), map: baseMap,
    }, 1000);
    assert.strictEqual(st.roadNameValid, '');
    assert.strictEqual(st.displayLabel, '前方路口', 'unknown action without valid road -> 前方路口');
    assert.strictEqual(st.hintSource, '');
    assert.strictEqual(st.hintText, '');
    assert.strictEqual(st.goalHint, null);

    // unknown split approach with placeholder road: 随后 copy falls back to distance
    st = stageMod.stepStage(stageMod.createStageState(), {
        nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 3 }, distanceToManeuverMeters: 2000, roadName: '无名道路' }),
        vehicle: veh(60, 950), map: baseMap,
    }, 1000);
    assert.strictEqual(st.stage, 'approach');
    assert.strictEqual(st.goalHint.roadName, '');
    assert.strictEqual(st.hintText, '随后 前往 2.0 km', 'invalid road name keeps distance fallback');
    assert.strictEqual(st.roadNameValid, '');

    // known split approach with placeholder road: distance fallback (no distance -> no tail)
    st = stageMod.stepStage(stageMod.createStageState(), {
        nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 5 }, distanceToManeuverMeters: null, roadName: '目的地' }),
        vehicle: veh(60, 950), map: map,
    }, 1000);
    assert.strictEqual(st.goalHint.roadName, '');
    assert.strictEqual(st.hintText, '随后 左转');
    // known split approach with valid road: 随后 左转 湖畔北路 (no distance)
    st = stageMod.stepStage(stageMod.createStageState(), {
        nav: navOf({ timestamp: 1000, maneuver: { actionCode: 2, modifierCode: 5 }, distanceToManeuverMeters: 2000, roadName: '湖畔北路' }),
        vehicle: veh(60, 950), map: map,
    }, 1000);
    assert.strictEqual(st.goalHint.roadName, '湖畔北路');
    assert.strictEqual(st.hintText, '随后 左转 湖畔北路');
    assert.strictEqual(st.displayLabel, '直行');
    // known action after switch: displayLabel = kind label, road name hint
    st = stageMod.stepStage(st, {
        nav: navOf({ timestamp: 2000, maneuver: { actionCode: 2, modifierCode: 5 }, distanceToManeuverMeters: 100, roadName: '湖畔北路' }),
        vehicle: veh(60, 1950), map: map,
    }, 2000);
    assert.strictEqual(st.stage, 'action');
    assert.strictEqual(st.displayLabel, '左转');
    assert.strictEqual(st.roadNameValid, '湖畔北路');
    assert.strictEqual(st.hintText, '湖畔北路');
}

console.log('PASS: hud-stage (map/tuning validation, thresholds, approach/action latch + hysteresis + dwell, speed cache/fallback, goalHint, validRoadName/displayLabel, reset)');

'use strict';

/**
 * HUD yield helpers: parse cluster-render status.txt, read the mgu-hud claim
 * directory, and pick the yield reason.
 *
 * status.txt parsing is structured per line (default "strict" parse mode):
 *   - guidance requires the SAME line to carry slot 0x3xx + guidance code
 *     (content/scene) + map 1..3 + active state (1/2/shown/mapped/active);
 *     a bare hex code anywhere in the file no longer triggers a yield.
 *   - popup requires slot 0x3xx + active state + alert/content 0x321/0x322.
 *   - panel fallback requires "target panel" on the line together with a
 *     runtime "fallback" word or 0x01000400; config-style keys such as
 *     "panel_fallback_scene_id=..." are ignored.
 *   - JSON status documents are parsed and their fields are evaluated with
 *     the same rules.
 *   - Unrecognized text fails open (guidance=false, parseMode='unrecognized')
 *     and records mentions/raw for later format confirmation.
 * hud-tuning.json statusParse:"legacy" restores the old whole-file token scan.
 *
 * Node 8.16.2 / ES2017 only (no lookbehind / named groups).
 */

const fs = require('fs');
const path = require('path');

const GUIDANCE_CODES = [0x01000200, 0x01000201, 0x01000210, 0x01000211];
const POPUP_CODES = [0x321, 0x322];
const PANEL_FALLBACK_CODES = [0x01000400];

const CLAIM_FRESH_MS = 6000;
const STATUS_UNAVAILABLE_MS = 5000;
const MAX_RAW = 160;
const MAX_LIST = 24;

const STATUS_PARSE_MODES = ['strict', 'legacy'];
const STATUS_FORMATS = ['strict', 'v2'];
const ACTIVE_STATES = ['1', '2', 'shown', 'mapped', 'active'];
const POPUP_STATES = ['1', '2', 'shown', 'active'];
// Real cluster-render status lines (2027-01-01 debug packs):
//   slot 0x330 status 2: 0x1000210 class 0 map 1
// v2 maps status 2 -> active/shown, 1 -> idle, 0 -> off and treats the bare
// hex after ':' as scene/content.  strict records diagnostics only.
const STATUS_LINE_RE = /slot\s+(0x[0-9a-fA-F]+|[0-9a-fA-F]{3,4})\s+status\s+(\d+)\s*:\s*(0x[0-9a-fA-F]+|[0-9a-fA-F]{3,8})\b/i;
const CLASS_RE = /\bclass\s+(\d+)\b/i;
const MAX_SLOT_SCENES = 32;

const HEX_TOKEN_RE = /0[xX][0-9a-fA-F]+|\b[0-9a-fA-F]{3,8}\b/g;
const KV = '["\']?\\s*[=:]?\\s*["\']?\\s*';
const SLOT_RE = new RegExp('slot' + KV + '(0[xX][0-9a-fA-F]+|[0-9a-fA-F]{3,4})\\b', 'i');
const STATE_RE = new RegExp('state' + KV + '(shown|mapped|parked|idle|hidden|free|active|\\d+)\\b', 'i');
const MAP_RE = new RegExp('\\bmap' + KV + '([0-3])\\b', 'i');
const HEX_LIST = '(?:0[xX][0-9a-fA-F]+|[0-9a-fA-F]{3,8})(?:\\s*[,/]\\s*(?:0[xX][0-9a-fA-F]+|[0-9a-fA-F]{3,8}))*';
const CONTENT_RE = new RegExp('(?:content|scene)' + KV + '(' + HEX_LIST + ')', 'i');
const ALERT_RE = new RegExp('\\balert' + KV + '(' + HEX_LIST + ')', 'i');
const TARGET_PANEL_RE = /\btarget\s*(?:=|:|\s)\s*panel\b/i;
// Config-key style names (underscore/hyphen or camelCase identifiers) are
// excluded from the panel-fallback runtime detection.
const PANEL_KEY_RE = /panel[_\-]fallback[_\-](?:scene|id|code)/i;
const PANEL_KEY_CAMEL_RE = /panelfallback(?:scene|id|code)/i;
const FALLBACK_WORD_RE = /\bfallback\b/i;
const KEYWORD_RE = /(?:^|[^a-z0-9_])(?:slot|state|map|content|scene|alert|target|fallback)(?:[^a-z0-9_]|$)/i;

function normalizeStatusParse(value) {
    return value === 'legacy' ? 'legacy' : 'strict';
}

function normalizeStatusFormat(value) {
    return value === 'v2' ? 'v2' : 'strict';
}

function parseSlotStatusLine(line) {
    const m = String(line || '').match(STATUS_LINE_RE);
    if (!m) return null;
    const slotValue = parseHexValue(m[1]);
    if (!isFinite(slotValue) || slotValue < 0x300 || slotValue > 0x3ff) return null;
    const statusNum = parseInt(m[2], 10);
    if (!isFinite(statusNum)) return null;
    const scene = m[3];
    const sceneValue = parseHexValue(scene);
    const mapM = String(line).match(MAP_RE);
    const map = mapM ? parseInt(mapM[1], 10) : null;
    const classM = String(line).match(CLASS_RE);
    const cls = classM ? parseInt(classM[1], 10) : null;
    // status mapping (v2): 2 -> active/shown, 1 -> idle, 0 -> off
    const state = statusNum === 2 ? 'shown' : (statusNum === 1 ? 'idle' : (statusNum === 0 ? 'off' : 'unknown'));
    return {
        slotValue: slotValue,
        slot: '0x' + slotValue.toString(16),
        statusNum: statusNum,
        state: state,
        scene: scene,
        sceneValue: sceneValue,
        map: map,
        cls: cls,
    };
}

function rawLine(line) {
    return String(line === null || line === undefined ? '' : line).slice(0, MAX_RAW);
}

function parseHexValue(tok) {
    if (typeof tok !== 'string') return NaN;
    const body = tok.replace(/^0[xX]/, '');
    if (!/^[0-9a-fA-F]+$/.test(body)) return NaN;
    return parseInt(body, 16);
}

function isGuidanceCode(value) {
    return GUIDANCE_CODES.indexOf(value) >= 0;
}

function isPopupCode(value) {
    if (POPUP_CODES.indexOf(value) >= 0) return true;
    return value >= 0x01000300 && value <= 0x010003ff && (value & 0xffff) >= 0x321 && (value & 0xffff) <= 0x322;
}

function isPanelFallbackCode(value) {
    return PANEL_FALLBACK_CODES.indexOf(value) >= 0;
}

function formatCode(value) {
    const h = value.toString(16);
    if (value > 0xffff) return '0x' + ('00000000' + h).slice(-8);
    if (value > 0xfff) return '0x' + ('0000' + h).slice(-4);
    return '0x' + ('000' + h).slice(-3);
}

function hexTokens(text) {
    const out = [];
    const re = new RegExp(HEX_TOKEN_RE.source, 'g');
    let m;
    while ((m = re.exec(text)) !== null) out.push(m[0]);
    return out;
}

function codesFromList(listText) {
    const out = [];
    const parts = String(listText || '').split(/[,/]/);
    for (let i = 0; i < parts.length; i++) {
        const tok = parts[i].trim();
        if (!tok) continue;
        const v = parseHexValue(tok);
        if (isFinite(v)) out.push(v);
    }
    return out;
}

function emptyStatus(parseMode, reason) {
    return {
        available: false,
        parseMode: parseMode || 'unrecognized',
        statusFormat: 'strict',
        guidance: false,
        popup: false,
        panelFallback: false,
        matches: { guidance: [], popup: [], panelFallback: [] },
        mentions: [],
        slotScenes: [],
        guidanceCandidates: [],
        reason: reason || 'empty',
    };
}

function pushLimited(list, item) {
    if (list.length < MAX_LIST) list.push(item);
}

/**
 * Extract the fields of one status line (structured, strict mode).
 */
function parseLineFields(line) {
    const text = String(line === null || line === undefined ? '' : line);
    const out = {
        text: text,
        slot: '',
        slotValue: NaN,
        state: '',
        map: null,
        contentCodes: [],
        alertCodes: [],
        tokens: hexTokens(text),
        recognized: false,
    };
    const slotM = text.match(SLOT_RE);
    if (slotM) {
        const sv = parseHexValue(slotM[1]);
        if (isFinite(sv) && sv >= 0x300 && sv <= 0x3ff) {
            out.slot = '0x' + sv.toString(16);
            out.slotValue = sv;
        }
    }
    const stateM = text.match(STATE_RE);
    if (stateM) out.state = String(stateM[1]).toLowerCase();
    const mapM = text.match(MAP_RE);
    if (mapM) out.map = parseInt(mapM[1], 10);
    const contentM = text.match(CONTENT_RE);
    if (contentM) out.contentCodes = codesFromList(contentM[1]);
    const alertM = text.match(ALERT_RE);
    if (alertM) out.alertCodes = codesFromList(alertM[1]);
    out.recognized = !!(
        out.slot || out.state || out.map !== null || contentM || alertM ||
        TARGET_PANEL_RE.test(text) || FALLBACK_WORD_RE.test(text) ||
        PANEL_KEY_RE.test(text) || KEYWORD_RE.test(text)
    );
    return out;
}

function evalFields(fields, lineNo) {
    const text = fields.text;
    const result = {
        guidance: false,
        popup: false,
        panelFallback: false,
        mention: false,
        guidanceMatch: null,
        popupMatch: null,
        panelMatch: null,
    };
    const slotOk = fields.slot !== '';
    const stateActive = ACTIVE_STATES.indexOf(fields.state) >= 0;
    const statePopup = POPUP_STATES.indexOf(fields.state) >= 0;
    const mapOk = fields.map === 1 || fields.map === 2 || fields.map === 3;
    let gCode = '';
    for (let i = 0; i < fields.contentCodes.length; i++) {
        if (isGuidanceCode(fields.contentCodes[i])) {
            gCode = formatCode(fields.contentCodes[i]);
            break;
        }
    }
    const pCode = (function () {
        const all = fields.alertCodes.concat(fields.contentCodes);
        for (let i = 0; i < all.length; i++) {
            if (isPopupCode(all[i])) return formatCode(all[i]);
        }
        return '';
    })();

    if (slotOk && gCode && mapOk && stateActive) {
        result.guidance = true;
        result.guidanceMatch = {
            line: lineNo,
            slot: fields.slot,
            state: fields.state,
            map: fields.map,
            content: gCode,
            raw: rawLine(text),
        };
    } else if (slotOk && statePopup && pCode) {
        result.popup = true;
        result.popupMatch = {
            line: lineNo,
            slot: fields.slot,
            state: fields.state,
            map: fields.map,
            content: pCode,
            raw: rawLine(text),
        };
    }
    // panel fallback: same line has target panel + runtime fallback / code,
    // excluding config-key style identifiers.
    if (TARGET_PANEL_RE.test(text) && !PANEL_KEY_RE.test(text) && !PANEL_KEY_CAMEL_RE.test(text)) {
        const hasFallbackWord = FALLBACK_WORD_RE.test(text);
        let hasPanelCode = false;
        for (let i = 0; i < fields.tokens.length; i++) {
            if (isPanelFallbackCode(parseHexValue(fields.tokens[i]))) { hasPanelCode = true; break; }
        }
        if (hasFallbackWord || hasPanelCode) {
            result.panelFallback = true;
            result.panelMatch = {
                line: lineNo,
                slot: fields.slot,
                state: fields.state,
                map: fields.map,
                content: hasPanelCode ? '0x01000400' : 'fallback',
                raw: rawLine(text),
            };
        }
    }
    // mentions: relevant codes present but the line did not trigger.
    if (!result.guidance && !result.popup && !result.panelFallback) {
        if (gCode || pCode) {
            result.mention = true;
        } else {
            for (let i = 0; i < fields.tokens.length; i++) {
                const v = parseHexValue(fields.tokens[i]);
                if (isGuidanceCode(v) || isPopupCode(v) || isPanelFallbackCode(v)) {
                    result.mention = true;
                    break;
                }
            }
        }
        if (PANEL_KEY_RE.test(text) || PANEL_KEY_CAMEL_RE.test(text)) result.mention = true;
    }
    return result;
}

function applyResult(out, result, lineNo, text) {
    if (result.guidance && result.guidanceMatch) {
        out.guidance = true;
        pushLimited(out.matches.guidance, result.guidanceMatch);
    }
    if (result.popup && result.popupMatch) {
        out.popup = true;
        pushLimited(out.matches.popup, result.popupMatch);
    }
    if (result.panelFallback && result.panelMatch) {
        out.panelFallback = true;
        pushLimited(out.matches.panelFallback, result.panelMatch);
    }
    if (result.mention) pushLimited(out.mentions, { line: lineNo, raw: rawLine(text) });
}

function finalReason(out) {
    if (out.guidance) return 'stock_guidance';
    if (out.popup) return 'stock_popup';
    if (out.panelFallback) return 'panel_fallback';
    return '';
}

/**
 * Record 'slot 0xNNN status N: <scene> class C map M' diagnostics (both
 * formats) and collect guidance candidates that strict mode deliberately does
 * not trigger on.
 */
function recordSlotScene(out, lineNo, line, slotInfo, triggeredGuidance) {
    if (!slotInfo) return;
    if (out.slotScenes.length < MAX_SLOT_SCENES) {
        out.slotScenes.push({
            line: lineNo,
            slot: slotInfo.slot,
            status: slotInfo.statusNum,
            class: slotInfo.cls,
            map: slotInfo.map,
            scene: slotInfo.scene,
            raw: rawLine(line),
        });
    }
    const sceneIsGuidance = isGuidanceCode(slotInfo.sceneValue);
    const mapOk = slotInfo.map === 1 || slotInfo.map === 2 || slotInfo.map === 3;
    const statusRelevant = slotInfo.statusNum === 1 || slotInfo.statusNum === 2;
    if (sceneIsGuidance && mapOk && statusRelevant && !triggeredGuidance) {
        if (out.guidanceCandidates.length < MAX_SLOT_SCENES) {
            out.guidanceCandidates.push({
                line: lineNo,
                slot: slotInfo.slot,
                status: slotInfo.statusNum,
                class: slotInfo.cls,
                map: slotInfo.map,
                scene: formatCode(slotInfo.sceneValue),
                raw: rawLine(line),
            });
        }
    }
}

/**
 * statusFormat "v2": structured 'slot 0xNNN status N: <scene> class C map M'
 * lines.  status 2 = active/shown; guidance requires slot 0x3xx + scene in
 * GUIDANCE_CODES + map 1..3 + status 2.  Popup requires an active popup code
 * (slot/scene 0x321/0x322) with slot 0x3xx + map 1..3.  0x01000400 / target
 * panel keep the original strict rule.  Lines without the structured status
 * form fall back to the strict field evaluation.
 */
function parseStatusV2(text) {
    const out = emptyStatus('strict', '');
    out.statusFormat = 'v2';
    out.available = true;
    const lines = text.split(/\r?\n/);
    let recognized = 0;
    for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        if (!line || !line.trim()) continue;
        const lineNo = i + 1;
        const slotInfo = parseSlotStatusLine(line);
        if (slotInfo) {
            recognized++;
            const slotOk = true;
            const mapOk = slotInfo.map === 1 || slotInfo.map === 2 || slotInfo.map === 3;
            const active = slotInfo.statusNum === 2;
            const sceneIsGuidance = isGuidanceCode(slotInfo.sceneValue);
            let lineGuidance = false;
            let linePopup = false;
            if (slotOk && active && mapOk && sceneIsGuidance) {
                out.guidance = true;
                lineGuidance = true;
                pushLimited(out.matches.guidance, {
                    line: lineNo,
                    slot: slotInfo.slot,
                    status: slotInfo.statusNum,
                    state: 'shown',
                    map: slotInfo.map,
                    content: formatCode(slotInfo.sceneValue),
                    raw: rawLine(line),
                });
            } else {
                const popupCode = isPopupCode(slotInfo.slotValue) || isPopupCode(slotInfo.sceneValue);
                if (slotOk && active && mapOk && popupCode) {
                    out.popup = true;
                    linePopup = true;
                    pushLimited(out.matches.popup, {
                        line: lineNo,
                        slot: slotInfo.slot,
                        status: slotInfo.statusNum,
                        state: 'shown',
                        map: slotInfo.map,
                        content: isPopupCode(slotInfo.sceneValue)
                            ? formatCode(slotInfo.sceneValue) : slotInfo.slot,
                        raw: rawLine(line),
                    });
                }
            }
            // panel fallback keeps the original strict rule (target panel + fallback).
            const fields = parseLineFields(line);
            const result = evalFields(fields, lineNo);
            if (result.panelFallback && result.panelMatch) {
                out.panelFallback = true;
                pushLimited(out.matches.panelFallback, result.panelMatch);
            }
            recordSlotScene(out, lineNo, line, slotInfo, lineGuidance);
            if (!lineGuidance && !linePopup && !(result.panelFallback && result.panelMatch)) {
                if (result.mention || isGuidanceCode(slotInfo.sceneValue) || isPopupCode(slotInfo.sceneValue) ||
                    isPanelFallbackCode(slotInfo.sceneValue)) {
                    pushLimited(out.mentions, { line: lineNo, raw: rawLine(line) });
                }
            }
            continue;
        }
        const fields = parseLineFields(line);
        if (fields.recognized) recognized++;
        const result = evalFields(fields, lineNo);
        applyResult(out, result, lineNo, line);
    }
    if (!recognized) {
        out.parseMode = 'unrecognized';
        out.guidance = false;
        out.popup = false;
        out.panelFallback = false;
        out.matches = { guidance: [], popup: [], panelFallback: [] };
        out.mentions = [];
        out.slotScenes = [];
        out.guidanceCandidates = [];
        for (let i = 0; i < lines.length; i++) {
            const line = lines[i];
            if (line && line.trim()) pushLimited(out.mentions, { line: i + 1, raw: rawLine(line) });
        }
        out.reason = 'unrecognized';
        return out;
    }
    out.reason = finalReason(out);
    return out;
}

/* ---------- legacy parser (whole-file token scan) ---------- */

function parseStatusLegacy(text) {
    const out = emptyStatus('legacy', '');
    if (typeof text !== 'string' || text.trim() === '') return emptyStatus('unrecognized', 'empty');
    out.available = true;
    const tokens = hexTokens(text);
    for (let i = 0; i < tokens.length; i++) {
        const tok = tokens[i];
        const value = parseHexValue(tok);
        if (!isFinite(value)) continue;
        if (GUIDANCE_CODES.indexOf(value) >= 0) {
            out.guidance = true;
            pushLimited(out.matches.guidance, { line: 0, slot: '', state: '', map: null, content: tok, raw: rawLine(tok) });
        } else if (POPUP_CODES.indexOf(value) >= 0 || (value >= 0x01000300 && value <= 0x010003ff && (value & 0xffff) >= 0x321 && (value & 0xffff) <= 0x322)) {
            out.popup = true;
            pushLimited(out.matches.popup, { line: 0, slot: '', state: '', map: null, content: tok, raw: rawLine(tok) });
        } else if (PANEL_FALLBACK_CODES.indexOf(value) >= 0) {
            out.panelFallback = true;
            pushLimited(out.matches.panelFallback, { line: 0, slot: '', state: '', map: null, content: tok, raw: rawLine(tok) });
        }
    }
    if (/(?:target\s+panel|panel)[^\n]*\bfallback\b/i.test(text)) {
        out.panelFallback = true;
        pushLimited(out.matches.panelFallback, { line: 0, slot: '', state: '', map: null, content: 'panel_fallback_text', raw: 'panel_fallback_text' });
    }
    out.reason = finalReason(out);
    return out;
}

/* ---------- strict text parser ---------- */

function parseStatusStrict(text) {
    const out = emptyStatus('strict', '');
    out.available = true;
    const lines = text.split(/\r?\n/);
    let recognized = 0;
    for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        if (!line || !line.trim()) continue;
        const fields = parseLineFields(line);
        if (fields.recognized) recognized++;
        const lineNo = i + 1;
        const result = evalFields(fields, lineNo);
        applyResult(out, result, lineNo, line);
        recordSlotScene(out, lineNo, line, parseSlotStatusLine(line), result.guidance);
    }
    if (!recognized) {
        out.parseMode = 'unrecognized';
        out.guidance = false;
        out.popup = false;
        out.panelFallback = false;
        out.matches = { guidance: [], popup: [], panelFallback: [] };
        out.mentions = [];
        out.slotScenes = [];
        out.guidanceCandidates = [];
        for (let i = 0; i < lines.length; i++) {
            const line = lines[i];
            if (line && line.trim()) pushLimited(out.mentions, { line: i + 1, raw: rawLine(line) });
        }
        out.reason = 'unrecognized';
        return out;
    }
    out.reason = finalReason(out);
    return out;
}

/* ---------- JSON status parser ---------- */

function jsonScalar(v) {
    if (typeof v === 'number' && isFinite(v)) {
        if (v >= 0x100 && v <= 0xffffffff && Math.floor(v) === v) return '0x' + v.toString(16);
        return String(v);
    }
    if (typeof v === 'boolean') return v ? 'true' : 'false';
    if (typeof v === 'string') return v.trim();
    return '';
}

function jsonField(obj, names) {
    const keys = Object.keys(obj);
    for (let i = 0; i < keys.length; i++) {
        const low = keys[i].toLowerCase();
        if (names.indexOf(low) >= 0) return { key: keys[i], value: obj[keys[i]] };
    }
    return null;
}

function syntheticLineFromObject(obj) {
    const parts = [];
    const slot = jsonField(obj, ['slot', 'slotid', 'slot_id']);
    if (slot) { const s = jsonFieldValue(slot.value); if (s) parts.push('slot ' + s); }
    const content = jsonField(obj, ['content', 'contents', 'scene', 'scenes', 'code', 'codes']);
    if (content) {
        const vals = Array.isArray(content.value) ? content.value : [content.value];
        const codes = [];
        for (let i = 0; i < vals.length; i++) {
            const s = jsonFieldValue(vals[i]);
            if (s) codes.push(s);
        }
        if (codes.length) parts.push((content.key.toLowerCase().indexOf('scene') >= 0 ? 'scene ' : 'content ') + codes.join(','));
    }
    const state = jsonField(obj, ['state', 'status']);
    if (state) { const s = jsonFieldValue(state.value); if (s && /^(?:\d+|shown|mapped|parked|idle|hidden|free|active)$/i.test(s)) parts.push('state ' + s); }
    const map = jsonField(obj, ['map', 'mapid', 'map_id']);
    if (map) { const s = jsonFieldValue(map.value); if (s && /^[0-3]$/.test(s)) parts.push('map ' + s); }
    const alert = jsonField(obj, ['alert', 'alerts']);
    if (alert) {
        const vals = Array.isArray(alert.value) ? alert.value : [alert.value];
        const codes = [];
        for (let i = 0; i < vals.length; i++) { const s = jsonFieldValue(vals[i]); if (s) codes.push(s); }
        if (codes.length) parts.push('alert ' + codes.join(','));
    }
    const target = jsonField(obj, ['target', 'targets']);
    if (target) {
        const s = jsonFieldValue(target.value).toLowerCase();
        if (s && s.indexOf('panel') >= 0) parts.push('target panel');
    }
    const fallback = jsonField(obj, ['fallback', 'panel_fallback', 'panelfallback']);
    if (fallback) {
        const v = fallback.value;
        if (v === true) parts.push('fallback');
        else if (typeof v === 'string' && v.trim() && v.trim().toLowerCase() !== 'false') parts.push('fallback ' + v.trim());
        else if (typeof v === 'number' && v !== 0) parts.push('fallback');
    }
    return parts.join(' ');
}

function jsonFieldValue(v) {
    if (Array.isArray(v)) return '';
    const s = jsonScalar(v);
    return s;
}

function parseStatusJson(doc, originalText) {
    const out = emptyStatus('json', '');
    out.available = true;
    let evaluated = 0;
    let lineNo = 0;
    function evalSynthetic(text, raw) {
        lineNo++;
        evaluated++;
        const fields = parseLineFields(text);
        const result = evalFields(fields, lineNo);
        applyResult(out, result, lineNo, raw || text);
    }
    function walk(node, depth) {
        if (node === null || node === undefined || depth > 6) return;
        if (typeof node === 'string') return;
        if (Array.isArray(node)) {
            for (let i = 0; i < node.length; i++) walk(node[i], depth + 1);
            return;
        }
        if (typeof node !== 'object') return;
        const keys = Object.keys(node);
        // string fields that look like status lines are evaluated as text
        for (let i = 0; i < keys.length; i++) {
            const k = keys[i].toLowerCase();
            const v = node[keys[i]];
            if (k === 'lines' || k === 'text' || k === 'raw' || k === 'status') {
                const items = Array.isArray(v) ? v : (typeof v === 'string' ? [v] : []);
                for (let n = 0; n < items.length; n++) {
                    if (typeof items[n] !== 'string') continue;
                    const sub = items[n].split(/\r?\n/);
                    for (let j = 0; j < sub.length; j++) {
                        if (sub[j] && sub[j].trim()) evalSynthetic(sub[j], sub[j]);
                    }
                }
            }
        }
        const synthetic = syntheticLineFromObject(node);
        if (synthetic) evalSynthetic(synthetic, synthetic);
        for (let i = 0; i < keys.length; i++) {
            const v = node[keys[i]];
            if (v && typeof v === 'object') walk(v, depth + 1);
        }
    }
    walk(doc, 0);
    if (!evaluated) {
        pushLimited(out.mentions, { line: 0, raw: rawLine(originalText) });
        out.reason = finalReason(out) || 'unrecognized';
        return out;
    }
    out.reason = finalReason(out);
    return out;
}

/**
 * Parse cluster-render status.txt.
 * mode: 'strict' (default) | 'legacy'; an options object {statusParse|mode} is
 * also accepted; invalid values fall back to 'strict'.
 */
function parseStatus(text, opts) {
    let mode = 'strict';
    let format = 'strict';
    if (typeof opts === 'string') mode = normalizeStatusParse(opts);
    else if (opts && typeof opts === 'object') {
        mode = normalizeStatusParse(opts.statusParse !== undefined ? opts.statusParse : opts.mode);
        format = normalizeStatusFormat(opts.statusFormat !== undefined ? opts.statusFormat : opts.format);
    }
    if (typeof text !== 'string' || text.trim() === '') return emptyStatus('unrecognized', 'empty');
    if (mode === 'legacy') return parseStatusLegacy(text);
    const trimmed = text.trim();
    if (trimmed.charAt(0) === '{' || trimmed.charAt(0) === '[') {
        let doc = null;
        let ok = false;
        try { doc = JSON.parse(trimmed); ok = true; } catch (e) { ok = false; }
        if (ok) {
            const out = parseStatusJson(doc, text);
            if (format === 'v2') out.statusFormat = 'v2';
            return out;
        }
    }
    if (format === 'v2') return parseStatusV2(text);
    return parseStatusStrict(text);
}

function readJsonSafe(fsImpl, file) {
    try {
        const raw = fsImpl.readFileSync(file, 'utf8');
        return JSON.parse(raw);
    } catch (e) {
        return null;
    }
}

/**
 * Read /dev/shm/mgu-hud claims. Other apps claim when a non-.standing entry
 * (not self) is fresh (<6s mtime) with held===true, or a *.standing entry
 * (not self) has on===true.
 */
function readClaims(dir, selfName, now, fsImpl) {
    const impl = fsImpl || fs;
    const result = { other: false, standingOn: false, names: [], failed: false };
    if (!dir) return result;
    let entries;
    try {
        entries = impl.readdirSync(dir);
    } catch (e) {
        if (e && e.code === 'ENOENT') return result;
        result.failed = true;
        return result;
    }
    for (let i = 0; i < entries.length; i++) {
        const name = String(entries[i]);
        if (name === selfName || name === selfName + '.standing') continue;
        if (name.charAt(0) === '.') continue;
        if (/\.tmp$/i.test(name)) continue;
        const full = path.join(dir, name);
        let st;
        try { st = impl.statSync(full); } catch (e) { continue; }
        const mtime = st && st.mtime ? new Date(st.mtime).getTime() : 0;
        if (/\.standing$/.test(name)) {
            const doc = readJsonSafe(impl, full);
            if (doc && doc.on === true) {
                result.standingOn = true;
                result.names.push(name);
            }
            continue;
        }
        if (mtime && now - mtime >= 0 && now - mtime < CLAIM_FRESH_MS) {
            const doc = readJsonSafe(impl, full);
            if (doc && doc.held === true) {
                result.other = true;
                result.names.push(name);
            }
        }
    }
    result.other = result.other || result.standingOn;
    return result;
}

/**
 * Pick the yield reason (empty string = no yield).
 * input: {otherClaim, standingOn, status, statusAvailable, statusUnavailableMs,
 *         requireStatus}
 * Priority: other claim > stock guidance > stock popup > panel fallback >
 *           status_unavailable (>5s missing/unparseable when requireStatus).
 */
function yieldReason(input) {
    const i = input || {};
    if (i.otherClaim || i.standingOn) return 'other_app_claim';
    const s = i.status;
    if (s && s.available) {
        if (s.guidance) return 'stock_guidance';
        if (s.popup) return 'stock_popup';
        if (s.panelFallback) return 'panel_fallback';
    }
    if (i.requireStatus !== false && (i.statusAvailable === false || !i.statusAvailable) &&
        Number(i.statusUnavailableMs || 0) > STATUS_UNAVAILABLE_MS) {
        return 'status_unavailable';
    }
    return '';
}

module.exports = {
    GUIDANCE_CODES: GUIDANCE_CODES,
    POPUP_CODES: POPUP_CODES,
    PANEL_FALLBACK_CODES: PANEL_FALLBACK_CODES,
    CLAIM_FRESH_MS: CLAIM_FRESH_MS,
    STATUS_UNAVAILABLE_MS: STATUS_UNAVAILABLE_MS,
    STATUS_PARSE_MODES: STATUS_PARSE_MODES,
    STATUS_FORMATS: STATUS_FORMATS,
    normalizeStatusParse: normalizeStatusParse,
    normalizeStatusFormat: normalizeStatusFormat,
    parseSlotStatusLine: parseSlotStatusLine,
    parseStatus: parseStatus,
    parseStatusV2: parseStatusV2,
    parseStatusLegacy: parseStatusLegacy,
    readClaims: readClaims,
    yieldReason: yieldReason,
};

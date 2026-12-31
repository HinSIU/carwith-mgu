'use strict';

/**
 * HUD yield helpers: parse cluster-render status.txt, read the mgu-hud claim
 * directory, and pick the yield reason. The status.txt format is not frozen
 * yet (M1-H); parsing below is intentionally loose (hex tokens / keywords).
 *
 * Node 8.16.2 / ES2017 only.
 */

const fs = require('fs');
const path = require('path');

const GUIDANCE_CODES = [0x01000200, 0x01000201, 0x01000210, 0x01000211];
const POPUP_CODES = [0x321, 0x322];
const PANEL_FALLBACK_CODES = [0x01000400];

const CLAIM_FRESH_MS = 6000;
const STATUS_UNAVAILABLE_MS = 5000;

function parseStatus(text) {
    const out = {
        available: false,
        guidance: false,
        popup: false,
        panelFallback: false,
        matches: { guidance: [], popup: [], panelFallback: [] },
    };
    if (typeof text !== 'string' || text.trim() === '') return out;
    out.available = true;
    const tokens = text.match(/0[xX][0-9a-fA-F]+|\b[0-9a-fA-F]{6,8}\b/g) || [];
    for (let i = 0; i < tokens.length; i++) {
        const tok = tokens[i];
        const hex = tok.replace(/^0[xX]/, '');
        const value = parseInt(hex, 16);
        if (!isFinite(value)) continue;
        if (GUIDANCE_CODES.indexOf(value) >= 0) {
            out.guidance = true;
            out.matches.guidance.push(tok);
        } else if (POPUP_CODES.indexOf(value) >= 0 || (value >= 0x01000300 && value <= 0x010003ff && (value & 0xffff) >= 0x321 && (value & 0xffff) <= 0x322)) {
            out.popup = true;
            out.matches.popup.push(tok);
        } else if (PANEL_FALLBACK_CODES.indexOf(value) >= 0) {
            out.panelFallback = true;
            out.matches.panelFallback.push(tok);
        }
    }
    if (/(?:target\s+panel|panel)[^\n]*\bfallback\b/i.test(text)) {
        out.panelFallback = true;
        out.matches.panelFallback.push('panel_fallback_text');
    }
    return out;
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
    parseStatus: parseStatus,
    readClaims: readClaims,
    yieldReason: yieldReason,
};

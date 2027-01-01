'use strict';

/**
 * CarWith cluster bottom ETA service (target panel, z=22, 400x40).
 *
 * Reads eta.json / nav.json / display.json every 120 ms and renders the ETA
 * row (remaining time | distance | arrival clock) with cluster-render.
 * Hidden entirely when navigation is inactive, eta is inactive/stale/rejected,
 * fields are null or any validation check is false; never draws "--" or an
 * empty placeholder. Transparent layer, no backdrop card.
 *
 * Style v6 ("xview-v1", aligned with the top xView tokens):
 *   layer 400x40 transparent, CY=20, BASELINE=round(20 + 0.40*28)=31,
 *   x0=round((400-total)/2); value 28px bold #F2F6FB, unit 16px #8EA6BF,
 *   icon stroke #CBD8E6, accent #FF9A4A, hub #F2F6FB, hairline separator
 *   RGB(210,224,240) per-row sine peak alpha 70/255 over y=9..31,
 *   text 1px 8-direction outline #02060C@94% (units too), icons no outline,
 *   ICON_BOX=30, ICON_GAP=8, VALUE_GAP=5, SEP_GAP=14, SEP_W=1 (block 29).
 *   Groups: [clock] {t} 分钟 | [road] {d} km | [flag] {HH:MM}.
 *   Fallback A (time+distance+arrival) -> B (time+distance) -> C (time only),
 *   decided by real text width (never shrinks the font).
 *   Estimate state: text, icons and accent all C_UNIT, "~" prefix on values.
 *
 * Node 8.16.2 / ES2017 only.
 */

const fs = require('fs');
const path = require('path');

const util = require('./hud_util.js');
const mediaMod = require('./cluster_media.js');
const { ClusterRender } = require('./cluster_render_client.js');

const POLL_MS = 120;
const LAYER_X = 470;
const LAYER_W = 400;
const LAYER_H = 40;
const LAYER_Z = 22;
const DEFAULT_Y = 668;
const Y_MIN = 600;
const Y_MAX = 690;
const ETA_MAX_AGE_MS = 15000;
const NAV_MAX_AGE_MS = 7000;
const NAV_HARD_MAX_AGE_MS = 120000;

/* style v6 ("xview-v1") tokens and geometry (all in 400x40 layer pixels) */
const C_WHITE = [242, 246, 251, 255];      // #F2F6FB value text
const C_UNIT = [142, 166, 191, 255];       // #8EA6BF unit / estimate colour
const C_ICON = [203, 216, 230, 255];       // #CBD8E6 icon stroke
const C_ACCENT = [255, 154, 74, 255];      // #FF9A4A accent
const C_HUB = [242, 246, 251, 255];        // #F2F6FB clock hub dot
const C_OUTLINE = [2, 6, 12, 240];         // #02060C @94% text outline
const SEP_RGB = [210, 224, 240];           // hairline RGB, alpha per row
const SEP_ALPHA_PEAK = 70;                 // peak alpha 70/255
const C_SEP = [142, 166, 191, 153];        // legacy v4 separator export (unused)

const S_VALUE = 28;
const S_UNIT = 16;
const ICON_BOX = 30;
const ICON_GAP = 8;
const VALUE_GAP = 5;
const SEP_GAP = 14;
const SEP_W = 1;
const SEP_BLOCK = SEP_GAP + SEP_W + SEP_GAP;
const CY = 20;
const BASELINE = Math.round(CY + 0.40 * S_VALUE);
const SEP_Y0 = 9;
const SEP_Y1 = 31;
const KEY_VERSION = 2;
const STYLE_REV = 'xview-v1';

function log(message) {
    process.stderr.write('carwith-cluster-eta: ' + String(message) + '\n');
}

function parseArgs(argv) {
    const out = {
        eta: '/run/carwith/eta.json',
        nav: '/run/carwith/nav.json',
        displaySettings: '/run/carwith/display.json',
        socket: '/dev/shm/cluster-render/render.sock',
        runtimeDir: '/run/carwith',
        target: 'panel',
        etaY: DEFAULT_Y,
        dumpDir: '',
        fixture: '',
        noEta: false,
    };
    for (let i = 0; i < argv.length; i++) {
        const a = argv[i];
        if (a === '--eta' && i + 1 < argv.length) out.eta = argv[++i];
        else if (a === '--nav' && i + 1 < argv.length) out.nav = argv[++i];
        else if (a === '--display-settings' && i + 1 < argv.length) out.displaySettings = argv[++i];
        else if (a === '--socket' && i + 1 < argv.length) out.socket = argv[++i];
        else if (a === '--runtime-dir' && i + 1 < argv.length) out.runtimeDir = argv[++i];
        else if (a === '--target' && i + 1 < argv.length) out.target = argv[++i];
        else if (a === '--eta-y' && i + 1 < argv.length) out.etaY = Number(argv[++i]);
        else if (a === '--dump-dir' && i + 1 < argv.length) out.dumpDir = argv[++i];
        else if (a === '--fixture' && i + 1 < argv.length) out.fixture = argv[++i];
        else if (a === '--no-eta') out.noEta = true;
    }
    return out;
}

function fileKey(file, fsImpl) {
    try {
        const st = (fsImpl || fs).statSync(file);
        return st.size + ':' + st.mtime.getTime();
    } catch (e) { return ''; }
}

function readJsonCached(cache, key, file, fsImpl) {
    const impl = fsImpl || fs;
    const fk = fileKey(file, impl);
    const token = file + '|' + fk;
    if (cache[key] && cache[key].token === token) return cache[key].value;
    let value = null;
    if (fk) {
        try { value = JSON.parse(impl.readFileSync(file, 'utf8')); } catch (e) { value = null; }
    }
    cache[key] = { token: token, value: value };
    return value;
}

function validY(value) {
    return typeof value === 'number' && isFinite(value) && Math.floor(value) === value && value >= Y_MIN && value <= Y_MAX;
}

function parseDisplay(raw, fallbackY) {
    const d = raw && typeof raw === 'object'
        ? (raw.display && typeof raw.display === 'object' ? raw.display : raw)
        : {};
    const fy = validY(fallbackY) ? fallbackY : DEFAULT_Y;
    return {
        etaOnCluster: d.etaOnCluster === true,
        etaShowEstimate: d.etaShowEstimate === true,
        etaClusterY: validY(d.etaClusterY) ? d.etaClusterY : fy,
        etaClusterYValid: validY(d.etaClusterY),
    };
}

function navHeldInfo(nav, now) {
    const out = { held: false, holdMode: '', holdUntil: 0, holdRemainingMs: 0 };
    if (!nav || typeof nav !== 'object' || nav.active !== true || nav.held !== true) return out;
    const ts = Number(nav.timestamp);
    if (!isFinite(ts) || ts <= 0) return out;
    const age = now - ts;
    const holdUntil = Number(nav.holdUntil) || 0;
    if (holdUntil <= now || age < 0 || age > NAV_HARD_MAX_AGE_MS) return out;
    out.held = true;
    out.holdMode = typeof nav.holdMode === 'string' ? nav.holdMode : '';
    out.holdUntil = holdUntil;
    out.holdRemainingMs = Math.max(0, holdUntil - now);
    return out;
}

function navActiveNow(nav, now) {
    if (!nav || typeof nav !== 'object') return false;
    if (nav.active !== true) return false;
    const man = nav.maneuver;
    if (!man || typeof man !== 'object') return false;
    if (man.actionCode !== 1 && man.actionCode !== 2) return false;
    const ts = Number(nav.timestamp);
    if (!isFinite(ts) || ts <= 0) return false;
    const age = now - ts;
    const holdUntil = Number(nav.holdUntil) || 0;
    if (nav.held === true && holdUntil > now && age >= 0 && age <= NAV_HARD_MAX_AGE_MS) return true;
    if (nav.stale === true) return false;
    return age >= 0 && age <= NAV_MAX_AGE_MS;
}

function checksAllTrue(eta) {
    const c = eta && eta.checks;
    if (!c || typeof c !== 'object') return false;
    return c.present === true && c.format === true && c.range === true && c.continuity === true && c.cross === true;
}

function eligibility(eta, display, nav, now, args) {
    const a = args || {};
    if (a.noEta) return { visible: false, reason: 'disabled' };
    if (!display || display.etaOnCluster !== true) return { visible: false, reason: 'disabled' };
    if (!navActiveNow(nav, now)) return { visible: false, reason: 'nav_inactive' };
    if (!eta || typeof eta !== 'object' || !(Number(eta.version) >= 1)) return { visible: false, reason: 'eta_missing' };
    if (eta.rejectReason !== '') return { visible: false, reason: 'eta_reject' };
    if (eta.active !== true) return { visible: false, reason: 'eta_inactive' };
    if (eta.stale === true) return { visible: false, reason: 'eta_stale' };
    const ts = Number(eta.timestamp);
    if (!isFinite(ts) || ts <= 0) return { visible: false, reason: 'eta_stale' };
    const age = now - ts;
    if (age < 0 || age > ETA_MAX_AGE_MS) return { visible: false, reason: 'eta_stale' };
    if (!checksAllTrue(eta)) return { visible: false, reason: 'checks' };
    if (typeof eta.remainingMinutes !== 'number' || !isFinite(eta.remainingMinutes) ||
        typeof eta.remainingKm !== 'number' || !isFinite(eta.remainingKm) ||
        typeof eta.etaEpochSecond !== 'number' || !isFinite(eta.etaEpochSecond)) {
        return { visible: false, reason: 'fields_missing' };
    }
    return { visible: true, reason: '' };
}

/* ---------- text composition ---------- */

function pad2(n) {
    return (n < 10 ? '0' : '') + String(n);
}

function arrivalHHMM(epochSecond) {
    const d = new Date(Number(epochSecond) * 1000);
    if (isNaN(d.getTime())) return '';
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
}

function formatKmNumber(km) {
    const v = Number(km);
    if (!isFinite(v)) return '';
    if (Math.abs(v - Math.round(v)) < 1e-9) return String(Math.round(v));
    return v.toFixed(1);
}

function estimateStyle(eta, display) {
    return !!(eta && eta.estimate === true && display && display.etaShowEstimate === true);
}

function styleColors(est) {
    return {
        num: est ? C_UNIT : C_WHITE,
        unit: C_UNIT,
        iconStroke: est ? C_UNIT : C_ICON,
        accent: est ? C_UNIT : C_ACCENT,
        hub: est ? C_UNIT : C_HUB,
        sepRgb: est ? [C_UNIT[0], C_UNIT[1], C_UNIT[2]] : [SEP_RGB[0], SEP_RGB[1], SEP_RGB[2]],
    };
}

function alphaColor(rgbColor, alpha255) {
    return util.withAlpha(rgbColor, alpha255 / 255);
}

/**
 * Compose the ETA row with width fallback A -> B -> C (real text measurement):
 *  A: [clock] {t} 分钟 | [road] {d} km | [flag] {HH:MM}
 *  B: [clock] {t} 分钟 | [road] {d} km
 *  C: [clock] {t} 分钟   (time only; the old C flag mismatch is gone)
 * Font sizes stay 28/16 (never shrunk). Returns {combo, parts, width, ...};
 * every part has kind 'icon' | 'gap' | 'sep' | 'text', width `w` and `off`.
 */
function composeEtaRow(eta, display, font) {
    const est = estimateStyle(eta, display);
    const prefix = est ? '~' : '';
    const colors = styleColors(est);
    const timeNum = prefix + String(Math.round(Number(eta.remainingMinutes)));
    const kmNumber = prefix + formatKmNumber(eta.remainingKm);
    const arrivalText = prefix + arrivalHHMM(eta.etaEpochSecond);

    function mkGap(w) { return { kind: 'gap', w: w }; }
    function mkText(text, size, bold, color) {
        return { kind: 'text', text: text, size: size, bold: !!bold, color: color, w: util.textWidth(font, text, size) };
    }
    function mkIcon(icon) {
        return { kind: 'icon', icon: icon, w: ICON_BOX, color: colors.iconStroke, accent: colors.accent, hub: colors.hub };
    }
    function group(icon, num, unit) {
        const parts = [mkIcon(icon), mkGap(ICON_GAP), mkText(num, S_VALUE, true, colors.num)];
        if (unit) parts.push(mkGap(VALUE_GAP), mkText(unit, S_UNIT, false, colors.unit));
        return parts;
    }
    function mkSep() {
        return {
            kind: 'sep', w: SEP_BLOCK, gap: SEP_GAP, lineW: SEP_W, y0: SEP_Y0, y1: SEP_Y1,
            peak: SEP_ALPHA_PEAK, rgb: colors.sepRgb.slice(),
            color: [colors.sepRgb[0], colors.sepRgb[1], colors.sepRgb[2], SEP_ALPHA_PEAK],
        };
    }
    function copy(list) {
        return list.map(function (p) { return Object.assign({}, p); });
    }
    const G1 = group('clock', timeNum, '分钟');
    const G2 = group('road', kmNumber, 'km');
    const G3 = group('flag', arrivalText, null);
    const cands = {
        A: copy(G1).concat([mkSep()], copy(G2), [mkSep()], copy(G3)),
        B: copy(G1).concat([mkSep()], copy(G2)),
        C: copy(G1),
    };
    function prep(list) {
        let off = 0;
        const parts = list.map(function (p) {
            const q = Object.assign({}, p, { off: off });
            off += q.w;
            return q;
        });
        return { parts: parts, total: off };
    }
    const built = { A: prep(cands.A), B: prep(cands.B), C: prep(cands.C) };
    let combo = 'A';
    if (built.A.total > LAYER_W) {
        combo = 'B';
        if (built.B.total > LAYER_W) combo = 'C';
    }
    const sel = built[combo];
    return {
        combo: combo,
        parts: sel.parts,
        width: sel.total,
        estimate: est,
        colors: colors,
        timeText: timeNum + '分钟',
        kmNumber: kmNumber,
        kmUnit: 'km',
        arrivalText: arrivalText,
        baseline: BASELINE,
        style: STYLE_REV,
        totals: { A: built.A.total, B: built.B.total, C: built.C.total },
    };
}

function drawClockIcon(cv, cx, cy, stroke, accent, hub) {
    cv.strokeCircle(cx, cy, 13.2, 1.55, alphaColor(stroke, 220));
    cv.line(cx, cy - 12.3, cx, cy - 9.8, 1.5, alphaColor(stroke, 230));
    cv.line(cx + 9.8, cy, cx + 12.3, cy, 1.5, alphaColor(stroke, 140));
    cv.line(cx, cy + 9.8, cx, cy + 12.3, 1.5, alphaColor(stroke, 140));
    cv.line(cx - 12.3, cy, cx - 9.8, cy, 1.5, alphaColor(stroke, 140));
    cv.line(cx, cy, cx, cy - 8.4, 2.3, accent);
    cv.line(cx, cy, cx + 4.8, cy + 2.9, 2.3, accent);
    cv.fillCircle(cx, cy, 2.1, hub);
}

function drawRoadIcon(cv, cx, cy, stroke, accent) {
    cv.line(cx - 9.5, cy + 12.0, cx - 4.8, cy - 11.0, 1.9, stroke);
    cv.line(cx + 9.5, cy + 12.0, cx + 4.8, cy - 11.0, 1.9, stroke);
    cv.line(cx, cy + 10.0, cx, cy + 6.0, 1.5, stroke);
    cv.line(cx, cy + 3.4, cx, cy - 0.6, 1.5, stroke);
    cv.line(cx, cy - 3.8, cx, cy - 8.8, 1.7, accent);
    cv.fillCircle(cx, cy - 11.0, 2.0, accent);
}

function drawFlagIcon(cv, cx, cy, stroke, accent) {
    cv.line(cx - 6.5, cy + 14.0, cx - 6.5, cy - 11.0, 1.9, stroke);
    cv.polyline([
        [cx - 6.5, cy - 10.5],
        [cx + 8.0, cy - 6.0],
        [cx - 6.5, cy - 1.5],
    ], 1.9, stroke, false);
    cv.fillCircle(cx - 6.5, cy + 14.0, 2.2, accent);
}

function drawEtaIcon(cv, name, cx, cy, stroke, accent, hub) {
    if (name === 'clock') drawClockIcon(cv, cx, cy, stroke, accent, hub);
    else if (name === 'road') drawRoadIcon(cv, cx, cy, stroke, accent);
    else if (name === 'flag') drawFlagIcon(cv, cx, cy, stroke, accent);
}

function drawSepHairline(cv, x, rgb) {
    for (let y = SEP_Y0; y <= SEP_Y1; y++) {
        const t = (y - SEP_Y0) / Math.max(1, SEP_Y1 - SEP_Y0);
        const a = Math.sin(Math.PI * t) * SEP_ALPHA_PEAK;
        if (a > 1) cv.blend(x, y, rgb[0], rgb[1], rgb[2], a / 255);
    }
}

function renderEtaRow(eta, display, font) {
    const composed = composeEtaRow(eta, display, font);
    const cv = new util.HudCanvas(LAYER_W, LAYER_H);
    const x0 = Math.round((LAYER_W - composed.width) / 2);
    for (let i = 0; i < composed.parts.length; i++) {
        const part = composed.parts[i];
        if (part.kind === 'icon') {
            drawEtaIcon(cv, part.icon, x0 + part.off + ICON_BOX / 2, CY, part.color, part.accent, part.hub);
        } else if (part.kind === 'sep') {
            drawSepHairline(cv, Math.round(x0 + part.off + SEP_GAP), part.rgb);
        } else if (part.kind === 'text') {
            cv.drawOutlinedText(font, part.text, x0 + part.off, BASELINE, 0, part.size, part.color, 'left', part.bold, C_OUTLINE, 1);
        }
    }
    const texts = composed.parts.filter(function (pt) { return pt.kind === 'text'; })
        .map(function (pt) { return pt.text; }).join('');
    const key = [KEY_VERSION, composed.combo, texts, composed.estimate ? 1 : 0, composed.estimate ? '~' : '', BASELINE, STYLE_REV].join('|');
    return {
        canvas: cv, combo: composed.combo, width: composed.width, estimate: composed.estimate,
        key: key, texts: texts, baseline: BASELINE, style: STYLE_REV,
    };
}

function canCompose(eta) {
    return !!(eta && typeof eta === 'object' &&
        typeof eta.remainingMinutes === 'number' && isFinite(eta.remainingMinutes) &&
        typeof eta.remainingKm === 'number' && isFinite(eta.remainingKm) &&
        typeof eta.etaEpochSecond === 'number' && isFinite(eta.etaEpochSecond));
}

/* ---------- controller ---------- */

function createEtaController(options) {
    const opts = options || {};
    const args = opts.args || parseArgs([]);
    const clock = opts.clock || function () { return Date.now(); };
    const fsImpl = opts.fs || fs;
    const cr = opts.cr || null;
    const cache = {};
    const self = {
        args: args,
        ready: false,
        layerRef: 0,
        layerY: null,
        needFullResend: false,
        lastKey: '',
        renderedKey: '',
        visible: false,
        reason: 'disabled',
        upload: { bytesTotal: 0, lastFrameBytes: 0, frames: 0 },
        errors: [],
        font: opts.font || null,
        lastDocText: '',
        lastWriteAt: 0,
        lastDisplay: null,
        lastEta: null,
        combo: '',
        width: null,
        targetState: '',
        closed: false,
    };

    function pushError(msg) {
        const t = String(msg || '').slice(0, 200);
        if (self.errors.indexOf(t) < 0) self.errors.push(t);
        if (self.errors.length > 8) self.errors.shift();
        log(t);
    }

    function getFont() {
        if (self.font) return self.font;
        try { self.font = mediaMod.loadFont(__dirname); }
        catch (e) { pushError('font load failed: ' + (e && e.message || e)); self.font = null; }
        return self.font;
    }

    function ensureLayer(y) {
        if (!cr) return 0;
        if (!self.layerRef) {
            const ref = cr.image({
                target: args.target, klass: 'overlay', z: LAYER_Z,
                x: LAYER_X, y: y, w: LAYER_W, h: LAYER_H, iw: LAYER_W, ih: LAYER_H,
                visible: false, contend: false,
            });
            if (ref) {
                self.layerRef = ref;
                self.layerY = y;
            }
            return ref;
        }
        if (self.layerY !== y) {
            cr.set(self.layerRef, { y: y });
            self.layerY = y;
            self.lastKey = '';
        }
        return self.layerRef;
    }

    function writeDiag(now) {
        const eta = self.lastEta;
        const display = self.lastDisplay || parseDisplay(null, args.etaY);
        const navHeld = navHeldInfo(self.lastNav, now);
        const doc = {
            version: 1,
            updatedAt: now,
            enabled: !args.noEta,
            configEnabled: display.etaOnCluster === true,
            visible: !!self.visible,
            reason: self.reason || '',
            eta: {
                version: eta && eta.version !== undefined ? eta.version : 0,
                active: !!(eta && eta.active === true),
                stale: !!(eta && eta.stale === true),
                ageMs: eta && eta.timestamp ? Math.max(0, now - Number(eta.timestamp)) : null,
                remainingMinutes: eta && typeof eta.remainingMinutes === 'number' ? eta.remainingMinutes : null,
                remainingKm: eta && typeof eta.remainingKm === 'number' ? eta.remainingKm : null,
                etaEpochSecond: eta && typeof eta.etaEpochSecond === 'number' ? eta.etaEpochSecond : null,
                etaText: eta && typeof eta.etaText === 'string' ? eta.etaText : null,
                estimate: !!(eta && eta.estimate === true),
                confidence: eta && typeof eta.confidence === 'number' ? eta.confidence : 0.0,
                rejectReason: eta && typeof eta.rejectReason === 'string' ? eta.rejectReason : '',
                navHeld: navHeld.held,
                navHoldMode: navHeld.holdMode,
                navHoldRemainingMs: navHeld.holdRemainingMs,
            },
            layer: {
                created: !!self.layerRef,
                visible: self.visible,
                ref: self.layerRef,
                x: LAYER_X,
                y: self.layerY === null ? display.etaClusterY : self.layerY,
                w: LAYER_W,
                h: LAYER_H,
                z: LAYER_Z,
                target: args.target,
            },
            renderedKey: self.renderedKey || '',
            style: STYLE_REV,
            combo: self.combo || '',
            width: typeof self.width === 'number' ? self.width : null,
            upload: {
                bytesTotal: self.upload.bytesTotal,
                lastFrameBytes: self.upload.lastFrameBytes,
                frames: self.upload.frames,
            },
            target: {
                name: args.target,
                state: self.targetState || '',
            },
            errors: self.errors.slice(0, 8),
        };
        const text = JSON.stringify(doc);
        if (text !== self.lastDocText || now - self.lastWriteAt >= 1000) {
            try {
                util.writeJsonAtomic(path.join(args.runtimeDir, 'cluster-eta.json'), doc);
            } catch (e) {
                pushError('cluster-eta.json write failed: ' + (e && e.message || e));
            }
            self.lastDocText = text;
            self.lastWriteAt = now;
        }
        return doc;
    }

    self.step = function (nowMs) {
        if (self.closed) return null;
        const now = typeof nowMs === 'number' ? nowMs : clock();
        try {
            return stepInner(now);
        } catch (e) {
            pushError('tick error: ' + (e && e.stack || e));
            self.visible = false;
            self.reason = 'error';
            return writeDiag(now);
        }
    };

    function stepInner(now) {
        self.errors = [];
        const display = parseDisplay(readJsonCached(cache, 'display', args.displaySettings, fsImpl), args.etaY);
        const eta = readJsonCached(cache, 'eta', args.eta, fsImpl);
        const nav = readJsonCached(cache, 'nav', args.nav, fsImpl);
        self.lastDisplay = display;
        self.lastEta = eta;
        self.lastNav = nav;
        const y = display.etaClusterY;
        const el = eligibility(eta, display, nav, now, args);

        if (!self.ready) {
            self.reason = el.visible ? 'waiting_renderer' : el.reason;
            self.visible = false;
            self.combo = '';
            self.width = null;
            if (canCompose(eta) && self.font) {
                try {
                    const pendingRow = composeEtaRow(eta, display, self.font);
                    self.combo = pendingRow.combo;
                    self.width = pendingRow.width;
                } catch (e) {}
            }
            return writeDiag(now);
        }
        const font = getFont();
        if (!font) {
            self.visible = false;
            self.reason = 'font_unavailable';
            return writeDiag(now);
        }
        if (!el.visible) {
            if (self.layerRef && self.visible) {
                try { cr.set(self.layerRef, { visible: false }); } catch (e) {}
            }
            self.visible = false;
            self.reason = el.reason;
            self.renderedKey = '';
            self.lastKey = '';
            self.combo = '';
            self.width = null;
            if (canCompose(eta)) {
                try {
                    const hiddenRow = composeEtaRow(eta, display, font);
                    self.combo = hiddenRow.combo;
                    self.width = hiddenRow.width;
                } catch (e) {}
            }
            return writeDiag(now);
        }
        // visible path
        const ref = ensureLayer(y);
        if (!ref) {
            self.visible = false;
            self.reason = 'layer_unavailable';
            return writeDiag(now);
        }
        const rendered = renderEtaRow(eta, display, font);
        const key = rendered.key + '|y=' + y;
        if (key !== self.lastKey || self.needFullResend) {
            if (cr.pixels(ref, null, rendered.canvas.data)) {
                self.upload.frames++;
                self.upload.lastFrameBytes = rendered.canvas.data.length;
                self.upload.bytesTotal += rendered.canvas.data.length;
            }
            cr.set(ref, { visible: true });
            self.lastKey = key;
            self.renderedKey = key;
            self.needFullResend = false;
        } else if (self.visible !== true) {
            cr.pixels(ref, null, rendered.canvas.data);
            cr.set(ref, { visible: true });
            self.upload.frames++;
            self.upload.lastFrameBytes = rendered.canvas.data.length;
            self.upload.bytesTotal += rendered.canvas.data.length;
        }
        if (args.dumpDir) {
            try {
                util.mkdirp(args.dumpDir);
                util.writeFileAtomic(path.join(args.dumpDir, 'cluster-eta.png'), util.encodePng(rendered.canvas));
            } catch (e) { pushError('dump failed: ' + (e && e.message || e)); }
        }
        self.visible = true;
        self.reason = '';
        self.combo = rendered.combo;
        self.width = rendered.width;
        return writeDiag(now);
    }

    self.handleReady = function () {
        self.ready = true;
        self.needFullResend = true;
    };
    self.handleTarget = function (target, state) {
        if (target === args.target) self.targetState = state || '';
    };
    self.handleRefused = function (op, ref, reason) {
        pushError('refused ' + op + ' ref=' + ref + ' ' + reason);
    };
    self.handleLayer = function (ref, state, reason) {
        if (state === 'error') pushError('layer error ref=' + ref + ' ' + reason);
    };
    self.handleDisconnected = function () {
        self.ready = false;
        self.visible = false;
    };
    self.close = function () {
        self.closed = true;
    };

    if (cr && typeof cr.on === 'function') {
        cr.on('ready', self.handleReady);
        cr.on('target', self.handleTarget);
        cr.on('refused', self.handleRefused);
        cr.on('layer', self.handleLayer);
        cr.on('disconnected', self.handleDisconnected);
    }
    return self;
}

/* ---------- fixture / offline dump ---------- */

function runFixture(args) {
    const font = mediaMod.loadFont(__dirname);
    const fixture = JSON.parse(fs.readFileSync(args.fixture, 'utf8'));
    const now = typeof fixture.now === 'number' ? fixture.now : Date.now();
    const display = parseDisplay({ display: Object.assign({
        etaOnCluster: true, etaShowEstimate: false, etaClusterY: DEFAULT_Y,
    }, fixture.display || {}) }, args.etaY);
    const nav = fixture.nav || null;
    const eta = fixture.eta || null;
    const el = eligibility(eta, display, nav, now, args);
    let summary;
    if (el.visible) {
        const rendered = renderEtaRow(eta, display, font);
        if (args.dumpDir) {
            util.mkdirp(args.dumpDir);
            const name = fixture.name || 'eta-fixture';
            util.writeFileAtomic(path.join(args.dumpDir, name + '.png'), util.encodePng(rendered.canvas));
        }
        summary = {
            name: fixture.name || 'eta-fixture', visible: true, combo: rendered.combo,
            width: rendered.width, estimate: rendered.estimate, key: rendered.key,
            baseline: rendered.baseline, style: rendered.style,
        };
    } else {
        summary = { name: fixture.name || 'eta-fixture', visible: false, reason: el.reason, style: STYLE_REV };
        if (canCompose(eta)) {
            try {
                const row = composeEtaRow(eta, display, font);
                summary.combo = row.combo;
                summary.width = row.width;
            } catch (e) {}
        }
    }
    console.log(JSON.stringify(summary));
    return summary;
}

function main() {
    const args = parseArgs(process.argv.slice(2));
    if (args.dumpDir && args.fixture) {
        runFixture(args);
        return;
    }
    const cr = new ClusterRender('carwith_eta', args.socket);
    const controller = createEtaController({ args: args, cr: cr });
    cr.connect();
    const timer = setInterval(function () {
        try { controller.step(Date.now()); } catch (e) { log('loop: ' + (e && e.message || e)); }
    }, POLL_MS);
    controller.step(Date.now());
    function stop() {
        clearInterval(timer);
        try { controller.close(); } catch (e) {}
        try { cr.close(); } catch (e) {}
        process.exit(0);
    }
    process.once('SIGTERM', stop);
    process.once('SIGINT', stop);
}

if (require.main === module) main();

module.exports = {
    POLL_MS: POLL_MS,
    LAYER_X: LAYER_X,
    LAYER_W: LAYER_W,
    LAYER_H: LAYER_H,
    LAYER_Z: LAYER_Z,
    DEFAULT_Y: DEFAULT_Y,
    Y_MIN: Y_MIN,
    Y_MAX: Y_MAX,
    ETA_MAX_AGE_MS: ETA_MAX_AGE_MS,
    C_WHITE: C_WHITE,
    C_ACCENT: C_ACCENT,
    C_UNIT: C_UNIT,
    C_ICON: C_ICON,
    C_HUB: C_HUB,
    C_OUTLINE: C_OUTLINE,
    C_SEP: C_SEP,
    SEP_RGB: SEP_RGB,
    SEP_ALPHA_PEAK: SEP_ALPHA_PEAK,
    S_VALUE: S_VALUE,
    S_UNIT: S_UNIT,
    ICON_BOX: ICON_BOX,
    ICON_GAP: ICON_GAP,
    VALUE_GAP: VALUE_GAP,
    SEP_GAP: SEP_GAP,
    SEP_W: SEP_W,
    SEP_BLOCK: SEP_BLOCK,
    CY: CY,
    BASELINE: BASELINE,
    SEP_Y0: SEP_Y0,
    SEP_Y1: SEP_Y1,
    KEY_VERSION: KEY_VERSION,
    STYLE_REV: STYLE_REV,
    parseArgs: parseArgs,
    parseDisplay: parseDisplay,
    NAV_HARD_MAX_AGE_MS: NAV_HARD_MAX_AGE_MS,
    navActiveNow: navActiveNow,
    navHeldInfo: navHeldInfo,
    eligibility: eligibility,
    composeEtaRow: composeEtaRow,
    renderEtaRow: renderEtaRow,
    createEtaController: createEtaController,
    runFixture: runFixture,
};

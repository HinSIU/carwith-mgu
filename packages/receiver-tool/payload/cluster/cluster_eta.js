'use strict';

/**
 * CarWith cluster bottom ETA service (target panel, z=22, 400x40).
 *
 * Reads eta.json / nav.json / display.json every 120 ms and renders the ETA
 * row (remaining time · distance · arrival clock) with cluster-render.
 * Hidden entirely when navigation is inactive, eta is inactive/stale/rejected,
 * fields are null or any validation check is false; never draws "--" or an
 * empty placeholder. Transparent layer, no backdrop card.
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

const C_WHITE = [242, 246, 251, 255];
const C_ACCENT = [255, 154, 74, 255];
const C_UNIT = [142, 166, 191, 255];
const C_SEP = [142, 166, 191, 153];
const C_OUTLINE = [2, 6, 12, 240];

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

function navActiveNow(nav, now) {
    if (!nav || typeof nav !== 'object') return false;
    if (nav.active !== true || nav.stale === true) return false;
    const man = nav.maneuver;
    if (!man || typeof man !== 'object') return false;
    if (man.actionCode !== 1 && man.actionCode !== 2) return false;
    const ts = Number(nav.timestamp);
    if (!isFinite(ts) || ts <= 0) return false;
    const age = now - ts;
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

function makeParts(eta, display) {
    const est = estimateStyle(eta, display);
    const prefix = est ? '~' : '';
    const numColor = est ? C_UNIT : C_WHITE;
    const unitColor = C_UNIT;
    const sepColor = est ? C_UNIT : C_SEP;
    const arrivalColor = est ? C_UNIT : C_ACCENT;
    const timeText = prefix + Math.round(Number(eta.remainingMinutes)) + '分钟';
    const kmNumber = prefix + formatKmNumber(eta.remainingKm);
    const kmUnit = ' km';
    const arrival = prefix + arrivalHHMM(eta.etaEpochSecond);
    return {
        estimate: est,
        timeText: timeText,
        kmNumber: kmNumber,
        kmUnit: kmUnit,
        arrivalText: arrival,
        flag: { kind: 'icon', icon: 'flag', w: 20, color: unitColor, dot: est ? C_UNIT : C_ACCENT },
        time: { kind: 'text', text: timeText, size: 26, bold: true, color: numColor },
        sep1: { kind: 'text', text: ' · ', size: 24, bold: false, color: sepColor },
        km: { kind: 'text', text: kmNumber, size: 26, bold: true, color: numColor },
        unit: { kind: 'text', text: kmUnit, size: 16, bold: false, color: unitColor },
        sep2: { kind: 'text', text: ' · ', size: 24, bold: false, color: sepColor },
        clock: { kind: 'icon', icon: 'clock', w: 20, color: unitColor },
        arrival: { kind: 'text', text: arrival, size: 24, bold: true, color: arrivalColor },
    };
}

function partWidth(font, part) {
    if (part.kind === 'icon') return part.w + 4;
    return util.textWidth(font, part.text, part.size);
}

/**
 * Compose the ETA row with width fallback A -> B -> C:
 *  A: time + km + arrival; B: time + km; C: time only. Never shrinks text
 * below 20px (the fixed sizes are 16/24/26). Returns {combo, parts, width, ...}.
 */
function composeEtaRow(eta, display, font) {
    const p = makeParts(eta, display);
    const groups = {
        flag: [p.flag],
        time: [p.time],
        sep1: [p.sep1],
        km: [p.km, p.unit],
        sep2: [p.sep2],
        clock: [p.clock],
        arrival: [p.arrival],
    };
    function build(keys) {
        let parts = [];
        for (let i = 0; i < keys.length; i++) {
            parts = parts.concat(groups[keys[i]]);
        }
        let width = 0;
        for (let i = 0; i < parts.length; i++) width += partWidth(font, parts[i]);
        return { parts: parts, width: width };
    }
    let combo = 'A';
    let built = build(['flag', 'time', 'sep1', 'km', 'sep2', 'clock', 'arrival']);
    if (built.width > LAYER_W) {
        combo = 'B';
        built = build(['flag', 'time', 'sep1', 'km']);
    }
    if (built.width > LAYER_W) {
        combo = 'C';
        built = build(['flag', 'time']);
    }
    return {
        combo: combo,
        parts: built.parts,
        width: built.width,
        estimate: p.estimate,
        timeText: p.timeText,
        kmNumber: p.kmNumber,
        kmUnit: p.kmUnit,
        arrivalText: p.arrivalText,
        flag: p.flag,
        clock: p.clock,
    };
}

function drawFlag(ctx, x, color, dotColor) {
    // thin flag: pole with an orange dot, small pennant
    ctx.line(x + 3, 9, x + 3, 27, 1.5, color);
    ctx.line(x + 3, 10, x + 14, 13, 1.5, color);
    ctx.line(x + 14, 13, x + 3, 16, 1.5, color);
    ctx.fillCircle(x + 3, 8.5, 2.2, dotColor);
}

function drawClock(ctx, x, color) {
    // thin 18px clock
    const cx = x + 9, cy = 18, r = 7;
    ctx.strokeCircle(cx, cy, r, 1.5, color);
    ctx.line(cx, cy, cx, cy - 4.5, 1.5, color);
    ctx.line(cx, cy, cx + 3.5, cy + 1.5, 1.5, color);
}

function renderEtaRow(eta, display, font) {
    const composed = composeEtaRow(eta, display, font);
    const cv = new util.HudCanvas(LAYER_W, LAYER_H);
    let x = Math.round((LAYER_W - composed.width) / 2);
    const baseline = 27;
    for (let i = 0; i < composed.parts.length; i++) {
        const part = composed.parts[i];
        if (part.kind === 'icon') {
            if (part.icon === 'flag') drawFlag(cv, x, part.color, composed.flag.dot);
            else if (part.icon === 'clock') drawClock(cv, x, part.color);
            x += part.w + 4;
            continue;
        }
        const w = util.textWidth(font, part.text, part.size);
        cv.drawOutlinedText(font, part.text, x, baseline, 0, part.size, part.color, 'left', part.bold, C_OUTLINE, 1);
        x += w;
    }
    const texts = composed.parts.filter(function (pt) { return pt.kind === 'text'; })
        .map(function (pt) { return pt.text; }).join('');
    const key = [1, composed.combo, texts, composed.estimate ? 1 : 0, composed.estimate ? '~' : '', baseline].join('|');
    return { canvas: cv, combo: composed.combo, width: composed.width, estimate: composed.estimate, key: key, texts: texts };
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
        const y = display.etaClusterY;
        const el = eligibility(eta, display, nav, now, args);

        if (!self.ready) {
            self.reason = el.visible ? 'waiting_renderer' : el.reason;
            self.visible = false;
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
        };
    } else {
        summary = { name: fixture.name || 'eta-fixture', visible: false, reason: el.reason };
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
    C_OUTLINE: C_OUTLINE,
    parseArgs: parseArgs,
    parseDisplay: parseDisplay,
    navActiveNow: navActiveNow,
    eligibility: eligibility,
    composeEtaRow: composeEtaRow,
    renderEtaRow: renderEtaRow,
    createEtaController: createEtaController,
    runFixture: runFixture,
};

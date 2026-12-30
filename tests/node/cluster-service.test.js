'use strict';

// Drives cluster_media.js against a fake cluster-render socket to verify the
// layer protocol: map/panel targets, image sizes, page cycling, animation
// throttling and hiding when media becomes inactive.

const assert = require('assert');
const cp = require('child_process');
const fs = require('fs');
const net = require('net');
const os = require('os');
const path = require('path');

const MEDIA_SCRIPT = path.join(__dirname, '..', '..', 'packages', 'receiver-tool', 'payload', 'cluster', 'cluster_media.js');

function frameJson(obj) {
    const body = Buffer.from(JSON.stringify(obj), 'utf8');
    const out = Buffer.alloc(5 + body.length);
    out.writeUInt32LE(body.length + 1, 0);
    out[4] = 0x4a;
    body.copy(out, 5);
    return out;
}

function waitFor(fn, timeoutMs, label) {
    const started = Date.now();
    return new Promise((resolve, reject) => {
        (function poll() {
            let ok = false;
            try { ok = !!fn(); } catch (e) { reject(e); return; }
            if (ok) { resolve(); return; }
            if (Date.now() - started > timeoutMs) { reject(new Error('timeout waiting for ' + label)); return; }
            setTimeout(poll, 30);
        })();
    });
}

function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

async function main() {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'carwith-cluster-'));
    const socketPath = process.platform === 'win32'
        ? '\\\\.\\pipe\\carwith-cluster-test-' + process.pid + '-' + Date.now()
        : path.join(tmp, 'render.sock');
    const mediaPath = path.join(tmp, 'media.json');
    const coverPath = path.join(tmp, 'media-cover.bin');
    const vehiclePath = path.join(tmp, 'vehicle.json');
    const navPath = path.join(tmp, 'nav.json');
    const displayPath = path.join(tmp, 'display.json');

    fs.writeFileSync(mediaPath, JSON.stringify({
        active: true, title: '晴天', artist: '周杰伦', album: '叶惠美',
        lyrics: ['看到了太阳的方向', '乘着风一直往前'],
        durationMs: 240000, positionMs: 96000,
    }));
    function writeVehicle(clicks, altitudeM = 45, headingDeg = 293) {
        fs.writeFileSync(vehiclePath, JSON.stringify({
            tpms: {
                FL: { pressureBar: 2.4, tempC: 32 }, FR: { pressureBar: 2.4, tempC: 33 },
                RL: { pressureBar: 2.5, tempC: 31 }, RR: { pressureBar: 2.5, tempC: 32 },
            },
            altitudeM: altitudeM, altitudeSource: 'gps',
            headingDeg: headingDeg, headingSource: 'gps',
            v12: 12.4, soc12: 64, coolantTempC: 88, oilTempC: 92, gearboxOilC: 78,
            odoKm: 58326, tripKm: 126, instFuelL100: 7.8, avgFuelL100: 8.6,
            powerKw: 135, torqueNm: 320, boostBar: 0.58,
            gLong: 0.15, gLat: 0.39, maxG: 0.62,
            units: { tempUnit: 'C', pressUnit: 'bar', distUnit: 'km', fuelUnit: 'l_100km', powerUnit: 'kw', torqueUnit: 'nm' },
            bcClicks: clicks, lastBcAt: Date.now(), lastBcSource: 'stalk_isc', updatedAt: Date.now(),
        }));
    }
    writeVehicle(0);
    const navNow = Date.now();
    fs.writeFileSync(navPath, JSON.stringify({
        active: true, stale: false, timestamp: navNow,
        remainingDistanceMeters: 12400, remainingTimeSeconds: 4800,
        etaEpochSeconds: Math.floor(navNow / 1000) + 4800,
        roadName: '测试路',
    }));

    const layers = new Map();
    const visible = new Map();
    const frameCounts = new Map();
    const frameBytes = new Map();
    const setOps = [];
    let stderr = '';
    let badFrame = null;
    let server = null;
    let child = null;

    try {
        server = net.createServer((sock) => {
            let inbuf = Buffer.alloc(0);
            sock.on('data', (chunk) => {
                inbuf = Buffer.concat([inbuf, chunk]);
                let off = 0;
                while (inbuf.length - off >= 5) {
                    const len = inbuf.readUInt32LE(off);
                    if (inbuf.length - off < 4 + len) break;
                    const type = inbuf[off + 4];
                    const body = inbuf.slice(off + 5, off + 4 + len);
                    off += 4 + len;
                    if (type === 0x4a) {
                        let msg;
                        try { msg = JSON.parse(body.toString('utf8')); } catch (e) { badFrame = 'invalid json: ' + e.message; continue; }
                        if (msg.op === 'hello') {
                            sock.write(frameJson({ ev: 'hello', backend: 'test', targets: 'map panel', text: 1 }));
                        } else if (msg.op === 'layer') {
                            layers.set(msg.ref, msg);
                            visible.set(msg.ref, msg.visible === 1);
                        } else if (msg.op === 'set') {
                            setOps.push(msg);
                            if (msg.visible !== undefined) visible.set(msg.ref, msg.visible === 1);
                        }
                    } else if (type === 0x46) {
                        const ref = body.readUInt32LE(0);
                        const rects = body.readUInt16LE(12);
                        const head = 14 + rects * 8;
                        const pixels = body.length - head;
                        const layer = layers.get(ref);
                        frameCounts.set(ref, (frameCounts.get(ref) || 0) + 1);
                        frameBytes.set(ref, pixels);
                        if (!layer) { badFrame = 'frame for unknown layer ' + ref; continue; }
                        const expected = layer.iw * layer.ih * 4;
                        if (pixels !== expected) badFrame = 'frame size ' + pixels + ' != ' + expected + ' for layer ' + ref;
                    }
                }
                inbuf = inbuf.slice(off);
            });
            sock.on('error', () => {});
        });
        await new Promise((resolve, reject) => {
            server.once('error', reject);
            server.listen(socketPath, resolve);
        });

        child = cp.spawn(process.execPath, [
            MEDIA_SCRIPT,
            '--media', mediaPath, '--cover', coverPath, '--socket', socketPath,
            '--vehicle', vehiclePath, '--nav', navPath, '--display-settings', displayPath,
            '--target', 'map',
        ], { stdio: ['ignore', 'ignore', 'pipe'] });
        child.stderr.on('data', (d) => { stderr += d.toString('utf8'); });

        await waitFor(() => layers.size >= 6 && Array.from(layers.keys()).every((r) => frameCounts.get(r) >= 1), 8000, 'all six layers with initial frames');
        assert.strictEqual(badFrame, null, String(badFrame));

        const byTarget = (target) => Array.from(layers.values()).filter((l) => l.target === target);
        const mapLayers = byTarget('map');
        const panelLayers = byTarget('panel');
        assert.strictEqual(mapLayers.length, 3, 'map target: base + eq + knob (no cover halo)');
        assert.strictEqual(panelLayers.length, 3, 'panel target: top + bc + ETA');
        assert.ok(mapLayers.some((l) => l.class === 'content' && l.contend === 1 && l.w === 1088 && l.h === 480));
        assert.ok(mapLayers.some((l) => l.class === 'overlay' && l.x === 520 && l.y === 232 && l.w === 288 && l.h === 56));
        assert.ok(mapLayers.some((l) => l.class === 'overlay' && l.x === 312 && l.y === 418 && l.w === 502 && l.h === 44));
        assert.ok(!mapLayers.some((l) => l.x === 296 && l.y === 62), 'cover halo layer was removed');
        const top = panelLayers.find((l) => l.x === 720 && l.y === 600);
        const bc = panelLayers.find((l) => l.x === 1268 && l.y === 186);
        const eta = panelLayers.find((l) => l.x === 720 && l.y === 22);
        assert.ok(top && top.w === 480 && top.h === 78, 'xView layer at bottom centre');
        assert.ok(bc && bc.w === 392 && bc.h === 338, 'BC layer');
        assert.ok(eta && eta.w === 480 && eta.h === 78, 'ETA layer at top centre');
        for (const l of layers.values()) {
            assert.ok(l.iw === l.w && l.ih === l.h, 'image buffer matches layer rect');
            assert.ok((frameCounts.get(l.ref) || 0) >= 1, 'every layer gets pixels');
            assert.ok(visible.get(l.ref) === true, 'every layer shown after ready');
        }
        // Map base is fully rendered; overlays are transparent outside their content.
        const baseLayer = mapLayers.find((l) => l.class === 'content');
        assert.strictEqual(frameBytes.get(baseLayer.ref), 1088 * 480 * 4);
        const topFrameBefore = frameCounts.get(top.ref);
        const bcFrameBefore = frameCounts.get(bc.ref);
        const baseFrameBefore = frameCounts.get(baseLayer.ref);
        assert.ok(bcFrameBefore >= 1);
        // No automatic page cycling: page 1 stays static when the file is unchanged.
        await sleep(1300);
        assert.strictEqual(frameCounts.get(bc.ref), bcFrameBefore, 'BC page 1 must not auto-switch or animate');
        // The large 1088x480 base frame stays cached while only small overlays animate.
        assert.strictEqual(frameCounts.get(baseLayer.ref), baseFrameBefore, 'base frame must not re-render for position updates');
        // Media animation overlays keep updating while active.
        const eqLayer = mapLayers.find((l) => l.x === 520 && l.y === 232);
        assert.ok(frameCounts.get(eqLayer.ref) >= 3, 'equalizer should animate');

        // One BC button click switches to static page 2 (no animated light effects).
        writeVehicle(1);
        await waitFor(() => frameCounts.get(bc.ref) >= bcFrameBefore + 1, 4000, 'BC page 2 after click');
        const afterPage2 = frameCounts.get(bc.ref);
        await sleep(700);
        assert.strictEqual(frameCounts.get(bc.ref), afterPage2, 'BC page 2 must stay static (no animated light effects)');
        // A second click switches to static page 3 (performance / G-force).
        writeVehicle(2);
        await waitFor(() => frameCounts.get(bc.ref) >= afterPage2 + 1, 3000, 'BC page 3 after second click');
        const afterPage3 = frameCounts.get(bc.ref);
        await sleep(700);
        assert.strictEqual(frameCounts.get(bc.ref), afterPage3, 'BC page 3 must stay static');
        // A third click returns to static page 1 (3-page cycle, no auto cycle).
        writeVehicle(3);
        await waitFor(() => frameCounts.get(bc.ref) >= afterPage3 + 1, 3000, 'BC page 1 after third click');
        const afterBack = frameCounts.get(bc.ref);
        await sleep(700);
        assert.strictEqual(frameCounts.get(bc.ref), afterBack, 'BC page 1 must stay static after cycling back');

        // Top panel stays static while date, altitude and compass are unchanged.
        assert.strictEqual(frameCounts.get(top.ref), topFrameBefore, 'top date+altitude+compass layer stays static');
        writeVehicle(3, 120, 293);
        await waitFor(() => frameCounts.get(top.ref) >= topFrameBefore + 1, 3000, 'top layer refresh after altitude update');
        assert.strictEqual(frameCounts.get(top.ref), topFrameBefore + 1, 'top redraws once for a new altitude');
        await sleep(400);
        assert.strictEqual(frameCounts.get(top.ref), topFrameBefore + 1, 'same altitude does not redraw the top layer');
        writeVehicle(3, 120, 10);
        await waitFor(() => frameCounts.get(top.ref) >= topFrameBefore + 2, 3000, 'top layer refresh after heading update');
        assert.strictEqual(frameCounts.get(top.ref), topFrameBefore + 2, 'top redraws once for a new heading');
        await sleep(400);
        assert.strictEqual(frameCounts.get(top.ref), topFrameBefore + 2, 'same heading/altitude does not redraw the top layer');

        // Unified panel switch hides/releases top xView, BC card and ETA together.
        fs.writeFileSync(displayPath, JSON.stringify({ media: true, panel: false }));
        await waitFor(() => visible.get(top.ref) === false && visible.get(bc.ref) === false && visible.get(eta.ref) === false,
            3000, 'top, BC and ETA hidden by panel switch');
        assert.ok(mapLayers.every((l) => visible.get(l.ref) === true), 'media stays visible when panel off');
        fs.writeFileSync(displayPath, JSON.stringify({ media: false, panel: false }));
        await waitFor(() => mapLayers.every((l) => visible.get(l.ref) === false),
            3000, 'media hidden by display switch while still active');
        assert.ok(visible.get(top.ref) === false && visible.get(bc.ref) === false && visible.get(eta.ref) === false);
        const hiddenEqCount = frameCounts.get(eqLayer.ref) || 0;
        await sleep(400);
        assert.strictEqual(frameCounts.get(eqLayer.ref) || 0, hiddenEqCount,
            'hidden media equalizer stops animating');
        // Legacy top/bc display files still map to the unified panel switch.
        fs.writeFileSync(displayPath, JSON.stringify({ media: true, top: true, bc: false }));
        await waitFor(() => mapLayers.every((l) => visible.get(l.ref) === true) &&
            visible.get(top.ref) === false && visible.get(bc.ref) === false && visible.get(eta.ref) === false,
        3000, 'legacy mixed top/bc keeps panel off');
        fs.writeFileSync(displayPath, JSON.stringify({ media: true, panel: true, xviewY: 600 }));
        await waitFor(() => mapLayers.every((l) => visible.get(l.ref) === true) &&
            visible.get(top.ref) === true && visible.get(bc.ref) === true && visible.get(eta.ref) === true,
        3000, 'panel switch re-enables media/top/BC/ETA');
        // App xView vertical fine-tune moves only the xView layer.
        fs.writeFileSync(displayPath, JSON.stringify({ media: true, panel: true, xviewY: 560 }));
        await waitFor(() => setOps.some((o) => o.ref === top.ref && o.y === 560), 3000, 'xView y moved to 560');
        const moved = setOps.filter((o) => o.ref === top.ref && o.y === 560).pop();
        assert.strictEqual(moved.y, 560);
        assert.ok(!setOps.some((o) => o.ref === bc.ref && o.y === 560), 'BC layer stays fixed');
        // ETA vertical fine-tune moves only the ETA layer.
        fs.writeFileSync(displayPath, JSON.stringify({ media: true, panel: true, xviewY: 560, etaY: 60 }));
        await waitFor(() => setOps.some((o) => o.ref === eta.ref && o.y === 60), 3000, 'ETA y moved to 60');
        assert.ok(!setOps.some((o) => o.ref === bc.ref && o.y === 60), 'BC layer stays fixed on ETA move');
        // Navigation inactive hides ETA and returns xView to the top slot.
        fs.writeFileSync(navPath, JSON.stringify({ active: false, stale: false, timestamp: Date.now() }));
        await waitFor(() => visible.get(eta.ref) === false, 3000, 'ETA hidden when navigation inactive');
        await waitFor(() => setOps.some((o) => o.ref === top.ref && o.y === 22), 3000, 'xView returned to top when navigation inactive');
        assert.ok(visible.get(top.ref) === true && visible.get(bc.ref) === true);
        // Entering navigation again moves xView back to the bottom slot and
        // shows the top ETA (with live speed-derived fallback).
        const navNow = Date.now();
        fs.writeFileSync(navPath, JSON.stringify({
            active: true, stale: false, timestamp: navNow,
            distanceToManeuverMeters: 482,
            remainingDistanceMeters: null, remainingTimeSeconds: null, etaEpochSeconds: null,
            roadName: '测试路',
        }));
        await waitFor(() => setOps.some((o) => o.ref === top.ref && o.y === 560), 3000, 'xView back at bottom in navigation');
        await waitFor(() => visible.get(eta.ref) === true, 3000, 'ETA shown with speed fallback in navigation');
        fs.writeFileSync(navPath, JSON.stringify({ active: false, stale: false, timestamp: Date.now() }));
        await waitFor(() => visible.get(eta.ref) === false &&
            setOps.some((o) => o.ref === top.ref && o.y === 22), 3000, 'xView back at top after navigation stops');
        // Defensive freshness: an old nav.json timestamp is treated as inactive
        // even if navd stopped updating and left stale=false in the file.
        fs.writeFileSync(navPath, JSON.stringify({
            active: true, stale: false, timestamp: Date.now(),
            distanceToManeuverMeters: 482,
        }));
        await waitFor(() => visible.get(eta.ref) === true &&
            setOps.some((o) => o.ref === top.ref && o.y === 560), 3000, 'fresh nav active before stale check');
        fs.writeFileSync(navPath, JSON.stringify({
            active: true, stale: false, timestamp: Date.now() - 60000,
            distanceToManeuverMeters: 482,
        }));
        await waitFor(() => visible.get(eta.ref) === false &&
            setOps.some((o) => o.ref === top.ref && o.y === 22), 3000, 'stale timestamp treated as inactive');
        fs.writeFileSync(navPath, JSON.stringify({ active: false, stale: false, timestamp: Date.now() }));

        // Media inactive: all three map layers hide and stop animating.
        await sleep(150);
        fs.writeFileSync(mediaPath, JSON.stringify({ active: false, title: '晴天', lyrics: [] }));
        await waitFor(() => mapLayers.every((l) => visible.get(l.ref) === false), 4000, 'map layers hidden when media inactive');
        const afterHide = new Map(mapLayers.map((l) => [l.ref, frameCounts.get(l.ref) || 0]));
        await sleep(500);
        for (const l of mapLayers) {
            assert.strictEqual(frameCounts.get(l.ref) || 0, afterHide.get(l.ref), 'hidden map layer must not receive animation frames');
        }
        // Panel layers remain visible while media is inactive.
        assert.ok(visible.get(top.ref) === true);
        assert.ok(visible.get(bc.ref) === true);

        // Media becomes active again: all map layers return.
        fs.writeFileSync(mediaPath, JSON.stringify({
            active: true, title: '七里香', artist: '周杰伦', album: '七里香',
            lyrics: ['窗外的麻雀', '在电线杆上多嘴'], durationMs: 299000, positionMs: 1000,
        }));
        await waitFor(() => mapLayers.every((l) => visible.get(l.ref) === true), 4000, 'map layers shown again');
        await waitFor(() => frameCounts.get(eqLayer.ref) > (afterHide.get(eqLayer.ref) || 0) + 1, 3000, 'animation resumes');

        assert.strictEqual(badFrame, null, String(badFrame));
        assert.ok(setOps.some((m) => m.visible === 0), 'visibility hide messages were sent');
        console.log('PASS: cluster service layers, BC button page switching, animation and media hide/show');
    } catch (error) {
        if (stderr) process.stderr.write(stderr);
        throw error;
    } finally {
        if (child) { try { child.kill(); } catch (e) {} }
        if (server) { try { server.close(); } catch (e) {} }
        await sleep(80);
        try { fs.rmSync ? fs.rmSync(tmp, { recursive: true, force: true }) : null; } catch (e) {}
    }
}

main().catch((error) => { console.error(error && error.stack || error); process.exit(1); });

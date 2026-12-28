'use strict';

/**
 * Generate SOME/IP proxy configs for the CarWith vehicle bridge at runtime.
 *
 * Primary path (same as MainApp's installer): use the head unit's own
 * IFConfigGenerator/AclGenerator from AppManagement.js and the master catalog
 * /etc/oap/someip/someip-interfaces.json. Adapted from the OAP generator
 * approach used by the idrive7-apps kit (MIT License; see
 * THIRD_PARTY_NOTICES.md).
 *
 * Fallback path: if the firmware bundle format differs or the generators
 * cannot be loaded, build the proxy config directly from the catalog's
 * interface/datatype definitions (clean-room converter, reference:
 * idrive7-cockpit-plus tools/cockpit-fullview COCKPIT_LANE_INJECT). No BMW
 * code is bundled here.
 *
 * usage: node someip_gen.js <someip-interfaces.json> <manifest.json> <userId> <outDir>
 */
const fs = require('fs');
const path = require('path');

const APPMGMT = process.env.OAP_APPMGMT || '/usr/lib/oap-mainapp/src/AppManagement/AppManagement.js';
let bundleReq = null;
let bundleText = null;

function mkdirp(dir) {
    if (!dir || fs.existsSync(dir)) return;
    mkdirp(path.dirname(dir));
    try { fs.mkdirSync(dir); } catch (e) { if (!fs.existsSync(dir)) throw e; }
}

function fromFirmware(name) {
    if (!bundleText) bundleText = fs.readFileSync(APPMGMT, 'utf8');
    const m = new RegExp('"someip-interfaces-generator/' + name + '(?:\\.js)?":(\\d+)').exec(bundleText);
    if (!m) throw new Error(name + ' not found in ' + APPMGMT);
    if (!bundleReq) {
        const tail = /,\{\},\[\d+\]\)\s*;?\s*$/;
        if (!tail.test(bundleText)) throw new Error('unexpected AppManagement bundle format');
        bundleReq = new Function('require', 'return ' + bundleText.replace(tail, ',{},[])'))(require);
    }
    return bundleReq(m[1]);
}

function load(name) {
    const local = path.join(__dirname, name + '.js');
    if (!fs.existsSync(local)) return fromFirmware(name);
    const m = { exports: {} };
    const src = fs.readFileSync(local, 'utf8');
    new Function('require', 'module', 'exports', src)(require, m, m.exports);
    return m.exports;
}

/* ---- direct catalog -> proxy schema converter (fallback) ---- */

function buildInterfaceSchema(all, ifName) {
    if (!all || !all.interfaces || !all.interfaces[ifName]) return null;
    const dt = all.datatypes || {};
    function collectMembers(def) {
        let list = def.extends && dt[def.extends] ? collectMembers(dt[def.extends]) : [];
        (def.members || []).forEach(function (m) {
            const s = resolveRef(m);
            list.push(Object.assign({ n: m.name }, s));
        });
        return list;
    }
    function resolveRef(m) {
        let s = resolveType(m.dataRef);
        if (m.stringEncoding && /16/.test(m.stringEncoding)) s = Object.assign({}, s, { t: 'Utf16D' });
        if (m.stringEncoding === 'utf16be') s = Object.assign({}, s, { bo: true });
        if (m.defaultValue !== undefined) s = Object.assign({}, s, { d: m.defaultValue });
        if (m.bitWidth !== undefined) s = Object.assign({}, s, { bw: m.bitWidth });
        if (m.dimension) {
            const a = { t: 'ArrayD', e: s };
            if (m.arrayMinLength !== undefined) a.nl = m.arrayMinLength;
            if (m.arrayMaxLength !== undefined) a.xl = m.arrayMaxLength;
            return a;
        }
        return s;
    }
    function resolveType(name) {
        const def = dt[name];
        if (!def) return { t: name };
        let s;
        if (def.type === 'struct') s = { t: 'Struct', e: collectMembers(def) };
        else if (def.type === 'union') s = { t: 'Union', e: (def.members || []).map(function (m) { return Object.assign({ n: m.name }, resolveRef(m)); }) };
        else if (def.type === 'enum') {
            s = { t: 'Enum', e: def.items || {} };
            if (def.enumWidth !== undefined && def.enumWidth !== 4) s.w = def.enumWidth;
        } else if (def.type === 'map') s = { t: 'Map', k: resolveType(def.keyDataRef), v: resolveType(def.valueDataRef) };
        else if (def.type === 'array') s = resolveRef(Object.assign({}, def, { dataRef: def.dataRef, dimension: 1 }));
        else if (def.type === 'typedef') s = resolveRef(def);
        else s = { t: name };
        if (def.defaultValue !== undefined) s.d = def.defaultValue;
        if (def.bitWidth !== undefined) s.bw = def.bitWidth;
        return s;
    }
    function buildArgs(list) {
        return Array.isArray(list) && list.length
            ? { t: 'Struct', e: list.map(function (m) { return Object.assign({ n: m.name }, resolveRef(m)); }) }
            : {};
    }
    const iface = all.interfaces[ifName];
    const out = {
        name: iface.name || ifName,
        serviceId: iface.serviceId,
        version: iface.version,
        instances: (all.instanceIDs && all.instanceIDs[ifName]) || {},
        methods: {},
        fields: {},
        events: {},
        eventGroups: { fields: {}, events: {} },
    };
    Object.keys(iface.methods || {}).forEach(function (k) {
        const m = iface.methods[k];
        out.methods[k] = { id: m.methodId, schema: buildArgs(m.inputs), retSchema: buildArgs(m.outputs) };
        if (m.fireAndForget) out.methods[k].fireAndForget = true;
        if (m.reliable) out.methods[k].reliable = true;
    });
    Object.keys(iface.fields || {}).forEach(function (k) {
        const f = iface.fields[k];
        const o = { schema: resolveRef(f) };
        if (f.getter) o.getter = { id: f.getter.id };
        if (f.setter) o.setter = { id: f.setter.id };
        if (f.notifier) {
            o.event = { id: f.notifier.id, groups: f.notifier.eventgroups };
            out.eventGroups.fields[f.notifier.id] = f.notifier.eventgroups;
        }
        out.fields[k] = o;
    });
    Object.keys(iface.events || {}).forEach(function (k) {
        const e = iface.events[k];
        out.events[k] = { id: e.eventId, groups: e.eventgroups, schema: buildArgs(e.outputs) };
        if (e.selective) out.events[k].selective = true;
        out.eventGroups.events[e.eventId] = e.eventgroups;
    });
    return out;
}

function directConfigs(db, manifest) {
    const out = {};
    const signals = (manifest && manifest.signals) || {};
    Object.keys(signals).forEach(function (iface) {
        const schema = buildInterfaceSchema(db, iface);
        if (schema) out[iface] = schema;
    });
    return out;
}

function main(argv) {
    if (argv.length < 4) {
        console.error('usage: node someip_gen.js <someip-interfaces.json> <manifest.json> <userId> <outDir>');
        return 2;
    }
    const dbPath = argv[0];
    const manifestPath = argv[1];
    const userId = argv[2];
    const outDir = argv[3];
    const db = JSON.parse(fs.readFileSync(dbPath, 'utf8'));
    const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8').replace(/\$\{userId\}/g, String(userId)));
    let ifs = null;
    let acl = null;
    let mode = 'firmware-generator';
    try {
        ifs = load('IFConfigGenerator').generate(db, manifest);
        acl = load('AclGenerator').generate(db, manifest);
        if (!ifs || typeof ifs !== 'object' || !Object.keys(ifs).length) throw new Error('generator returned no interfaces');
    } catch (error) {
        console.error('someip_gen: firmware generator unavailable (' + (error && error.message || error) + '); using direct schema');
        ifs = directConfigs(db, manifest);
        if (!Object.keys(ifs).length) throw new Error('no interfaces could be built from ' + dbPath);
        acl = { offers: [], requests: [] };
        mode = 'direct-schema';
    }
    mkdirp(outDir);
    let count = 0;
    Object.keys(ifs).forEach(function (id) {
        fs.writeFileSync(path.join(outDir, id.replace(/\./g, '_') + '.json'), JSON.stringify(ifs[id]));
        count++;
    });
    fs.writeFileSync(path.join(outDir, 'acl.json'), JSON.stringify(acl));
    fs.writeFileSync(path.join(outDir, 'generator.json'), JSON.stringify({ mode: mode, count: count, at: Date.now() }));
    console.log('generated ' + count + ' interface configs + acl.json (' + mode + ')');
    return 0;
}

if (require.main === module) {
    try {
        process.exit(main(process.argv.slice(2)));
    } catch (error) {
        console.error('someip_gen failed: ' + (error && error.stack || error));
        process.exit(1);
    }
}

module.exports = { main: main, buildInterfaceSchema: buildInterfaceSchema, directConfigs: directConfigs };

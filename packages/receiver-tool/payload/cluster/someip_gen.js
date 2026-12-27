'use strict';

/**
 * Generate SOME/IP proxy configs for the CarWith vehicle bridge at runtime.
 *
 * Adapted from kit/tools/oapgen/gen.js in cauliflowermossgrape/idrive7-apps
 * (MIT License; see THIRD_PARTY_NOTICES.md). It reuses the head
 * unit's own IFConfigGenerator from MainApp's AppManagement bundle and the
 * master catalog /etc/oap/someip/someip-interfaces.json; no BMW code is
 * bundled here.
 *
 * usage: node someip_gen.js <someip-interfaces.json> <manifest.json> <userId> <outDir>
 */
const fs = require('fs');
const path = require('path');

const APPMGMT = process.env.OAP_APPMGMT || '/usr/lib/oap-mainapp/src/AppManagement/AppManagement.js';
let bundleReq = null;
let bundleText = null;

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

function mkdirp(dir) {
    if (!dir || fs.existsSync(dir)) return;
    mkdirp(path.dirname(dir));
    try { fs.mkdirSync(dir); } catch (e) { if (!fs.existsSync(dir)) throw e; }
}

function load(name) {
    const local = path.join(__dirname, name + '.js');
    if (!fs.existsSync(local)) return fromFirmware(name);
    const m = { exports: {} };
    const src = fs.readFileSync(local, 'utf8');
    new Function('require', 'module', 'exports', src)(require, m, m.exports);
    return m.exports;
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
    const ifs = load('IFConfigGenerator').generate(db, manifest);
    const acl = load('AclGenerator').generate(db, manifest);
    mkdirp(outDir);
    let count = 0;
    Object.keys(ifs).forEach((id) => {
        fs.writeFileSync(path.join(outDir, id.replace(/\./g, '_') + '.json'), JSON.stringify(ifs[id]));
        count++;
    });
    fs.writeFileSync(path.join(outDir, 'acl.json'), JSON.stringify(acl));
    console.log('generated ' + count + ' interface configs + acl.json');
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

module.exports = { main: main };

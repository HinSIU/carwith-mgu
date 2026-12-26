'use strict';

// Minimal OAP entry for the first Store-installable debug package.
// Node 8.16.2 / ES2017 compatible.
function report(error) {
    const message = error && (error.stack || error.message) || error;
    console.error('CarWith UI: ' + message);
    try {
        const fs = require('fs');
        const directory = '/var/opt/public/oap/oap_' + process.getuid() + '/data';
        fs.mkdirSync(directory, 0o755);
    } catch (_) {}
}

let OnlineApp;
try {
    OnlineApp = require('oap-sdk').OnlineApp;
} catch (error) {
    report(error);
    throw error;
}

const page = 'CarWithBridge';

class CarWithApplication extends OnlineApp {
    constructor() {
        super();
        this.on('error', report);
        this.on('entryPointExecute', uuid => this.openPanel(uuid).catch(report));
        this.on('shutdown', () => {
            Promise.resolve().then(() => this.destroyBundles()).catch(report).then(() => process.exit(0));
        });
    }

    async initializeApp() {
        const rhmi = this.rhmiApplication ||
            (this.getRhmiApplication ? await this.getRhmiApplication() : undefined);
        if (rhmi) {
            const entries = await this.getEntryPoints();
            const entry = entries && entries[0];
            if (!entry) throw Error('The OAP manager did not supply the CarWith entry');
            const uuid = entry.getDescription().uuid;
            this.entryUuid = uuid;
            await entry.init();
            const state = rhmi.getByName(page);
            if (!state) throw Error('The CarWith RHMI page was not loaded');
            await state.updateResources();
            if (rhmi.flush) await rhmi.flush();
            await rhmi.mapEntryState(uuid, state);
            state.on('visible', event => {
                if (event && (event.visible === false || event.visible === 0)) {
                    Promise.resolve().then(() => this.unregisterHmiVisible()).catch(report);
                } else if (event && event.visible) {
                    Promise.resolve().then(() => this.registerHmiVisible()).catch(report);
                }
            });
        }
        const last = this.getLastExecutedEntryPointUuid && this.getLastExecutedEntryPointUuid();
        if (this.entryUuid && last === this.entryUuid) await this.registerActive();
        await this.initialized();
        if (last) await this.openPanel(last);
    }

    async openPanel(uuid) {
        if (!this.entryUuid || uuid !== this.entryUuid) return;
        const rhmi = this.rhmiApplication ||
            (this.getRhmiApplication ? await this.getRhmiApplication() : undefined);
        await this.registerActive();
        if (rhmi && rhmi.openEntryState) await rhmi.openEntryState(uuid);
    }
}

const app = new CarWithApplication();
app.start().then(() => app.initializeApp()).catch(report);

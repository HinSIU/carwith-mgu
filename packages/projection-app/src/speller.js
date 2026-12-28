'use strict';

// Open the ID7 system free-text speller (same platform use case used by the
// MGU Store). Resolves the confirmed text, or null when the driver left the
// speller without confirming. Node 8 / ES2017.

const SPELLER_ID7 = '02076b22-d19b-4aef-9e8c-0d7305d8b88c';
const PARAM_TITLE = 4;
const PARAM_INPUT = 102;
const PARAM_CONFIRMED = 105;
const FINAL_STATES = ['ABORTED', 'FAILED', 'COMPLETED'];
const FACTORY_TIMEOUT_MS = 10000;

function withTimeout(promise, ms, label) {
    let timer = null;
    return Promise.race([
        promise,
        new Promise(function (_resolve, reject) {
            timer = setTimeout(function () { reject(new Error(label + ' timed out')); }, ms);
        }),
    ]).then(function (value) {
        if (timer) clearTimeout(timer);
        return value;
    }, function (error) {
        if (timer) clearTimeout(timer);
        throw error;
    });
}

function spell(app, title) {
    return new Promise(function (resolve, reject) {
        let inst = null;
        let subscription = null;
        let finished = false;
        let text = '';
        const finish = function (error, result) {
            if (finished) return;
            finished = true;
            const cleanup = subscription !== null && inst && inst.proxy && inst.proxy.notify
                ? Promise.resolve().then(function () { return inst.proxy.notify.unsubscribe(subscription); }).catch(function () {})
                : Promise.resolve();
            cleanup.then(function () {
                if (error) reject(error);
                else resolve(result);
            });
        };
        withTimeout(Promise.resolve().then(function () {
            return app.getUseCaseFactory();
        }), FACTORY_TIMEOUT_MS, 'use case factory')
            .then(function (factory) { return factory.create(SPELLER_ID7); })
            .then(function (created) {
                inst = created;
                return inst.proxy.init();
            })
            .then(function () { return inst.proxy.waitUntilAvailable(); })
            .then(function () {
                return inst.proxy.notify.subscribe(function (note) {
                    const params = note && note.interactionParameters;
                    if (params && typeof params.has === 'function') {
                        if (params.has(PARAM_INPUT)) text = String(params.get(PARAM_INPUT));
                        if (params.has(PARAM_CONFIRMED)) {
                            finish(null, text);
                            return;
                        }
                    }
                    if (note && FINAL_STATES.indexOf(note.interactionState) >= 0) finish(null, null);
                });
            })
            .then(function (id) {
                subscription = id === undefined ? null : id;
                if (finished) return null;
                return Promise.resolve(inst.proxy.interactionState.getValue()).then(function (state) {
                    if (state !== 'READY') throw new Error('speller state ' + state);
                    return inst.proxy.start({
                        token: inst.token,
                        startParameters: new Map([[PARAM_TITLE, String(title || '输入').slice(0, 22)]]),
                    });
                });
            })
            .catch(function (error) { finish(error); });
    });
}

module.exports = { spell: spell };

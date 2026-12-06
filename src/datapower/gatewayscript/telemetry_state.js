/**
 * telemetry_state.js
 * ------------------------------------------------------------------------------
 * DataPower API Telemetry - shared health state module.
 *
 * Required by telemetry_request.js (read) and telemetry_healthcheck.js (write).
 * The scheduled health watcher publishes { enabled, healthy, cfg, ... }; live
 * transactions only read it. Missing, expired or unreadable state means
 * telemetry is OFF (fail-safe).
 *
 * State stores (deployment setting, see STORE below):
 *   'dist'  var://dist/telemetry/state via the distributed-metadata module,
 *           expire 10 s. In-memory and shared by all transactions. Requires an
 *           operational gateway-peering object bound to distributed-variable.
 *   'file'  temporary:///telemetry-state.json. DataPower removes files written by
 *           GatewayScript in temporary:/// about 10 s after the last write, which
 *           gives the same fail-safe expiry. No extra DataPower objects needed.
 *
 * Note: when gateway-peering is not operational, any distributed-metadata call
 * terminates the transaction with an error that GatewayScript cannot catch, so
 * the module is loaded only when STORE is 'dist'.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
'use strict';

var STATE_VAR = 'var://dist/telemetry/state';
var STATE_FILE = 'temporary:///telemetry-state.json';
var STATE_TTL_S = 10;

// Deployment setting: 'file' (default, no extra objects) or 'dist' (gateway-peering).
// Kept as a constant so live transactions never read a file to choose the store.
// Set by the installer/lab tooling on the marked line. Reload GatewayScript
// (or restart the domain) after changing it.
var STORE = 'file'; // @@STATE_STORE@@

function parse(v) {
    if (!v) return null;
    if (typeof v === 'object') return v;
    try { return JSON.parse(v); } catch (e) { return null; }
}

// cb(state | null)
function read(store, cb) {
    var called = false;
    function once(v) { if (!called) { called = true; cb(v); } }
    if (store === 'dist') {
        try {
            require('distributed-metadata').getVariable(STATE_VAR, function (err, v) {
                once(err ? null : parse(v));
            });
        } catch (e) { once(null); }
        return;
    }
    try {
        var fs = require('fs');
        fs.exists(STATE_FILE, function (yes) {
            if (!yes) return once(null);
            fs.readFile(STATE_FILE, function (err, data) { once(err ? null : parse(data && data.toString())); });
        });
    } catch (e) { once(null); }
}

// cb(err | null)
function write(store, state, cb) {
    var called = false;
    function once(e) { if (!called) { called = true; cb(e || null); } }
    var json = JSON.stringify(state);
    if (store === 'dist') {
        try {
            require('distributed-metadata').setVariable(STATE_VAR, json, { expire: STATE_TTL_S }, function (err) {
                once(err ? String(err) : null);
            });
        } catch (e) { once(String(e)); }
        return;
    }
    try { require('fs').writeFile(STATE_FILE, json, function (err) { once(err ? String(err) : null); }); }
    catch (e) { once(String(e)); }
}

module.exports = { read: read, write: write, STORE: STORE, STATE_TTL_S: STATE_TTL_S };

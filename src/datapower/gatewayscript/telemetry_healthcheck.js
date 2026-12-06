/**
 * telemetry_healthcheck.js
 * ------------------------------------------------------------------------------
 * DataPower API Telemetry - background health watcher (scheduled rule).
 *
 * Runs every 3 s via:  xml-manager <...> schedule-rule "telemetry-healthcheck-rule" 3
 * No client transaction is attached; live traffic never waits on this script.
 *
 * Each run:
 *   1. Reads local:///telemetry-config.json. This is the only place the
 *      configuration file is read; changes apply within one cycle.
 *   2. In push mode (async), checks with a 1 s timeout each:
 *        health_url    Fluent Bit /api/v1/health          must return 2xx
 *        receiver_url  receiver (F5 CE) reachability      any HTTP response
 *        metrics_url   Fluent Bit /api/v1/metrics         output errors and
 *                                                         retries_failed must not rise
 *   3. Hysteresis: one failed check sets healthy=false immediately;
 *      3 consecutive passing checks set healthy=true.
 *   4. Publishes the state through telemetry_state.js. The state expires about
 *      10 s after the last write, so if the scheduler stops, telemetry turns OFF.
 *
 * In file mode no network checks are made (DataPower does not push records).
 *
 * SPDX-License-Identifier: Apache-2.0
 */
'use strict';

var RECOVER_AFTER = 3;          // consecutive passing checks before telemetry turns back on
var CONFIG_FILE = 'local:///telemetry-config.json';

var DEFAULTS = {
    enabled: true,
    mode: 'async',
    http_url: 'http://fluent-bit:9880/dp_telemetry_http',
    health_url: 'http://fluent-bit:2020/api/v1/health',
    metrics_url: 'http://fluent-bit:2020/api/v1/metrics',
    receiver_url: ''
};

var ST = require('local:///telemetry_state.js');

function done() { try { session.output.write(''); } catch (e) {} }

function log(msg) { try { console.error('F5_TELEMETRY_HEALTH: ' + msg); } catch (e) {} }

// GET url with a 1 s timeout. cb(ok, detail, body)
function probe(url, needs2xx, cb) {
    var finished = false;
    function fin(ok, detail, body) { if (!finished) { finished = true; cb(ok, detail, body); } }
    try {
        require('urlopen').open({ target: url, method: 'GET', timeout: 1 }, function (err, res) {
            if (err || !res) return fin(false, String(err || 'no response').slice(0, 120));
            var code = res.statusCode;
            var ok = needs2xx ? (code >= 200 && code < 300) : (code > 0);
            try {
                res.readAsBuffer(function (e2, buf) { fin(ok, 'HTTP ' + code, buf ? buf.toString() : ''); });
            } catch (e) { fin(ok, 'HTTP ' + code, ''); }
        });
    } catch (e) { fin(false, String(e).slice(0, 120)); }
}

function outputFailures(metricsBody) {
    try {
        var m = JSON.parse(metricsBody);
        var total = 0;
        Object.keys(m.output || {}).forEach(function (k) {
            var o = m.output[k];
            total += (o.errors || 0) + (o.retries_failed || 0);
        });
        return total;
    } catch (e) { return -1; }
}

function mergeConfig(raw) {
    var cfg = {}, k;
    for (k in DEFAULTS) cfg[k] = DEFAULTS[k];
    try {
        var p = JSON.parse(raw);
        for (k in p) if (p[k] !== undefined && p[k] !== null) cfg[k] = p[k];
    } catch (e) {}
    cfg.enabled = String(cfg.enabled).toLowerCase() !== 'false';
    cfg.mode = String(cfg.mode).toLowerCase();
    return cfg;
}

function publish(prev, cfg, passed, why, metricFailures) {
    var streak = passed ? ((prev && prev.streak) || 0) + 1 : 0;
    var wasHealthy = !!(prev && prev.healthy);
    var healthy = passed && (wasHealthy || streak >= RECOVER_AFTER);
    var state = {
        enabled: cfg.enabled,
        healthy: healthy,
        streak: streak,
        why: why,
        out_failures: metricFailures,
        checked_at: Date.now(),
        cfg: cfg
    };
    if (healthy !== wasHealthy) log((healthy ? 'HEALTHY' : 'UNHEALTHY') + ' - ' + why);
    ST.write(ST.STORE, state, function (err) {
        if (err) log('could not publish state to ' + ST.STORE + ' store (telemetry stays OFF): ' + err);
        done();
    });
}

function run(cfg, prev) {
    if (!cfg.enabled || (cfg.mode !== 'async' && cfg.mode !== 'http')) {
        return publish(prev, cfg, cfg.enabled, cfg.enabled ? 'file mode' : 'disabled by config', 0);
    }
    probe(cfg.health_url, true, function (fbOk, fbDetail) {
        if (!fbOk) return publish(prev, cfg, false, 'fluent-bit health ' + fbDetail, null);
        var checkMetrics = function () {
            probe(cfg.metrics_url, true, function (mOk, mDetail, body) {
                var failures = mOk ? outputFailures(body) : -1;
                var prevFailures = prev && typeof prev.out_failures === 'number' ? prev.out_failures : failures;
                if (failures >= 0 && prevFailures >= 0 && failures > prevFailures) {
                    return publish(prev, cfg, false,
                        'fluent-bit output errors rising (' + prevFailures + ' -> ' + failures + ')', failures);
                }
                publish(prev, cfg, true, 'all checks passed', failures);
            });
        };
        if (!cfg.receiver_url) return checkMetrics();     // receiver check is optional
        probe(cfg.receiver_url, false, function (rcvOk, rcvDetail) {
            if (!rcvOk) return publish(prev, cfg, false, 'receiver unreachable ' + rcvDetail, null);
            checkMetrics();
        });
    });
}

try {
    require('fs').readFile(CONFIG_FILE, function (err, data) {
        var cfg = mergeConfig(err ? '' : data.toString());
        ST.read(ST.STORE, function (prev) { run(cfg, prev); });
    });
} catch (e) {
    log('health check error (telemetry stays OFF): ' + e);
    done();
}

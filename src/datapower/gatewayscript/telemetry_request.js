/**
 * telemetry_request.js
 * ------------------------------------------------------------------------------
 * DataPower API Telemetry - request rule action (telemetry-req-gws, output NULL).
 *
 * This script never writes the client message. The action output is NULL and the
 * following results action (INPUT -> OUTPUT) streams the original request to the
 * backend unchanged, including its Content-Type.
 *
 * Flow:
 *   1. Read the shared state published by the health watcher (no config file
 *      read on the live path).
 *   2. If the state is missing/expired, telemetry is disabled or unhealthy, or
 *      the transaction is not sampled: return immediately. No header read, no
 *      body read, no record, no network call.
 *   3. Otherwise capture request metadata, and the body only when its type is
 *      capturable and it is within max_body_bytes, into the 'telemetry' context
 *      for telemetry_response.js.
 *
 * Privacy: hop-by-hop headers are dropped; credential headers are kept by name
 * with the value replaced by "[REDACTED]".
 *
 * All errors are contained; telemetry never affects the transaction.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
'use strict';

var ST = require('local:///telemetry_state.js');

var SKIP_HEADERS = { 'transfer-encoding': 1, 'connection': 1, 'keep-alive': 1, 'upgrade': 1,
                     'proxy-authenticate': 1, 'proxy-authorization': 1 };
var MASK_HEADERS = { 'cookie': 1, 'authorization': 1, 'x-api-key': 1, 'x-auth-token': 1,
                     'x-ibm-client-secret': 1 };

function finish() { try { session.output.write(''); } catch (e) {} }

function isValidIp(ip) {
    if (!ip || typeof ip !== 'string') return false;
    ip = ip.trim();
    return (/^(?:\d{1,3}\.){3}\d{1,3}$/.test(ip) || (/^[0-9a-fA-F:]+$/.test(ip) && ip.indexOf(':') !== -1));
}

function cleanIp(raw) {
    if (!raw || typeof raw !== 'string') return '';
    raw = raw.trim();
    if (raw.indexOf(',') !== -1) raw = raw.split(',')[0].trim();                    // X-Forwarded-For: client, proxy...
    if (/^(?:\d{1,3}\.){3}\d{1,3}:\d+$/.test(raw)) raw = raw.split(':')[0].trim();   // strip IPv4 port
    return isValidIp(raw) ? raw : '';
}

function capture(cfg) {
    var sm = require('service-metadata');
    var hm = require('header-metadata');
    var ctx = session.name('telemetry') || session.createContext('telemetry');

    function v(name) { try { return sm.getVar(name) || ''; } catch (e) { return ''; } }
    function h(name) { try { return hm.current.get(name) || ''; } catch (e) { return ''; } }

    function clientIp() {
        return cleanIp(h('X-Forwarded-For')) || cleanIp(h('X-Client-IP')) || cleanIp(h('X-Real-IP')) ||
               cleanIp(v('var://service/client-address')) || cleanIp(v('var://service/remote-address')) ||
               cleanIp(v('var://service/client-ip-address')) || '127.0.0.1';
    }

    function headers() {
        var out = {};
        try {
            var all = hm.current.get() || {};
            Object.keys(all).forEach(function (k) {
                var lk = k.toLowerCase();
                if (SKIP_HEADERS[lk]) return;
                out[lk] = MASK_HEADERS[lk] ? '[REDACTED]' : all[k];
            });
        } catch (e) {}
        return out;
    }

    // The URL as the client called it (scheme + client Host header + path and query),
    // not DataPower's internal listener address.
    function clientUrl() {
        var inUrl = v('var://service/URL-in');
        var host = h('Host');
        var m = /^(https?):\/\/[^\/]*(\/.*)?$/i.exec(inUrl);
        if (!m || !host) return inUrl;
        return m[1].toLowerCase() + '://' + host + (m[2] || '/');
    }

    var types = String(cfg.capturable_types || '').split(',').map(function (t) { return t.trim().toLowerCase(); });
    var maxBytes = parseInt(cfg.max_body_bytes, 10) || 8192;
    var captureBody = String(cfg.capture_body).toLowerCase() === 'true';
    var base = h('Content-Type').split(';')[0].trim().toLowerCase();
    var cl = parseInt(h('Content-Length') || '-1', 10);

    ctx.setVariable('sampled', 'true');
    ctx.setVariable('req-id', h('X-Request-ID') || h('X-Correlation-ID') ||
                              ('dp-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8)));
    ctx.setVariable('req-ts', String(Date.now()));
    ctx.setVariable('req-headers', JSON.stringify(headers()));
    ctx.setVariable('req-url', clientUrl());
    ctx.setVariable('req-method', v('var://service/protocol-method'));
    ctx.setVariable('client-ip', clientIp());
    ctx.setVariable('cfg', JSON.stringify(cfg));
    ctx.setVariable('req-payload', '');

    // Body is read only when it will be captured. Bodies over the limit are omitted, not truncated.
    var wantBody = captureBody && types.indexOf(base) !== -1 && !(cl > maxBytes);
    if (!wantBody) return finish();
    session.input.readAsBuffer(function (err, buf) {
        try {
            if (!err && buf && buf.length > 0 && buf.length <= maxBytes) {
                ctx.setVariable('req-payload', buf.toString('base64'));
            }
        } catch (e) {}
        finish();
    });
}

try {
    ST.read(ST.STORE, function (state) {
        try {
            if (!state || !state.enabled || !state.healthy || !state.cfg) return finish();   // OFF: passthrough
            var rate = parseInt(state.cfg.sample_rate, 10) || 1;
            if (rate > 1 && Math.random() >= 1 / rate) return finish();                       // not sampled
            capture(state.cfg);
        } catch (e) { finish(); }
    });
} catch (e) { finish(); }

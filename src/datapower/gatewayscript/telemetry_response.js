/**
 * telemetry_response.js
 * ------------------------------------------------------------------------------
 * DataPower API Telemetry - response rule action (telemetry-rsp-gws, output NULL).
 *
 * This script never writes the client response. The action output is NULL and the
 * following results action (INPUT -> OUTPUT) streams the backend response to the
 * client unchanged.
 *
 * Work is done only when telemetry_request.js captured the transaction. It then
 * builds the 13-field record and hands it off according to the mode:
 *
 *   async   Record -> TELEMETRY context; push-url = http_url;
 *           send-rule = telemetry-send-rule. The response rule's call action
 *           (telemetry-send) runs that rule, whose results-async action POSTs the
 *           record to Fluent Bit without waiting for a reply. GatewayScript makes
 *           no network call.
 *   file    console.error -> DataPower log target -> file -> Fluent Bit tail.
 *           DataPower truncates log messages at about 2,048 characters, so the
 *           record is split into numbered chunks that Fluent Bit reassembles.
 *
 * When nothing is to be sent (telemetry OFF, not sampled, file mode, any error),
 * send-rule = telemetry-skip-rule: the call action runs a rule with a single
 * NULL -> NULL results action. No send attempt, no error, no log entry.
 *
 * Privacy: set-cookie response header values are replaced by "[REDACTED]".
 *
 * SPDX-License-Identifier: Apache-2.0
 */
'use strict';

var CHUNK_SIZE = 1500;                      // file mode: below DataPower's ~2,048-char log message limit
var SEND_RULE = 'telemetry-send-rule';      // called rule: on-error continue + results-async
var SKIP_RULE = 'telemetry-skip-rule';      // called rule: does nothing
var handedOff = false;

// Selects the rule run by the telemetry-send call action. Always called exactly once.
function finish() {
    if (!handedOff) {
        handedOff = true;
        try {
            var c = session.name('telemetry') || session.createContext('telemetry');
            c.setVariable('send-rule', SKIP_RULE);
        } catch (e) {}
    }
    try { session.output.write(''); } catch (e) {}
}

function emitFile(json) {
    var cid = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    var total = Math.ceil(json.length / CHUNK_SIZE) || 1;
    for (var i = 0; i < total; i++) {
        console.error('F5_TELEMETRY_CHUNK: ' + cid + '|' + (i + 1) + '|' + total + '|' +
                      json.substr(i * CHUNK_SIZE, CHUNK_SIZE));
    }
}

function emitAsync(ctx, cfg, json) {
    var out = session.name('TELEMETRY') || session.createContext('TELEMETRY');
    out.write(json);
    ctx.setVariable('push-url', cfg.http_url);
    ctx.setVariable('send-rule', SEND_RULE);
    handedOff = true;
}

function parse(s) { try { return JSON.parse(s || '{}'); } catch (e) { return {}; } }

try {
    var ctx = session.name('telemetry');
    if (!ctx || ctx.getVariable('sampled') !== 'true') {
        finish();                           // not captured: passthrough
    } else {
        var hm = require('header-metadata');
        var sm = require('service-metadata');
        var cfg = parse(ctx.getVariable('cfg'));
        var status = 200;
        try { status = hm.current.statusCode || 200; } catch (e) {}
        var rspHeaders = {};
        try {
            var all = hm.current.get() || {};
            Object.keys(all).forEach(function (k) {
                var lk = k.toLowerCase();
                rspHeaders[lk] = (lk === 'set-cookie') ? '[REDACTED]' : all[k];
            });
        } catch (e) {}
        var base = String(rspHeaders['content-type'] || '').split(';')[0].trim().toLowerCase();
        var types = String(cfg.capturable_types || '').split(',').map(function (t) { return t.trim().toLowerCase(); });
        var maxBytes = parseInt(cfg.max_body_bytes, 10) || 8192;
        var captureBody = String(cfg.capture_body).toLowerCase() === 'true';
        var rspTs = Date.now();
        var dst = '';
        try { dst = sm.getVar('var://service/routing-url') || ''; } catch (e) {}

        var deliver = function (rspB64) {
            try {
                var record = {
                    method            : ctx.getVariable('req-method') || '',
                    url               : ctx.getVariable('req-url') || '',
                    client_ip         : ctx.getVariable('client-ip') || '127.0.0.1',
                    req_headers       : parse(ctx.getVariable('req-headers')),
                    request_timestamp : parseInt(ctx.getVariable('req-ts') || '0', 10),
                    req_payload       : ctx.getVariable('req-payload') || '',
                    rsp_status        : status,
                    rsp_headers       : rspHeaders,
                    response_timestamp: rspTs,
                    rsp_payload       : rspB64 || '',
                    req_id            : ctx.getVariable('req-id') || '',
                    dst               : dst,
                    rsp_code_details  : String(status)
                };
                var json = JSON.stringify(record);
                var mode = String(cfg.mode || 'async').toLowerCase();
                if (mode === 'async' || mode === 'http') emitAsync(ctx, cfg, json);
                else emitFile(json);
            } catch (e) {}
            finish();
        };

        // Response body is read only when it will be captured.
        if (captureBody && types.indexOf(base) !== -1) {
            session.input.readAsBuffer(function (err, buf) {
                var b64 = '';
                try { if (!err && buf && buf.length > 0 && buf.length <= maxBytes) b64 = buf.toString('base64'); } catch (e) {}
                deliver(b64);
            });
        } else {
            deliver('');
        }
    }
} catch (e) { finish(); }

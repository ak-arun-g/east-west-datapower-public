/**
 * Lab only - misbehaving telemetry receiver for resilience tests.
 *
 * Point the telemetry http_url at one of these paths to verify that client
 * traffic is never delayed or failed by a bad receiver:
 *   POST /dp_telemetry/ok     204 immediately (records are counted)
 *   POST /dp_telemetry/err    500 immediately
 *   POST /dp_telemetry/slow   204 after 5 s
 *   POST /dp_telemetry/hang   accepts the connection, never replies
 *
 * Paths contain "dp_telemetry" so the shipped add-header-policy applies.
 *
 * Status API:
 *   GET  /count?req_id=<id>   number of /ok records with exactly that req_id
 *   GET  /count?prefix=<p>    number of /ok records whose req_id starts with p
 *   GET  /last                method, path, headers and body start of the last POST
 *   POST /reset               clear
 *
 * SPDX-License-Identifier: Apache-2.0
 */
'use strict';

const http = require('http');
let ids = [];
let last = null;

http.createServer((req, res) => {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => {
        const body = Buffer.concat(chunks).toString();
        const u = new URL(req.url, 'http://x');
        if (req.method === 'GET' && u.pathname === '/count') {
            const id = u.searchParams.get('req_id');
            const p = u.searchParams.get('prefix');
            const n = id !== null ? ids.filter((x) => x === id).length
                                  : ids.filter((x) => x.startsWith(p || '')).length;
            return res.end(String(n));
        }
        if (req.method === 'GET' && u.pathname === '/last') {
            res.setHeader('Content-Type', 'application/json');
            return res.end(JSON.stringify(last));
        }
        if (req.method === 'POST' && u.pathname === '/reset') { ids = []; last = null; return res.end('{}'); }

        last = { method: req.method, path: req.url, headers: req.headers, body: body.slice(0, 300) };
        switch (u.pathname) {
        case '/dp_telemetry/ok': {
            let id = '';
            try { id = JSON.parse(body).req_id || ''; } catch (e) { /* not a record */ }
            ids.push(id);
            if (ids.length > 200000) ids.shift();
            res.writeHead(204); return res.end();
        }
        case '/dp_telemetry/err': res.writeHead(500); return res.end('error');
        case '/dp_telemetry/slow': setTimeout(() => { res.writeHead(204); res.end(); }, 5000); return;
        case '/dp_telemetry/hang': return;                          // never answer
        default: res.writeHead(404); return res.end();
        }
    });
}).listen(8080, '0.0.0.0', () => console.log('fault-sink on :8080'));

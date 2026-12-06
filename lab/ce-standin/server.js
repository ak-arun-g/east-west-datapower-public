/**
 * Lab only - F5 CE stand-in.
 *
 * Accepts telemetry the way the CE API discovery endpoint is expected to, and
 * verifies every record so the tests can assert end-to-end correctness:
 *
 *   :8443  HTTPS, mutual TLS (client certificate signed by the lab CA required)
 *          POST <any path>
 *            - header x-volterra-apisec-auth-token must equal CE_TOKEN  -> else 401
 *            - Content-Type must be application/json                     -> else 415
 *            - body: one or more JSON records (json_stream / NDJSON / array)
 *            - each record is validated against the 13-field CE schema; valid
 *              records are stored, invalid ones counted with the reason
 *
 *   :8081  HTTP status API for tests (lab network / localhost only)
 *          GET  /health                 200
 *          GET  /stats                  counters
 *          GET  /records?req_id=<id>    stored records with that exact req_id
 *          GET  /records?prefix=<p>     stored records whose req_id starts with p
 *          POST /reset                  clear records and counters
 *
 * SPDX-License-Identifier: Apache-2.0
 */
'use strict';

const fs = require('fs');
const http = require('http');
const https = require('https');
const crypto = require('crypto');

const TOKEN = Buffer.from(process.env.CE_TOKEN || '');
const MAX_RECORDS = 200000;

// CE record schema: field -> type check
const SCHEMA = {
    method: (v) => typeof v === 'string' && v.length > 0,
    url: (v) => typeof v === 'string' && /^https?:\/\//.test(v),
    client_ip: (v) => typeof v === 'string',
    req_headers: (v) => v !== null && typeof v === 'object' && !Array.isArray(v),
    request_timestamp: (v) => Number.isInteger(v) && v > 0,
    req_payload: (v) => typeof v === 'string',
    rsp_status: (v) => Number.isInteger(v),
    rsp_headers: (v) => v !== null && typeof v === 'object' && !Array.isArray(v),
    response_timestamp: (v) => Number.isInteger(v) && v > 0,
    rsp_payload: (v) => typeof v === 'string',
    req_id: (v) => typeof v === 'string' && v.length > 0,
    dst: (v) => typeof v === 'string',
    rsp_code_details: (v) => typeof v === 'string',
};
const B64 = /^[A-Za-z0-9+/]*={0,2}$/;

let records = [];
let stats;
function resetStats() {
    stats = { posts: 0, records_accepted: 0, records_invalid: 0, rejected_auth: 0, rejected_content_type: 0,
              rejected_parse: 0, max_records_per_post: 0, last_invalid_reason: null, client_cn: null };
}
resetStats();

function validate(r) {
    if (r === null || typeof r !== 'object' || Array.isArray(r)) return 'record is not an object';
    for (const k of Object.keys(SCHEMA)) {
        if (!(k in r)) return `missing field ${k}`;
        if (!SCHEMA[k](r[k])) return `bad type/value for ${k}`;
    }
    const extra = Object.keys(r).filter((k) => !(k in SCHEMA));
    if (extra.length) return `unexpected fields ${extra.join(',')}`;
    if (!B64.test(r.req_payload) || !B64.test(r.rsp_payload)) return 'payload is not base64';
    if (r.response_timestamp < r.request_timestamp) return 'response_timestamp before request_timestamp';
    return null;
}

// Splits concatenated JSON values ({..}{..}, NDJSON, or a JSON array).
function splitJson(text) {
    text = text.trim();
    if (text.startsWith('[')) return JSON.parse(text);
    const out = [];
    let depth = 0, inStr = false, esc = false, start = -1;
    for (let i = 0; i < text.length; i++) {
        const c = text[i];
        if (inStr) {
            if (esc) esc = false; else if (c === '\\') esc = true; else if (c === '"') inStr = false;
            continue;
        }
        if (c === '"') inStr = true;
        else if (c === '{') { if (depth++ === 0) start = i; }
        else if (c === '}') { if (--depth === 0) out.push(JSON.parse(text.slice(start, i + 1))); }
        else if (depth === 0 && !/\s/.test(c)) throw new Error('unexpected character outside a record');
    }
    if (depth !== 0) throw new Error('truncated record');
    return out;
}

function tokenOk(h) {
    const got = Buffer.from(String(h || ''));
    return TOKEN.length > 0 && got.length === TOKEN.length && crypto.timingSafeEqual(got, TOKEN);
}

function ingest(req, res) {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => {
        stats.posts++;
        const cert = req.socket.getPeerCertificate && req.socket.getPeerCertificate();
        stats.client_cn = (cert && cert.subject && cert.subject.CN) || null;
        if (req.method !== 'POST') { res.writeHead(405); return res.end(); }
        if (!tokenOk(req.headers['x-volterra-apisec-auth-token'])) {
            stats.rejected_auth++; res.writeHead(401); return res.end('invalid token');
        }
        const ct = String(req.headers['content-type'] || '').split(';')[0].trim().toLowerCase();
        if (ct !== 'application/json') {
            stats.rejected_content_type++; res.writeHead(415); return res.end('content-type must be application/json');
        }
        let list;
        try { list = splitJson(Buffer.concat(chunks).toString('utf8')); } catch (e) {
            stats.rejected_parse++; res.writeHead(400); return res.end('invalid json');
        }
        stats.max_records_per_post = Math.max(stats.max_records_per_post, list.length);
        for (const r of list) {
            const why = validate(r);
            if (why) { stats.records_invalid++; stats.last_invalid_reason = why; continue; }
            stats.records_accepted++;
            records.push(r);
            if (records.length > MAX_RECORDS) records.shift();
        }
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end('{"ok":true}');
    });
}

https.createServer({
    key: fs.readFileSync(process.env.TLS_KEY),
    cert: fs.readFileSync(process.env.TLS_CERT),
    ca: fs.readFileSync(process.env.TLS_CA),
    requestCert: true,
    rejectUnauthorized: true,
    minVersion: 'TLSv1.2',
}, ingest).listen(8443, '0.0.0.0', () => console.log('ce-standin: mTLS ingest on :8443'));

http.createServer((req, res) => {
    const u = new URL(req.url, 'http://x');
    const json = (code, body) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(body)); };
    if (u.pathname === '/health') return json(200, { status: 'ok' });
    if (u.pathname === '/stats') return json(200, Object.assign({ stored: records.length }, stats));
    if (u.pathname === '/reset' && req.method === 'POST') { records = []; resetStats(); return json(200, { reset: true }); }
    if (u.pathname === '/records') {
        const id = u.searchParams.get('req_id');
        const p = u.searchParams.get('prefix');
        if (id !== null) return json(200, records.filter((r) => r.req_id === id));
        if (p !== null) return json(200, records.filter((r) => r.req_id.startsWith(p)));
        return json(400, { error: 'req_id or prefix required' });
    }
    json(404, { error: 'not found' });
}).listen(8081, '0.0.0.0', () => console.log('ce-standin: status API on :8081'));

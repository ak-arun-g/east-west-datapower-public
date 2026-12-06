/**
 * Lab only - protocol-aware echo backend.
 *
 * Replies in the format of the request:
 *   application/json                    -> JSON   {"echo":true,"protocol":"json",...}
 *   application/xml, text/xml           -> XML    <EchoResponse>...
 *   SOAP 1.1 (text/xml + Envelope)      -> SOAP 1.1 envelope
 *   SOAP 1.2 (application/soap+xml)     -> SOAP 1.2 envelope
 *   GET / empty body                    -> JSON
 *   anything else                       -> text/plain echo
 *
 * Test hooks:
 *   request header x-echo-status: <code>      reply with that HTTP status
 *   request header x-echo-set-cookie: <value>  add Set-Cookie to the reply
 *
 * SPDX-License-Identifier: Apache-2.0
 */
'use strict';

const http = require('http');
const PORT = Number(process.env.PORT || 8080);

const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

function protocol(ct, body) {
    const base = String(ct || '').split(';')[0].trim().toLowerCase();
    if (base === 'application/soap+xml') return 'soap12';
    if (base === 'application/xml' || base === 'text/xml') {
        return /<(\w+:)?Envelope[\s>]/.test(body) ? 'soap11' : 'xml';
    }
    if (base === 'application/json') return 'json';
    return 'text';
}

function reply(req, body) {
    const proto = (req.method === 'GET' || body.length === 0) ? 'json' : protocol(req.headers['content-type'], body);
    const ts = new Date().toISOString();
    switch (proto) {
    case 'json': {
        let parsed = body || null;
        try { parsed = JSON.parse(body); } catch (e) { /* keep raw */ }
        return ['application/json', JSON.stringify({ echo: true, protocol: 'json', method: req.method, url: req.url, timestamp: ts, body: parsed })];
    }
    case 'xml':
        return ['application/xml; charset=utf-8',
            `<?xml version="1.0" encoding="UTF-8"?><EchoResponse><protocol>xml</protocol><method>${esc(req.method)}</method>` +
            `<url>${esc(req.url)}</url><timestamp>${ts}</timestamp><body>${esc(body)}</body></EchoResponse>`];
    case 'soap11':
        return ['text/xml; charset=utf-8',
            '<?xml version="1.0" encoding="UTF-8"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" ' +
            'xmlns:echo="urn:lab:echo:v1"><soapenv:Body><echo:EchoResponse><echo:protocol>soap11</echo:protocol>' +
            `<echo:url>${esc(req.url)}</echo:url><echo:timestamp>${ts}</echo:timestamp><echo:receivedBody>${esc(body)}</echo:receivedBody>` +
            '</echo:EchoResponse></soapenv:Body></soapenv:Envelope>'];
    case 'soap12':
        return ['application/soap+xml; charset=utf-8',
            '<?xml version="1.0" encoding="UTF-8"?><env:Envelope xmlns:env="http://www.w3.org/2003/05/soap-envelope" ' +
            'xmlns:echo="urn:lab:echo:v1"><env:Body><echo:EchoResponse><echo:protocol>soap12</echo:protocol>' +
            `<echo:url>${esc(req.url)}</echo:url><echo:timestamp>${ts}</echo:timestamp><echo:receivedBody>${esc(body)}</echo:receivedBody>` +
            '</echo:EchoResponse></env:Body></env:Envelope>'];
    default:
        return ['text/plain', `ECHO method=${req.method} url=${req.url} body=${body}`];
    }
}

http.createServer((req, res) => {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => {
        const body = Buffer.concat(chunks).toString('utf8');
        const [ct, out] = reply(req, body);
        const headers = { 'Content-Type': ct, 'Content-Length': Buffer.byteLength(out), 'X-Echo-Backend': 'lab' };
        if (req.headers['x-echo-set-cookie']) headers['Set-Cookie'] = req.headers['x-echo-set-cookie'];
        const status = Number(req.headers['x-echo-status']) || 200;
        res.writeHead(status, headers);
        res.end(out);
    });
    req.on('error', () => { res.writeHead(400); res.end(); });
}).listen(PORT, '0.0.0.0', () => console.log(`echo-backend listening on :${PORT}`));

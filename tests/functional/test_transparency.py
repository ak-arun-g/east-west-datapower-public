#!/usr/bin/env python3
"""Functional: telemetry never changes what the client sees.

Each request is sent through the control gateway (:18081, no telemetry) and the
telemetry gateway (:18080); status, content type and echoed payload must match.
Includes body-size boundaries, malformed input, a 1 MB body and concurrent
mixed-protocol traffic (no cross-talk between transactions).

Runs in both delivery modes. Usage: python3 -I tests/functional/test_transparency.py
SPDX-License-Identifier: Apache-2.0
"""
import concurrent.futures as cf
import hashlib
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
import lab  # noqa: E402

S = lab.Suite("functional-transparency")


def norm(body):
    """Echo replies carry timestamps; compare the echoed content only."""
    try:
        d = json.loads(body)
        return json.dumps(d.get("body"), sort_keys=True) + d.get("method", "")
    except Exception:  # noqa: BLE001
        s = body.decode("utf8", "replace")
        return re.sub(r"<(\w+:)?timestamp>[^<]*</(\w+:)?timestamp>", "", s)


def same(name, method, path, body=None, ct=None, headers=None):
    a = lab.call(lab.CTL, method, path, body, ct, headers)
    b = lab.call(lab.TEL, method, path, body, ct, headers)
    ok = a["status"] == b["status"] and a["ct"] == b["ct"] and norm(a["body"]) == norm(b["body"])
    S.check(name, ok, f"{b['status']} {b['ct']} {len(b['body'])}B" if ok else
            f"control={a['status']}/{a['ct']} telemetry={b['status']}/{b['ct']}")


S.section("identical responses with and without telemetry")
j = json.dumps({"k": "v", "n": [1, 2, 3], "u": "café ✓"})
same("JSON POST", "POST", "/orders/t1", j, "application/json")
same("XML POST", "POST", "/accounts/t2", "<a><b>1</b></a>", "application/xml")
same("SOAP 1.1 text/xml", "POST", "/accounts/t3",
     '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><x>1</x></s:Body></s:Envelope>',
     "text/xml; charset=utf-8")
same("SOAP 1.2", "POST", "/accounts/t4",
     '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"><e:Body><x>1</x></e:Body></e:Envelope>',
     "application/soap+xml")
same("GET", "GET", "/orders/t5")
same("GET with query string", "GET", "/orders/t6?a=1&b=two")
same("PUT", "PUT", "/orders/t7", j, "application/json")
same("DELETE", "DELETE", "/orders/t8")
same("text/plain (not captured)", "POST", "/orders/t9", "hello world", "text/plain")
same("binary octet-stream (not captured)", "POST", "/orders/t10", bytes(range(256)) * 4, "application/octet-stream")
same("empty JSON body", "POST", "/orders/t11", b"", "application/json")

S.section("body size boundaries (default max_body_bytes 8192)")
for size in (1000, 8000, 8192, 8193, 20000, 200000):
    body = json.dumps({"d": "x" * size})
    same(f"JSON body {len(body)} B", "POST", "/orders/size", body, "application/json")

S.section("malformed input")
same("invalid JSON declared as JSON", "POST", "/orders/m1", '{"a":', "application/json")
same("invalid XML declared as XML", "POST", "/accounts/m2", "<a><b></a>", "application/xml")
same("JSON body declared as XML", "POST", "/accounts/m3", '{"a":1}', "application/xml")
same("body without Content-Type", "POST", "/orders/m4", '{"a":1}')
same("4 KB URL", "GET", "/orders/" + "a" * 4000)
same("percent-encoded unicode path", "GET", "/orders/%E2%9C%93")

S.section("large body")
body = json.dumps({"d": "y" * 1_000_000})
a = lab.call(lab.CTL, "POST", "/orders/big", body, "application/json")
b = lab.call(lab.TEL, "POST", "/orders/big", body, "application/json")
S.check("1 MB JSON round-trips identically", a["status"] == b["status"] == 200 and
        hashlib.sha256(norm(a["body"]).encode()).digest() == hashlib.sha256(norm(b["body"]).encode()).digest(),
        f"control={len(a['body'])}B telemetry={len(b['body'])}B")

S.section("concurrent mixed traffic: no cross-talk")
EXP = {0: "application/json", 1: "application/xml", 2: "application/soap+xml", 3: "application/json"}
RUN = lab.run_id("mix")


def one(i):
    tag = f"{RUN}-{i}"
    k = i % 4
    h = {"X-Request-ID": tag}
    if k == 0:
        r = lab.call(lab.TEL, "POST", f"/orders/{tag}", json.dumps({"id": tag}), "application/json", h)
    elif k == 1:
        r = lab.call(lab.TEL, "POST", f"/accounts/{tag}", f"<r><id>{tag}</id></r>", "application/xml", h)
    elif k == 2:
        r = lab.call(lab.TEL, "POST", f"/accounts/{tag}",
                     f'<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"><e:Body><id>{tag}</id></e:Body></e:Envelope>',
                     "application/soap+xml", h)
    else:
        r = lab.call(lab.TEL, "GET", f"/orders/{tag}", headers=h)
    return r["status"] == 200 and r["ct"] == EXP[k] and tag.encode() in r["body"]


N = 1200
with cf.ThreadPoolExecutor(max_workers=40) as ex:
    out = list(ex.map(one, range(N)))
bad = out.count(False)
S.check(f"{N} concurrent mixed requests (c=40): correct status, type and own body", bad == 0, f"{bad} wrong")

# Regression: the skip path (telemetry OFF / not sampled) must be as transparent as the
# capture path. An earlier skip implementation changed Content-Type to application/octet-stream,
# and a refused no-op destination wrote 2-3 default-log errors per transaction.
DEFAULT_LOG = lab.RUN / "logs" / "default-log"


def log_lines():
    """Error/warning lines raised by DataPower processing (not telemetry records themselves:
    in file mode the record chunks are gatewayscript-user entries and are flushed with delay)."""
    try:
        text = DEFAULT_LOG.read_text(errors="replace")
    except OSError:
        return 0
    return sum(1 for ln in text.splitlines()
               if ("[error]" in ln or "[warn]" in ln) and "[gatewayscript-user]" not in ln)


for label, overrides in (("telemetry OFF (enabled=false)", {"enabled": "false"}),
                         ("not sampled (sample_rate=1000000)", {"sample_rate": 1000000})):
    S.section(f"skip path transparency: {label}")
    with lab.LiveConfig(**overrides):
        same(f"{label}: JSON POST", "POST", "/orders/s1", j, "application/json")
        same(f"{label}: SOAP 1.2", "POST", "/accounts/s2",
             '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope"><e:Body><x>1</x></e:Body></e:Envelope>',
             "application/soap+xml")
        same(f"{label}: GET", "GET", "/orders/s3")
        before = log_lines()
        for i in range(50):
            lab.call(lab.TEL, "GET", f"/orders/quiet{i}")
        lab.time.sleep(5)
        added = log_lines() - before
        S.check(f"{label}: 50 requests add no default-log errors", added == 0, f"{added} new error lines")
S.finish()

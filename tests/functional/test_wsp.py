#!/usr/bin/env python3
"""Functional + resilience: Web Service Proxy (WSP) with telemetry.

The lab runs two WSPs on the same WSDL (lab/datapower/wsdl/echo.wsdl, SOAP 1.1 and
SOAP 1.2 ports): the telemetry WSP (:18082) uses the shipped telemetry actions in its
request/response rules; the control WSP (:18083) has the standard results-only rules.
Every request goes to both; the client view must be identical, and the telemetry WSP
must deliver one complete, correct CE record per captured transaction.

Covers: SOAP 1.1/1.2 operations, record fields, credential masking, WSDL schema
rejection, backend faults, skip path (OFF / not sampled), concurrency without
cross-talk, and (async mode) a hung or refusing receiver.

A WSP parses every message. The recorded req_payload is the message DataPower sends
to the backend (re-serialised XML); it is compared with what the backend received and
with the client request after XML canonicalisation.

Concurrent sections compare the telemetry WSP with the control WSP under the same
load, because the WSP XML parser itself can fail under concurrency on emulated x86
(QEMU) - with or without telemetry. WSP_ENFORCE=1 (native x86) additionally requires
zero client errors under concurrency.

Runs in both delivery modes. Usage: python3 -I tests/functional/test_wsp.py
SPDX-License-Identifier: Apache-2.0
"""
import concurrent.futures as cf
import html
import json
import pathlib
import re
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
import lab  # noqa: E402

S = lab.Suite("functional-wsp")
MODE = lab.lab_mode()
RUN = lab.run_id("wsp")
WAIT = 90 if MODE == "async" else 240
ENFORCE = lab.os.environ.get("WSP_ENFORCE") == "1"
# Allowed extra client error rate of the telemetry WSP over the control WSP under the
# same concurrent load (percentage points). Emulated parsers fail at random; 0 on native.
EXTRA_ERR_PCT = float(lab.os.environ.get("WSP_EXTRA_ERR_PCT", "0" if ENFORCE else "15"))


def canon(xml_bytes):
    """XML canonical form (C14N 2.0): attribute/namespace order and declaration ignored."""
    try:
        return ET.canonicalize(xml_bytes.decode("utf8"), strip_text=True)
    except Exception:  # noqa: BLE001
        return None


def backend_received(rsp_body):
    """The request body the echo backend saw, from its <echo:receivedBody> element."""
    m = re.search(rb"<echo:receivedBody>(.*?)</echo:receivedBody>", rsp_body, re.S)
    return html.unescape(m.group(1).decode("utf8")).encode() if m else None

NS = "urn:lab:echo:v1"
P11, P12 = "/soap/echo11", "/soap/echo12"
CT11, CT12 = "text/xml; charset=utf-8", 'application/soap+xml; charset=utf-8; action="urn:{op}"'


def env11(body):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            f'xmlns:e="{NS}"><soapenv:Body>{body}</soapenv:Body></soapenv:Envelope>')


def env12(body):
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<env:Envelope xmlns:env="http://www.w3.org/2003/05/soap-envelope" '
            f'xmlns:e="{NS}"><env:Body>{body}</env:Body></env:Envelope>')


def balance(acc):
    return f"<e:GetBalance><e:account>{acc}</e:account></e:GetBalance>"


def order(sku, qty):
    return f"<e:PlaceOrder><e:sku>{sku}</e:sku><e:qty>{qty}</e:qty></e:PlaceOrder>"


def soap(port, ver, op, body, headers=None, timeout=60):
    h = dict(headers or {})
    if ver == 11:
        h["SOAPAction"] = f'"urn:{op}"'
        return lab.call(port, "POST", P11, env11(body), CT11, h, timeout=timeout)
    return lab.call(port, "POST", P12, env12(body), CT12.format(op=op), h, timeout=timeout)


def norm(b):
    """Echo replies carry timestamps and DataPower transaction ids in faults; drop them."""
    s = b.decode("utf8", "replace")
    s = re.sub(r"<(\w+:)?timestamp>[^<]*</(\w+:)?timestamp>", "", s)
    s = re.sub(r"\(\s*0x[0-9a-f]+\s*\)|tid[=:]\s*\d+|transaction \d+", "", s)
    return s


def same(name, ver, op, body, headers=None):
    a = soap(lab.WSP_CTL, ver, op, body, headers)
    b = soap(lab.WSP, ver, op, body, headers)
    ok = (a["status"] == b["status"] and a["ct"] == b["ct"] and norm(a["body"]) == norm(b["body"]))
    S.check(name, ok, f"{b['status']} {b['ct']} {len(b['body'])}B" if ok else
            f"control={a['status']}/{a['ct']}/{len(a['body'])}B telemetry={b['status']}/{b['ct']}/{len(b['body'])}B")
    return a, b


# ------------------------------------------------------------------------------
S.section("WSP pass-through: identical to the control WSP")
r = soap(lab.WSP, 11, "GetBalance", balance("PROBE"))
S.check("telemetry WSP answers SOAP 1.1", r["status"] == 200 and b"EchoResponse" in r["body"],
        f"{r['status']} {r['body'][:160]!r}")
same("SOAP 1.1 GetBalance", 11, "GetBalance", balance("ACC-1"))
same("SOAP 1.1 PlaceOrder", 11, "PlaceOrder", order("SKU-1", 2))
same("SOAP 1.2 GetBalance", 12, "GetBalance", balance("ACC-2"))
same("SOAP 1.2 PlaceOrder", 12, "PlaceOrder", order("SKU-2", 3))
same("SOAP 1.1 unicode payload", 11, "GetBalance", balance("café ✓ ÄÖÜ"))
same("SOAP 1.1 8 KB payload", 11, "GetBalance", balance("x" * 8000))
same("SOAP 1.1 200 KB payload (over max_body_bytes)", 11, "GetBalance", balance("y" * 200000))

S.section("WSP schema enforcement is unchanged (WSDL validation)")
same("unknown operation element rejected identically", 11, "GetBalance", "<e:NoSuchOp><e:x>1</e:x></e:NoSuchOp>")
same("invalid xsd:int rejected identically", 11, "PlaceOrder", order("SKU-3", "not-a-number"))
a = lab.call(lab.WSP_CTL, "POST", P11, "<not-soap/>", CT11, {"SOAPAction": '"urn:GetBalance"'})
b = lab.call(lab.WSP, "POST", P11, "<not-soap/>", CT11, {"SOAPAction": '"urn:GetBalance"'})
S.check("non-SOAP body rejected identically", a["status"] == b["status"] and a["ct"] == b["ct"],
        f"control={a['status']}/{a['ct']} telemetry={b['status']}/{b['ct']}")

S.section("backend faults pass through identically")
for code in (500, 503):
    same(f"backend HTTP {code}", 11, "GetBalance", balance(f"E{code}"), {"X-Echo-Status": str(code)})

# ------------------------------------------------------------------------------
S.section("CE records from the WSP")
cases = [
    ("SOAP 1.1 GetBalance", 11, "GetBalance", balance("REC-1"), P11, "text/xml"),
    ("SOAP 1.1 PlaceOrder", 11, "PlaceOrder", order("REC-2", 5), P11, "text/xml"),
    ("SOAP 1.2 GetBalance", 12, "GetBalance", balance("REC-3"), P12, "application/soap+xml"),
    ("SOAP 1.2 PlaceOrder", 12, "PlaceOrder", order("REC-4", 7), P12, "application/soap+xml"),
]
sent = {}
for i, (name, ver, op, body, path, rct) in enumerate(cases):
    rid = f"{RUN}-r{i}"
    r = soap(lab.WSP, ver, op, body, {"X-Request-ID": rid})
    S.check(f"client response: {name}", r["status"] == 200 and r["ct"] == rct, f"{r['status']} {r['ct']}")
    sent[rid] = (name, ver, body, path, backend_received(r["body"]))

for rid, (name, ver, body, path, at_backend) in sent.items():
    recs = lab.wait_ce(req_id=rid, timeout=WAIT)
    if not S.check(f"record delivered exactly once: {name}", len(recs) == 1, f"{len(recs)} records"):
        continue
    rec = recs[0]
    problems = []
    sent_env = (env11 if ver == 11 else env12)(body).encode()
    if rec["method"] != "POST":
        problems.append(f"method={rec['method']}")
    if not (rec["url"].startswith("http://") and rec["url"].endswith(path)):
        problems.append(f"url={rec['url']}")
    if path not in rec["dst"] or "echo-backend" not in rec["dst"]:
        problems.append(f"dst={rec['dst']}")
    if rec["rsp_status"] != 200 or rec["rsp_code_details"] != "200":
        problems.append(f"rsp_status={rec['rsp_status']}")
    captured = lab.b64(rec["req_payload"])
    if at_backend is None or captured != at_backend:
        problems.append("req_payload differs from the message the backend received")
    if canon(captured) is None or canon(captured) != canon(sent_env):
        problems.append("req_payload is not the client request (canonical XML)")
    rsp = lab.b64(rec["rsp_payload"])
    if b"EchoResponse" not in rsp or b"Envelope" not in rsp:
        problems.append("rsp_payload missing the SOAP response")
    if ver == 11 and rec["req_headers"].get("soapaction") is None:
        problems.append("SOAPAction header not recorded")
    if not rec["client_ip"]:
        problems.append("client_ip empty")
    if rec["response_timestamp"] < rec["request_timestamp"]:
        problems.append("timestamps out of order")
    S.check(f"record fields correct: {name}", not problems, "; ".join(problems))
    if len(rec) != 13:
        S.check(f"record has 13 fields: {name}", False, str(sorted(rec)))

S.section("privacy on the WSP: credential headers are masked")
rid = f"{RUN}-mask"
r = soap(lab.WSP, 11, "GetBalance", balance("MASK"), {
    "X-Request-ID": rid, "Authorization": "Basic U0VDUkVULTE=", "Cookie": "s=SECRET-2",
    "X-API-Key": "SECRET-3", "X-Echo-Set-Cookie": "sid=SECRET-4; HttpOnly"})
S.check("client receives Set-Cookie unchanged", r["headers"].get("set-cookie", "").startswith("sid=SECRET-4"))
recs = lab.wait_ce(req_id=rid, timeout=WAIT)
if S.check("masking record delivered", len(recs) == 1):
    rec = recs[0]
    scrubbed = dict(rec, req_headers={k: v for k, v in rec["req_headers"].items() if k != "x-echo-set-cookie"})
    S.check("no credential value appears anywhere in the record",
            "SECRET" not in json.dumps(scrubbed) and "U0VDUkVULTE" not in json.dumps(scrubbed))
    S.check("authorization/cookie/x-api-key = [REDACTED]",
            all(rec["req_headers"].get(h) == "[REDACTED]" for h in ("authorization", "cookie", "x-api-key")))
    S.check("response set-cookie = [REDACTED]", rec["rsp_headers"].get("set-cookie") == "[REDACTED]")

S.section("backend error recorded with its status")
rid = f"{RUN}-e500"
r = soap(lab.WSP, 11, "GetBalance", balance("ERR"), {"X-Request-ID": rid, "X-Echo-Status": "500"})
recs = lab.wait_ce(req_id=rid, timeout=WAIT)
S.check("record rsp_status = 500 for a backend 500",
        len(recs) == 1 and recs[0]["rsp_status"] == 500,
        f"client {r['status']}, record " + (str(recs[0]["rsp_status"]) if recs else "none"))

# ------------------------------------------------------------------------------
S.section("concurrent SOAP 1.1/1.2 traffic: telemetry WSP vs control WSP, no cross-talk")
N, C = 400, 20


def mixed(port, prefix):
    """N mixed SOAP 1.1/1.2 requests at concurrency C. Returns (ok tags, error count, wrong-body count)."""
    def one(i):
        tag = f"{prefix}-{i}"
        ver = 11 if i % 2 == 0 else 12
        r = soap(port, ver, "GetBalance", balance(tag), {"X-Request-ID": tag})
        if r["status"] != 200:
            return tag, "error"
        exp = "text/xml" if ver == 11 else "application/soap+xml"
        return tag, "ok" if (r["ct"] == exp and tag.encode() in r["body"]) else "wrong"
    with cf.ThreadPoolExecutor(max_workers=C) as ex:
        out = list(ex.map(one, range(N)))
    return ({t for t, s in out if s == "ok"}, sum(1 for _, s in out if s == "error"),
            sum(1 for _, s in out if s == "wrong"))


_, ctl_err, ctl_wrong = mixed(lab.WSP_CTL, lab.run_id("wspctl"))
MIX = lab.run_id("wspmix")
ok_tags, tel_err, tel_wrong = mixed(lab.WSP, MIX)
ctl_pct, tel_pct = 100 * ctl_err / N, 100 * tel_err / N
S.metric("wsp_c20_control_error_pct", round(ctl_pct, 1))
S.metric("wsp_c20_telemetry_error_pct", round(tel_pct, 1))
S.check(f"{N} concurrent requests (c={C}): every 200 response carries its own body (no cross-talk)",
        tel_wrong == 0 and ctl_wrong == 0, f"telemetry {tel_wrong} wrong, control {ctl_wrong} wrong")
S.check(f"telemetry WSP client errors within {EXTRA_ERR_PCT:.0f} pts of control WSP at c={C}",
        tel_pct <= ctl_pct + EXTRA_ERR_PCT,
        f"telemetry {tel_err}/{N} ({tel_pct:.1f}%), control {ctl_err}/{N} ({ctl_pct:.1f}%)")
if ENFORCE:
    S.check(f"WSP_ENFORCE: zero client errors at c={C}", tel_err == 0 and ctl_err == 0,
            f"telemetry {tel_err}, control {ctl_err}")
recs = lab.wait_ce(prefix=f"{MIX}-", expect=len(ok_tags), timeout=WAIT * 2)
got = {x["req_id"] for x in recs}
own = sum(1 for x in recs if f"{x['req_id']}</e:account>".encode() in lab.b64(x["req_payload"]))
S.check(f"a record for every successful transaction ({len(ok_tags)}), each with its own request body",
        ok_tags <= got and own == len(recs), f"{len(ok_tags & got)}/{len(ok_tags)} delivered, "
        f"{own}/{len(recs)} matched, {len(got - ok_tags)} for failed transactions")

# ------------------------------------------------------------------------------
DEFAULT_LOG = lab.RUN / "logs" / "default-log"


def log_lines():
    try:
        text = DEFAULT_LOG.read_text(errors="replace")
    except OSError:
        return 0
    return sum(1 for ln in text.splitlines()
               if ("[error]" in ln or "[warn]" in ln) and "[gatewayscript-user]" not in ln)


for label, overrides in (("telemetry OFF (enabled=false)", {"enabled": "false"}),
                         ("not sampled (sample_rate=1000000)", {"sample_rate": 1000000})):
    S.section(f"WSP skip path: {label}")
    with lab.LiveConfig(**overrides):
        same(f"{label}: SOAP 1.1", 11, "GetBalance", balance("SKIP-1"))
        same(f"{label}: SOAP 1.2", 12, "PlaceOrder", order("SKIP-2", 1))
        tag = lab.run_id("wspskip")
        time.sleep(3)
        before = log_lines()
        res = [soap(lab.WSP, 11, "GetBalance", balance("Q"), {"X-Request-ID": f"{tag}-{i}"}) for i in range(30)]
        time.sleep(5)
        S.check(f"{label}: 30 sequential requests all 200", all(r["status"] == 200 for r in res),
                f"{sum(1 for r in res if r['status'] != 200)} non-200")
        S.check(f"{label}: 30 requests add no default-log errors", log_lines() - before == 0,
                f"{log_lines() - before} new error lines")
        S.check(f"{label}: no records produced", not lab.ce_records(prefix=f"{tag}-"))

# ------------------------------------------------------------------------------
S.section("WSP with a failing telemetry receiver (async mode)")
if MODE != "async":
    S.skip("WSP receiver faults", "async mode only (file mode makes no network call per transaction)")
else:
    P99_MAX_MS = float(lab.os.environ.get("FAULT_P99_MAX_MS", "1500"))

    def fire(port, tag, n, c):
        with cf.ThreadPoolExecutor(c) as ex:
            return list(ex.map(lambda k: soap(port, 11, "GetBalance", balance(f"{tag}-{k}"),
                                              {"X-Request-ID": f"{tag}-{k}"}), range(n)))

    with lab.LiveConfig() as cfg:
        for name, url in (("hang (never replies)", "http://fault-sink:8080/dp_telemetry/hang"),
                          ("connection refused", "http://fault-sink:9/dp_telemetry/x")):
            cfg.set(http_url=url)
            tag = lab.run_id("wspfault")
            seq = fire(lab.WSP, tag + "-s", 15, 1)
            S.check(f"{name}: 15 sequential requests all 200, none waits for the receiver",
                    all(r["status"] == 200 for r in seq),
                    f"{sum(1 for r in seq if r['status'] != 200)} non-200, "
                    f"p50 {lab.pct([r['ms'] for r in seq], .5):.0f} ms")
            ctl = fire(lab.WSP_CTL, tag + "-k", 200, 20)
            res = fire(lab.WSP, tag + "-c", 200, 20)
            fails, cfails = (sum(1 for r in x if r["status"] != 200) for x in (res, ctl))
            p99 = lab.pct([r["ms"] for r in res], .99)
            S.check(f"{name}: c=20 client errors within {EXTRA_ERR_PCT:.0f} pts of control WSP",
                    100 * fails / 200 <= 100 * cfails / 200 + EXTRA_ERR_PCT,
                    f"telemetry {fails}/200, control {cfails}/200")
            S.check(f"{name}: client p99 {p99:.0f} ms <= {P99_MAX_MS:.0f} ms", p99 <= P99_MAX_MS,
                    f"p50 {lab.pct([r['ms'] for r in res], .5):.0f} ms")
            S.metric(f"fault_{name.split()[0]}_p99_ms", round(p99))

# ------------------------------------------------------------------------------
S.section("WSP sequential latency: telemetry vs control (informational)")


def seq_ms(port, n=100):
    res = [soap(port, 11, "GetBalance", balance(f"T{i}")) for i in range(n)]
    return lab.pct([r["ms"] for r in res], .5), sum(1 for r in res if r["status"] != 200)


rows = [(seq_ms(lab.WSP_CTL), seq_ms(lab.WSP)) for _ in range(3)]
ctl = sorted(r[0][0] for r in rows)[1]
tel = sorted(r[1][0] for r in rows)[1]
errs = sum(r[0][1] + r[1][1] for r in rows)
S.check("600 sequential requests (both WSPs) without client errors", errs == 0, f"{errs} errors")
S.metric("wsp_seq_p50_control_ms", round(ctl, 1))
S.metric("wsp_seq_p50_telemetry_ms", round(tel, 1))
print(f"  sequential p50: WSP control {ctl:.1f} ms, WSP telemetry {tel:.1f} ms "
      f"(+{tel - ctl:.1f} ms) - emulated hosts: indicative only", flush=True)
S.finish()

#!/usr/bin/env python3
"""Functional: every supported message type is passed through unchanged AND produces a
complete, correct CE record (13 fields, payloads, masking, status, routing).

Runs in both delivery modes. Usage: python3 -I tests/functional/test_capture.py
SPDX-License-Identifier: Apache-2.0
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
import lab  # noqa: E402

S = lab.Suite("functional-capture")
RUN = lab.run_id("fn")
WAIT = 90 if lab.lab_mode() == "async" else 240     # file mode drains through the log target

SOAP11 = ('<?xml version="1.0"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">'
          '<soapenv:Body><GetBalance><account>ACC-1</account></GetBalance></soapenv:Body></soapenv:Envelope>')
SOAP12 = ('<?xml version="1.0"?><env:Envelope xmlns:env="http://www.w3.org/2003/05/soap-envelope">'
          '<env:Body><GetBalance><account>ACC-2</account></GetBalance></env:Body></env:Envelope>')

# name, method, path, body, content-type, extra headers, expected client content-type, response marker,
# request body captured?, response body captured?
CASES = [
    ("GET",                 "GET",    "/orders/123?expand=items", None, None, {}, "application/json", b'"protocol":"json"', False, True),
    ("JSON POST",           "POST",   "/orders",  '{"sku":"A-1","qty":2,"note":"café ✓"}', "application/json; charset=utf-8", {}, "application/json", b'"sku":"A-1"', True, True),
    ("JSON PUT",            "PUT",    "/orders/123", '{"qty":3}', "application/json", {}, "application/json", b'"qty":3', True, True),
    ("JSON PATCH",          "PATCH",  "/orders/123", '{"qty":4}', "application/json", {}, "application/json", b'"qty":4', True, True),
    ("DELETE",              "DELETE", "/orders/123", None, None, {}, "application/json", b'"method":"DELETE"', False, True),
    ("XML POST",            "POST",   "/accounts/xml", "<account><id>7</id></account>", "application/xml", {}, "application/xml", b"<EchoResponse>", True, True),
    ("SOAP 1.1 (text/xml)", "POST",   "/accounts/soap11", SOAP11, "text/xml; charset=utf-8", {"SOAPAction": '"urn:GetBalance"'}, "text/xml", b"<soapenv:Envelope", True, True),
    ("SOAP 1.2",            "POST",   "/accounts/soap12", SOAP12, "application/soap+xml; charset=utf-8", {}, "application/soap+xml", b"<env:Envelope", True, True),
    ("non-capturable type (text/plain)", "POST", "/orders/text", "plain text body", "text/plain", {}, "text/plain", b"plain text body", False, False),
    ("binary (application/octet-stream)", "POST", "/orders/bin", bytes(range(256)), "application/octet-stream", {}, "text/plain", b"ECHO", False, False),
]

S.section("pass-through and capture by message type")
sent = {}
for i, (name, method, path, body, ct, extra, exp_ct, marker, req_cap, rsp_cap) in enumerate(CASES):
    rid = f"{RUN}-{i}"
    r = lab.call(lab.TEL, method, path, body, ct, dict(extra, **{"X-Request-ID": rid}))
    ok = r["status"] == 200 and r["ct"] == exp_ct and marker in r["body"]
    S.check(f"client response: {name}", ok, f"{r['status']} {r['ct']}")
    sent[rid] = (name, method, path, body, req_cap, rsp_cap, marker)

S.section("CE records")
for rid, (name, method, path, body, req_cap, rsp_cap, marker) in sent.items():
    recs = lab.wait_ce(req_id=rid, timeout=WAIT)
    if not S.check(f"record delivered exactly once: {name}", len(recs) == 1, f"{len(recs)} records"):
        continue
    rec = recs[0]
    problems = []
    if rec["method"] != method:
        problems.append(f"method={rec['method']}")
    if not rec["url"].endswith(path) or not rec["url"].startswith("http://"):
        problems.append(f"url={rec['url']}")
    if path.split("?")[0] not in rec["dst"]:
        problems.append(f"dst={rec['dst']}")
    if rec["rsp_status"] != 200 or rec["rsp_code_details"] != "200":
        problems.append(f"rsp_status={rec['rsp_status']}/{rec['rsp_code_details']}")
    if not rec["client_ip"]:
        problems.append("client_ip empty")
    if rec["response_timestamp"] < rec["request_timestamp"]:
        problems.append("timestamps out of order")
    req_body = lab.b64(rec["req_payload"])
    want = body.encode() if isinstance(body, str) else (body or b"")
    if req_cap and req_body != want:
        problems.append("req_payload does not match the request body")
    if not req_cap and req_body:
        problems.append("req_payload captured for a non-capturable request")
    rsp_body = lab.b64(rec["rsp_payload"])
    if rsp_cap and marker not in rsp_body:
        problems.append("rsp_payload missing the response body")
    if not rsp_cap and rsp_body:
        problems.append("rsp_payload captured for a non-capturable response")
    S.check(f"record fields correct: {name}", not problems, "; ".join(problems))

S.section("privacy: credential headers are masked")
rid = f"{RUN}-mask"
r = lab.call(lab.TEL, "POST", "/orders/mask", '{"a":1}', "application/json", {
    "X-Request-ID": rid, "Authorization": "Bearer SECRET-TOKEN-1", "Cookie": "session=SECRET-2",
    "X-API-Key": "SECRET-3", "X-Echo-Set-Cookie": "sid=SECRET-4; HttpOnly"})
S.check("client receives Set-Cookie unchanged", r["headers"].get("set-cookie", "").startswith("sid=SECRET-4"))
recs = lab.wait_ce(req_id=rid, timeout=WAIT)
if S.check("masking record delivered", len(recs) == 1):
    rec = recs[0]
    # x-echo-set-cookie is the lab's instruction header to the echo backend, not a credential
    scrubbed = dict(rec, req_headers={k: v for k, v in rec["req_headers"].items() if k != "x-echo-set-cookie"})
    S.check("no credential value appears anywhere in the record", "SECRET" not in json.dumps(scrubbed))
    for h in ("authorization", "cookie", "x-api-key"):
        S.check(f"request header {h} = [REDACTED]", rec["req_headers"].get(h) == "[REDACTED]", str(rec["req_headers"].get(h)))
    S.check("response header set-cookie = [REDACTED]", rec["rsp_headers"].get("set-cookie") == "[REDACTED]")

S.section("backend error statuses are passed through and recorded")
for code in (404, 500, 503):
    rid = f"{RUN}-st{code}"
    r = lab.call(lab.TEL, "GET", f"/orders/status{code}", headers={"X-Request-ID": rid, "X-Echo-Status": str(code)})
    S.check(f"client receives {code}", r["status"] == code, str(r["status"]))
    recs = lab.wait_ce(req_id=rid, timeout=WAIT)
    S.check(f"record rsp_status = {code}", len(recs) == 1 and recs[0]["rsp_status"] == code,
            str(recs[0]["rsp_status"]) if recs else "no record")

S.section("request id")
r = lab.call(lab.TEL, "GET", f"/orders/noid-{RUN}")
found = False
for _ in range(WAIT):
    if any(x["url"].endswith(f"/orders/noid-{RUN}") for x in lab.ce_records(prefix="dp-")):
        found = True
        break
    lab.time.sleep(1)
S.check("generated req_id (dp-<ts>-<rand>) when the client sends none", found)

S.section("CE stand-in acceptance")
st = lab.ce_stats()
S.check("no record failed CE schema validation", st["records_invalid"] == 0, str(st.get("last_invalid_reason")))
S.check("no delivery rejected for token or content type",
        st["rejected_auth"] == 0 and st["rejected_content_type"] == 0 and st["rejected_parse"] == 0)
S.check("delivered over mutual TLS with the Fluent Bit client certificate",
        st["client_cn"] == "dpt-fluent-bit", str(st["client_cn"]))
S.metric("max_records_per_post", st["max_records_per_post"])
S.finish()

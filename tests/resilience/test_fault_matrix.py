#!/usr/bin/env python3
"""Resilience (async mode): a misbehaving telemetry receiver never delays or fails client traffic.

The push URL (http_url) is pointed at receivers that answer slowly, never answer,
return errors, refuse connections or do not exist. Fluent Bit stays healthy, so
telemetry stays ON and every transaction really attempts a send. For each target:
15 sequential + 200 concurrent (c=20) requests; latency and failures are compared
with a healthy receiver.

Usage: python3 -I tests/resilience/test_fault_matrix.py
SPDX-License-Identifier: Apache-2.0
"""
import concurrent.futures as cf
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
import lab  # noqa: E402

S = lab.Suite("resilience-fault-matrix")
if lab.lab_mode() != "async":
    S.skip("fault matrix", "applies to async mode only (file mode makes no network call per transaction)")
    S.finish()

TARGETS = [
    ("healthy receiver (204)",     "http://fault-sink:8080/dp_telemetry/ok"),
    ("HTTP 500",                   "http://fault-sink:8080/dp_telemetry/err"),
    ("slow (5 s)",                 "http://fault-sink:8080/dp_telemetry/slow"),
    ("hang (never replies)",       "http://fault-sink:8080/dp_telemetry/hang"),
    ("connection refused",         "http://fault-sink:9/dp_telemetry/x"),
    ("unroutable (black hole)",    "http://10.255.255.1:9880/dp_telemetry/x"),
]
# Absolute ceiling on p99 latency (ms) under c=20 for a failing receiver, and the allowed
# ratio to the healthy-receiver p50. Generous for emulated labs; tune with env on real hardware.
P99_MAX_MS = float(lab.os.environ.get("FAULT_P99_MAX_MS", "1500"))
RUN = lab.run_id("fm")


def hit(tag):
    r = lab.call(lab.TEL, "POST", f"/orders/{tag}", json.dumps({"t": tag}), "application/json",
                 {"X-Request-ID": tag}, timeout=60)
    return r["status"], r["ms"]


rows = []
with lab.LiveConfig() as cfg:
    for i, (name, url) in enumerate(TARGETS):
        cfg.set(http_url=url)
        tag = f"{RUN}-{i}"
        seq = [hit(f"{tag}-s{n}") for n in range(15)]
        t0 = time.time()
        with cf.ThreadPoolExecutor(20) as ex:
            con = list(ex.map(hit, [f"{tag}-c{n}" for n in range(200)]))
        rps = 200 / (time.time() - t0)
        non200 = sum(1 for s, _ in seq + con if s != 200)
        p50, p99 = lab.pct([m for _, m in con], .5), lab.pct([m for _, m in con], .99)
        delivered = ""
        if i == 0:
            time.sleep(3)
            n = lab.sink_count(prefix=f"{tag}-")
            delivered = f"{n}/215"
            S.check("healthy receiver: all records delivered", n == 215, delivered)
        rows.append({"target": name, "seq_p50_ms": round(lab.pct([m for _, m in seq], .5)),
                     "c20_p50_ms": round(p50), "c20_p99_ms": round(p99), "c20_rps": round(rps),
                     "client_failures": non200, "delivered": delivered})
        S.check(f"{name}: 0 client failures", non200 == 0, f"{non200} non-200")
        S.check(f"{name}: client p99 {p99:.0f} ms <= {P99_MAX_MS:.0f} ms", p99 <= P99_MAX_MS,
                f"p50 {p50:.0f} ms, {rps:.0f} req/s")

print("\n  target                     seq_p50  c20_p50  c20_p99  c20_rps  failures  delivered")
for r in rows:
    print(f"  {r['target']:<26} {r['seq_p50_ms']:>7}  {r['c20_p50_ms']:>7}  {r['c20_p99_ms']:>7}  "
          f"{r['c20_rps']:>7}  {r['client_failures']:>8}  {r['delivered']}")
S.metric("rows", rows)
S.finish()

#!/usr/bin/env python3
"""Resilience: the health gate turns telemetry OFF when the pipeline is unhealthy, keeps
client traffic unaffected while OFF, and turns it back ON after recovery.

Scenarios
  async mode
    A. receiver (CE) unreachable  -> OFF within ~1-2 watcher cycles, ON after 3 passing checks
    B. Fluent Bit stopped         -> OFF, client traffic unaffected, ON after restart
  both modes
    C. enabled=false              -> no records; enabled=true -> records again
    D. sample_rate=4              -> roughly 1 in 4 transactions captured
  file mode
    E. Fluent Bit stopped         -> client traffic unaffected; records written meanwhile
                                     are shipped after restart (tail resumes)

Usage: python3 -I tests/resilience/test_health_gate.py
SPDX-License-Identifier: Apache-2.0
"""
import pathlib
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
import lab  # noqa: E402

S = lab.Suite("resilience-health-gate")
MODE = lab.lab_mode()
RUN = lab.run_id("hg")
COMPOSE = ["docker", "compose", "-f", str(lab.ROOT / "lab" / "docker-compose.yml")]
WAIT = 60 if MODE == "async" else 240


def compose(*args):
    subprocess.run(COMPOSE + list(args), check=True, capture_output=True)


def stream(name, seconds, interval=0.25):
    """Send one request every `interval` s for `seconds`. Returns [(t, req_id, status, ms)]."""
    rows, t0 = [], time.time()
    while time.time() - t0 < seconds:
        rid = f"{RUN}-{name}-{len(rows)}"
        r = lab.call(lab.TEL, "POST", f"/orders/{rid}", '{"x":1}', "application/json", {"X-Request-ID": rid}, timeout=30)
        rows.append((time.time() - t0, rid, r["status"], r["ms"]))
        time.sleep(interval)
    return rows


def delivered(rows, settle=5):
    time.sleep(settle)
    ids = {x["req_id"] for x in lab.ce_records(prefix=f"{RUN}-")}
    return [(t, rid in ids) for t, rid, _, _ in rows]


def client_ok(name, rows):
    bad = sum(1 for *_, st, _ in rows if st != 200)
    p99 = lab.pct([ms for *_, ms in rows], .99)
    S.check(f"{name}: 0 client failures, p99 {p99:.0f} ms", bad == 0 and p99 < 1000, f"{bad} failures")


if MODE == "async":
    S.section("A. receiver unreachable -> OFF, recovery -> ON")
    with lab.LiveConfig() as cfg:
        before = stream("a-healthy", 4)
        cfg.set(settle=False, receiver_url="http://fault-sink:9/down")      # measure the switch-over itself
        down = stream("a-down", 15)
        cfg.set(settle=False)                                               # receiver back
        back = stream("a-back", 25)
        d_before, d_down, d_back = delivered(before), delivered(down, 0), delivered(back, 0)
        S.check("healthy: every transaction delivered", all(x for _, x in d_before),
                f"{sum(x for _, x in d_before)}/{len(d_before)}")
        last_on = max((t for t, x in d_down if x), default=0.0)
        S.check(f"OFF within 9 s of the receiver failing (last record at {last_on:.1f} s)", last_on <= 9)
        S.check("no records while the receiver is down (after switch-off)",
                not any(x for t, x in d_down if t > last_on + 0.01))
        first_back = next((t for t, x in d_back if x), None)
        S.check("ON again after recovery (3 passing checks)", first_back is not None,
                f"first record {first_back:.1f} s after recovery" if first_back is not None else "never resumed")
        if first_back is not None:
            S.metric("gate_off_s", round(last_on, 1))
            S.metric("gate_on_s", round(first_back, 1))
        client_ok("during outage and recovery", before + down + back)

    S.section("B. Fluent Bit stopped -> OFF, traffic unaffected, restart -> ON")
    compose("stop", "fluent-bit")
    try:
        time.sleep(4)
        rows = stream("b-down", 12)
        client_ok("Fluent Bit down", rows)
    finally:
        compose("start", "fluent-bit")
    S.check("telemetry ON again after Fluent Bit restart", lab.wait_telemetry_on(120))

S.section("C. enabled=false / true")
with lab.LiveConfig(enabled="false"):
    rows = stream("c-off", 4)
    client_ok("disabled", rows)
    time.sleep(10)
    n = sum(1 for _, x in delivered(rows, 0) if x)
    S.check("disabled: no records", n == 0, f"{n} records")
S.check("re-enabled: records delivered again", lab.wait_telemetry_on(WAIT + 60))

S.section("D. sample_rate=4")
with lab.LiveConfig(sample_rate=4):
    for i in range(200):
        rid = f"{RUN}-d-{i}"
        lab.call(lab.TEL, "GET", f"/orders/{rid}", headers={"X-Request-ID": rid})
    time.sleep(10 if MODE == "async" else 120)
    n = len(lab.ce_records(prefix=f"{RUN}-d-"))
    S.check("about 1 in 4 captured (20-80 of 200)", 20 <= n <= 80, f"{n}/200")

if MODE == "file":
    S.section("E. Fluent Bit stopped (file mode) -> traffic unaffected, backlog shipped after restart")
    compose("stop", "fluent-bit")
    try:
        rows = stream("e-down", 8)
        client_ok("Fluent Bit down", rows)
    finally:
        compose("start", "fluent-bit")
    recs = lab.wait_ce(prefix=f"{RUN}-e-down-", expect=len(rows), timeout=300)
    S.check("records written while Fluent Bit was down are delivered after restart",
            len(recs) >= len(rows), f"{len(recs)}/{len(rows)}")

S.finish()

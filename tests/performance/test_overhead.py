#!/usr/bin/env python3
"""Performance: telemetry overhead and delivery.

1. Throughput/latency: control gateway (no telemetry) vs telemetry gateway, same
   request, alternating rounds, keep-alive clients. Reports medians.
2. Telemetry OFF cost: enabled=false on the telemetry gateway (passthrough path).
3. DataPower CPU and memory during the telemetry runs (docker stats).
4. Delivery: a burst of N requests, then how many records reach the CE and how fast.

Numbers depend heavily on the host. On ARM hosts DataPower runs under x86
emulation and absolute numbers are NOT representative of production; compare
ratios only. Thresholds are informational unless PERF_ENFORCE=1.

Env: PERF_SECONDS (default 20), PERF_CONCURRENCY (20), PERF_ROUNDS (3), PERF_BURST (1000)
Usage: python3 -I tests/performance/test_overhead.py
SPDX-License-Identifier: Apache-2.0
"""
import http.client
import json
import os
import pathlib
import statistics
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "lib"))
import lab  # noqa: E402

SECONDS = int(os.environ.get("PERF_SECONDS", "20"))
CONC = int(os.environ.get("PERF_CONCURRENCY", "20"))
ROUNDS = int(os.environ.get("PERF_ROUNDS", "3"))
BURST = int(os.environ.get("PERF_BURST", "1000"))
ENFORCE = os.environ.get("PERF_ENFORCE") == "1"
BODY = json.dumps({"api": "perf", "payload": "x" * 400}).encode()
MODE = lab.lab_mode()
S = lab.Suite("performance-overhead")


def load(port, seconds, conc, tag="perf"):
    """Keep-alive load for `seconds`. Returns (rps, p50, p99, errors)."""
    lat, errs, stop = [], [0], time.time() + seconds
    lock = threading.Lock()

    def worker(w):
        conn, i, mine = None, 0, []
        while time.time() < stop:
            if conn is None:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            t0 = time.time()
            try:
                conn.request("POST", f"/orders/{tag}", BODY,
                             {"Content-Type": "application/json", "X-Request-ID": f"{tag}-{w}-{i}"})
                r = conn.getresponse()
                r.read()
                if r.status != 200:
                    with lock:
                        errs[0] += 1
                mine.append((time.time() - t0) * 1000)
            except Exception:  # noqa: BLE001
                with lock:
                    errs[0] += 1
                conn.close()
                conn = None
            i += 1
        if conn:
            conn.close()
        with lock:
            lat.extend(mine)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(conc)]
    t0 = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return len(lat) / (time.time() - t0), lab.pct(lat, .5), lab.pct(lat, .99), errs[0]


class Sampler(threading.Thread):
    """docker stats for the DataPower container every ~1 s."""

    def __init__(self):
        super().__init__(daemon=True)
        self.cpu, self.mem, self.running = [], [], True

    def run(self):
        while self.running:
            out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}",
                                  "dpt-datapower"], capture_output=True, text=True).stdout.split()
            try:
                self.cpu.append(float(out[0].rstrip("%")))
                m = out[1]
                self.mem.append(float(m[:-3]) * (1024 if m.endswith("GiB") else 1))
            except (IndexError, ValueError):
                pass

    def stop(self):
        self.running = False
        self.join(timeout=10)
        return (statistics.mean(self.cpu) if self.cpu else 0, max(self.cpu, default=0), max(self.mem, default=0))


S.section(f"warm-up ({MODE} mode)")
load(lab.CTL, 5, CONC)
load(lab.TEL, 5, CONC)

S.section(f"control vs telemetry: {ROUNDS} alternating rounds of {SECONDS} s at c={CONC}")
ctl, tel, res = [], [], []
for rnd in range(ROUNDS):
    ctl.append(load(lab.CTL, SECONDS, CONC))
    smp = Sampler()
    smp.start()
    tel.append(load(lab.TEL, SECONDS, CONC, tag=f"perf{rnd}"))
    res.append(smp.stop())
    print(f"  round {rnd + 1}: control {ctl[-1][0]:.0f} req/s, telemetry {tel[-1][0]:.0f} req/s", flush=True)

S.section("telemetry gateway with enabled=false (passthrough cost)")
with lab.LiveConfig(enabled="false"):
    off = [load(lab.TEL, SECONDS, CONC) for _ in range(max(1, ROUNDS - 1))]


def med(rows, k):
    return statistics.median(r[k] for r in rows)


summary = {
    "mode": MODE, "concurrency": CONC, "seconds_per_run": SECONDS, "rounds": ROUNDS,
    "control_rps": round(med(ctl, 0)), "control_p50_ms": round(med(ctl, 1), 1), "control_p99_ms": round(med(ctl, 2), 1),
    "telemetry_rps": round(med(tel, 0)), "telemetry_p50_ms": round(med(tel, 1), 1), "telemetry_p99_ms": round(med(tel, 2), 1),
    "telemetry_off_rps": round(med(off, 0)), "telemetry_off_p50_ms": round(med(off, 1), 1),
    "dp_cpu_avg_pct": round(statistics.median(r[0] for r in res)), "dp_cpu_peak_pct": round(max(r[1] for r in res)),
    "dp_mem_peak_mib": round(max(r[2] for r in res)),
}
summary["telemetry_vs_control_pct"] = round(100 * summary["telemetry_rps"] / max(1, summary["control_rps"]))
summary["off_vs_control_pct"] = round(100 * summary["telemetry_off_rps"] / max(1, summary["control_rps"]))
errors = sum(r[3] for r in ctl + tel + off)

print(f"""
  gateway               req/s    p50 ms   p99 ms
  control (no telemetry) {summary['control_rps']:>6}   {summary['control_p50_ms']:>6}   {summary['control_p99_ms']:>6}
  telemetry ON           {summary['telemetry_rps']:>6}   {summary['telemetry_p50_ms']:>6}   {summary['telemetry_p99_ms']:>6}   ({summary['telemetry_vs_control_pct']}% of control)
  telemetry OFF          {summary['telemetry_off_rps']:>6}   {summary['telemetry_off_p50_ms']:>6}            ({summary['off_vs_control_pct']}% of control)
  DataPower CPU avg {summary['dp_cpu_avg_pct']}% (peak {summary['dp_cpu_peak_pct']}%, % of one core), memory peak {summary['dp_mem_peak_mib']} MiB""")

S.check("no client errors during load", errors == 0, f"{errors} errors")
if ENFORCE:
    # file mode also writes every record through the log subsystem; native x86-64 runs measure
    # 58-60% (async 65-69%), so each mode has its own floor. PERF_MIN_ON_PCT overrides both.
    min_on = int(os.environ.get("PERF_MIN_ON_PCT", "60" if MODE == "async" else "55"))
    S.check(f"telemetry ON >= {min_on}% of control throughput", summary["telemetry_vs_control_pct"] >= min_on,
            f"{summary['telemetry_vs_control_pct']}%")
    S.check("telemetry OFF >= 85% of control throughput", summary["off_vs_control_pct"] >= 85,
            f"{summary['off_vs_control_pct']}%")

S.section(f"delivery: burst of {BURST} requests (c={CONC})")
lab.wait_telemetry_on(120)
run = lab.run_id("burst")
import concurrent.futures as cf  # noqa: E402
t0 = time.time()
with cf.ThreadPoolExecutor(CONC) as ex:
    ok = sum(1 for r in ex.map(lambda i: lab.call(lab.TEL, "POST", f"/orders/{run}", BODY, "application/json",
                                                  {"X-Request-ID": f"{run}-{i}"}), range(BURST)) if r["status"] == 200)
send_s = time.time() - t0
deadline, n, t_last = time.time() + (120 if MODE == "async" else 600), 0, time.time()
while time.time() < deadline:
    m = len(lab.ce_records(prefix=f"{run}-"))
    if m != n:
        n, t_last = m, time.time()
    if n >= BURST or time.time() - t_last > 30:
        break
    time.sleep(2)
drain_s = t_last - t0
summary.update({"burst": BURST, "burst_client_ok": ok, "burst_delivered": n,
                "burst_delivered_pct": round(100 * n / BURST, 1), "burst_send_s": round(send_s, 1),
                "burst_drain_s": round(drain_s, 1)})
print(f"  sent {BURST} in {send_s:.1f} s, client OK {ok}; delivered {n} ({summary['burst_delivered_pct']}%) "
      f"after {drain_s:.0f} s")
S.check("burst: all client requests succeeded", ok == BURST, f"{ok}/{BURST}")
if ENFORCE:
    S.check("burst: records delivered (best effort, >= 90%)", n >= 0.9 * BURST, f"{n}/{BURST}")
S.metric("summary", summary)
S.finish()

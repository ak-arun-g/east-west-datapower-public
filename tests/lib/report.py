#!/usr/bin/env python3
"""Summarises tests/results/<mode>/*.json into tests/results/SUMMARY.md and stdout.

Usage: python3 -I tests/lib/report.py tests/results
SPDX-License-Identifier: Apache-2.0
"""
import datetime
import json
import pathlib
import platform
import subprocess
import sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "tests/results")
lines = [f"# Test run summary", "",
         f"- Date (UTC): {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M}",
         f"- Host: {platform.system()} {platform.machine()}"]
try:
    img = subprocess.run(["docker", "inspect", "-f", "{{.Config.Image}}", "dpt-datapower"],
                         capture_output=True, text=True).stdout.strip()
    lines.append(f"- DataPower image: {img or 'n/a'}")
except OSError:
    pass
lines += ["", "| Mode | Suite | Passed | Failed | Skipped | Duration |", "|---|---|---:|---:|---:|---:|"]
total_failed = 0
perf = {}
for f in sorted(root.glob("*/*.json")):
    d = json.loads(f.read_text())
    total_failed += d["failed"]
    lines.append(f"| {d['mode']} | {d['suite']} | {d['passed']} | {d['failed']} | {d['skipped']} | {d['duration_s']} s |")
    if "summary" in d.get("metrics", {}):
        perf[d["mode"]] = d["metrics"]["summary"]
    for c in d["checks"]:
        if c["ok"] is False:
            lines.append(f"|  | FAILED: {c['name']} | | | | {c['detail']} |")
if perf:
    keys = ["control_rps", "telemetry_rps", "telemetry_vs_control_pct", "telemetry_off_rps", "off_vs_control_pct",
            "telemetry_p50_ms", "telemetry_p99_ms", "dp_cpu_avg_pct", "dp_mem_peak_mib",
            "burst_delivered_pct", "burst_drain_s"]
    modes = sorted(perf)
    lines += ["", "## Performance", "", "| Metric | " + " | ".join(modes) + " |", "|---|" + "---:|" * len(modes)]
    for k in keys:
        lines.append(f"| {k} | " + " | ".join(str(perf[m].get(k, "")) for m in modes) + " |")
lines += ["", f"**Result: {'PASS' if total_failed == 0 else 'FAIL'}**", ""]
(root / "SUMMARY.md").write_text("\n".join(lines))
print("\n".join(lines))
sys.exit(1 if total_failed else 0)

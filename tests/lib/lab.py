"""Shared helpers for the lab test suites (Python 3.8+ standard library only).

Endpoints (see lab/docker-compose.yml):
  TEL      127.0.0.1:18080  DataPower MPGW, telemetry ON
  CTL      127.0.0.1:18081  DataPower MPGW, telemetry OFF (baseline)
  WSP      127.0.0.1:18082  DataPower Web Service Proxy, telemetry ON
  WSP_CTL  127.0.0.1:18083  DataPower Web Service Proxy, telemetry OFF (baseline)
  CE       127.0.0.1:18091  CE stand-in status API
  SINK     127.0.0.1:18092  fault-sink status API

Host ports can be overridden with LAB_PORT_TEL, LAB_PORT_CTL, LAB_PORT_WSP, LAB_PORT_WSP_CTL,
LAB_PORT_CE, LAB_PORT_SINK.

SPDX-License-Identifier: Apache-2.0
"""
import base64
import http.client
import json
import os
import pathlib
import sys
import time
import urllib.parse
import urllib.request
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
RUN = ROOT / "lab" / ".run"
CONFIG = RUN / "local" / "telemetry-config.json"
RESULTS = ROOT / "tests" / "results"
TEL = int(os.environ.get("LAB_PORT_TEL", "18080"))
CTL = int(os.environ.get("LAB_PORT_CTL", "18081"))
WSP = int(os.environ.get("LAB_PORT_WSP", "18082"))
WSP_CTL = int(os.environ.get("LAB_PORT_WSP_CTL", "18083"))
CE_API = "http://127.0.0.1:" + os.environ.get("LAB_PORT_CE", "18091")
SINK_API = "http://127.0.0.1:" + os.environ.get("LAB_PORT_SINK", "18092")
# The health watcher reads the config every 3 s; two cycles plus margin.
CONFIG_SETTLE_S = 7


def lab_mode():
    """Delivery mode the lab was rendered with (async | file)."""
    try:
        for line in (RUN / "rendered").read_text().splitlines():
            if line.startswith("MODE="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    sys.exit("lab is not rendered - run `make up` first")


def run_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def call(port, method, path, body=None, ct=None, headers=None, timeout=60):
    """One request on a fresh connection. Returns dict(status, ct, headers, body, ms)."""
    h = dict(headers or {})
    if ct:
        h["Content-Type"] = ct
    if isinstance(body, str):
        body = body.encode()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    t0 = time.time()
    try:
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        data = r.read()
        return {"status": r.status, "ct": (r.getheader("Content-Type") or "").split(";")[0].strip(),
                "headers": {k.lower(): v for k, v in r.getheaders()}, "body": data,
                "ms": (time.time() - t0) * 1000}
    except Exception as e:  # noqa: BLE001 - report as a failed call
        return {"status": -1, "ct": "", "headers": {}, "body": repr(e).encode(), "ms": (time.time() - t0) * 1000}
    finally:
        conn.close()


def _get_json(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


def ce_records(req_id=None, prefix=None):
    q = {"req_id": req_id} if req_id is not None else {"prefix": prefix}
    try:
        return _get_json(f"{CE_API}/records?{urllib.parse.urlencode(q)}")
    except Exception:  # noqa: BLE001
        return []


def ce_stats():
    return _get_json(f"{CE_API}/stats")


def sink_count(req_id=None, prefix=None):
    q = {"req_id": req_id} if req_id is not None else {"prefix": prefix}
    with urllib.request.urlopen(f"{SINK_API}/count?{urllib.parse.urlencode(q)}", timeout=10) as r:
        return int(r.read())


def wait_ce(req_id=None, prefix=None, expect=1, timeout=60):
    """Poll the CE stand-in until `expect` records arrived (or timeout). Returns the records."""
    end = time.time() + timeout
    recs = []
    while time.time() < end:
        recs = ce_records(req_id=req_id, prefix=prefix)
        if len(recs) >= expect:
            return recs
        time.sleep(1)
    return recs


def b64(s):
    return base64.b64decode(s) if s else b""


# --- live configuration --------------------------------------------------------
class LiveConfig:
    """Context manager: apply telemetry-config.json overrides, restore on exit."""

    def __init__(self, **overrides):
        self.overrides = overrides
        self.original = None

    def __enter__(self):
        self.original = CONFIG.read_text()
        cfg = json.loads(self.original)
        cfg.update(self.overrides)
        _write(cfg)
        time.sleep(CONFIG_SETTLE_S)
        return self

    def set(self, settle=True, **overrides):
        """Apply overrides on top of the original config (and the constructor overrides).
        settle=False returns immediately, for tests that measure the switch-over itself."""
        cfg = json.loads(self.original)
        cfg.update(self.overrides)
        cfg.update(overrides)
        _write(cfg)
        if settle:
            time.sleep(CONFIG_SETTLE_S)

    def __exit__(self, *exc):
        CONFIG.write_text(self.original)
        time.sleep(CONFIG_SETTLE_S)
        return False


def _write(cfg):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2))
    os.replace(tmp, CONFIG)


def wait_telemetry_on(timeout=90):
    """Block until a probe request is delivered to the CE (telemetry healthy and ON)."""
    end = time.time() + timeout
    while time.time() < end:
        rid = run_id("probe")
        call(TEL, "GET", "/orders/probe", headers={"X-Request-ID": rid}, timeout=10)
        if wait_ce(req_id=rid, timeout=15):
            return True
    return False


# --- reporting -----------------------------------------------------------------
class Suite:
    """Minimal check collector: prints PASS/FAIL lines, writes tests/results/<name>.json."""

    def __init__(self, name):
        self.name = name
        self.checks = []
        self.metrics = {}
        self.t0 = time.time()
        print(f"\n=== {name} (mode={lab_mode()}) ===", flush=True)

    @staticmethod
    def section(title):
        print(f"\n-- {title}", flush=True)

    def check(self, name, ok, detail=""):
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}{(' - ' + detail) if detail else ''}", flush=True)
        return ok

    def skip(self, name, why):
        self.checks.append({"name": name, "ok": None, "detail": why})
        print(f"  [SKIP] {name} - {why}", flush=True)

    def metric(self, key, value):
        self.metrics[key] = value

    def finish(self):
        failed = [c for c in self.checks if c["ok"] is False]
        passed = [c for c in self.checks if c["ok"] is True]
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / f"{self.name}.json").write_text(json.dumps({
            "suite": self.name, "mode": lab_mode(), "passed": len(passed), "failed": len(failed),
            "skipped": len(self.checks) - len(passed) - len(failed),
            "duration_s": round(time.time() - self.t0, 1), "checks": self.checks, "metrics": self.metrics,
        }, indent=2))
        print(f"\n{self.name}: {len(passed)} passed, {len(failed)} failed"
              f"{', ' + str(len(self.checks) - len(passed) - len(failed)) + ' skipped' if len(self.checks) > len(passed) + len(failed) else ''}"
              f" ({time.time() - self.t0:.0f}s)", flush=True)
        sys.exit(1 if failed else 0)


def pct(values, p):
    s = sorted(values)
    return s[min(len(s) - 1, int(len(s) * p))] if s else 0.0

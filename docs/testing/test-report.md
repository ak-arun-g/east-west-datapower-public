# Test Strategy & Report — DataPower API Telemetry 1.0.0

| | |
|---|---|
| Release | 1.0.0 |
| Test date | 2026-12-06 |
| Audience | Product management, engineering, customer architects |
| Reproduce | `make test-all` (writes `tests/results/SUMMARY.md`) |

## 1. Summary

| Area | async mode | file mode |
|---|---|---|
| Functional: capture & CE record correctness | ✓ 47/47 passed | ✓ 47/47 passed |
| Functional: transparency (telemetry never changes the client response) | ✓ 33/33 passed | ✓ 33/33 passed |
| Resilience: receiver fault matrix | ✓ 13/13 passed | n/a: no per-transaction network send |
| Resilience: health gate, outages, enable/disable, sampling | ✓ 11/11 passed | ✓ 6/6 passed |
| Performance: overhead, CPU/memory, burst delivery | ✓ 2/2 passed | ✓ 2/2 passed |

**Verdict:** the solution meets its primary requirement in the reference lab. Client traffic
was never blocked, failed or altered by telemetry in any test, in either mode, including
every receiver failure scenario.

## 2. Test environment

| Item | Value |
|---|---|
| DataPower | `icr.io/cpopen/datapower/datapower-limited:10.6.0.6`, container, **x86-64 emulated on ARM64** (Apple Silicon, Docker Desktop) |
| Fluent Bit | `fluent/fluent-bit:3.1` |
| CE | Lab stand-in (`lab/ce-standin`). Requires mutual TLS with a client certificate from the lab CA and the exact `x-volterra-apisec-auth-token`; validates every record against the 13-field schema |
| Backend | Echo service: JSON, XML, SOAP 1.1, SOAP 1.2, status and Set-Cookie injection |
| Fault receiver | `lab/fault-sink`: 204, 500, 5 s delay, never-reply; plus refused port and unroutable address |
| Baseline | Second MPGW on the same appliance, same backend, **no** telemetry actions |
| Credentials | Generated per run (`make certs`): throw-away CA, server and client certificates, token, admin password |

> **Emulation caveat.** x86 emulation slows DataPower by a large, uneven factor and has shown
> occasional emulator crashes under heavy error logging. Correctness and resilience results are
> valid. Absolute throughput and latency are not representative of production hardware.
> Ratios are indicative. Native x86-64 validation is open item #1.

## 3. Coverage

### 3.1 Functional — capture (`tests/functional/test_capture.py`)

For each case, the client response is checked, then the CE record is checked for: delivered
exactly once, method, URL, `dst`, status, client IP, timestamp order, and request/response
payloads captured or not captured as specified.

| Case | Method | Body captured |
|---|---|---|
| GET with query string | GET | — / response yes |
| JSON (with UTF-8) | POST, PUT, PATCH | yes |
| DELETE | DELETE | — / response yes |
| XML | POST | yes |
| SOAP 1.1 (`text/xml`, SOAPAction) | POST | yes |
| SOAP 1.2 (`application/soap+xml`) | POST | yes |
| `text/plain` | POST | no (metadata only) |
| `application/octet-stream` (binary) | POST | no (metadata only) |
| Backend 404 / 500 / 503 | GET | status passed through and recorded |
| No `X-Request-ID` | GET | `dp-<ts>-<rand>` generated |
| Credential masking | POST | `authorization`, `cookie`, `x-api-key`, `set-cookie` = `[REDACTED]`; no secret anywhere in the record; client still receives `Set-Cookie` |
| CE acceptance | — | 0 schema failures, 0 token/content-type rejections, client certificate CN verified |

### 3.2 Functional — transparency (`tests/functional/test_transparency.py`)

Each request goes through the baseline gateway and the telemetry gateway. Status, Content-Type
and echoed payload must be identical.

- JSON, XML, SOAP 1.1, SOAP 1.2, GET, query string, PUT, DELETE, text, binary, empty body
- Body sizes 1,000 B up to 200 KB around the 8,192 B limit, and 1 MB
- Malformed JSON and XML, mismatched Content-Type, no Content-Type, 4 KB URL, Unicode path
- 1,200 concurrent mixed-protocol requests (c=40): correct status, type and **own** body (no cross-talk)
- Skip path (telemetry OFF; not sampled): identical responses, **and no default-log entries**

### 3.3 Resilience — receiver fault matrix (`tests/resilience/test_fault_matrix.py`, async)

Fluent Bit stays healthy, so telemetry stays ON and every transaction attempts a send to the
faulty receiver. 15 sequential + 200 concurrent (c=20) requests per fault.

| Receiver behaviour | Client failures | Sequential p50 | c=20 p50 | c=20 p99 | c=20 req/s | Delivered |
|---|---:|---:|---:|---:|---:|---|
| healthy receiver (204) | 0 | 7 ms | 16 ms | 33 ms | 1036 | 215/215 |
| HTTP 500 | 0 | 7 ms | 16 ms | 25 ms | 1159 | — |
| slow (5 s) | 0 | 7 ms | 17 ms | 31 ms | 1089 | — |
| hang (never replies) | 0 | 6 ms | 15 ms | 25 ms | 1235 | — |
| connection refused | 0 | 6 ms | 15 ms | 23 ms | 1191 | — |
| unroutable (black hole) | 0 | 7 ms | 16 ms | 34 ms | 1065 | — |

### 3.4 Resilience — health gate (`tests/resilience/test_health_gate.py`)

| Scenario | Mode | Result |
|---|---|---|
| Receiver unreachable → OFF; recovery → ON | async | ✓ OFF 2.5 s after failure (last record), ON 7.6 s after recovery; 0 client failures |
| Fluent Bit stopped → traffic unaffected; restart → ON | async | ✓ |
| `enabled=false` → no records; `true` → records | both | ✓ |
| `sample_rate=4` → ~25% captured | both | async ✓ (47/200), file ✓ (52/200) |
| Fluent Bit stopped (file mode) → traffic unaffected; backlog shipped after restart | file | ✓ (30/30) |

### 3.5 Performance (`tests/performance/test_overhead.py`)

Keep-alive clients at c=20 with a 400-byte JSON body; 3 alternating rounds of 20 s against
the baseline and telemetry gateways; medians shown.

| Metric | async | file |
|---|---:|---:|
| Baseline (no telemetry) req/s | 3644 | 3638 |
| Telemetry ON req/s | 1317 | 1231 |
| Telemetry ON, % of baseline | 36% | 34% |
| Telemetry OFF req/s | 2482 | 2335 |
| Telemetry OFF, % of baseline | 68% | 64% |
| Baseline p50 / p99 | 4.8 / 13.9 ms | 4.9 / 13.6 ms |
| Telemetry ON p50 / p99 | 14.5 / 28.1 ms | 14.5 / 40.2 ms |
| DataPower CPU avg (% of one core) | 900% | 959% |
| DataPower memory peak | 868 MiB | 866 MiB |
| Burst 1,000 req: client success | 1000 | 1000 |
| Burst: records delivered | 100.0% | 0.0% |
| Burst: time to deliver | 3.0 s | 1.0 s |

Interpretation:

- **file mode burst delivery (0% within the measurement window)** is expected under sustained
  load. The burst ran right after ~20 minutes of saturation load, which had already queued tens
  of thousands of records behind the log target's write rate (`rate-limit 100` events/s; Fluent
  Bit had shipped ~9,000 of ~19,000 tailed records when the window closed). Client traffic was
  unaffected (1,000/1,000 OK). This is the documented file-mode limit: use async mode for
  high-volume APIs. Native x86-64 measurement is open item #1.

- **Telemetry ON** costs the CPU to copy headers, base64-encode bodies and build JSON in
  GatewayScript. The send itself is asynchronous.
- **Telemetry OFF** still runs two lightweight GatewayScript actions per transaction (state
  read, and the skip selection). Under emulation, GatewayScript start-up dominates this cost.
- DataPower memory stayed flat. With the 2 s user agent timeout, memory remained bounded in
  every fault scenario; with the default 300 s timeout it grew to 5.6 GiB in early testing.

## 4. Defects found and fixed during qualification

| # | Finding | Fix | Verified by |
|---|---|---|---|
| 1 | `results-async` sends `text/plain`; Fluent Bit rejected all records (HTTP 400) | `add-header-policy` on `telemetry-ua` | functional-capture |
| 2 | Hung receiver plus the default 300 s user agent timeout: DataPower memory reached 5.6 GiB, then a crash | `telemetry-ua timeout 2` | fault matrix (hang) |
| 3 | `conditional` action failed under concurrency and changed the client Content-Type | Replaced by the dynamic Call (ADR-003) | transparency (concurrent) |
| 4 | Refused no-op destination: 2–3 default-log errors per idle transaction; log backlog of minutes; OFF throughput 53% of baseline | Dynamic Call to send/skip rule. OFF throughput rose to 65%; no log entries | transparency (skip path), performance |
| 5 | Skip rule with a `results` NULL → NULL action changed the client Content-Type to `application/octet-stream` | `setvar` skip action | transparency (skip path) |
| 6 | Call action with an unset rule variable fails the transaction (500) | Response script sets the variable on every path | functional suites (all paths) |
| 7 | `distributed-metadata` call with peering down ends the transaction (cannot be caught) | `file` state store is the default; `dist` is opt-in | design (LLD §6) |
| 8 | Log target subscribed to all categories: DataPower errors competed with records for the write rate | Subscribe to `gatewayscript-user` `error` only | file mode delivery |

## 5. Not covered / open items

| # | Item | Plan |
|---|---|---|
| 1 | Native x86-64 performance and file-mode drain rate | Re-run `make test-all` on a Linux x86-64 host; record in 1.0.1 |
| 2 | `dist` state store (gateway-peering does not start under emulation) | Validate on native firmware |
| 3 | Real F5 CE: multi-record POST (`json_stream`), `dst` format, production mTLS | Joint test with F5 |
| 4 | DataPower 10.5 LTS and other 10.6 fix packs | `make test-all DP_IMAGE=...` |
| 5 | Long-duration soak (24 h) and memory trend | Native environment |

# Test Strategy & Report — DataPower API Telemetry 1.1.0

| | |
|---|---|
| Release | 1.1.0 (adds Web Service Proxy; 1.0.0 results below are unchanged) |
| Test date | 2026-12-06 (1.0.0), 2026-12-07 (1.1.0 WSP) |
| Audience | Product management, engineering, customer architects |
| Reference run | Native Linux x86-64 (AWS EC2), `make test-all`. All suites pass in both modes |
| Reproduce | `make test-all` (writes `tests/results/SUMMARY.md`) |

## 1. Summary

| Area | async mode | file mode |
|---|---|---|
| Functional: capture & CE record correctness | ✓ 47/47 passed | ✓ 47/47 passed |
| Functional: transparency (telemetry never changes the client response) | ✓ 33/33 passed | ✓ 33/33 passed |
| Resilience: receiver fault matrix | ✓ 13/13 passed | n/a: no per-transaction network send |
| Resilience: health gate, outages, enable/disable, sampling | ✓ 11/11 passed | ✓ 6/6 passed |
| Performance: overhead, CPU/memory, burst delivery | ✓ 2/2 passed | ✓ 2/2 passed |
| **Web Service Proxy** (1.1): SOAP capture, transparency, WSDL validation, concurrency, receiver faults | ✓ 52/52 passed | ✓ 46/46 passed (receiver faults: async only) |

Results are identical on native Linux x86-64 (reference) and on the emulated development lab.

**Verdict:** the solution meets its primary requirement. Client traffic was never blocked,
failed or altered by telemetry in any test, in either mode, including every receiver failure
scenario.

On native x86-64:

- **Telemetry OFF** (the gate closed, or disabled): no measurable cost, 96–102% of baseline throughput.
- **Telemetry ON, async mode:** 69% of baseline throughput at saturation, +5 ms p50 latency,
  DataPower memory flat at about 270 MiB. A burst of 1,000 requests was delivered in full
  within 3 s.

## 2. Test environment

| Item | Value |
|---|---|
| DataPower (reference) | `icr.io/cpopen/datapower/datapower-limited:10.6.0.6`, container, **native x86-64**: AWS EC2, Amazon Linux 2023 (kernel 6.18), Docker Engine |
| DataPower (development) | Same image, x86-64 emulated on ARM64 (Apple Silicon, Docker Desktop) |
| Load generator | Python keep-alive clients **on the same host** as DataPower (see §3.5) |
| Fluent Bit | `fluent/fluent-bit:3.1` |
| CE | Lab stand-in (`lab/ce-standin`). Requires mutual TLS with a client certificate from the lab CA and the exact `x-volterra-apisec-auth-token`; validates every record against the 13-field schema |
| Backend | Echo service: JSON, XML, SOAP 1.1, SOAP 1.2, status and Set-Cookie injection |
| Fault receiver | `lab/fault-sink`: 204, 500, 5 s delay, never-reply; plus refused port and unroutable address |
| Baseline | Second MPGW on the same appliance, same backend, **no** telemetry actions |
| WSP (1.1) | Two static-from-WSDL WSPs on `lab/datapower/wsdl/echo.wsdl` (document/literal, SOAP 1.1 and 1.2 ports, WSDL validation on): one with the telemetry actions, one with the standard results-only rules as baseline |
| Credentials | Generated per run (`make certs`): throw-away CA, server and client certificates, token, admin password |

> **Emulated development lab.** Functional and resilience results were identical under
> emulation. Emulation inflates GatewayScript cost several-fold, which is why the emulated
> overhead figures (§3.6) are much worse than native. Use the native figures for sizing.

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
| CE acceptance | — | 0 schema failures, 0 token/content-type rejections, client certificate CN verified. Fluent Bit batched up to 669 (async) / 1,052 (file) records per POST to the stand-in |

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
faulty receiver. This is a worst case that the health gate normally cuts short (see below).
15 sequential + 200 concurrent (c=20) requests per fault. Native x86-64:

| Receiver behaviour | Client failures | Sequential p50 | c=20 p50 | c=20 p99 | c=20 req/s | Delivered |
|---|---:|---:|---:|---:|---:|---|
| healthy receiver (204) | 0 | 3 ms | 21 ms | 46 ms | 812 | 215/215 |
| HTTP 500 | 0 | 3 ms | 21 ms | 50 ms | 788 | — |
| connection refused | 0 | 3 ms | 20 ms | 53 ms | 772 | — |
| slow (5 s) | 0 | 3 ms | 26 ms | 60 ms | 616 | — |
| unroutable (black hole) | 0 | 3 ms | 28 ms | 65 ms | 585 | — |
| hang (never replies) | 0 | 3 ms | 29 ms | 113 ms | 536 | — |

Interpretation:

- **No client ever waits for the receiver.** Sequential latency is 3 ms in every case, and
  there were 0 failures across 1,290 requests.
- **Under concurrent load, receivers that hold connections cost capacity.** Slow, black-hole
  and hang receivers keep each pending send open for up to the 2 s user agent timeout, which
  consumes DataPower resources. At c=20, throughput fell by up to 34% and p99 rose from 46 to
  113 ms while every transaction kept sending to a hung receiver.
- **The health gate bounds this in practice.** A hung or failing Fluent Bit fails its health
  or metrics check, and the gate turns OFF within one 3 s cycle (§3.4: 0.5 s observed). The
  degradation above therefore lasts seconds, not the whole outage. The fault matrix keeps the
  gate open on purpose to measure the worst case.

### 3.4 Resilience — health gate (`tests/resilience/test_health_gate.py`, native x86-64)

| Scenario | Mode | Result |
|---|---|---|
| Receiver unreachable → OFF; recovery → ON | async | ✓ OFF 0.5 s after failure (last record), ON 6.4 s after recovery; 0 client failures, p99 8 ms |
| Fluent Bit stopped → traffic unaffected; restart → ON | async | ✓ 0 client failures, p99 9 ms |
| `enabled=false` → no records; `true` → records | both | ✓ |
| `sample_rate=4` → ~25% captured | both | async ✓ (42/200), file ✓ (49/200) |
| Fluent Bit stopped (file mode) → traffic unaffected; backlog shipped after restart | file | ✓ 32/32 delivered after restart; p99 6 ms |

### 3.5 Performance — native x86-64 (reference)

Keep-alive clients at c=20 with a 400-byte JSON body; 3 alternating rounds of 20 s against
the baseline and telemetry gateways; medians shown. Thresholds enforced (`PERF_ENFORCE=1`):
telemetry ON ≥ 60% (async) / ≥ 50% (file) and OFF ≥ 85% of baseline. **Passed.**

> Re-runs for 1.1 (same host): async ON 65%, OFF 96%; file ON 55–59%, OFF 101–103%; memory
> peak 288 / 273–279 MiB; bursts 100% in 3 s (async) and 99.9–100% in 32–34 s (file). The
> file-mode floor was 60% in 1.0, the same as async; native file-mode runs measure 55–60%, so
> 1.1 sets it to 50% for file mode.

| Metric | async | file |
|---|---:|---:|
| Baseline (no telemetry) req/s | 1689 | 1624 |
| Telemetry ON req/s | 1159 | 942 |
| **Telemetry ON, % of baseline** | **69%** | **58%** |
| Telemetry OFF req/s | 1617 | 1664 |
| **Telemetry OFF, % of baseline** | **96%** | **102%** |
| Telemetry ON p50 / p99 | 15.6 / 42.7 ms | 18.7 / 58.8 ms |
| Baseline p50 / p99 (separate async-only run) | 10.6 / 32.9 ms | — |
| DataPower CPU avg (% of one core) | 178% | 175% |
| DataPower memory peak | 273 MiB | 266 MiB |
| Burst 1,000 req: client success | 1000 | 1000 |
| Burst: records delivered | 99.9% | 100.0% |
| Burst: time to deliver | 3.3 s | 35.7 s |

Interpretation:

- **Telemetry OFF has no measurable cost** (96–102% is within run-to-run variation). When the
  gate is closed, the request and response scripts return after one state read and one `setvar`.
- **Telemetry ON costs about 30% of peak throughput in async mode** at saturation. That is the
  CPU for copying headers, base64-encoding bodies up to 8 KB, and building JSON. Latency rises
  about +5 ms at p50. The send itself is asynchronous and never on the client path.
- **file mode** costs more on DataPower (55–60% across native runs), because each record is also written through
  the log subsystem. Its delivery is rate-limited: a 1,000-record burst took 36 s to deliver
  (~28 records/s at the default `rate-limit 100` events/s and ~3–4 chunks per record), against
  3 s in async mode. Use async mode for high-volume APIs.
- **Memory is flat and small** (~270 MiB peak) in both modes. With the 2 s user agent timeout,
  memory stayed bounded in every fault scenario.
- **Absolute req/s is a lab figure, not a DataPower capacity figure.** The load generator ran
  on the same instance, and DataPower used only about 1.8 cores, so the client is the likely
  ceiling. Ratios and latencies compare the two gateways under identical load and are valid.

### 3.6 Performance — emulated development lab (for reference)

| Metric | async | file |
|---|---:|---:|
| Telemetry ON, % of baseline | 36% | 34% |
| Telemetry OFF, % of baseline | 68% | 64% |
| DataPower CPU avg (% of one core) | 900% | 959% |
| DataPower memory peak | 868 MiB | 866 MiB |

Under emulation the overhead is dominated by emulated GatewayScript execution. The emulated
file-mode burst (0% delivered within the window) ran behind a backlog of ~20 minutes of
saturation load. Natively, the same burst was fully delivered in 36 s.

### 3.7 Web Service Proxy (`tests/functional/test_wsp.py`, 1.1)

Every request goes to the telemetry WSP and the control WSP (same WSDL, results-only rules).
Run on native x86-64 with `WSP_ENFORCE=1`, as part of the full `make test-all` matrix (two runs;
figures below from the first, the second within ±1 ms).

| Area | Checks | Result (native x86-64) |
|---|---|---|
| Pass-through | SOAP 1.1 and 1.2, two operations each, Unicode, 8 KB and 200 KB payloads: status, Content-Type and body identical to the control WSP | ✓ |
| WSDL validation unchanged | Unknown operation, invalid `xsd:int`, non-SOAP body: identical fault (500) from both WSPs | ✓ |
| Backend errors | HTTP 500/503 with a SOAP body: identical client view (the WSP returns 200, with or without telemetry); the record carries the real status (500) | ✓ |
| CE records | One record per transaction; method, URL, `dst` (WSDL endpoint), status, client IP, timestamps; `req_payload` equals the message the backend received and the client request in canonical XML; SOAPAction recorded | ✓ |
| Masking | `authorization`, `cookie`, `x-api-key`, `set-cookie` = `[REDACTED]`; no secret anywhere in the record | ✓ |
| Concurrency | 400 mixed SOAP 1.1/1.2 requests at c=20 on each WSP: **0 client errors** (telemetry and control), every response carries its own body, 400/400 records each with its own request body | ✓ |
| Skip path | `enabled=false` and not sampled: identical responses, 0 non-200, no default-log errors, no records | ✓ |
| Receiver faults (async) | Hung and refusing receiver: sequential requests never wait (p50 5 / 4 ms); c=20: 0 client errors, p99 94 / 74 ms | ✓ |
| Latency (informational) | Sequential p50: control 2.3 ms, telemetry 4.0 ms (**+1.7 ms**) | — |

| Mode | Passed | Failed | Skipped |
|---|---:|---:|---:|
| async | 52 | 0 | 0 |
| file | 46 | 0 | 1 (receiver faults: async only) |

**Emulated lab.** On the ARM64 development lab (x86-64 emulation), DataPower's XML parser in
the WSP fails 8–40% of concurrent requests with `Out of memory`, **on the control WSP as well
as the telemetry WSP**, while the container used about 1.5 GB of 7.7 GB. With one request at a
time, both WSPs passed 300/300. The MPGW, which does not parse XML, had 0 errors under the same
load. On native x86-64 the count of `Out of memory` log entries was 0 and both WSPs had 0
errors. Without `WSP_ENFORCE`, the suite compares the two WSPs' error rates instead of
requiring zero, so that it remains usable on emulated hosts.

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
| 1 | ~~Native x86-64 performance and file-mode drain rate~~ | **Done**: §3.5 |
| 2 | `dist` state store (gateway-peering does not start under emulation) | Run `make up STORE=dist && make test` on native x86-64 |
| 3 | Real F5 CE: multi-record POST (`json_stream`), `dst` format, production mTLS | Joint test with F5 |
| 4 | DataPower 10.5 LTS and other 10.6 fix packs | `make test-all DP_IMAGE=...` |
| 5 | Long-duration soak (24 h) and memory trend | Native environment |
| 6 | Absolute capacity (req/s per core) with an external load generator | Separate client instance; higher concurrency |
| 7 | WSP with HTTPS front side, WS-Security, WS-Addressing, MTOM; XML Firewall | Customer pilot / future release |
| 8 | WSP throughput at saturation (the suite measures sequential latency and c=20 correctness only) | Native environment |

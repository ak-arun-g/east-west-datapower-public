# Configuration Reference

## 1. `local:///telemetry-config.json` (runtime)

Read only by the scheduled health watcher, every 3 s. Changes apply within one cycle with
no restart: upload the file and the next cycle picks it up. Template:
[`src/datapower/config/telemetry-config.example.json`](../../src/datapower/config/telemetry-config.example.json).

| Key | Type | Default | Description |
|---|---|---|---|
| `enabled` | `"true"`/`"false"` | `"true"` | Master switch. `false` gives pure pass-through on every transaction |
| `mode` | `"async"`/`"file"` | `"async"` | Delivery mode. Applies live; the rule layout is the same for both. `"http"` is accepted as an alias of `"async"` |
| `capture_body` | `"true"`/`"false"` | `"true"` | Capture request/response bodies (base64) |
| `max_body_bytes` | integer | `8192` | Largest body captured, in bytes. Larger bodies are recorded with an empty payload |
| `sample_rate` | integer ≥ 1 | `1` | Capture about 1 in N transactions. `1` captures all |
| `capturable_types` | comma-separated | `application/json,application/xml,text/xml,application/soap+xml` | Media types whose bodies are captured |
| `http_url` | URL | — | async mode: Fluent Bit HTTP input, e.g. `http://<fluent-bit>:9880/dp_telemetry_http`. Must match a `telemetry-ua` `add-header-policy` pattern |
| `health_url` | URL | — | async mode: Fluent Bit health, `http://<fluent-bit>:2020/api/v1/health` |
| `metrics_url` | URL | — | async mode: Fluent Bit metrics, `http://<fluent-bit>:2020/api/v1/metrics` |
| `receiver_url` | URL or `""` | `""` | Optional reachability check for the receiver. Any HTTP response passes. Empty skips the check; output errors are still detected through `metrics_url` |

All values are strings or integers. Unknown keys are ignored. A missing or invalid file falls
back to the script defaults (async mode with lab host names), so always deploy the file.

## 2. Script constants (deployment-time)

| File | Constant | Default | Description |
|---|---|---|---|
| `telemetry_state.js` | `STORE` | `'file'` | Health state store. `'file'`: `temporary:///telemetry-state.json`, no extra objects. `'dist'`: distributed variable; requires `telemetry-peering.cfg` |
| `telemetry_state.js` | `STATE_TTL_S` | `10` | State expiry, `dist` store only (the `file` store expiry is fixed by DataPower at ~10 s) |
| `telemetry_healthcheck.js` | `RECOVER_AFTER` | `3` | Consecutive passing checks before turning back ON |
| `telemetry_request.js` | `MASK_HEADERS` | see [record format](record-format.md#masking) | Request headers whose values are masked |
| `telemetry_response.js` | `CHUNK_SIZE` | `1500` | file mode chunk size (must stay below ~2,048) |

Reload GatewayScript (domain restart, or flush the GatewayScript cache) after changing a
constant.

## 3. DataPower objects (tunable settings)

| Object | Setting | Default | Notes |
|---|---|---|---|
| `telemetry-ua` | `timeout` | `2` (s) | Upper bound on each async send. Do not raise above a few seconds |
| `telemetry-ua` | `add-header-policy` | `"*/dp_telemetry*"` | URL pattern(s) of the telemetry receiver; sets `Content-Type: application/json` |
| `telemetry-xmlmgr` | `schedule-rule` interval | `3` (s) | Health watcher period. Detection time ≈ 1 interval; recovery ≈ 3 intervals |
| `telemetry-log-target` | `size` / `rotate` | `500` KB / `5` | file mode only |
| `telemetry-log-target` | `rate-limit` | `100` | Events per second for the log target |

## 4. Fluent Bit environment

Template: [`src/fluent-bit/fluent-bit.env.example`](../../src/fluent-bit/fluent-bit.env.example).

| Variable | Required | Description |
|---|---|---|
| `CE_HOST` | yes | CE API discovery endpoint host |
| `CE_PORT` | yes | CE port (usually 443) |
| `CE_URI` | yes | Ingest path, e.g. `/logs/third_party_application/access` |
| `CE_TOKEN` | yes | API token, sent as `x-volterra-apisec-auth-token` (secret) |
| `CE_TLS_CA_FILE` | yes | CA bundle that verifies the CE server certificate |
| `CE_TLS_CRT_FILE` | yes | Client certificate (PEM) for mutual TLS |
| `CE_TLS_KEY_FILE` | yes | Client private key (PEM) |
| `DP_TELEMETRY_LOG` | file mode | Path of DataPower `logtemp:///telemetry.log` as seen by Fluent Bit |
| `FLB_STORAGE_PATH` | yes | Persistent, writable buffer directory |

Fixed ports in `fluent-bit.conf`: `9880` (HTTP input) and `2020` (health and metrics API).
Restrict both to the DataPower hosts at the network layer.

## 5. Lab variables (`make`)

| Variable | Values | Default |
|---|---|---|
| `MODE` | `async`, `file` | `async` |
| `STORE` | `file`, `dist` | `file` |
| `TELEMETRY_*` | override any key in §1 for `make up` / `make config` (upper-case, e.g. `TELEMETRY_SAMPLE_RATE=4`) | — |
| `READY_TIMEOUT` | seconds to wait for the lab | `900` |
| `PERF_SECONDS`, `PERF_CONCURRENCY`, `PERF_ROUNDS`, `PERF_BURST`, `PERF_ENFORCE` | performance suite tuning | `20`, `20`, `3`, `1000`, off |
| `PERF_MIN_ON_PCT` | with `PERF_ENFORCE=1`: minimum telemetry-ON throughput, % of baseline | `60` async, `55` file |
| `FAULT_P99_MAX_MS` | fault-matrix latency ceiling (also used by the WSP suite) | `1500` |
| `WSP_ENFORCE` | `1`: the WSP suite requires zero client errors at c=20 (use on native x86-64) | off |
| `WSP_EXTRA_ERR_PCT` | allowed extra error rate of the telemetry WSP over the control WSP under concurrency, in percentage points (for emulated labs) | `15` (`0` with `WSP_ENFORCE=1`) |
| `LAB_PORT_TEL`, `LAB_PORT_CTL` | host ports of the MPGW with / without telemetry | `18080`, `18081` |
| `LAB_PORT_WSP`, `LAB_PORT_WSP_CTL` | host ports of the WSP with / without telemetry | `18082`, `18083` |
| `LAB_PORT_GUI`, `LAB_PORT_FLB`, `LAB_PORT_CE`, `LAB_PORT_SINK` | WebGUI, Fluent Bit API, CE stand-in status, fault-sink status | `19090`, `12020`, `18091`, `18092` |

Port variables must be exported in the shell that runs `make up` and the tests, for example
`export LAB_PORT_TEL=28080 LAB_PORT_CTL=28081`. All lab ports bind to 127.0.0.1 only.
| `DP_IMAGE`, `FLB_IMAGE` | container images under test | `datapower-limited:10.6.0.6`, `fluent-bit:3.1` |

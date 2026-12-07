# Operations & Troubleshooting

## 1. What to monitor

| Signal | Where | Healthy |
|---|---|---|
| Health gate transitions | DataPower log, category `gatewayscript-user`: `F5_TELEMETRY_HEALTH:` | Last message `HEALTHY` |
| Fluent Bit health | `GET http://<flb>:2020/api/v1/health` | `ok` (HTTP 200) |
| Records in / out | `GET http://<flb>:2020/api/v1/metrics` → `input.http.0.records`, `output.http.0.proc_records` | Both increasing with traffic |
| Delivery errors | same → `output.http.0.errors`, `retries_failed`, `dropped_records` | Flat |
| Fluent Bit buffer | `FLB_STORAGE_PATH` disk usage | Well below `storage.total_limit_size` |
| DataPower | Standard CPU, memory and latency monitoring for the MPGW or WSP | No change vs. baseline beyond the expected overhead |

Rising `output.http.0.errors` also turns the gate OFF automatically.

## 2. Expected log entries

| Message | Level | Meaning | Action |
|---|---|---|---|
| `F5_TELEMETRY_HEALTH: HEALTHY - all checks passed` | error* | Gate turned ON | none |
| `F5_TELEMETRY_HEALTH: UNHEALTHY - fluent-bit health <detail>` | error* | Fluent Bit unreachable or not ready | Check the Fluent Bit process and network |
| `F5_TELEMETRY_HEALTH: UNHEALTHY - receiver unreachable <detail>` | error* | `receiver_url` failed | Check the CE reachability from DataPower |
| `F5_TELEMETRY_HEALTH: UNHEALTHY - fluent-bit output errors rising (a -> b)` | error* | Fluent Bit cannot deliver to the CE | Check the Fluent Bit log: TLS, token, CE status |
| `F5_TELEMETRY_CHUNK: ...` | error* | file mode record chunks | none (consumed by Fluent Bit) |

\* GatewayScript `console.error` is used so that only these messages reach the telemetry log
target (category `gatewayscript-user`, level `error`). They are not failures.

Transactions that are not captured (OFF, not sampled) write nothing to the log.

**file mode:** records are written with `console.error`, so any log target subscribed to
`gatewayscript-user` at `error` (including the domain's default log) also receives the
`F5_TELEMETRY_CHUNK` lines. To keep the default log free of records, add an event filter that
excludes `gatewayscript-user` from the default log target, or suppress the
`F5_TELEMETRY_CHUNK` message on it. async mode is not affected.
While the receiver fails, `telemetry-async-send` errors (connection refused, timeout) may appear
in the default log until the gate turns OFF (≤ 3 s).

## 3. Common tasks

| Task | How | Effect |
|---|---|---|
| Disable telemetry now | `"enabled": "false"` in `local:///telemetry-config.json` | ≤ 3 s; pass-through |
| Change sampling | `"sample_rate": N` | ≤ 3 s |
| Stop body capture | `"capture_body": "false"` | ≤ 3 s |
| Rotate the CE token or client cert | Update `telemetry.env` / cert files, restart Fluent Bit | The gate goes OFF briefly during the restart, then recovers |
| Point to another Fluent Bit | Update `http_url`, `health_url`, `metrics_url` (and the user agent pattern if the path changes) | ≤ 3 s |
| Switch async ↔ file | Change `mode` (file mode also needs the log target and the Fluent Bit tail path) | ≤ 3 s |

## 4. Troubleshooting

### No records at the CE

1. **Gate state:** find the last `F5_TELEMETRY_HEALTH` message. If it is `UNHEALTHY`, fix the reported check.
   If there is none, check that the MPGW or WSP uses `telemetry-xmlmgr` (or that the scheduled rule is on
   its XML manager), and that `telemetry_healthcheck.js` is in `local:///`.
2. **Fluent Bit input:** check whether `input.http.0.records` increases with traffic.
   - No: verify `http_url` and the network from DataPower to 9880. Verify the response rule
     ends with `telemetry-send`.
   - Fluent Bit logs `HTTP 400` on input: the request was not `application/json`, so the
     `add-header-policy` pattern in `telemetry-ua` does not match `http_url`.
3. **Fluent Bit output:** check whether `output.http.0.errors` is rising, then read the Fluent Bit log:
   - `certificate verify failed`: wrong `CE_TLS_CA_FILE`, or the CE host name does not match its certificate
   - `HTTP status=401/403`: wrong or expired `CE_TOKEN`, or the client certificate is not accepted
   - `connection refused` or `timeout`: CE host, port or firewall

### Records missing some transactions

- `sample_rate` > 1 is in effect.
- The gate was OFF for a period; see the `UNHEALTHY` messages.
- Burst load above the delivery capacity. Telemetry is best-effort; consider raising
  `sample_rate` for high-volume APIs.
- file mode: the log target rate limit was reached, or the file rotated before Fluent Bit read
  it. Prefer async mode.

### Empty `req_payload` / `rsp_payload`

Expected when the content type is not in `capturable_types`, the body is larger than
`max_body_bytes`, or `capture_body` is `false`.

### Increased latency on the MPGW or WSP

Compare with `"enabled": "false"`. Telemetry adds CPU work per captured transaction (header
copy, body base64, JSON build), and the send itself never waits. To reduce the overhead:

- raise `sample_rate`
- lower `max_body_bytes`
- set `capture_body=false`

## 5. Support data to collect

- `local:///telemetry-config.json` (contains no secrets)
- The DataPower default log around the issue, filtered on `telemetry` and `F5_TELEMETRY`
- `show xml-manager telemetry-xmlmgr`, `show user-agent telemetry-ua`, the MPGW or WSP policy export
- Fluent Bit `api/v1/metrics` output and log (redact the token)
- Firmware version (`show version`) and the release version of this package

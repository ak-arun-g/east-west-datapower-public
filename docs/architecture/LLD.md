# Low-Level Design — DataPower API Telemetry

| | |
|---|---|
| Version | 1.1.0 |
| Audience | DataPower engineers, integration engineers, support |
| Related | [HLD](HLD.md) · [Configuration reference](../reference/configuration.md) · [Record format](../reference/record-format.md) |

## 1. Artifacts

| File | Installed to | Purpose |
|---|---|---|
| `src/datapower/gatewayscript/telemetry_request.js` | `local:///` | Request-rule capture |
| `src/datapower/gatewayscript/telemetry_response.js` | `local:///` | Response-rule record build and hand-off |
| `src/datapower/gatewayscript/telemetry_healthcheck.js` | `local:///` | Scheduled health watcher |
| `src/datapower/gatewayscript/telemetry_state.js` | `local:///` | Shared state module (`require`d) |
| `src/datapower/config/telemetry-config.example.json` | `local:///telemetry-config.json` | Runtime configuration |
| `src/datapower/config/telemetry-objects.cfg` | domain configuration | User agent, XML manager, actions, scheduled rule, log target |
| `src/datapower/config/telemetry-rules-example.cfg` | — (reference) | How to wire actions into MPGW and WSP rules |
| `src/datapower/config/telemetry-peering.cfg` | domain configuration (optional) | Gateway-peering for the `dist` state store |
| `src/fluent-bit/*` | Fluent Bit host | Pipeline, parsers, Lua filter, environment template |

## 2. DataPower objects

| Object | Type | Key settings | Why |
|---|---|---|---|
| `telemetry-ua` | User Agent | `timeout 2`, `max-redirects 0`, `add-header-policy "*/dp_telemetry*" Content-Type application/json` | `results-async` uses the XML manager's user agent. The default 300 s timeout held memory per pending send; under load against a hung receiver, memory grew to 5.6 GiB in 40 s. `results-async` sends `text/plain`, which Fluent Bit's HTTP input rejects with 400 |
| `telemetry-xmlmgr` | XML Manager | `user-agent telemetry-ua`, `schedule-rule telemetry-healthcheck-rule 3` | Binds the user agent to the MPGW or WSP and runs the health watcher every 3 s |
| `telemetry-healthcheck-rule` | Processing rule | one GatewayScript action, input/output NULL | Body of the scheduled rule |
| `telemetry-req-gws` | GatewayScript action | input `INPUT`, output `NULL` | Never writes the request |
| `telemetry-rsp-gws` | GatewayScript action | input `INPUT`, output `NULL` | Never writes the response |
| `telemetry-results` | Results | `INPUT → OUTPUT` | Passes the original message on unchanged |
| `telemetry-send` | Call | `rule "var://context/telemetry/send-rule"`, input/output `NULL` | Last action of each response rule. Runs the send rule or the skip rule, as chosen by `telemetry_response.js` |
| `telemetry-send-rule` | Rule (called) | `telemetry-continue-on-error` → `telemetry-async-send` | Sends a ready record |
| `telemetry-skip-rule` | Rule (called) | `telemetry-skip` (setvar marker) | Nothing to send. No I/O, no log entry, message untouched |
| `telemetry-continue-on-error` | On Error | `error-mode continue` | Fail-open for the send |
| `telemetry-async-send` | Results Async | input `TELEMETRY`, destination `var://context/telemetry/push-url`, `http-method-limited POST`, output `NULL` | Fire-and-forget POST |
| `telemetry-log-target` | Log Target (file) | `logtemp:///telemetry.log`, event `gatewayscript-user` `error` only, rotate 5 × 500 KB | file mode transport. Other categories are excluded so DataPower errors don't compete for its write rate |
| `telemetry-peering` + `distributed-variable` | Gateway Peering | 127.0.0.1, memory persistence | Only for `STORE='dist'` |

### 2.1 Rule layout

```
request rule   : telemetry-req-gws → telemetry-results
response rule  : telemetry-rsp-gws → telemetry-results → telemetry-send
                                                           └─ call var://context/telemetry/send-rule
                                                                ├─ telemetry-send-rule: on-error continue → results-async
                                                                └─ telemetry-skip-rule: setvar (nothing)
scheduled rule : telemetry-healthcheck-gws                                    (every 3 s)
```

The layout is identical in both modes. The mode is a runtime setting: in file mode the
response script logs the record and selects the skip rule.

The same layout applies to a Web Service Proxy (since 1.1), using `wsm-rule` objects in the
WSP's `wsm-stylepolicy`, with the WSP's XML manager set to `telemetry-xmlmgr`. WSP specifics:

- The WSP runs its own WSDL/schema validation before the request rule. Rejected requests never
  reach `telemetry_request.js` and produce no record; the client sees the WSP fault unchanged.
- The WSP parses the message, so `session.input` in both scripts is DataPower's serialisation
  of the SOAP message (same XML content as on the wire, possibly different bytes).
- `var://service/routing-url` (the `dst` field) is the endpoint from the WSDL or the endpoint
  rewrite policy.
- `hm.current.statusCode` in the response rule is the backend status, even where the WSP
  returns 200 to the client for an HTTP error carrying a non-fault SOAP body.

## 3. Runtime state machine

```
                 ┌──────────── any check fails ────────────┐
                 ▼                                         │
   (start) ──► OFF ── 3 consecutive passing checks ──►  ON ┘
                 ▲
                 └── state missing / expired (>10 s) / unreadable
```

- **Writer:** `telemetry_healthcheck.js` only, every 3 s.
- **Readers:** `telemetry_request.js` on every transaction. A read is a single file or
  distributed-variable read, with no parsing of configuration.
- **State document:**
  `{ enabled, healthy, streak, why, out_failures, checked_at, cfg }`. `cfg` is the merged
  configuration, so live transactions never read `telemetry-config.json`.
- **Expiry:** `file` store — DataPower deletes GatewayScript-written `temporary:///` files about
  10 s after the last write. `dist` store — `expire: 10`. Both give "watcher stopped means OFF".

### 3.1 Health checks (async mode)

| Order | Check | Pass condition | Timeout |
|---|---|---|---|
| 1 | `health_url` (Fluent Bit `/api/v1/health`) | HTTP 2xx | 1 s |
| 2 | `receiver_url` (optional; CE or a reachability URL) | any HTTP response | 1 s |
| 3 | `metrics_url` (Fluent Bit `/api/v1/metrics`) | sum of `output.*.errors + retries_failed` not increased since the previous cycle | 1 s |

The first failing check publishes `healthy=false` with the reason. Transitions are logged once:
`F5_TELEMETRY_HEALTH: HEALTHY|UNHEALTHY - <reason>` (category `gatewayscript-user`).
In file mode no network checks are made; the state is ON when `enabled`.

## 4. Transaction flow

### 4.1 Request (`telemetry_request.js`)

1. `ST.read(STORE)`. If the state is missing, not enabled, not healthy or not sampled
   (`Math.random() >= 1/sample_rate`), call `session.output.write('')` and return.
   No headers or body are touched.
2. Capture into context `telemetry`:
   - `sampled`
   - `req-id`: `X-Request-ID`, else `X-Correlation-ID`, else `dp-<ms>-<rand6>`
   - `req-ts`
   - `req-headers`: hop-by-hop headers dropped; credential headers masked
   - `req-url`: scheme + client `Host` + original path and query
   - `req-method`
   - `client-ip`: `X-Forwarded-For` first hop → `X-Client-IP` → `X-Real-IP` → connection
     address (`127.0.0.1` if none is valid)
   - `cfg`
3. Body: read with `readAsBuffer` only if `capture_body`, the base content type is in
   `capturable_types`, and the declared `Content-Length` is ≤ `max_body_bytes`. Stored as base64.
   Larger bodies are dropped from the record; the transaction is unaffected.

### 4.2 Response (`telemetry_response.js`)

1. If the `telemetry` context is absent or `sampled != true`, select the skip rule (§4.3) and
   return.
2. Collect `rsp_status` and the response headers (`set-cookie` is masked). Read the response
   body under the same rules as the request body.
3. `dst` = `var://service/routing-url` (backend URL including the path).
4. Build the 13-field record ([record format](../reference/record-format.md)) and:
   - **async:** write the JSON into context `TELEMETRY`, set `push-url = http_url` and
     `send-rule = telemetry-send-rule`.
   - **file:** split the JSON into 1,500-character chunks and log each one with
     `console.error('F5_TELEMETRY_CHUNK: <id>|<seq>|<total>|<slice>')`. DataPower truncates log
     messages at about 2,048 characters. Then select the skip rule.

### 4.3 Send or skip: the dynamic call

The last response action, `telemetry-send`, is a Call action whose rule name is read from
`var://context/telemetry/send-rule`. DataPower's own policy framework uses the same pattern.
`telemetry_response.js` always sets the variable, on every path including errors:

| Situation | `send-rule` | What runs |
|---|---|---|
| async mode, record ready | `telemetry-send-rule` | `on-error continue` → `results-async` POST (no wait) |
| telemetry OFF, not sampled, file mode, any script error | `telemetry-skip-rule` | One `setvar` action. No I/O, no log entry |

Why this design (all alternatives were measured in the lab):

| Alternative | Problem |
|---|---|
| Always run `results-async`, pointing it at a refused local URL when idle | 2–3 error lines in the default log per idle transaction. Under load the log backlogged by minutes, and OFF throughput was 53% of baseline vs. 65% with the call design |
| `conditional` action around `results-async` | "Unable to allocate execution resources" under concurrency; changed the client Content-Type |
| `results-async` with an empty context | Sends a 0-byte POST |
| Skip rule using a `results` NULL → NULL action | Changes the client Content-Type to `application/octet-stream`; `setvar` does not |
| Call action with the variable unset | The transaction fails (HTTP 500); an `on-error` before the call avoids the 500 but changes the Content-Type. The script therefore sets the variable on every path |

### 4.4 Fluent Bit pipeline

| Stage | async | file |
|---|---|---|
| Input | `http` :9880, tag = URI path (`dp_telemetry_http`) | `tail` on the log file, regex parser `dp_chunk_parser` |
| Reassembly | — | Lua `reassemble`: buffers chunks per id, emits `{log=<json>}` when complete; incomplete sets are dropped after 60 s |
| Parse | — | `parser dp_json` on `log` |
| Filter | `grep req_id .+` | same |
| Output | `http` → CE, `json_stream`, mTLS, token header, `Retry_Limit 2`, filesystem buffer bounded at 500 MB | same |

## 5. Resource bounds

| Resource | Bound |
|---|---|
| Per-transaction memory | Two bodies ≤ `max_body_bytes` each (default 8 KB), base64 encoded, plus headers |
| Pending async sends | Each send ends after at most 2 s (user agent timeout) |
| Health watcher | 1 run every 3 s, ≤ 3 HTTP GETs with 1 s timeout each |
| Log target (file mode) | 5 × 500 KB rotating files in `logtemp:` |
| Fluent Bit buffer | `storage.total_limit_size 500M` per output; backlog memory 50 MB |

## 6. Error handling

| Location | Error | Handling |
|---|---|---|
| Any script | Exception | Caught. `session.output.write('')`, so the transaction continues |
| `telemetry_request.js` | State unreadable | Treated as OFF |
| `telemetry_response.js` | Record build fails | Skip rule selected; record lost |
| `telemetry-async-send` | Refused, timeout, HTTP error | `on-error continue` in the send rule; record lost |
| Health watcher | Cannot publish state | Logs it; state expires, so telemetry is OFF |
| `dist` store | gateway-peering down | `distributed-metadata` raises an error that GatewayScript cannot catch, which ends the transaction. This is why the module is loaded only when `STORE='dist'`, and why `file` is the default |

## 7. Configuration lifecycle

| Change | Mechanism | Takes effect |
|---|---|---|
| `telemetry-config.json` values | Upload the file | Next watcher cycle (≤ 3 s) |
| Delivery mode async ↔ file | `mode` in config | Next watcher cycle (≤ 3 s); file mode also needs the log target and the Fluent Bit tail path |
| State store `file` ↔ `dist` | `STORE` constant in `telemetry_state.js` (+ peering objects) | After a GatewayScript cache flush or domain restart |
| User agent timeout or URL patterns | `telemetry-ua` | Immediately |
| Watcher interval | `schedule-rule ... <seconds>` | Immediately |

## 8. Known platform behaviours relied upon

Verified on 10.6.0.6:

- `results-async` sends with `Content-Type: text/plain` and `SOAPAction: ""` unless a user agent
  header policy overrides them.
- `results-async` with a missing input context fails the rule; with an empty context it sends
  a 0-byte POST.
- `urlopen` keeps the client transaction open until its callback completes, so it is not used
  on the live path.
- GatewayScript cannot write `local:///`. Files written to `temporary:///` by GatewayScript
  are removed about 10 s after the last write.
- `require('local:///x.js')` modules are cached per GatewayScript instance.
- A log target's `event "gatewayscript-user" "error"` receives only `console.error` output.

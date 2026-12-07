# High-Level Design — DataPower API Telemetry

| | |
|---|---|
| Version | 1.1.0 |
| Status | Released for review |
| Audience | Product management, solution architects, engineering leads, customer architects |
| Related | [LLD](LLD.md) · [Installation Guide](../guides/installation.md) · [Compatibility](../reference/compatibility.md) · [Test Report](../testing/test-report.md) |

## 1. Purpose

F5 Distributed Cloud API discovery and security need API traffic samples:
method, URL, headers, payloads, status and timing. Many enterprises route their east-west and
partner APIs through IBM DataPower Gateway. Those APIs are invisible to the F5 CE unless the
gateway reports them.

This solution makes DataPower report each API transaction to the F5 CE without:

- installing anything on the appliance beyond DataPower configuration and four scripts
- adding latency or failure modes to the customer's API traffic
- requiring a sidecar, agent or host-level watcher. It works the same on physical,
  virtual, Linux and container form factors.

## 2. Scope

**In scope**

- HTTP/HTTPS APIs on a DataPower Multi-Protocol Gateway (MPGW)
- SOAP web services on a DataPower Web Service Proxy (WSP), since 1.1
- Body capture for JSON, XML, SOAP 1.1 and SOAP 1.2
- Metadata capture for all HTTP methods and content types
- Delivery to F5 CE through Fluent Bit with mutual TLS and the API token
- Automatic ON/OFF according to the health of the delivery path

**Out of scope (1.1)**

- API Connect API Gateway service (`apigw`): it uses assembly policies, not processing rules.
- XML Firewall: the actions are generic, but only MPGW and WSP are validated.
- Non-HTTP protocols (MQ, Kafka, SFTP)
- Guaranteed delivery. Telemetry is best-effort by design (see §6).
- Payload transformation or redaction rules beyond header masking

## 3. Requirements

| ID | Requirement | How it is met |
|---|---|---|
| R1 | Client traffic must never be blocked or slowed by telemetry delivery | No network call on the live path; the send is `results-async` (fire-and-forget) |
| R2 | When the telemetry receiver or Fluent Bit is down, stop intercepting traffic until it is back | Scheduled health watcher sets an OFF state; live transactions skip all capture work while OFF; no probing from live traffic |
| R3 | Only built-in DataPower features; platform-agnostic | GatewayScript, policy actions, scheduled rule, log target. No sidecar, no host script |
| R4 | Minimal resource use on DataPower | Capture only when ON and sampled; bodies only for supported types within a size limit; 2 s user-agent timeout on sends |
| R5 | CE-compatible record format | 13-field JSON record defined by the CE API ([record format](../reference/record-format.md)) |
| R6 | Secure delivery to CE | Fluent Bit output with TLS verification, client certificate and `x-volterra-apisec-auth-token` |
| R7 | No sensitive credentials in telemetry | `Authorization`, `Cookie`, API-key and `Set-Cookie` header values are replaced by `[REDACTED]` |

## 4. Architecture

```
                         ┌──────────────────────── DataPower (one domain) ───────────────────────┐
                         │                                                                       │
 API client ──HTTP(S)──► │ MPGW  ── request rule ─────────────────────────────────►  backend    │
     (or SOAP client)    │ or WSP                                                                │
                         │   │      1. telemetry-req-gws   capture → context (output NULL)        │
                         │   │      2. results             original request → backend           │
                         │   │                                                                   │
 API client ◄──────────  │   └──── response rule ◄──────────────────────────────────  backend    │
                         │          1. telemetry-rsp-gws   build 13-field record (output NULL)    │
                         │          2. results             original response → client           │
                         │          3. telemetry-send      call send-rule or skip-rule           │
                         │             send: results-async POST, no wait            ──┐ async    │
                         │             file mode: record already logged to log target─┤ file     │
                         │                                                             │          │
                         │ XML manager scheduled rule (every 3 s)                     │          │
                         │   telemetry_healthcheck.js ── health / metrics / receiver ─┼──┐      │
                         │   publishes ON/OFF state  ◄─────────────────────────────────┘  │      │
                         └───────────────────────────────────────────────────────────────┼──────┘
                                                                                         ▼
                                              ┌──────────── Fluent Bit ────────────┐
                                              │ http input :9880  | tail (file)     │
                                              │ reassemble → parse → filter         │──mTLS + token──► F5 CE
                                              │ filesystem buffer, bounded retries  │
                                              └─────────────────────────────────────┘
```

### 4.1 Components

| Component | Runs on | Responsibility |
|---|---|---|
| `telemetry_request.js` | DataPower, request rule | Reads the ON/OFF state. When ON and sampled, captures request metadata and the body (if capturable) into a transaction context |
| `telemetry_response.js` | DataPower, response rule | Builds the 13-field record and hands it to the delivery mechanism |
| `telemetry_healthcheck.js` | DataPower, scheduled rule (3 s) | Reads the configuration, checks Fluent Bit health, output errors and receiver reachability, and publishes the ON/OFF state |
| `telemetry_state.js` | DataPower, shared module | Reads and writes the state with a 10 s expiry (fail-safe) |
| DataPower objects | DataPower | User agent (2 s timeout, JSON content type), XML manager with scheduled rule, actions, log target |
| Fluent Bit | Customer host/VM/container next to DataPower | Receives records, buffers, forwards to the CE over mTLS |
| F5 CE | Customer F5 Distributed Cloud site | API discovery and security |

### 4.2 Delivery modes

| | **async** (default) | **file** |
|---|---|---|
| Path | `results-async` HTTP POST → Fluent Bit HTTP input | `console.error` → DataPower log target file → Fluent Bit tail |
| Network call from DataPower | Yes, fire-and-forget, 2 s timeout | None |
| Shared filesystem needed | No | Yes. Fluent Bit must read the DataPower log directory |
| Latency to CE | ~1 s (1,000-record burst delivered in 3 s) | Seconds to minutes; limited by log target write rate (1,000-record burst in 36 s) |
| Throughput vs no-telemetry baseline (native x86-64, saturation) | 65–69% | 55–60% |
| When to choose | Default for all deployments | Network path from DataPower to Fluent Bit not allowed, Fluent Bit co-located on the same host |

## 5. Key design decisions

| Decision | Rationale | Record |
|---|---|---|
| Fluent Bit between DataPower and CE | Keeps TLS handshakes, batching, buffering, retries and the CE token off DataPower. Isolates CE outages from the gateway. File mode needs a tailer anyway | [ADR-001](../adr/ADR-001-fluent-bit-relay.md) |
| `results-async` for delivery (no `urlopen`) | `urlopen` keeps the client transaction open until its callback completes, even after the response is written. `results-async` returns immediately | [ADR-002](../adr/ADR-002-non-blocking-delivery.md) |
| Health gate in a scheduled rule | Live traffic must never probe a broken receiver. The scheduled rule runs outside any client transaction | [ADR-003](../adr/ADR-003-health-gate.md) |
| Send/skip through a Call action with a variable rule name | Idle transactions (OFF, not sampled) do no send attempt and write no log. The `conditional` action failed under concurrency; a refused no-op destination flooded the default log | [ADR-003](../adr/ADR-003-health-gate.md) |

## 6. Reliability and failure behaviour

Telemetry is **best-effort**. The API transaction always takes priority.

| Failure | Client impact | Telemetry behaviour |
|---|---|---|
| Fluent Bit down or unhealthy | None | OFF within one watcher cycle (≈3 s). Back ON after 3 consecutive passing checks (≈9 s) |
| CE unreachable (receiver check configured) | None | Same as above |
| CE returns errors (Fluent Bit output errors rising) | None | OFF until errors stop rising |
| Receiver slow / hangs | No wait and no failures (sequential p50 3 ms). Under heavy concurrency, pending sends cost capacity (up to −34% throughput, p99 46 → 113 ms) until the gate turns OFF within ~3 s | Sends time out after 2 s; records in flight are lost |
| Health watcher stops (e.g. domain quiesced) | None | State expires after 10 s, so telemetry is OFF |
| Telemetry script error | None. All errors are contained, output is NULL, the skip rule is selected | That record is lost |
| Burst beyond delivery capacity | None | Some records may be dropped (best-effort). Natively, a 1,000-request burst was delivered 99.9–100% |

## 7. Security

- **In transit:** DataPower to Fluent Bit uses HTTP inside the trusted network segment by default.
  HTTPS is supported by using an `https://` URL and a TLS client profile on the user agent.
  Fluent Bit to CE uses TLS 1.2+ with server verification and a client certificate, and the
  API token is sent in a header.
- **At source:** credential header values are masked before the record leaves DataPower.
  Payload content is not inspected or masked. Use `capture_body=false` or narrow
  `capturable_types` for APIs that carry regulated data in bodies.
- **Secrets:** no secret is stored in DataPower configuration or scripts. The CE token and TLS
  keys live only on the Fluent Bit host.
- **Footprint:** no new listener on DataPower. The optional `dist` state store binds
  gateway-peering to 127.0.0.1 only.

See [SECURITY.md](../../SECURITY.md) for vulnerability reporting.

## 8. Performance summary

Measured on DataPower 10.6.0.6, native Linux x86-64 (AWS EC2), at saturation (c=20).

| Scenario | Throughput vs no-telemetry baseline | Added p50 latency | DataPower memory |
|---|---|---|---|
| Telemetry configured, OFF (gate closed / disabled) | **96–105%** (no measurable cost) | none | flat |
| async mode, ON (every transaction captured) | **65–69%** | ~+5 ms | ~270–290 MiB peak |
| file mode, ON | 55–60% | ~+8 ms | ~270–280 MiB peak |

- In every receiver fault scenario (hang, slow, 500, refused, black hole) there were 0
  client failures and no client waited for the receiver. Under heavy concurrency, a receiver
  that holds connections costs capacity until the health gate turns OFF (≤ ~3 s).
  See the test report, §3.3.
- At lower than peak load the overhead is CPU only. `sample_rate` reduces it proportionally.
- The absolute req/s from the lab is not a capacity figure: the load generator shared the
  host. Full details: [Test Report](../testing/test-report.md).

## 9. Supportability

| Item | Support |
|---|---|
| DataPower firmware | **Tested:** 10.6.0.6. **Expected compatible:** 10.5.0.x LTS and 10.6 CD releases. Validate before production ([matrix](../reference/compatibility.md)) |
| Form factors | Physical, virtual, Linux, container. Only built-in features are used |
| Fluent Bit | 3.1 tested; 2.2+ expected |
| Service types | Multi-Protocol Gateway (since 1.0), Web Service Proxy (since 1.1). Same actions and rule layout |
| Message types | JSON, XML, SOAP 1.1, SOAP 1.2 bodies; all other types metadata-only |
| Configuration changes | Live within ~3 s (`telemetry-config.json`), including the delivery mode |

## 10. Open items

| # | Item | Owner | Impact |
|---|---|---|---|
| 1 | ~~Native x86 Linux performance and file-mode drain~~. Done; see §8 | Engineering | — |
| 2 | Validate the `dist` state store (gateway-peering) on native firmware; it does not start under emulation | Engineering | Optional feature |
| 3 | Confirm that the CE accepts multiple records per POST (`json_stream`) and the expected `dst` format | F5 | CE ingestion |
| 4 | End-to-end test against a real CE endpoint with production mTLS material | F5 + customer | Go-live |
| 5 | Absolute capacity per core with an external load generator; 24 h soak | Engineering | Sizing guide |

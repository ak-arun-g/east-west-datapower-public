# Release Notes — DataPower API Telemetry 1.0.0

**Release date:** 2026-12-06
**Status:** General availability for pilot deployments. See *Release qualification* below.

## Summary

DataPower API Telemetry reports every API transaction on IBM DataPower Gateway to the F5
Distributed Cloud Customer Edge, for API discovery and security. It is built only from DataPower
firmware features: GatewayScript, processing actions, a scheduled rule and a log target. It is
engineered so that **client traffic is never blocked or modified by telemetry**.

## Highlights

| Capability | Detail |
|---|---|
| Non-blocking delivery | `results-async` fire-and-forget POST; no network wait on the live path. 0 client failures with a hung, slow, failing, refusing or unroutable receiver; the health gate stops sends to a failed receiver within ~3 s |
| Automatic health gate | Telemetry turns OFF within ~3 s when Fluent Bit or the receiver is unhealthy and back ON after recovery. While OFF, the gateway does pure pass-through: no capture, no send attempt, no log entries |
| Two delivery modes | `async` (default, HTTP to Fluent Bit) and `file` (log target + Fluent Bit tail). One rule layout; switch at runtime |
| CE-ready output | 13-field CE record; Fluent Bit delivers over mutual TLS with the `x-volterra-apisec-auth-token` header |
| Live configuration | Enable/disable, sampling, body capture, size limit, content types, mode — applied within 3 s without a restart |
| Privacy | Credential headers masked at source (`Authorization`, `Cookie`, API keys, `Set-Cookie`) |
| Test lab | `make up` / `make test` / `make test-all`: DataPower, Fluent Bit, mTLS CE stand-in, fault injection, throw-away certificates |

## Supported environment

| Component | Tested | Expected compatible |
|---|---|---|
| IBM DataPower Gateway | 10.6.0.6 | 10.5.0.x LTS, 10.6 CD |
| Service type | Multi-Protocol Gateway | — |
| Fluent Bit | 3.1 | 2.2+ |
| Message bodies | JSON, XML, SOAP 1.1, SOAP 1.2 | — |

Full matrix: [docs/reference/compatibility.md](docs/reference/compatibility.md).

## Release qualification

| Suite | async | file |
|---|---|---|
| Functional: capture, CE schema, masking, status codes | ✓ | ✓ |
| Functional: transparency (identical client responses, 1,200 concurrent mixed requests) | ✓ | ✓ |
| Resilience: receiver fault matrix (6 fault types) | ✓ | n/a (no network send) |
| Resilience: health gate, Fluent Bit outage, enable/disable, sampling | ✓ | ✓ |
| Performance: overhead vs. baseline, CPU/memory, burst delivery | ✓ | ✓ |

All suites passed on **native Linux x86-64** (AWS EC2, Amazon Linux 2023) and on the emulated development lab.

| Performance (native x86-64, saturation) | async | file |
|---|---:|---:|
| Telemetry OFF, % of baseline throughput | 96% | 102% |
| Telemetry ON, % of baseline throughput | 69% | 58% |
| Added p50 latency when ON | ~+5 ms | ~+8 ms |
| DataPower memory peak | 273 MiB | 266 MiB |
| 1,000-request burst delivered | 99.9% in 3 s | 100% in 36 s |

## Upgrade notes

First release. Nothing to upgrade from.

## Known limitations

1. **Best-effort delivery.** Records in flight when the receiver fails, and records produced
   while the gate is OFF, are not delivered. This is by design: traffic takes priority.
2. **file mode delivery** is limited by the DataPower log target write rate (~28 records/s at
   defaults). Use async mode for high-volume APIs.
3. **Bodies are not masked.** Only headers are. Use `capture_body=false` or narrow
   `capturable_types` for APIs with regulated payloads.
4. **MPGW only.** API Connect API Gateway (`apigw`), WSP and XML Firewall are not validated.
5. **One relay per site.** DataPower sends to a single Fluent Bit URL. Use a load balancer or
   DNS for relay high availability.

## Open items (tracked for 1.0.x)

| # | Item | Owner |
|---|---|---|
| 1 | Validate the optional `dist` state store (gateway-peering) on native x86-64 | Engineering |
| 2 | Confirm CE acceptance of multiple records per POST (`json_stream`) and the expected `dst` format | F5 |
| 3 | End-to-end validation against a production CE endpoint | F5 + customer |
| 4 | Absolute capacity per core (external load generator) and 24 h soak | Engineering |

## Artifacts

| File | Description |
|---|---|
| `datapower-api-telemetry-1.0.0.tar.gz` | `src/` (DataPower scripts and objects, Fluent Bit pipeline), `docs/`, release documents |
| `datapower-api-telemetry-1.0.0.tar.gz.sha256` | SHA-256 checksum |

Install: [docs/guides/installation.md](docs/guides/installation.md).

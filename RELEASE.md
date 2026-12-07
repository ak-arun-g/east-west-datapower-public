# Release Notes — DataPower API Telemetry 1.1.0

**Release date:** 2026-12-07
**Status:** General availability for pilot deployments. See *Release qualification* below.

## Summary

DataPower API Telemetry reports every API transaction on IBM DataPower Gateway to the F5
Distributed Cloud Customer Edge, for API discovery and security. It is built only from DataPower
firmware features: GatewayScript, processing actions, a scheduled rule and a log target. It is
engineered so that **client traffic is never blocked or modified by telemetry**.

**New in 1.1:** the **Web Service Proxy (WSP)** is a qualified service type, alongside the
Multi-Protocol Gateway (MPGW). The same telemetry objects, actions and rule layout are used; no
shipped script or object changed, so 1.0 installations need no change.

## What's new in 1.1

| Change | Detail |
|---|---|
| Web Service Proxy support | Add the telemetry actions to a WSP's request and response rules and set its XML manager to `telemetry-xmlmgr`. Tested with SOAP 1.1 and SOAP 1.2, WSDL validation on. Guide: [installation §3.5](docs/guides/installation.md#35-wire-a-web-service-proxy-optional) |
| WSP qualification suite | `make test-wsp` (part of `make test`): identical client view to a WSP without telemetry, WSDL rejections unchanged, record correctness, masking, 400 concurrent SOAP requests, receiver faults |
| Configurable lab ports | `LAB_PORT_*` variables move every lab host port ([configuration §5](docs/reference/configuration.md#5-lab-variables-make)) |

## Highlights

| Capability | Detail |
|---|---|
| Non-blocking delivery | `results-async` fire-and-forget POST; no network wait on the live path. 0 client failures with a hung, slow, failing, refusing or unroutable receiver; the health gate stops sends to a failed receiver within ~3 s |
| Automatic health gate | Telemetry turns OFF within ~3 s when Fluent Bit or the receiver is unhealthy and back ON after recovery. While OFF, the gateway does pure pass-through: no capture, no send attempt, no log entries |
| Two delivery modes | `async` (default, HTTP to Fluent Bit) and `file` (log target + Fluent Bit tail). One rule layout; switch at runtime |
| Two service types | Multi-Protocol Gateway and Web Service Proxy, same actions |
| CE-ready output | 13-field CE record; Fluent Bit delivers over mutual TLS with the `x-volterra-apisec-auth-token` header |
| Live configuration | Enable/disable, sampling, body capture, size limit, content types, mode — applied within 3 s without a restart |
| Privacy | Credential headers masked at source (`Authorization`, `Cookie`, API keys, `Set-Cookie`) |
| Test lab | `make up` / `make test` / `make test-all`: DataPower (MPGW and WSP), Fluent Bit, mTLS CE stand-in, fault injection, throw-away certificates |

## Supported environment

| Component | Tested | Expected compatible |
|---|---|---|
| IBM DataPower Gateway | 10.6.0.6 | 10.5.0.x LTS, 10.6 CD |
| Service type | Multi-Protocol Gateway, Web Service Proxy | XML Firewall |
| Fluent Bit | 3.1 | 2.2+ |
| Message bodies | JSON, XML, SOAP 1.1, SOAP 1.2 | — |

Full matrix: [docs/reference/compatibility.md](docs/reference/compatibility.md).

## Release qualification

| Suite | async | file |
|---|---|---|
| Functional: capture, CE schema, masking, status codes (MPGW) | ✓ | ✓ |
| Functional: transparency (identical client responses, 1,200 concurrent mixed requests) (MPGW) | ✓ | ✓ |
| **Functional + resilience: Web Service Proxy (new)** | ✓ 52/52 | ✓ 46/46 (receiver faults: async only) |
| Resilience: receiver fault matrix (6 fault types) | ✓ | n/a (no network send) |
| Resilience: health gate, Fluent Bit outage, enable/disable, sampling | ✓ | ✓ |
| Performance: overhead vs. baseline, CPU/memory, burst delivery | ✓ | ✓ |

All suites passed on **native Linux x86-64** (AWS EC2, Amazon Linux 2023), with the WSP suite in
strict mode (`WSP_ENFORCE=1`: zero client errors at 20 concurrent requests) and performance
thresholds enforced (`PERF_ENFORCE=1`: telemetry ON ≥ 60% of baseline in async mode, ≥ 50% in
file mode; OFF ≥ 85%).

| Performance (native x86-64, saturation, MPGW; range of native runs) | async | file |
|---|---:|---:|
| Telemetry OFF, % of baseline throughput | 96% | 101–105% |
| Telemetry ON, % of baseline throughput | 65–69% | 55–60% |
| Added p50 latency when ON | ~+5 ms | ~+8 ms |
| DataPower memory peak | 273–288 MiB | 266–279 MiB |
| 1,000-request burst delivered | 99.9% in 3 s | 100% in 36 s |

| Web Service Proxy (native x86-64) | Result |
|---|---|
| Client errors at c=20, telemetry WSP / control WSP | 0 / 0 |
| Records delivered for 400 concurrent SOAP requests | 400/400, each with its own body |
| Added sequential p50 latency vs. control WSP | +1.0 to +1.7 ms |
| Hung / refusing receiver, c=20 p99 | 80–94 / 74–78 ms, 0 client errors |

Details: [test report §3.7](docs/testing/test-report.md#37-web-service-proxy-testsfunctionaltest_wsppy-11).

## Upgrade notes

From 1.0.x: no action required. The GatewayScript files and `telemetry-objects.cfg` objects are
unchanged (comments only). To add a WSP, follow [installation §3.5](docs/guides/installation.md#35-wire-a-web-service-proxy-optional).

## Known limitations

1. **Best-effort delivery.** Records in flight when the receiver fails, and records produced
   while the gate is OFF, are not delivered. This is by design: traffic takes priority.
2. **file mode delivery** is limited by the DataPower log target write rate (~28 records/s at
   defaults). Use async mode for high-volume APIs.
3. **Bodies are not masked.** Only headers are. Use `capture_body=false` or narrow
   `capturable_types` for APIs with regulated payloads.
4. **Service types.** MPGW and WSP are validated. XML Firewall is expected to work but is not
   validated. API Connect API Gateway (`apigw`) is not supported (assembly policies).
5. **WSP specifics.** Requests rejected by WSDL validation produce no record. Recorded SOAP
   bodies are DataPower's serialisation of the message (same XML content). WSP HTTPS front side,
   WS-Security, WS-Addressing and MTOM are expected but not tested.
6. **One relay per site.** DataPower sends to a single Fluent Bit URL. Use a load balancer or
   DNS for relay high availability.
7. **Emulated labs.** On ARM64 hosts (x86-64 emulation), DataPower's WSP XML parser fails part
   of concurrent requests with or without telemetry. Use native x86-64 for WSP load testing.

## Open items (tracked for 1.1.x)

| # | Item | Owner |
|---|---|---|
| 1 | Validate the optional `dist` state store (gateway-peering) on native x86-64 | Engineering |
| 2 | Confirm CE acceptance of multiple records per POST (`json_stream`) and the expected `dst` format | F5 |
| 3 | End-to-end validation against a production CE endpoint | F5 + customer |
| 4 | Absolute capacity per core (external load generator), WSP saturation throughput, and 24 h soak | Engineering |

## Artifacts

| File | Description |
|---|---|
| `datapower-api-telemetry-1.1.0.tar.gz` | `src/` (DataPower scripts and objects, Fluent Bit pipeline), `docs/`, release documents |
| `datapower-api-telemetry-1.1.0.tar.gz.sha256` | SHA-256 checksum |

Install: [docs/guides/installation.md](docs/guides/installation.md).

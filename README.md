# DataPower API Telemetry

Captures API transactions on IBM DataPower Gateway and delivers them, through Fluent Bit,
to the F5 Distributed Cloud Customer Edge (CE) for API discovery and security analysis.
The solution uses only built-in DataPower features: no sidecar, no agent on the appliance,
and no network call on the live transaction path.

| | |
|---|---|
| **Version** | 1.1.0 ([release notes](RELEASE.md)) |
| **DataPower** | Tested on 10.6.0.6. Expected to be compatible with 10.5 LTS and 10.6 CD ([compatibility](docs/reference/compatibility.md)) |
| **Service types** | Multi-Protocol Gateway (MPGW), Web Service Proxy (WSP, since 1.1) |
| **Captured message types** | JSON, XML, SOAP 1.1, SOAP 1.2 (bodies); metadata for all HTTP traffic |
| **Delivery modes** | `async` (default): DataPower `results-async` → Fluent Bit HTTP input<br>`file`: DataPower log target → Fluent Bit tail |
| **Output** | F5 CE, HTTPS with mutual TLS and the `x-volterra-apisec-auth-token` header |

## Design principles

1. **Client traffic is never blocked.** Telemetry sends are fire-and-forget (`results-async`).
   No script waits on the network while serving a request.
2. **Fail-safe.** A scheduled health watcher turns telemetry OFF when Fluent Bit or the receiver
   is unhealthy. While OFF, the gateway does pure pass-through: no capture and no send attempts.
   Telemetry turns back ON automatically after recovery.
3. **Transparent.** The client request and the backend response are never modified.
   Telemetry actions write to `NULL` outputs.
4. **Low footprint.** Bodies are captured only for supported types and within a size limit.
   Credential headers are masked at source.

## How it works

```
 client ──► DataPower MPGW/WSP ────────────────────────────► backend
              │ request rule:  telemetry_request.js   (capture, output NULL)
              │ response rule: telemetry_response.js  (build record, output NULL)
              │                send: results-async ─┐  (async mode, no wait)
              │                log target ──────────┤  (file mode)
              │ scheduled rule (every 3 s):         │
              │   telemetry_healthcheck.js          ▼
              │   ON/OFF gate ◄── checks ── Fluent Bit ──mTLS + token──► F5 CE
```

See the [High-Level Design](docs/architecture/HLD.md) and the
[Low-Level Design](docs/architecture/LLD.md) for details.

## Documentation

| Audience | Document |
|---|---|
| Product, architecture review | [High-Level Design](docs/architecture/HLD.md) |
| Engineering | [Low-Level Design](docs/architecture/LLD.md) · [ADRs](docs/adr/) |
| Customer installation | [Installation Guide](docs/guides/installation.md) |
| Operations | [Operations & Troubleshooting](docs/guides/operations.md) |
| Reference | [Configuration](docs/reference/configuration.md) · [Record format](docs/reference/record-format.md) · [Compatibility & support matrix](docs/reference/compatibility.md) |
| Quality | [Test Strategy & Report](docs/testing/test-report.md) |
| Contributors | [Repository layout](docs/reference/repository-layout.md) · [Security policy](SECURITY.md) |

## Quick start (test lab)

Prerequisites: Docker with Compose v2, OpenSSL, Python 3.8+, curl, and access to the
`icr.io/cpopen/datapower/datapower-limited` image.

```bash
make up            # generate lab certs, start DataPower + Fluent Bit + CE stand-in (async mode)
make test          # functional (MPGW + WSP) and resilience suites
make config MODE=file  # switch to file mode at runtime (applies within ~3 s, no restart)
make test-all      # full matrix (both modes, incl. performance), report in tests/results/
make clean         # stop and delete everything generated
```

`make help` lists all targets. Lab host ports start at 18080 and can be changed with
`LAB_PORT_*` variables ([configuration §5](docs/reference/configuration.md#5-lab-variables-make)). The lab generates its own CA, certificates, CE token and
DataPower admin password in `lab/.run/`. That directory is git-ignored and never shipped.

## Repository layout

```
src/                 shipped artifacts (install these)
  datapower/gatewayscript/   4 GatewayScript files -> local:///
  datapower/config/          DataPower objects, rule wiring example, optional peering
  fluent-bit/                Fluent Bit pipeline, parsers, Lua filter, env template
lab/                 self-contained test lab (docker compose)
tests/               functional, resilience, performance suites
docs/                architecture, guides, reference, testing, ADRs
```

Full description: [docs/reference/repository-layout.md](docs/reference/repository-layout.md).

## License

Apache License 2.0. See [LICENSE](LICENSE). IBM DataPower is a product of IBM and is
licensed separately. The lab uses IBM's `datapower-limited` developer image under its own
license terms (`DATAPOWER_ACCEPT_LICENSE`).

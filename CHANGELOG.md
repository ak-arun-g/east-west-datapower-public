# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [1.0.0] - 2026-12-05

First general release.

### Added

- Request and response capture GatewayScripts producing the 13-field F5 CE record
  (JSON, XML, SOAP 1.1, SOAP 1.2 bodies; metadata for all traffic).
- **async** delivery mode (default): DataPower `results-async` to the Fluent Bit HTTP input. No
  network wait on the client path.
- **file** delivery mode: DataPower log target with Fluent Bit tail and chunk reassembly.
- Health gate: a scheduled rule (every 3 s) checks Fluent Bit health, the receiver and output
  errors. Telemetry turns OFF on failure (pure pass-through) and back ON after 3 passing checks.
  The state expires in 10 s if the watcher stops.
- Live configuration (`local:///telemetry-config.json`): enable/disable, sampling, body capture,
  size limit, content types. Applied within 3 s.
- Credential header masking (`Authorization`, `Cookie`, API keys, `Set-Cookie`).
- DataPower object definitions (`telemetry-objects.cfg`), a rule wiring example, and an optional
  gateway-peering state store.
- Fluent Bit pipeline with mutual TLS, `x-volterra-apisec-auth-token`, filesystem buffering and
  bounded retries.
- Self-contained test lab (`make up`, `make test`, `make test-all`) with an mTLS CE stand-in,
  fault-injection receiver and generated throw-away certificates.
- Documentation: HLD, LLD, installation, operations, configuration, record format,
  compatibility, test report, ADRs.

### Verified

- All suites pass on native Linux x86-64 (AWS EC2): telemetry OFF has no measurable cost
  (96–102% of baseline); async telemetry ON keeps 69% of peak throughput, at ~+5 ms p50.

### Security

- No credentials or key material in the repository. Lab secrets are generated at run time.

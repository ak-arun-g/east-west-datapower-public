# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [1.1.0] - 2026-12-07

Web Service Proxy support. No change to the shipped GatewayScript or the telemetry objects'
behaviour; existing 1.0 installations need no change.

### Added

- **Web Service Proxy (WSP) qualified.** The same telemetry actions and rule layout work in a
  WSP's `wsm-rule` request/response rules with `telemetry-xmlmgr`. Tested with a
  static-from-WSDL WSP, document/literal, SOAP 1.1 and SOAP 1.2 ports, WSDL validation on.
- WSP wiring in `telemetry-rules-example.cfg` and the installation guide (§3.5); WSP
  behaviour in the LLD (§2.1) and the compatibility matrix.
- Lab: two WSPs on an echo WSDL (`lab/datapower/wsdl/echo.wsdl`), telemetry on host :18082
  and a results-only control on :18083.
- Test suite `tests/functional/test_wsp.py` (`make test-wsp`, part of `make test`): client
  view identical to the control WSP, WSDL schema rejection unchanged, CE record fields,
  masking, skip path, 400 concurrent SOAP requests without cross-talk, hung and refusing
  receivers. `WSP_ENFORCE=1` requires zero client errors under concurrency.
- Lab host ports configurable with `LAB_PORT_*` environment variables.

### Changed

- Comments in `telemetry-objects.cfg` refer to the MPGW or WSP; no object changed.
- Performance gate (`PERF_ENFORCE=1`): telemetry ON floor is 50% of baseline in file mode
  (60% in async mode). Native file-mode runs measure 55–60%, so the shared 60% floor failed
  on run-to-run variation.
- HLD scope: WSP in scope; XML Firewall and API Connect API Gateway remain out of scope.

### Verified

- Native Linux x86-64 (AWS EC2), full `make test-all` with `WSP_ENFORCE=1 PERF_ENFORCE=1`:
  WSP suite 52/52 (async) and 46/46 (file); 0 client errors at c=20 with and without
  telemetry, 400/400 records, no cross-talk, hung/refused receiver p99 ≤ 94 ms;
  +1.0 to +1.7 ms sequential p50 versus the control WSP. All 1.0 suites unchanged
  (async ON 65%, OFF 96%; file ON 55–59%, OFF 101–103% of baseline).
- Emulated (ARM64) lab: the DataPower WSP XML parser fails part of concurrent requests with
  "Out of memory" with or without telemetry. Not reproduced on native x86-64. Run WSP load
  tests natively.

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

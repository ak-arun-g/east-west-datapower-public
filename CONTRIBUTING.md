# Contributing

## Workflow

1. Create a branch from `main`.
2. Make the change. Shipped artifacts live in `src/`; the lab reads them from there.
3. Run, on a lab host:

   ```bash
   make lint scan-secrets
   make up && make test                     # async mode
   make config MODE=file && make test       # file mode (runtime switch)
   ```

   For changes to GatewayScript, DataPower objects or Fluent Bit configuration, also run
   `make test-all` and attach `tests/results/SUMMARY.md` to the pull request.
4. Update `CHANGELOG.md` (section `Unreleased`) and the affected documents in `docs/`.
5. Open a pull request using the template.

## Rules

- **No secrets.** Never commit certificates, keys, tokens, password hashes, hostnames or IP
  addresses of real environments. `make scan-secrets` must pass.
- **The live path must not wait on the network.** No `urlopen` or other blocking I/O in
  `telemetry_request.js` or `telemetry_response.js`. Every change to them must keep the fault
  matrix green.
- **Fail-open.** Every code path in the request and response scripts must end with
  `session.output.write('')`, and must never throw.
- **GatewayScript compatibility.** ES5 syntax (`var`, `function`); no ES2015+ features beyond
  what DataPower 10.5 supports.
- **Tests:** Python standard library only.

## Releasing

1. Update `VERSION`, `CHANGELOG.md` and `RELEASE.md`.
2. Run `make test-all` on the reference lab and record the results in `docs/testing/test-report.md`.
3. Run `make package`, tag `v<version>`, and attach `dist/*.tar.gz` and `.sha256` to the release.

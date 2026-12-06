# ADR-002: Non-blocking delivery with `results-async`

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

The primary requirement is that telemetry never blocks or slows client traffic, including
when the receiver is slow, hung or down.

## Options evaluated

| Option | Result in testing |
|---|---|
| GatewayScript `urlopen` in the response rule | **Rejected.** DataPower keeps the client transaction open until the `urlopen` callback completes, even after `session.output.write`. A hung receiver adds the full timeout (≥ 1 s minimum) to the client response |
| `urlopen` + circuit breaker | **Rejected.** Every half-open probe still blocks one client transaction. GatewayScript has no shared memory for breaker state (frozen globals; `temporary:///` files expire) |
| `results-async` action | **Accepted.** Returns immediately; the POST completes in the background. Fault tests (hang, slow, 500, refused, black hole), native x86-64: 0 client failures, sequential p50 3 ms in every case |
| Log target only (file mode) | Accepted as the alternative mode. No network call at all; lower throughput |

## Decision

Deliver with a `results-async` action whose destination is read from
`var://context/telemetry/push-url`. Use a dedicated user agent (`telemetry-ua`) with:

- `timeout 2`: the default 300 s let pending sends to a hung receiver accumulate.
  Memory reached 5.6 GiB in 40 s under load in testing.
- `add-header-policy` setting `Content-Type: application/json` for the telemetry URL.
  `results-async` sends `text/plain`, which Fluent Bit rejects with 400.

## Consequences

- No network wait on the client path, whatever the receiver does.
- Each pending send holds a connection for up to 2 s, so a hung receiver under heavy load
  costs capacity (up to −34% throughput at c=20 in testing). The health gate (ADR-003) limits
  this to one check interval.
- Records sent while the receiver is failing are lost. This is acceptable: telemetry is
  best-effort, and the health gate (ADR-003) stops sending soon after.
- `results-async` requires its input context to exist. It therefore runs only inside
  `telemetry-send-rule`, which is selected only after the response script has written the
  record (ADR-003).

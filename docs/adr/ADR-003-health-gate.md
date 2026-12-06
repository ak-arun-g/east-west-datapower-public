# ADR-003: Health gate in a scheduled rule, and send/skip by dynamic call

- **Status:** Accepted
- **Date:** 2026-12-06

## Context

When Fluent Bit or the receiver is down, the requirement is to stop intercepting traffic
entirely until it recovers, without live traffic probing the broken path.
GatewayScript has no memory shared between transactions, and only built-in DataPower
features may be used (no sidecar or host script).

## Decision 1 — Health watcher in an XML manager scheduled rule

`telemetry-xmlmgr` runs `telemetry-healthcheck-rule` every 3 s. The watcher:

- reads `telemetry-config.json`
- probes Fluent Bit health, the optional receiver URL and Fluent Bit output error counters
  (1 s timeouts)
- publishes `{enabled, healthy, cfg}`

It turns OFF on the first failure and back ON after 3 consecutive passes.

Live transactions read only the published state. When it is OFF, missing or expired, they
return immediately: no capture and no send.

State store: `temporary:///` file by default. DataPower removes GatewayScript-written
temporary files about 10 s after the last write, which gives a built-in "watcher stopped means
OFF" expiry. Distributed variables (gateway-peering) are optional. They are not the default
because a `distributed-metadata` call while peering is down ends the transaction with an error
that GatewayScript cannot catch.

## Decision 2 — Send or skip through a Call action with a variable rule name

Every instrumented response rule ends with `telemetry-send`, a Call action with
`rule "var://context/telemetry/send-rule"`. `telemetry_response.js` sets the variable on
every path:

- `telemetry-send-rule` (`on-error continue` → `results-async`) when a record is ready
- `telemetry-skip-rule` (a single `setvar`) otherwise

Rejected alternatives, from testing on 10.6.0.6:

| Alternative | Problem |
|---|---|
| Always `results-async`, pointing it at a refused local URL when idle (initial implementation) | 2–3 default-log errors per idle transaction; under load the log backlogged by minutes. OFF throughput 53% of baseline vs. 65% with the call |
| `conditional` action around the send | "Unable to allocate execution resources" under concurrency, failed client transactions; with on-error continue it changed the client Content-Type to `text/xml` and lost ~3% of records |
| `results-async` with an empty context | Still sends a 0-byte POST |
| Missing input context | The transaction fails (HTTP 500) |
| Separate rules per state | The state is dynamic; DataPower rule selection cannot read it |
| Skip rule with a `results` NULL → NULL action | Changes the client Content-Type to `application/octet-stream` |

## Consequences

- Live traffic never waits on health checks. Detection takes ≤ 1 interval (≈ 3 s) and
  recovery ≈ 3 intervals.
- Idle transactions (OFF, not sampled) cost one variable read and one `setvar`. They make
  no network attempt and write no log entry.
- The response rule layout is the same in async and file mode, so the mode is purely a
  runtime setting.
- Correctness depends on the variable always being set. An unset variable makes the Call
  fail. `telemetry_response.js` sets it on every path, including all error paths, and the
  test suite covers OFF, not-sampled, file mode and error statuses.

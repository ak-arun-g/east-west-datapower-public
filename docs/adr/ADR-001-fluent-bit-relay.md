# ADR-001: Fluent Bit as the relay between DataPower and the F5 CE

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Telemetry records must reach the F5 CE over HTTPS with mutual TLS and the
`x-volterra-apisec-auth-token` header. DataPower could POST to the CE directly
(`results-async` to the CE URL, with the TLS client profile and header policy on the user
agent), or through a relay.

## Options

| | Direct DataPower → CE | DataPower → Fluent Bit → CE |
|---|---|---|
| TLS handshakes and connection management | On DataPower, per send | On Fluent Bit, with keep-alive |
| Batching | None (one POST per transaction) | Yes (`json_stream`, many records per POST) |
| Buffering during a CE outage | None. Records are lost | Filesystem buffer, bounded retries |
| CE token storage | DataPower user agent header policy (domain configuration) | Fluent Bit env file on the relay host |
| Isolation of CE latency or errors from the gateway | 2 s timeout per send, still a pending connection each | Complete: DataPower talks only to a local relay |
| file mode support | Not possible (needs a tailer) | Same pipeline |
| Extra component to operate | No | Yes (Fluent Bit) |

## Decision

Use Fluent Bit as the relay in both modes.

## Consequences

- DataPower does only one cheap local HTTP POST (async) or log write (file) per transaction.
  All CE-facing work — TLS, batching, retry and buffering — happens off the gateway.
  This serves the primary requirement: unblocked traffic and low resource use on DataPower.
- The CE token and client key never enter DataPower configuration.
- Fluent Bit health becomes part of the health gate (`health_url`, `metrics_url`).
- Customers operate one more component. It is lightweight, widely deployed and has a
  standard health and metrics API.
- Open: confirm that the CE accepts several records per POST (`json_stream`). If not, set
  Fluent Bit to send one record per request (for example `Format json_lines` with a batch
  size of 1), at the cost of more requests.

# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 1.1.x | Yes |
| 1.0.x | Yes |

## Reporting a vulnerability

Do not open a public issue for security problems. Report them privately through the
repository's **Security → Report a vulnerability** (GitHub private vulnerability reporting),
or through your F5 support channel. Include:

- the affected version and component (GatewayScript, DataPower configuration, Fluent Bit
  configuration, lab)
- reproduction steps and impact

We acknowledge reports within 3 business days.

## Security model

| Area | Design |
|---|---|
| Client traffic | Never modified. Telemetry actions write to `NULL` outputs |
| Credentials in telemetry | `Authorization`, `Cookie`, `X-API-Key`, `X-Auth-Token`, `X-IBM-Client-Secret` and `Set-Cookie` values are replaced with `[REDACTED]` before leaving DataPower |
| Payloads | Captured as-is (base64) for configured content types up to `max_body_bytes`. Not masked. Disable or narrow capture for APIs that carry regulated data |
| Secrets | No secret in DataPower configuration or scripts. The CE token and TLS keys reside only on the Fluent Bit host |
| Transport to CE | TLS with server verification (`tls.verify On`), client certificate (mTLS) and API token header |
| Transport DataPower → Fluent Bit | HTTP on a restricted network segment by default; HTTPS supported |
| New listeners on DataPower | None. The optional gateway-peering store binds to 127.0.0.1 |

## Repository hygiene

- No certificates, private keys, tokens or password hashes are committed. The lab generates
  its own throw-away CA, certificates, token and admin password in `lab/.run/` (git-ignored).
- `make scan-secrets` fails if key or certificate material or password hashes appear in
  tracked files. It runs as part of `make package`.
- Lab credentials are for local testing only. Never use them in any shared or production
  environment.

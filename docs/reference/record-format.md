# Record Format Reference

Each captured transaction produces one JSON record in the F5 CE third-party access-log format.
Fluent Bit POSTs records to the CE with `Content-Type: application/json` and the
`x-volterra-apisec-auth-token` header.

## Fields

| Field | Type | Source | Example |
|---|---|---|---|
| `method` | string | `var://service/protocol-method` | `"POST"` |
| `url` | string | scheme + client `Host` header + original path and query | `"https://api.example.com/orders/123?expand=items"` |
| `client_ip` | string | `X-Forwarded-For` (first hop) → `X-Client-IP` → `X-Real-IP` → connection address | `"203.0.113.10"` |
| `req_headers` | object | request headers, lower-case names; hop-by-hop removed; credentials masked | `{"content-type":"application/json","authorization":"[REDACTED]"}` |
| `request_timestamp` | integer | epoch milliseconds when the request rule ran | `1796494662213` |
| `req_payload` | string | request body, base64; `""` when not captured | `"eyJza3UiOiJBLTEifQ=="` |
| `rsp_status` | integer | backend HTTP status | `200` |
| `rsp_headers` | object | response headers, lower-case names; `set-cookie` masked | `{"content-type":"application/json"}` |
| `response_timestamp` | integer | epoch milliseconds when the response rule ran | `1796494662228` |
| `rsp_payload` | string | response body, base64; `""` when not captured | `"eyJvayI6dHJ1ZX0="` |
| `req_id` | string | `X-Request-ID` → `X-Correlation-ID` → generated `dp-<ms>-<rand>` | `"7f9c2b1e-..."` |
| `dst` | string | backend URL the transaction was routed to (`var://service/routing-url`) | `"http://10.0.1.50:8080/orders/123"` |
| `rsp_code_details` | string | `rsp_status` as a string | `"200"` |

## Example

```json
{
  "method": "POST",
  "url": "https://api.example.com/orders",
  "client_ip": "203.0.113.10",
  "req_headers": {
    "host": "api.example.com",
    "content-type": "application/json",
    "authorization": "[REDACTED]",
    "x-request-id": "7f9c2b1e-4a1d-4f0e-9a8e-2b1d3c4e5f60"
  },
  "request_timestamp": 1796494662213,
  "req_payload": "eyJza3UiOiJBLTEiLCJxdHkiOjJ9",
  "rsp_status": 201,
  "rsp_headers": { "content-type": "application/json", "set-cookie": "[REDACTED]" },
  "response_timestamp": 1796494662228,
  "rsp_payload": "eyJpZCI6IjEyMyJ9",
  "req_id": "7f9c2b1e-4a1d-4f0e-9a8e-2b1d3c4e5f60",
  "dst": "http://10.0.1.50:8080/orders",
  "rsp_code_details": "201"
}
```

## Body capture rules

A body is captured (base64) only when **all** of the following hold:

1. `capture_body` is `true`
2. The base media type (before `;`) is listed in `capturable_types`.
   Default: `application/json, application/xml, text/xml, application/soap+xml`.
3. The body size is ≤ `max_body_bytes` (default 8,192). For requests, a declared
   `Content-Length` above the limit skips the read entirely.

Otherwise the payload field is `""`, and the transaction is unaffected.

## Masking

| Header | Direction | Value in record |
|---|---|---|
| `authorization`, `cookie`, `x-api-key`, `x-auth-token`, `x-ibm-client-secret` | request | `[REDACTED]` |
| `set-cookie` | response | `[REDACTED]` |
| `transfer-encoding`, `connection`, `keep-alive`, `upgrade`, `proxy-authenticate`, `proxy-authorization` | request | removed |

To mask other headers, extend `MASK_HEADERS` in `telemetry_request.js`.
Bodies are not masked.

## Transport framing

| Hop | Framing |
|---|---|
| DataPower → Fluent Bit (async) | one record per HTTP POST |
| DataPower → Fluent Bit (file) | chunk lines `F5_TELEMETRY_CHUNK: <id>\|<seq>\|<total>\|<slice>` (≤ 1,500 characters each) |
| Fluent Bit → CE | `json_stream`: one or more records concatenated per POST (up to ~1,000 observed under load). **Open item:** confirm CE support for multiple records per POST |

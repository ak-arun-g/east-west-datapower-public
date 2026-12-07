# Compatibility and Support Matrix

Status legend: **Tested** means validated by this release's test suite. **Expected** means
it uses the same features but was not tested in this release; validate it in a
pre-production environment first. **Not supported** means it is out of scope for 1.1.

## DataPower firmware

| Firmware | Status | Notes |
|---|---|---|
| 10.6.0.6 | **Tested** | `datapower-limited` container image on native Linux x86-64 (reference) and emulated on ARM (development) |
| 10.6.0.x (other fix packs) | Expected | Same feature set |
| 10.5.0.x LTS | Expected | All required features (GatewayScript `require`, `results-async` with variable destination, `schedule-rule`, user agent `add-header-policy`, on-error) exist in 10.5 |
| 10.6 CD releases (10.6.1+) | Expected | Re-run `make test` with `DP_IMAGE=<image>` |
| 2018.4.x, 10.0.x | Not supported | Not evaluated |

To test another firmware image: `make up DP_IMAGE=<registry>/<image>:<tag> && make test`.

## Form factors

| Form factor | Status | Notes |
|---|---|---|
| Docker container (Linux x86-64) | **Tested** | Native: AWS EC2, Amazon Linux 2023 (kernel 6.18), Docker Engine |
| Kubernetes / OpenShift (Linux x86-64) | Expected | Same container image |
| Linux form factor | Expected | Uses no container-specific feature |
| Virtual appliance (VMware, Hyper-V, KVM) | Expected | |
| Physical appliance | Expected | |
| Cloud (AWS, Azure, IBM Cloud) | Expected | |

## DataPower service types

| Service | Status |
|---|---|
| Multi-Protocol Gateway (HTTP/HTTPS front side) | **Tested** (HTTP front side in lab) |
| Multi-Protocol Gateway, HTTPS front side | Expected (TLS ends before the processing policy) |
| Web Service Proxy (WSDL, SOAP 1.1 and SOAP 1.2, HTTP front side) | **Tested** since 1.1 (static-from-WSDL, document/literal, WSDL validation on) |
| Web Service Proxy, HTTPS front side; WS-Security, WS-Addressing, MTOM | Expected (metadata). Telemetry runs after DataPower's own WSP processing |
| XML Firewall | Expected. Same processing rules and actions; not validated |
| API Connect API Gateway (`apigw`) | Not supported. It uses assembly policies, not processing rules |

### Web Service Proxy specifics

| Behaviour | Detail |
|---|---|
| Captured request body | The message DataPower forwards to the backend. A WSP parses every message, so the bytes are DataPower's serialisation (XML declaration, namespace order); the XML content equals the client request (verified by canonical comparison) |
| Requests rejected by WSDL validation | Rejected exactly as without telemetry. The request rule does not run, so no record is produced |
| Backend HTTP error with a non-fault SOAP body | The WSP may return 200 to the client (standard WSP behaviour, unchanged by telemetry); the record carries the real backend status |
| `dst` | The backend endpoint from the WSDL or the endpoint rewrite policy |

## Message types

| Content type | Metadata | Body captured | Status |
|---|---|---|---|
| `application/json` | yes | yes | **Tested** |
| `application/xml` | yes | yes | **Tested** |
| `text/xml` (incl. SOAP 1.1) | yes | yes | **Tested** |
| `application/soap+xml` (SOAP 1.2) | yes | yes | **Tested** |
| `text/plain`, `text/html`, other text | yes | no (add to `capturable_types` to capture) | **Tested** (metadata) |
| `application/octet-stream`, binary | yes | no | **Tested** (metadata) |
| `multipart/*`, MTOM/attachments | yes | no | Expected (metadata only) |
| GET / DELETE without body | yes | — | **Tested** |
| Bodies above `max_body_bytes` | yes | no (empty payload) | **Tested** (8,193 B up to 1 MB) |
| Malformed JSON/XML | yes | yes (raw bytes) | **Tested**. Never parsed, so never rejected |
| Non-UTF-8 / binary in a capturable type | yes | yes (base64 of raw bytes) | Expected |

| HTTP method | Status |
|---|---|
| GET, POST, PUT, PATCH, DELETE | **Tested** |
| HEAD, OPTIONS | Expected |

| Backend status | Status |
|---|---|
| 2xx, 4xx, 5xx passed through and recorded | **Tested** (200, 404, 500, 503) |
| Backend unreachable | Expected. The DataPower error response is recorded if the response rule runs |

## Delivery

| Component | Version | Status |
|---|---|---|
| Fluent Bit | 3.1 | **Tested** |
| Fluent Bit | 2.2.x, 3.0.x, 3.2+ | Expected (same input/output plug-ins) |
| async mode | — | **Tested** |
| file mode | — | **Tested**. Delivery rate limited by the DataPower log target (~28 records/s at defaults); see the test report |
| `STORE='file'` state store | — | **Tested** |
| `STORE='dist'` state store (gateway-peering) | — | Expected. Gateway-peering does not start under x86 emulation; validate on native firmware |
| F5 CE, mTLS + token | — | **Tested against a stand-in** that enforces mTLS, the token and the 13-field schema. A real CE test is an open item |
| DataPower → Fluent Bit over HTTPS | — | Expected (`https://` `http_url` + TLS client profile on `telemetry-ua`) |

## Lab host requirements

| Requirement | Version |
|---|---|
| Docker Engine with Compose v2 | 24+ |
| Architecture | x86-64 (native) or ARM64 (emulated; slower, with occasional emulator instability under heavy error logging. Under emulation the WSP XML parser fails part of concurrent requests with "Out of memory", with or without telemetry; run WSP load tests on native x86-64) |
| Memory | 6 GB free for the lab (DataPower 4 GB) |
| Python | 3.8+ (standard library only) |
| OpenSSL | 1.1.1+ |

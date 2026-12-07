# Installation Guide

Installs DataPower API Telemetry 1.1.0 into an existing DataPower domain and connects it to
your F5 Distributed Cloud CE through Fluent Bit.

**Time required:** about 60 minutes per environment.
**Change impact:** the MPGW or WSP policy gains telemetry actions. Client traffic is not modified.
Roll back by removing the actions (§7).

---

## 1. Before you start

### 1.1 Prerequisites

| Item | Requirement |
|---|---|
| DataPower | 10.5.0.x LTS or 10.6.x ([compatibility](../reference/compatibility.md)); a Multi-Protocol Gateway (MPGW) or Web Service Proxy (WSP) serving the APIs to observe |
| Access | Domain administrator (CLI or WebGUI) for the target domain |
| Fluent Bit host | Linux VM or container, Fluent Bit 3.1+, reachable from DataPower on TCP 9880 and 2020 |
| F5 CE | API discovery endpoint host, port and ingest URI; API token; CA certificate for the CE; client certificate and key issued for this integration |
| Network | DataPower → Fluent Bit 9880/tcp, 2020/tcp. Fluent Bit → CE 443/tcp (or the CE port) |
| file mode only | Fluent Bit can read the DataPower `logtemp:` directory (same host or shared volume) |

### 1.2 Decide

| Decision | Options | Recommendation |
|---|---|---|
| Delivery mode | `async` or `file` | `async` |
| Capture bodies | `capture_body` true/false, `max_body_bytes` | `true`, 8192. Set `false` for APIs with regulated payloads |
| Sampling | `sample_rate` N | `1` (all); raise for very high-volume APIs |
| Receiver check | `receiver_url` | A CE URL reachable from DataPower, or empty |

### 1.3 Download and verify

```bash
sha256sum -c datapower-api-telemetry-1.1.0.tar.gz.sha256
tar xzf datapower-api-telemetry-1.1.0.tar.gz && cd datapower-api-telemetry-1.1.0
```

---

## 2. Install Fluent Bit (relay to CE)

1. Install Fluent Bit 3.1+ (package or container) on the relay host.
2. Copy the pipeline files:

   ```bash
   sudo install -d -m 0755 /etc/fluent-bit/telemetry /var/lib/fluent-bit/telemetry
   sudo install -m 0644 src/fluent-bit/fluent-bit.conf src/fluent-bit/parsers.conf \
                        src/fluent-bit/reassemble.lua /etc/fluent-bit/telemetry/
   ```

3. Install the CE certificates and create the environment file from the template:

   ```bash
   sudo install -d -m 0750 /etc/fluent-bit/certs
   sudo install -m 0644 ce-ca.crt     /etc/fluent-bit/certs/ca.crt
   sudo install -m 0644 client.crt    /etc/fluent-bit/certs/client.crt
   sudo install -m 0600 client.key    /etc/fluent-bit/certs/client.key
   sudo install -m 0600 src/fluent-bit/fluent-bit.env.example /etc/fluent-bit/telemetry.env
   sudo vi /etc/fluent-bit/telemetry.env      # CE_HOST, CE_PORT, CE_URI, CE_TOKEN, paths
   ```

4. Run Fluent Bit with that environment, for example with a systemd drop-in:

   ```ini
   # /etc/systemd/system/fluent-bit.service.d/telemetry.conf
   [Service]
   EnvironmentFile=/etc/fluent-bit/telemetry.env
   ExecStart=
   ExecStart=/opt/fluent-bit/bin/fluent-bit -c /etc/fluent-bit/telemetry/fluent-bit.conf
   ```

   ```bash
   sudo systemctl daemon-reload && sudo systemctl restart fluent-bit
   ```

5. Verify:

   ```bash
   curl -s http://localhost:2020/api/v1/health          # -> ok
   journalctl -u fluent-bit -n 20                       # no TLS or config errors
   ```

6. Firewall: allow 9880/tcp and 2020/tcp **only** from the DataPower hosts.

---

## 3. Install on DataPower

Repeat for each appliance and domain. Examples use the CLI; the WebGUI equivalents are
**File Management** (upload) and **Objects** (configuration).

### 3.1 Upload the scripts

Upload to `local:///` of the domain:

```
src/datapower/gatewayscript/telemetry_request.js
src/datapower/gatewayscript/telemetry_response.js
src/datapower/gatewayscript/telemetry_healthcheck.js
src/datapower/gatewayscript/telemetry_state.js
```

### 3.2 Create the runtime configuration

Copy `src/datapower/config/telemetry-config.example.json`, set the Fluent Bit host, and upload
it as `local:///telemetry-config.json`:

```json
{
  "enabled": "true",
  "mode": "async",
  "capture_body": "true",
  "max_body_bytes": 8192,
  "sample_rate": 1,
  "capturable_types": "application/json,application/xml,text/xml,application/soap+xml",
  "http_url": "http://flb.example.internal:9880/dp_telemetry_http",
  "health_url": "http://flb.example.internal:2020/api/v1/health",
  "metrics_url": "http://flb.example.internal:2020/api/v1/metrics",
  "receiver_url": ""
}
```

All keys are described in the [configuration reference](../reference/configuration.md).

### 3.3 Create the DataPower objects

1. Review `src/datapower/config/telemetry-objects.cfg`. If `http_url` does not contain
   `/dp_telemetry`, adjust the `add-header-policy` pattern.
2. Upload it to `local:///` and apply it:

   ```
   switch domain <your-domain>
   exec local:///telemetry-objects.cfg
   ```

3. Confirm the objects are up:

   ```
   show user-agent telemetry-ua
   show xml-manager telemetry-xmlmgr
   show action telemetry-send
   ```

### 3.4 Wire the MPGW

Follow `src/datapower/config/telemetry-rules-example.cfg` for each API rule pair of the MPGW.

**Request rule.** Add `telemetry-req-gws` as the **first** action. Keep your existing actions.
If the rule has no results action, end it with `telemetry-results`.

**Response rule.** Add:

1. `telemetry-rsp-gws` as the first action
2. your existing actions and results action (or `telemetry-results`)
3. `telemetry-send` as the last action

The same layout serves both delivery modes.

**MPGW XML manager.** Set the MPGW's XML manager to `telemetry-xmlmgr`. If the MPGW must keep
its current XML manager, add these to that XML manager instead:

- user agent `telemetry-ua`
- scheduled rule `telemetry-healthcheck-rule`, interval 3

Check first that the backend calls of this MPGW do not rely on the old user agent's settings.

### 3.5 Wire a Web Service Proxy (optional)

A WSP uses the same actions in the same order. Its rules are `wsm-rule` objects in the WSP's
processing policy (`wsm-stylepolicy`); the WebGUI shows them under the WSP's *Policy* tab, per
WSDL, service, port or operation. See the WSP section of `telemetry-rules-example.cfg`.

1. In each request rule you want to observe, add `telemetry-req-gws` as the **first** action.
2. In the matching response rule, add `telemetry-rsp-gws` first and `telemetry-send` **last**,
   after the results action.
3. Set the WSP's XML manager to `telemetry-xmlmgr` (or add `telemetry-ua` and the scheduled
   rule to its current XML manager, as for the MPGW).

What to expect with a WSP:

- WSDL validation is unchanged. Requests the WSP rejects never reach the telemetry actions,
  so they produce no record.
- Recorded SOAP bodies are the message as DataPower forwards it: same XML content, possibly
  different bytes (XML declaration, namespace declaration order).
- Wire the request and response rule at the same level (for example, both at WSDL level).
  The response script only builds a record when the request script captured the transaction.

Then save the configuration:

```
write memory
```

> **file mode:** set `"mode": "file"` and make `logtemp:///telemetry.log` readable by Fluent Bit
> at `DP_TELEMETRY_LOG`. The rule layout does not change.

---

## 4. Verify

| # | Check | Expected |
|---|---|---|
| 1 | DataPower default log, category `gatewayscript-user`, within 15 s | `F5_TELEMETRY_HEALTH: HEALTHY - all checks passed` |
| 2 | Send a test call: `curl -H 'X-Request-ID: install-check-1' https://<api>/...` (WSP: a valid SOAP request for one WSDL operation) | Normal response, unchanged |
| 3 | Fluent Bit metrics `curl -s http://<flb>:2020/api/v1/metrics` | `input.http.0.records` and `output.http.0.proc_records` increase; `errors` stays 0 |
| 4 | F5 Distributed Cloud console, API discovery for the CE | The endpoint of the test call appears |

If check 1 shows `UNHEALTHY`, the message gives the failing check. See
[Operations & Troubleshooting](operations.md).

---

## 5. Production hardening checklist

- [ ] Fluent Bit ports 9880/2020 reachable only from DataPower
- [ ] Client key `0600` and owned by the Fluent Bit user; token only in the env file
- [ ] `capture_body=false`, or a narrowed `capturable_types`, for APIs with regulated payloads
- [ ] `max_body_bytes` sized to your traffic (default 8 KB)
- [ ] file mode only: exclude `gatewayscript-user` from the default log target so records are
      not duplicated there ([operations §2](operations.md#2-expected-log-entries))
- [ ] Fluent Bit buffer directory on persistent storage with ≥ 1 GB free
- [ ] Fluent Bit monitored (process, `/api/v1/health`, output errors)
- [ ] Pilot on a non-production domain with representative traffic, and compare latency with
      telemetry `enabled=false`
- [ ] One Fluent Bit relay per site or availability zone; DataPower peers in the same site
      point at the same relay

---

## 6. Operate

- **Turn telemetry off immediately:** set `"enabled": "false"` and upload the config.
  It takes effect within 3 s.
- **Change sampling or body capture:** edit and upload the config.
- See [Operations & Troubleshooting](operations.md) for monitoring, log messages and common
  issues.

---

## 7. Rollback

1. Set `"enabled": "false"` (immediate pass-through), then
2. remove the telemetry actions from the MPGW or WSP rules and restore the service's XML manager, then
3. optionally delete the objects (`telemetry-*`) and the files in `local:///`, and
4. `write memory`.

The objects hold no state. Removing them has no effect on traffic once the rule actions are gone.

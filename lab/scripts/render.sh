#!/usr/bin/env bash
# ==============================================================================
# Lab only - renders the DataPower configuration and GatewayScript files for the
# lab into lab/.run/ from the shipped sources. Tracked files are never modified.
#
#   MODE   async (default) | file          delivery mode
#   STORE  file (default)  | dist          health state store
#   TELEMETRY_* overrides, see docs/reference/configuration.md
#
# MODE and all TELEMETRY_* values are runtime settings: `make config` applies them
# live within ~3 s. A STORE change requires a DataPower restart (`make up`).
# SPDX-License-Identifier: Apache-2.0
# ==============================================================================
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LAB="$ROOT/lab"; RUN="$LAB/.run"; SRC="$ROOT/src/datapower"
MODE="${MODE:-async}"; STORE="${STORE:-file}"
CONFIG_ONLY="${1:-}"

case "$MODE" in async|file) ;; *) echo "MODE must be async or file (got '$MODE')" >&2; exit 1;; esac
case "$STORE" in file|dist) ;; *) echo "STORE must be file or dist (got '$STORE')" >&2; exit 1;; esac
mkdir -p "$RUN/config" "$RUN/local" "$RUN/logs"
chmod 0777 "$RUN/logs"

# --- telemetry-config.json (read live by the health watcher) ---------------------
python3 -I - "$MODE" > "$RUN/local/telemetry-config.json.tmp" <<'PY'
import json, os, sys
e = os.environ.get
print(json.dumps({
    "enabled": e("TELEMETRY_ENABLED", "true").lower(),
    "mode": sys.argv[1],
    "capture_body": e("TELEMETRY_CAPTURE_BODY", "true").lower(),
    "max_body_bytes": int(e("TELEMETRY_MAX_BODY_BYTES", "8192")),
    "sample_rate": int(e("TELEMETRY_SAMPLE_RATE", "1")),
    "capturable_types": e("TELEMETRY_CAPTURABLE_TYPES",
                          "application/json,application/xml,text/xml,application/soap+xml"),
    "http_url": e("TELEMETRY_HTTP_URL", "http://fluent-bit:9880/dp_telemetry_http"),
    "health_url": e("TELEMETRY_HEALTH_URL", "http://fluent-bit:2020/api/v1/health"),
    "metrics_url": e("TELEMETRY_METRICS_URL", "http://fluent-bit:2020/api/v1/metrics"),
    "receiver_url": e("TELEMETRY_RECEIVER_URL", "http://ce-standin:8081/health"),
}, indent=2))
PY
mv "$RUN/local/telemetry-config.json.tmp" "$RUN/local/telemetry-config.json"
if [ "$CONFIG_ONLY" = "--config-only" ]; then
    RENDERED_STORE="$(sed -n 's/^STORE=//p' "$RUN/rendered" 2>/dev/null || true)"
    printf 'MODE=%s\nSTORE=%s\n' "$MODE" "${RENDERED_STORE:-$STORE}" > "$RUN/rendered"
    echo "rendered telemetry-config.json (mode=$MODE), applies within ~3 s"
    exit 0
fi

# --- GatewayScript (STORE constant set in the copy only) -------------------------
cp "$SRC"/gatewayscript/*.js "$RUN/local/"
cp "$LAB"/datapower/wsdl/*.wsdl "$RUN/local/"          # WSDL for the lab Web Service Proxies
sed -i.bak -E "s|^var STORE = '[a-z]+'; // @@STATE_STORE@@|var STORE = '$STORE'; // @@STATE_STORE@@|" "$RUN/local/telemetry_state.js"
rm -f "$RUN/local/telemetry_state.js.bak"
grep -q "var STORE = '$STORE'; // @@STATE_STORE@@" "$RUN/local/telemetry_state.js" \
    || { echo "could not set STORE in telemetry_state.js" >&2; exit 1; }

# --- auto-startup.cfg -------------------------------------------------------------
{
    cat "$LAB/datapower/config/lab-system.cfg"
    echo
    cat "$SRC/config/telemetry-objects.cfg"
    echo
    [ "$STORE" = "dist" ] && { cat "$SRC/config/telemetry-peering.cfg"; echo; }
    cat "$LAB/datapower/config/lab-services.cfg"
} > "$RUN/config/auto-startup.cfg"
printf 'MODE=%s\nSTORE=%s\n' "$MODE" "$STORE" > "$RUN/rendered"
echo "rendered lab config (mode=$MODE, store=$STORE)"

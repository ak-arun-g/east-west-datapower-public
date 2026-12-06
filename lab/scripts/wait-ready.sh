#!/usr/bin/env bash
# ==============================================================================
# Lab only - waits until the lab is fully ready:
#   1. DataPower answers on :8080 and :8081
#   2. telemetry is ON end to end: 3 consecutive probe requests reach the CE stand-in
# Timeout: READY_TIMEOUT seconds (default 900; DataPower boots slowly under emulation).
# SPDX-License-Identifier: Apache-2.0
# ==============================================================================
set -uo pipefail
TIMEOUT="${READY_TIMEOUT:-900}"
start=$(date +%s)
elapsed() { echo $(( $(date +%s) - start )); }
fail() { echo "lab not ready after $(elapsed)s: $1" >&2; echo "see: make logs" >&2; exit 1; }

printf 'waiting for DataPower gateways'
until [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:18081/orders/ready)" = "200" ] \
   && [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:18080/orders/ready)" = "200" ]; do
    [ "$(elapsed)" -ge "$TIMEOUT" ] && { echo; fail "gateways not answering"; }
    printf '.'; sleep 5
done
echo " up ($(elapsed)s)"

printf 'waiting for telemetry to reach the CE stand-in'
ok=0
while [ "$ok" -lt 3 ]; do
    [ "$(elapsed)" -ge "$TIMEOUT" ] && { echo; fail "telemetry not delivered"; }
    id="ready-$(date +%s)-$RANDOM"
    curl -s -o /dev/null --max-time 10 -H "X-Request-ID: $id" http://127.0.0.1:18080/orders/ready
    got=0
    for _ in $(seq 1 30); do
        n=$(curl -s --max-time 5 "http://127.0.0.1:18091/records?req_id=$id" | python3 -I -c 'import json,sys; print(len(json.load(sys.stdin)))' 2>/dev/null || echo 0)
        [ "$n" -ge 1 ] && { got=1; break; }
        sleep 2
    done
    if [ "$got" = 1 ]; then ok=$((ok + 1)); else ok=0; fi
    printf '.'
done
echo " ready ($(elapsed)s)"

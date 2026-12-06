#!/usr/bin/env bash
# ==============================================================================
# Lab only - generates all test credentials into lab/.run/ (git-ignored).
#
#   certs/ca.crt, ca.key                     lab certificate authority
#   certs/ce-server.crt, .key                CE stand-in server cert (SAN ce-standin)
#   certs/fluent-bit-client.crt, .key        Fluent Bit client cert for mTLS
#   certs/webgui-sscert.pem, -privkey.pem    DataPower WebGUI self-signed cert
#   lab.env                                  CE_TOKEN=<random>
#   config/auto-user.cfg                     DataPower admin user (random password)
#   webgui-password                          that password, for the WebGUI (user admin)
#
# Existing material is kept; `make clean` removes it. Never use these in production.
# SPDX-License-Identifier: Apache-2.0
# ==============================================================================
set -euo pipefail
RUN="$(cd "$(dirname "$0")/.." && pwd)/.run"
C="$RUN/certs"
mkdir -p "$C" "$RUN/config"
umask 077
DAYS=365
SUBJ="/O=DataPower Telemetry Lab"

if [ ! -f "$C/ca.crt" ]; then
    openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days "$DAYS" \
        -keyout "$C/ca.key" -out "$C/ca.crt" -subj "$SUBJ/CN=dpt-lab-ca" \
        -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
    echo "created lab CA"
fi

issue() {  # name CN extensions
    local name="$1" cn="$2" ext="$3"
    [ -f "$C/$name.crt" ] && return 0
    openssl req -newkey rsa:2048 -nodes -sha256 -keyout "$C/$name.key" -out "$C/$name.csr" \
        -subj "$SUBJ/CN=$cn" 2>/dev/null
    printf '%s\n' "$ext" > "$C/$name.ext"
    openssl x509 -req -in "$C/$name.csr" -CA "$C/ca.crt" -CAkey "$C/ca.key" -CAcreateserial \
        -days "$DAYS" -sha256 -extfile "$C/$name.ext" -out "$C/$name.crt" 2>/dev/null
    rm -f "$C/$name.csr" "$C/$name.ext"
    echo "created $name certificate (CN=$cn)"
}

issue ce-server ce-standin \
"basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:ce-standin,DNS:localhost,IP:127.0.0.1"

issue fluent-bit-client dpt-fluent-bit \
"basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=clientAuth"

if [ ! -f "$C/webgui-sscert.pem" ]; then
    openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days "$DAYS" \
        -keyout "$C/webgui-privkey.pem" -out "$C/webgui-sscert.pem" -subj "$SUBJ/CN=localhost" \
        -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" 2>/dev/null
    echo "created WebGUI self-signed certificate"
fi

if [ ! -f "$RUN/lab.env" ]; then
    printf 'CE_TOKEN=%s\n' "$(openssl rand -hex 24)" > "$RUN/lab.env"
    echo "created CE API token"
fi

if [ ! -f "$RUN/config/auto-user.cfg" ]; then
    PW="$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | cut -c1-16)"
    HASH="$(openssl passwd -1 "$PW")"
    cat > "$RUN/config/auto-user.cfg" <<EOF
top; configure terminal;
%if% available "user"
user "admin"
  summary "Lab administrator (generated)"
  password-hashed "$HASH"
  access-level privileged
exit
%endif%
EOF
    printf '%s\n' "$PW" > "$RUN/webgui-password"
    echo "created DataPower admin user (password in lab/.run/webgui-password)"
fi

# Containers run as non-root users and need to read the mounted material.
chmod 0644 "$C"/*.crt "$C"/*.pem "$RUN/lab.env" "$RUN/config/auto-user.cfg"
chmod 0644 "$C"/*.key
chmod 0600 "$C/ca.key"

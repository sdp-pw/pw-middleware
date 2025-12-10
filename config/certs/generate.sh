#!/usr/bin/env bash
set -euo pipefail
umask 077

# Eseguire dalla directory certs
CERTS_DIR="$(pwd)"
CA_DIR="${CERTS_DIR}/ca"
SERIAL_FILE="${CA_DIR}/ca.srl"
DAYS="${DAYS:-365}"

check_cmd() {
  command -v "$1" >/dev/null 2>&1 || { echo "Errore: comando '$1' non trovato"; exit 1; }
}

ensure_dirs() {
  mkdir -p "${CA_DIR}" \
           "${CERTS_DIR}/rabbitmq" \
           "${CERTS_DIR}/keycloak" \
           "${CERTS_DIR}/gateway" \
           "${CERTS_DIR}/postgres" \
           "${CERTS_DIR}/quality-svc" \
           "${CERTS_DIR}/alerts-svc"
}

maybe_overwrite() {
  local path="$1"
  if [[ -f "$path" && "${FORCE:-0}" != "1" ]]; then
    echo "File esistente: $path. Imposta FORCE=1 per sovrascrivere." >&2
    exit 1
  fi
}

gen_ca() {
  local key="${CA_DIR}/ca.key"
  local crt="${CA_DIR}/ca.crt"
  maybe_overwrite "$key"
  maybe_overwrite "$crt"
  rm -f "$SERIAL_FILE"

  # Genera CA con localhost nel SAN per coerenza
  # Usa un file di configurazione completo per includere le estensioni
  local config
  config="$(mktemp)"
  cat >"$config" <<EOF
[req]
distinguished_name = req_distinguished_name
x509_extensions = v3_ca
prompt = no

[req_distinguished_name]
CN = SDP-PW-CA

[v3_ca]
subjectAltName = @alt_names
basicConstraints = CA:TRUE
keyUsage = keyCertSign, cRLSign

[alt_names]
DNS.1 = SDP-PW-CA
DNS.2 = localhost
IP.1 = 127.0.0.1
EOF

  openssl req -x509 -newkey rsa:2048 -keyout "$key" -out "$crt" -days "$DAYS" -nodes -sha256 -config "$config"
  rm -f "$config"
  echo "CA generata (con localhost): $crt"
}

gen_cert() {
  local type="$1"        # server|client
  local name="$2"        # cartella (es. rabbitmq)
  local hostname="$3"    # DNS da mettere in CN/SAN
  local add_localhost="${4:-false}"  # Se true, aggiunge localhost e 127.0.0.1 al SAN

  local dir="${CERTS_DIR}/${name}"
  local key="${dir}/${type}.key"
  local csr="${dir}/${type}.csr"
  local crt="${dir}/${type}.crt"

  maybe_overwrite "$key"
  maybe_overwrite "$crt"

  local ext
  ext="$(mktemp)"
  
  # Costruisci SAN: sempre il hostname DNS, opzionalmente localhost e IP
  local san="DNS:${hostname}"
  if [[ "$add_localhost" == "true" ]]; then
    san="${san},DNS:localhost,IP:127.0.0.1"
  fi
  
  cat >"$ext" <<EOF
subjectAltName=${san}
basicConstraints=CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = ${type}Auth
EOF

  openssl req -new -newkey rsa:2048 -nodes -keyout "$key" -out "$csr" -subj "/CN=${hostname}"
  openssl x509 -req -in "$csr" -CA "${CA_DIR}/ca.crt" -CAkey "${CA_DIR}/ca.key" -CAserial "$SERIAL_FILE" -CAcreateserial -out "$crt" -days "$DAYS" -sha256 -extfile "$ext"
  rm -f "$csr" "$ext"
  echo "Certificato ${type} generato per ${hostname}${add_localhost:+ (con localhost)}: $crt"
}

main() {
  check_cmd openssl
  ensure_dirs
  gen_ca

  # Server
  gen_cert "server" "rabbitmq" "sdp-pw-rabbitmq" "false"  # Solo DNS interno
  gen_cert "server" "keycloak" "sdp-pw-keycloak" "true"   # Esposto su localhost:8443
  gen_cert "server" "gateway" "sdp-pw-gateway" "true"     # Esposto su localhost:8000
  gen_cert "server" "postgres" "postgres" "false"         # Server Postgres interno

  # Client (mTLS)
  gen_cert "client" "gateway" "sdp-pw-gateway"
  gen_cert "client" "quality-svc" "sdp-pw-quality-svc"
  gen_cert "client" "alerts-svc" "sdp-pw-alerts-svc"

  echo "Completato. CA in ${CA_DIR}/ca.crt, chiave in ${CA_DIR}/ca.key (non committare)."
}

main "$@"

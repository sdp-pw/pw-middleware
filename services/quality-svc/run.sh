#!/bin/bash
set -euo pipefail
CERT_SRC=/certs
CERT_DST=/app/certs

# Copia certificati TLS con permessi leggibili da utente quality
if [ -d "$CERT_SRC" ]; then
  echo "Setting up TLS certificates for quality-svc..."
  mkdir -p "$CERT_DST/ca" "$CERT_DST/quality-svc"
  
  # Copia certificati con verifica esplicita
  if [ -f "$CERT_SRC/ca/ca.crt" ]; then
    cp "$CERT_SRC/ca/ca.crt" "$CERT_DST/ca/ca.crt" && echo "  ✓ CA cert copiato" || echo "  ✗ Errore copia CA cert"
  else
    echo "  ✗ CA cert non trovato in $CERT_SRC/ca/ca.crt"
  fi
  
  if [ -f "$CERT_SRC/quality-svc/client.crt" ]; then
    cp "$CERT_SRC/quality-svc/client.crt" "$CERT_DST/quality-svc/client.crt" && echo "  ✓ Client cert copiato" || echo "  ✗ Errore copia client cert"
  else
    echo "  ✗ Client cert non trovato in $CERT_SRC/quality-svc/client.crt"
  fi
  
  if [ -f "$CERT_SRC/quality-svc/client.key" ]; then
    cp "$CERT_SRC/quality-svc/client.key" "$CERT_DST/quality-svc/client.key" && echo "  ✓ Client key copiata" || echo "  ✗ Errore copia client key"
  else
    echo "  ✗ Client key non trovata in $CERT_SRC/quality-svc/client.key"
  fi
  
  # Imposta permessi leggibili da utente quality
  chown -R quality:quality "$CERT_DST" 2>/dev/null || true
  chmod -R u+r "$CERT_DST" 2>/dev/null || true
  chmod 600 "$CERT_DST/quality-svc/client.key" 2>/dev/null || true
  
  # Verifica finale che i certificati siano stati copiati
  echo "Verifica certificati copiati:"
  [ -f "$CERT_DST/ca/ca.crt" ] && echo "  ✓ $CERT_DST/ca/ca.crt esiste" || echo "  ✗ $CERT_DST/ca/ca.crt MANCANTE"
  [ -f "$CERT_DST/quality-svc/client.crt" ] && echo "  ✓ $CERT_DST/quality-svc/client.crt esiste" || echo "  ✗ $CERT_DST/quality-svc/client.crt MANCANTE"
  [ -f "$CERT_DST/quality-svc/client.key" ] && echo "  ✓ $CERT_DST/quality-svc/client.key esiste" || echo "  ✗ $CERT_DST/quality-svc/client.key MANCANTE"
else
  echo "⚠️  Directory $CERT_SRC non trovata, certificati non copiati"
fi

# Aggiorna variabili d'ambiente con path corretti se certificati copiati
# Sovrascrive le variabili dal podman-compose-tls.yml con path locali
if [ -f "$CERT_DST/ca/ca.crt" ]; then
  export RABBITMQ_CA_CERT="$CERT_DST/ca/ca.crt"
fi
if [ -f "$CERT_DST/quality-svc/client.crt" ]; then
  export RABBITMQ_CLIENT_CERT="$CERT_DST/quality-svc/client.crt"
fi
if [ -f "$CERT_DST/quality-svc/client.key" ]; then
  export RABBITMQ_CLIENT_KEY="$CERT_DST/quality-svc/client.key"
fi

# Assicura che TLS sia abilitato se certificati sono presenti
if [ -f "$CERT_DST/quality-svc/client.crt" ] && [ -f "$CERT_DST/quality-svc/client.key" ]; then
  export RABBITMQ_TLS_ENABLED="true"
fi

PYTHON_USER_SITE="/home/quality/.local/lib/python3.12/site-packages"

# Verifica finale prima di eseguire Python
CA_CERT="$CERT_DST/ca/ca.crt"
CLIENT_CERT="$CERT_DST/quality-svc/client.crt"
CLIENT_KEY="$CERT_DST/quality-svc/client.key"

if [ -f "$CA_CERT" ] && [ -f "$CLIENT_CERT" ] && [ -f "$CLIENT_KEY" ]; then
  echo "Usando certificati da $CERT_DST"
  echo "RABBITMQ_CA_CERT=$CA_CERT"
  echo "RABBITMQ_CLIENT_CERT=$CLIENT_CERT"
  echo "RABBITMQ_CLIENT_KEY=$CLIENT_KEY"
  exec gosu quality env \
    PYTHONPATH="$PYTHON_USER_SITE:${PYTHONPATH:-}" \
    RABBITMQ_CA_CERT="$CA_CERT" \
    RABBITMQ_CLIENT_CERT="$CLIENT_CERT" \
    RABBITMQ_CLIENT_KEY="$CLIENT_KEY" \
    RABBITMQ_TLS_ENABLED="true" \
    "$@"
else
  echo "Certificati non trovati in $CERT_DST, usando fallback da /certs"
  echo "CA cert: $CA_CERT - $([ -f "$CA_CERT" ] && echo 'esiste' || echo 'MANCANTE')"
  echo "Client cert: $CLIENT_CERT - $([ -f "$CLIENT_CERT" ] && echo 'esiste' || echo 'MANCANTE')"
  echo "Client key: $CLIENT_KEY - $([ -f "$CLIENT_KEY" ] && echo 'esiste' || echo 'MANCANTE')"
  # Fallback: usa le variabili d'ambiente esistenti se i certificati non sono stati copiati
  exec gosu quality env PYTHONPATH="$PYTHON_USER_SITE:${PYTHONPATH:-}" "$@"
fi

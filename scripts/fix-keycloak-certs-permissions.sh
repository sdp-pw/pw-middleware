#!/bin/bash
# Script per sistemare i permessi dei certificati Keycloak
# Questo script deve essere eseguito come root o con sudo

set -e

CERTS_DIR="${1:-./config/certs}"
KEYCLOAK_CERTS_DIR="${CERTS_DIR}/keycloak"

if [ ! -d "$KEYCLOAK_CERTS_DIR" ]; then
    echo "ERRORE: Directory $KEYCLOAK_CERTS_DIR non trovata"
    exit 1
fi

echo "Sistemazione permessi certificati Keycloak in $KEYCLOAK_CERTS_DIR..."

# I certificati devono essere leggibili dal container Keycloak (UID 1000)
# Sul filesystem host, li rendiamo leggibili da tutti (o almeno dal gruppo)
# Questo è necessario perché quando montati nel container, l'UID 1000 deve poterli leggere

if [ -f "$KEYCLOAK_CERTS_DIR/server.crt" ]; then
    chmod 644 "$KEYCLOAK_CERTS_DIR/server.crt"
    echo "Permessi server.crt sistemati (644)"
else
    echo "ATTENZIONE: server.crt non trovato"
fi

if [ -f "$KEYCLOAK_CERTS_DIR/server.key" ]; then
    chmod 644 "$KEYCLOAK_CERTS_DIR/server.key"
    echo "Permessi server.key sistemati (644)"
else
    echo "ATTENZIONE: server.key non trovato"
fi

echo ""
echo "Permessi attuali:"
ls -la "$KEYCLOAK_CERTS_DIR/"

echo ""
echo "NOTA: Se il volume è montato come :ro (read-only), i permessi nel container"
echo "saranno quelli del filesystem host."

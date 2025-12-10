#!/bin/bash
# Script per creare il marker file dopo che Keycloak è stato avviato completamente
# Questo permette a Keycloak di usare --optimized ai riavvii successivi

set -e

CONTAINER_NAME="sdp-pw-keycloak"
MARKER_FILE="/opt/keycloak/data/.keycloak-built"
MAX_WAIT=300  # 5 minuti
ELAPSED=0

echo "Attesa che Keycloak sia pronto per creare marker file..."

while [ $ELAPSED -lt $MAX_WAIT ]; do
    # Verifica se Keycloak risponde
    if podman exec "$CONTAINER_NAME" curl -k -f https://localhost:8443/health/ready >/dev/null 2>&1; then
        echo "Keycloak è pronto!"
        sleep 5  # Attendi che tutto sia completamente inizializzato
        
        # Crea il marker file
        podman exec "$CONTAINER_NAME" touch "$MARKER_FILE"
        echo "Marker file creato: $MARKER_FILE"
        echo "Al prossimo riavvio, Keycloak userà --optimized"
        exit 0
    fi
    
    # Verifica se il container è ancora in esecuzione
    if ! podman ps --format "{{.Names}}" | grep -q "^${CONTAINER_NAME}$"; then
        echo "ERROR: Container $CONTAINER_NAME non è in esecuzione"
        exit 1
    fi
    
    sleep 2
    ELAPSED=$((ELAPSED + 2))
    echo "Attesa... (${ELAPSED}s/${MAX_WAIT}s)"
done

echo "WARNING: Timeout nell'attesa di Keycloak"
echo "Esegui manualmente: podman exec $CONTAINER_NAME touch $MARKER_FILE"
exit 1

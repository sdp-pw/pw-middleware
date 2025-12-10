#!/bin/bash
# Script per rinominare le immagini da localhost/* o sdp.pw/* a nomi senza prefisso
# Oppure per convertire localhost/* a sdp.pw/* se configurato

set -e

# Configurazione: usa sdp.pw come registry locale?
USE_SDP_PW_REGISTRY="${USE_SDP_PW_REGISTRY:-false}"

if [ "$USE_SDP_PW_REGISTRY" = "true" ]; then
    echo "Rinominazione immagini da localhost/ a sdp.pw/..."
    TARGET_PREFIX="sdp.pw"
else
    echo "Rinominazione immagini da localhost/ a nomi senza prefisso..."
    TARGET_PREFIX=""
fi

# Lista delle immagini da rinominare
IMAGES=(
    "localhost/keycloak:latest"
    "localhost/rabbitmq:latest"
    "localhost/rabbitmq-exporter:latest"
    "localhost/postgres-exporter:latest"
    "localhost/alerts-svc:latest"
    "localhost/quality-svc:latest"
    "localhost/gateway:latest"
    "localhost/sdppw_keycloak:latest"
    "localhost/sdppw_rabbitmq:latest"
    "localhost/sdppw_rabbitmq-exporter:latest"
    "localhost/sdppw_postgres-exporter:latest"
    "localhost/sdppw_alerts-svc:latest"
    "localhost/sdppw_quality-svc:latest"
    "localhost/sdppw_gateway:latest"
)

# Mappa delle immagini: localhost/nome -> nome o sdp.pw/nome
declare -A RENAME_MAP=(
    ["localhost/keycloak:latest"]="keycloak:latest"
    ["localhost/rabbitmq:latest"]="rabbitmq:latest"
    ["localhost/rabbitmq-exporter:latest"]="rabbitmq-exporter:latest"
    ["localhost/postgres-exporter:latest"]="postgres-exporter:latest"
    ["localhost/alerts-svc:latest"]="alerts-svc:latest"
    ["localhost/quality-svc:latest"]="quality-svc:latest"
    ["localhost/gateway:latest"]="gateway:latest"
    ["localhost/sdppw_keycloak:latest"]="keycloak:latest"
    ["localhost/sdppw_rabbitmq:latest"]="rabbitmq:latest"
    ["localhost/sdppw_rabbitmq-exporter:latest"]="rabbitmq-exporter:latest"
    ["localhost/sdppw_postgres-exporter:latest"]="postgres-exporter:latest"
    ["localhost/sdppw_alerts-svc:latest"]="alerts-svc:latest"
    ["localhost/sdppw_quality-svc:latest"]="quality-svc:latest"
    ["localhost/sdppw_gateway:latest"]="gateway:latest"
)

# Se usiamo sdp.pw come registry, aggiungi il prefisso
if [ "$USE_SDP_PW_REGISTRY" = "true" ]; then
    declare -A NEW_RENAME_MAP=()
    for key in "${!RENAME_MAP[@]}"; do
        value="${RENAME_MAP[$key]}"
        # Rimuovi eventuale prefisso esistente e aggiungi sdp.pw/
        new_value="${value#*/}"  # Rimuovi tutto prima di /
        new_value="sdp.pw/${new_value}"
        NEW_RENAME_MAP["$key"]="$new_value"
    done
    RENAME_MAP=()
    for key in "${!NEW_RENAME_MAP[@]}"; do
        RENAME_MAP["$key"]="${NEW_RENAME_MAP[$key]}"
    done
fi

# Rinomina le immagini
for old_name in "${!RENAME_MAP[@]}"; do
    new_name="${RENAME_MAP[$old_name]}"
    
    # Verifica se l'immagine esiste
    if podman image exists "$old_name" 2>/dev/null; then
        echo "  $old_name -> $new_name"
        podman tag "$old_name" "$new_name" || true
        podman rmi "$old_name" 2>/dev/null || true
    fi
done

echo "Rinominazione completata!"
echo ""
echo "Immagini disponibili:"
if [ "$USE_SDP_PW_REGISTRY" = "true" ]; then
    podman images | grep -E "(sdp\.pw|keycloak|rabbitmq|gateway|quality-svc|alerts-svc|postgres-exporter|rabbitmq-exporter)" | grep -v "localhost/" || echo "Nessuna immagine trovata"
else
    podman images | grep -E "(keycloak|rabbitmq|gateway|quality-svc|alerts-svc|postgres-exporter|rabbitmq-exporter)" | grep -v "localhost/" || echo "Nessuna immagine trovata"
fi

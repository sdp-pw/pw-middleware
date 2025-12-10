#!/bin/bash
# Script per configurare Podman per usare sdp.pw come registry locale

set -e

CONFIG_DIR="$HOME/.config/containers"
REGISTRIES_CONF="$CONFIG_DIR/registries.conf"

echo "Configurazione Podman per usare sdp.pw come registry locale..."

# Crea directory se non esiste
mkdir -p "$CONFIG_DIR"

# Backup configurazione esistente se presente
if [ -f "$REGISTRIES_CONF" ]; then
    echo "Backup configurazione esistente..."
    cp "$REGISTRIES_CONF" "$REGISTRIES_CONF.backup.$(date +%Y%m%d_%H%M%S)"
fi

# Crea configurazione per sdp.pw come registry locale
cat > "$REGISTRIES_CONF" << 'EOF'
# Configurazione registri Podman per SDP.PW
# sdp.pw viene trattato come registry locale (come localhost)

[[registry]]
location = "sdp.pw"
insecure = true

[[registry]]
location = "localhost"
insecure = true
EOF

echo "Configurazione creata in $REGISTRIES_CONF"
echo ""
echo "Ora puoi usare sdp.pw/ come prefisso per le immagini locali."
echo "Esempio: podman build -t sdp.pw/keycloak:latest ./services/keycloak/"
echo ""
echo "Per applicare le modifiche, esegui:"
echo "  export USE_SDP_PW_REGISTRY=true"
echo "  make build"

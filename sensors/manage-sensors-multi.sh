#!/bin/bash

# Script di gestione per sensori multi-container
# Generato automaticamente da generate-containers.sh

set -e

# Configurazione
CONTAINER_PREFIX="sensor"
NETWORK_NAME="sdp_pw_sensors-net"
IMAGE_NAME="docker.io/library/sensors:latest"

# Colori per output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Funzione per trovare tutti i container sensori
find_sensor_containers() {
    podman ps -a --filter "name=$CONTAINER_PREFIX-" --format "{{.Names}}"
}

# Funzione per contare container attivi
count_active_containers() {
    podman ps --filter "name=$CONTAINER_PREFIX-" --format "{{.Names}}" | wc -l
}

#!/bin/bash
# Questo script configura i file .container sostituendo il placeholder /opt/sdp-pw
# con il percorso reale della directory del progetto corrente.

set -e

# Directory base del progetto (dove si trova questo script ../..)
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
QUADLET_DIR="${PROJECT_ROOT}/services-quadlets"
PLACEHOLDER="/opt/sdp-pw"

echo "Configurazione percorsi Quadlet..."
echo "Project Root: ${PROJECT_ROOT}"
echo "Placeholder:  ${PLACEHOLDER}"

if [ ! -d "${QUADLET_DIR}" ]; then
    echo "Errore: Directory ${QUADLET_DIR} non trovata."
    exit 1
fi

# Trova tutti i file .container
find "${QUADLET_DIR}" -name "*.container" | while read -r file; do
    echo "Aggiornamento: $file"
    # Usa sed per sostituire il placeholder con il percorso reale
    # Usa | come delimitatore per evitare conflitti con i path
    sed -i "s|${PLACEHOLDER}|${PROJECT_ROOT}|g" "$file"
done

echo "Percorsi aggiornati con successo."
echo "Nota: Se sposti la directory del progetto, riesegui questo script."

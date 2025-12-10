#!/bin/bash
# Script per creare database e utenti mancanti se lo script init.sql non è stato eseguito

set -euo pipefail

echo "Verificando e creando database e utenti mancanti..."

# Verifica e crea keycloak_db
if ! podman exec sdp-pw-postgres psql -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='keycloak_db'" | grep -q 1; then
    echo "Creando database keycloak_db..."
    podman exec sdp-pw-postgres psql -U postgres -c "CREATE DATABASE keycloak_db;"
else
    echo "Database keycloak_db già esistente"
fi

# Verifica e crea sdp_db
if ! podman exec sdp-pw-postgres psql -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname='sdp_db'" | grep -q 1; then
    echo "Creando database sdp_db..."
    podman exec sdp-pw-postgres psql -U postgres -c "CREATE DATABASE sdp_db;"
else
    echo "Database sdp_db già esistente"
fi

# Verifica e crea utente sdp_user
if ! podman exec sdp-pw-postgres psql -U postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname='sdp_user'" | grep -q 1; then
    echo "Creando utente sdp_user..."
    podman exec sdp-pw-postgres psql -U postgres -c "CREATE USER sdp_user WITH PASSWORD 'sdp_password';"
else
    echo "Utente sdp_user già esistente"
fi

# Concedi privilegi
echo "Concedendo privilegi a sdp_user..."
podman exec sdp-pw-postgres psql -U postgres -c "GRANT ALL PRIVILEGES ON DATABASE sdp_db TO sdp_user;"

# Esegui script init.sql sul database sdp_db
echo "Eseguendo script init.sql su sdp_db..."
podman exec sdp-pw-postgres psql -U postgres -d sdp_db -f /docker-entrypoint-initdb.d/01-init.sql

echo "Completato!"

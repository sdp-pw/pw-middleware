#!/bin/bash
# Entrypoint semplificato per Keycloak
# Esegue sempre il build (idempotente) prima di avviare con --optimized

set -e

# Fix permessi certificati se montati come volume
# L'immagine ufficiale Keycloak gira con utente keycloak (UID 1000)
# IMPORTANTE: Se il volume è montato come :ro (read-only), questa sezione non può modificare i permessi.
# In quel caso, i permessi devono essere sistemati sul filesystem host PRIMA di montare il volume.
if [ -d "/certs/keycloak" ]; then
    echo "Verifica permessi certificati..."
    CURRENT_UID=$(id -u)
    
    # Verifica se i file esistono e sono leggibili
    if [ -f "/certs/keycloak/server.crt" ]; then
        if [ ! -r "/certs/keycloak/server.crt" ]; then
            echo "ERRORE: server.crt non è leggibile (UID: $CURRENT_UID)"
            echo "Soluzione: sistemare i permessi sul filesystem host o montare il volume senza :ro"
            exit 1
        fi
        echo "✓ server.crt è leggibile"
    else
        echo "ERRORE: server.crt non trovato in /certs/keycloak/"
        exit 1
    fi
    
    if [ -f "/certs/keycloak/server.key" ]; then
        if [ ! -r "/certs/keycloak/server.key" ]; then
            echo "ERRORE: server.key non è leggibile (UID: $CURRENT_UID)"
            echo "Soluzione: sistemare i permessi sul filesystem host o montare il volume senza :ro"
            exit 1
        fi
        echo "✓ server.key è leggibile"
    else
        echo "ERRORE: server.key non trovato in /certs/keycloak/"
        exit 1
    fi
    
    # Se siamo root e il volume NON è read-only, possiamo sistemare i permessi
    if [ "$CURRENT_UID" -eq 0 ]; then
        # Verifica se il filesystem è read-only tentando di creare un file di test
        if touch /certs/keycloak/.test_write 2>/dev/null; then
            rm -f /certs/keycloak/.test_write
            # Volume non è read-only, possiamo sistemare i permessi
            if [ -f "/certs/keycloak/server.crt" ]; then
                chmod 644 /certs/keycloak/server.crt
                chown 1000:1000 /certs/keycloak/server.crt 2>/dev/null || true
            fi
            if [ -f "/certs/keycloak/server.key" ]; then
                chmod 600 /certs/keycloak/server.key
                chown 1000:1000 /certs/keycloak/server.key 2>/dev/null || true
            fi
            echo "Permessi certificati sistemati (owner: 1000:1000)"
        else
            echo "Volume montato come read-only: i permessi devono essere sistemati sul filesystem host"
        fi
    else
        echo "Esecuzione come UID $CURRENT_UID (non root)"
    fi
fi

# Esegui sempre il build - è idempotente, quindi se già buildato sarà veloce
echo "Esecuzione build configurazione Keycloak..."
/opt/keycloak/bin/kc.sh build

if [ $? -eq 0 ]; then
    echo "Build completato con successo"
else
    echo "ERRORE: Build fallito"
    exit 1
fi

# Avvia sempre Keycloak con --optimized dopo il build garantito
# L'immagine ufficiale gestisce già il cambio di utente se necessario
echo "Avvio Keycloak ottimizzato..."
exec /opt/keycloak/bin/kc.sh start --import-realm --optimized "$@"

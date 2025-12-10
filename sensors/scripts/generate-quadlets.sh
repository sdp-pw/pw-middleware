#!/bin/bash

# Script per generare quadlets basati sulla configurazione YAML
# Uso: ./generate-quadlets.sh [ACTION] [config-file]

set -e

# Configurazione
NETWORK_NAME="sdp_pw_sensors-net"
# ACTION will be the first argument, config-file the second
ACTION=${1}
CONFIG_FILE=${2:-"config/sensors-config.yaml"}


CONTAINER_PREFIX="sensor"
IMAGE_NAME="localhost/sensors:latest"

# Colori per output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Funzioni di utilità
log_info() {
    echo -e "${BLUE}INFO: $1${NC}"
}

log_success() {
    echo -e "${GREEN}SUCCESS: $1${NC}"
}

log_warning() {
    echo -e "${YELLOW}WARNING: $1${NC}"
}

log_error() {
    echo -e "${RED}ERROR: $1${NC}"
}

# Funzione per trovare tutti i container sensori
find_sensor_containers() {
    podman ps -a --filter "name=$CONTAINER_PREFIX-" --format "{{.Names}}"
}

# Funzione per contare container attivi
count_active_containers() {
    podman ps --filter "name=$CONTAINER_PREFIX-" --format "{{.Names}}" | wc -l
}

# Funzione per estrarre sensori dalla configurazione YAML
extract_sensors() {
    local config_file="$1"
    local sensor_type="$2"
    
    if [ ! -f "$config_file" ]; then
        log_error "File configurazione non trovato: $config_file"
        exit 1
    fi
    
    local output=""
    
    # Tentativo con yq (se presente e funzionante)
    if command -v yq &> /dev/null; then
        # Prova a eseguire yq. Se fallisce (es. versione errata o syntax error), output sarà vuoto
        output=$(yq eval ".sensors.$sensor_type[].id" "$config_file" 2>/dev/null | grep -E '^[A-Z0-9_-]+$' || true)
    fi
    
    # Se yq ha fallito (output vuoto), prova con Python
    if [ -z "$output" ] && command -v python3 >/dev/null 2>&1; then
        output=$(python3 -c "
import yaml
import sys
try:
    with open('$config_file', 'r') as f:
        data = yaml.safe_load(f)
        if 'sensors' in data and '$sensor_type' in data['sensors']:
            for sensor in data['sensors']['$sensor_type']:
                print(sensor['id'])
except Exception as e:
    # Ignora errori qui, gestiti dal chiamante se output vuoto
    pass
" 2>/dev/null | grep -E '^[A-Z0-9_-]+$' || true)
    fi
    
    if [ -z "$output" ]; then
        # Se ancora vuoto, potremmo voler loggare un warning ma qui stampiamo solo vuoto
        # Il chiamante non itererà.
        # Verifica se era un errore di tool mancanti
        if ! command -v yq >/dev/null 2>&1 && ! command -v python3 >/dev/null 2>&1; then
             log_error "yq o python3 richiesti per leggere configurazione YAML" >&2
             exit 1
        fi
    fi
    
    echo "$output"
}

# Funzione per generare quadlet per un sensore
generate_quadlet() {
    local sensor_id="$1"
    local sensor_type="$2"
    local config_file="$3"
    
    # Crea directory quadlets se non esiste
    mkdir -p quadlets
    
    # Ottieni percorsi assoluti
    local sensors_dir="$(cd "$(dirname "$0")/.." && pwd)"
    local config_dir="$sensors_dir/config"
    local certs_dir="$(cd "$sensors_dir/../config/certs" && pwd 2>/dev/null || echo "/certs")"
    
    local quadlet_file="quadlets/${CONTAINER_PREFIX}-${sensor_id}.container"
    
    cat > "$quadlet_file" << EOF
[Unit]
Description=Sensor $sensor_id - $sensor_type
After=network-online.target
Wants=network-online.target

[Container]
Image=$IMAGE_NAME
Pull=never
ContainerName=$CONTAINER_PREFIX-$sensor_id
Network=$NETWORK_NAME
Volume=$config_dir:/app/config:ro
Volume=$certs_dir:/certs:ro
Environment=SENSORS_CA_CERT=/certs/ca/ca.crt
Environment=SSL_CERT_FILE=/certs/ca/ca.crt
Environment=REQUESTS_CA_BUNDLE=/certs/ca/ca.crt
Exec=--sensor-id=$sensor_id --sensor-type=$sensor_type --config=/app/config/sensors-config.yaml --log=DEBUG

[Service]
Restart=always
RestartSec=10
Type=notify
NotifyAccess=all
After=network-online.target
Wants=network-online.target

[Install]
WantedBy=default.target
EOF

    log_success "Generato: $quadlet_file"
}

# Funzione di help
show_help() {
    echo "Script per gestire i quadlets dei sensori SDP.PW"
    echo ""
    echo "Uso: $0 <comando> [config-file]"
    echo ""
    echo "Comandi disponibili:"
    echo "  generate    - Genera i quadlets dei sensori dalla configurazione YAML (default)"
    echo "  build       - Compila l'immagine Podman dei sensori"
    echo "  start       - Avvia tutti i sensori (usando systemd se installati, altrimenti direttamente con Podman)"
    echo "  stop        - Ferma tutti i sensori"
    echo "  restart     - Riavvia tutti i sensori"
    echo "  status      - Mostra lo stato dei sensori"
    echo "  logs        - Mostra i log dei sensori (tutti o specifici)"
    echo "  clean       - Pulisce i file generati, i container e i quadlets da systemd"
    echo "  help        - Mostra questo help"
    echo ""
    echo "Argomenti:"
    echo "  config-file - Percorso al file di configurazione YAML (default: config/sensors-config.yaml)"
    echo ""
    echo "Esempi:"
    echo "  $0 generate                           # Genera quadlets dalla configurazione di default"
    echo "  $0 generate config/my-sensors.yaml    # Genera quadlets da un file di configurazione specifico"
    echo "  $0 build                              # Compila l'immagine del sensore"
    echo "  $0 start                              # Avvia tutti i sensori"
    echo "  $0 status                             # Verifica stato dei sensori"
    echo "  $0 logs TEMP-001                      # Mostra log per il sensore TEMP-001"
    echo "  $0 clean                              # Pulisce l'ambiente dei sensori"
}

# Funzione per installare i quadlets generati nel systemd user directory
install_quadlets() {
    local source_dir="quadlets" # Generated quadlets are in ./quadlets
    local systemd_user_dir="$HOME/.config/containers/systemd"

    log_info "Copia i quadlets generati da '$source_dir' in '$systemd_user_dir'..."
    mkdir -p "$systemd_user_dir"
    
    # Rimuovi eventuali quadlets sensori esistenti nel systemd user dir prima di copiare
    rm -f "$systemd_user_dir"/${CONTAINER_PREFIX}-*.container

    if [ -n "$(find "$source_dir" -maxdepth 1 -name "*.container" -print -quit)" ]; then
        cp "$source_dir"/*.container "$systemd_user_dir/"
        log_info "Ricarica systemd daemon..."
        systemctl --user daemon-reload
        systemctl --user reset-failed
        log_success "Quadlets sensori installati in $systemd_user_dir"
    else
        log_warning "Nessun file container trovato in $source_dir. Nessuna installazione effettuata."
    fi
}

# Funzione per generare script di gestione
generate_management_script() {
    local config_file="$1"
    
    local script_file="manage-sensors-multi.sh"
    
    cat > "$script_file" << 'EOF'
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
EOF

    chmod +x "$script_file"
    log_success "Generato: $script_file"
}

# Funzione principale
main() {
    case "${ACTION:-generate}" in # Default a 'generate' se ACTION è vuoto
        "build")
            log_info "Build immagine sensori..."
            ./scripts/build.sh "$IMAGE_NAME"
            log_success "Immagine creata: $IMAGE_NAME"
            ;;
        
        "start")
            log_info "Avvio tutti i sensori..."
            
            # Verifica rete (deve essere creata da systemd/quadlet)
            if ! podman network exists "$NETWORK_NAME"; then
                log_error "Errore: Rete '$NETWORK_NAME' non trovata. Assicurati che il quadlet 'sdp-sensors-network.network' sia installato e avviato."
                exit 1
            fi
            
            # Avvia sensori direttamente con podman (più affidabile di systemd)
            log_info "Avvio container sensori..."
            SENSORS_DIR="$(cd "$(dirname "$0")/.." && pwd)"
            CONFIG_DIR="$SENSORS_DIR/config"
            CERTS_DIR="$(cd "$SENSORS_DIR/../config/certs" && pwd 2>/dev/null || echo "/certs")"
            
            # Estrai sensori dalla configurazione
            for sensor_id in $(extract_sensors "$CONFIG_FILE" "telemetry"); do
                container_name="$CONTAINER_PREFIX-$sensor_id"
                if podman ps -a --format "{{.Names}}" | grep -q "^${container_name}$"; then
                    log_warning "Container $container_name già esistente, rimozione..."
                    podman stop "$container_name" &>/dev/null || true
                    podman rm "$container_name" &>/dev/null || true
                fi
                log_info "Avvio $container_name..."
                podman run -d --name "$container_name" \
                    --network "$NETWORK_NAME" \
                    -v "$CONFIG_DIR:/app/config:ro" \
                    -v "$CERTS_DIR:/certs:ro" \
                    "$IMAGE_NAME" \
                    --sensor-id="$sensor_id" \
                    --sensor-type=telemetry \
                    --config=/app/config/sensors-config.yaml \
                    --log=INFO 2>&1 | grep -v "^[0-9a-f]" || true
            done
            
            for sensor_id in $(extract_sensors "$CONFIG_FILE" "quality"); do
                container_name="$CONTAINER_PREFIX-$sensor_id"
                if podman ps -a --format "{{.Names}}" | grep -q "^${container_name}$"; then
                    log_warning "Container $container_name già esistente, rimozione..."
                    podman stop "$container_name" &>/dev/null || true
                    podman rm "$container_name" &>/dev/null || true
                fi
                log_info "Avvio $container_name..."
                podman run -d --name "$container_name" \
                    --network "$NETWORK_NAME" \
                    -v "$CONFIG_DIR:/app/config:ro" \
                    -v "$CERTS_DIR:/certs:ro" \
                    "$IMAGE_NAME" \
                    --sensor-id="$sensor_id" \
                    --sensor-type=quality \
                    --config=/app/config/sensors-config.yaml \
                    --log=INFO 2>&1 | grep -v "^[0-9a-f]" || true
            done
            
            sleep 2
            active_count=$(count_active_containers)
            log_success "$active_count sensori attivi"
            ;;
        
        "stop")
            log_warning "Fermando tutti i sensori..."
            
            # Ferma e disabilita servizi systemd generati
            # Elenca tutti i servizi sensori installati dall'utente
            local sensor_services=$(systemctl --user list-unit-files --no-pager --full --no-legend | grep "^sensor-" | awk '{print $1}')
            
            if [ -n "$sensor_services" ]; then
                log_info "Disabilitazione e arresto dei seguenti servizi systemd sensori: $sensor_services"
                systemctl --user disable $sensor_services || true
                systemctl --user stop $sensor_services || true
            else
                log_info "Nessun servizio systemd sensore trovato da fermare/disabilitare."
            fi
            
            # Ferma container rimanenti
            for container in $(find_sensor_containers); do
                log_info "Fermando $container..."
                podman stop "$container" &>/dev/null || true
            done
            log_success "Tutti i sensori fermati"
            ;;
        
        "restart")
            log_warning "Riavvio tutti i sensori..."
            main "stop" "$CONFIG_FILE"
            sleep 2
            main "start" "$CONFIG_FILE"
            ;;
        
        "logs")
            local sensor_id="$2"
            if [ -z "$sensor_id" ]; then
                log_warning "Log di tutti i sensori:"
                for container in $(find_sensor_containers); do
                    echo -e "${BLUE}=== $container ===${NC}"
                    podman logs "$container" --tail 20
                done
            else
                log_info "Log sensore $sensor_id:"
                podman logs "sensor-$sensor_id" --tail 50 -f
            fi
            ;;
        
        "status")
            log_info "Stato sensori:"
            active=$(count_active_containers)
            log_success "Sensori attivi: $active"
            podman ps --filter "name=$CONTAINER_PREFIX-" --format "table {{.Names}}\t{{.Status}}"
            ;;
        
        "generate")
            log_info "Generazione quadlets basati su: $CONFIG_FILE"
            
            # Crea directory per quadlets
            mkdir -p quadlets
            
            # Genera quadlets per sensori telemetria
            log_warning "Generazione sensori telemetria..."
            for sensor_id in $(extract_sensors "$CONFIG_FILE" "telemetry"); do
                generate_quadlet "$sensor_id" "telemetry" "$CONFIG_FILE"
            done
            
            # Genera quadlets per sensori qualità
            log_warning "Generazione stazioni qualità..."
            for sensor_id in $(extract_sensors "$CONFIG_FILE" "quality"); do
                generate_quadlet "$sensor_id" "quality" "$CONFIG_FILE"
            done
            
            # Genera script di gestione
            generate_management_script "$CONFIG_FILE"

            # Installa i quadlets generati nel systemd user directory
            install_quadlets
            
            log_success "Generazione e installazione completata!"
            log_info "Per avviare: systemctl --user start sensor-TEMP-001.service (e altri) o use 'start' action"
            ;;
        
        "clean")
            log_warning "Pulizia file generati..."
            
            # Ferma tutti i sensori (systemd e container diretti)
            main "stop" "$CONFIG_FILE"
            
            # Rimuove container Podman rimasti
            for container in $(find_sensor_containers); do
                log_info "Rimozione container Podman $container..."
                podman rm -f "$container" &>/dev/null || true
            done
            
            # Rimuove quadlets da systemd
            # Disabilita e ferma i servizi sensor-* prima di rimuovere i file
            local sensor_unit_files=$(find "$SYSTEMD_USER_DIR" -type f -name "sensor-*.{container,service,network}")
            if [ -n "$sensor_unit_files" ]; then
                log_info "Disabilitazione e arresto dei servizi/reti systemd sensori prima della rimozione dei file..."
                for unit_file in $sensor_unit_files; do
                    local unit_name=$(basename "$unit_file" | sed 's/\.container$//;s/\.service$//;s/\.network$//')
                    systemctl --user disable "$unit_name" 2>/dev/null || true
                    systemctl --user stop "$unit_name" 2>/dev/null || true
                done
                log_info "Rimozione dei file systemd sensori da $SYSTEMD_USER_DIR..."
                find "$SYSTEMD_USER_DIR" -type f -name "sensor-*.{container,service,network}" -delete || true
            else
                log_info "Nessun file systemd sensore trovato da rimuovere."
            fi
            
            # Ricarica systemd
            systemctl --user daemon-reload
            systemctl --user reset-failed
            
            # Rimuove file generati localmente
            log_info "Rimozione file generati localmente (manage-sensors-multi.sh, generated/, quadlets/)..."
            rm -f manage-sensors-multi.sh
            rm -rf generated/
            rm -rf quadlets/
            
            log_success "Pulizia completata"
            ;;
        
        "help"|"-h"|"--help"|"") # Se ACTION è vuoto o help flags
            show_help
            ;;
        *)
            log_error "Comando sconosciuto: $ACTION"
            echo ""
            show_help
            exit 1
            ;;
    esac
}

main "$@"

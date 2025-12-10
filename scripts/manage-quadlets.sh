#!/bin/bash

# Script per gestire i quadlets SDP.PW
# Gestisce il deployment con systemd e podman

set -e

# Colori per output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Variabili
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
QUADLETS_DIR="$PROJECT_ROOT/services-quadlets"
SYSTEMD_USER_DIR="$HOME/.config/containers/systemd"
PROJECT_NAME="sdp-pw"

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

# Funzione di help
show_help() {
    echo "Script per gestire i quadlets SDP.PW"
    echo ""
    echo "Uso: $0 <comando>"
    echo ""
    echo "Comandi disponibili:"
    echo "  install     - Installa i quadlets in systemd"
    echo "  uninstall   - Rimuove i quadlets da systemd"
    echo "  start       - Avvia tutti i servizi"
    echo "  stop        - Ferma tutti i servizi"
    echo "  restart     - Riavvia tutti i servizi"
    echo "  status      - Mostra stato dei servizi"
    echo "  logs        - Mostra log dei servizi"
    echo "  enable      - Abilita i servizi all'avvio"
    echo "  disable     - Disabilita i servizi all'avvio"
    echo "  build       - Compila le immagini Podman"
    echo "  clean       - Pulisce container e immagini"
    echo "  help        - Mostra questo help"
    echo ""
    echo "Esempi:"
    echo "  $0 install    # Installa i quadlets"
    echo "  $0 start      # Avvia i servizi"
    echo "  $0 status     # Verifica stato"
    echo "  $0 logs       # Mostra log"
}

# Installa i quadlets
install_quadlets() {
    log_info "Installazione quadlets SDP.PW..."
    
    # Crea directory systemd user se non esiste
    mkdir -p "$SYSTEMD_USER_DIR"
    
    log_info "Copia file di rete (.network) in $SYSTEMD_USER_DIR..."
    cp "$QUADLETS_DIR"/*.network "$SYSTEMD_USER_DIR/" || log_warning "Nessun file di rete trovato o copiato."
    
    log_info "Copia file container (.container) in $SYSTEMD_USER_DIR..."
    cp "$QUADLETS_DIR"/*.container "$SYSTEMD_USER_DIR/" || log_warning "Nessun file container trovato o copiato."
    
    # Ricarica systemd
    systemctl --user daemon-reload
    systemctl --user reset-failed # Resetta gli stati di fallimento per un riavvio pulito
    
    log_success "Quadlets installati in $SYSTEMD_USER_DIR"
}

# Rimuove i quadlets
uninstall_quadlets() {
    log_info "Disabilitazione e rimozione quadlets SDP.PW..."
    
    # Ferma e disabilita tutti i servizi e le reti gestite
    local units=$(systemctl --user list-unit-files --no-pager --full --no-legend | grep -E "(sdp[-_]pw[-_].*|sdp[-_].*)\.(service|network)" | awk '{print $1}')
    
    if [ -n "$units" ]; then
        log_info "Disabilitazione dei seguenti servizi/reti: $units"
        systemctl --user disable $units || true
        log_info "Arresto dei seguenti servizi/reti: $units"
        systemctl --user stop $units || true
    else
        log_warning "Nessun servizio o rete SDP.PW trovato da disabilitare/fermare."
    fi

    # Rimuove i file dei quadlets
    log_info "Rimozione file quadlet da $SYSTEMD_USER_DIR..."
    rm -f "$SYSTEMD_USER_DIR"/sdp-pw-*.{container,network}
    rm -f "$SYSTEMD_USER_DIR"/sdp_pw_*.{container,network} 
    
    # Ricarica systemd
    systemctl --user daemon-reload
    systemctl --user reset-failed
    
    log_success "Quadlets disabilitati e rimossi con successo."
}

# Avvia i servizi
start_services() {
    log_info "Avvio servizi SDP.PW..."
    
    # Avvia in ordine di dipendenza
    systemctl --user start sdp-pw-postgres
    systemctl --user start sdp-pw-rabbitmq
    systemctl --user start sdp-pw-keycloak
    systemctl --user start sdp-pw-gateway
    systemctl --user start sdp-pw-alerts-svc
    systemctl --user start sdp-pw-quality-svc
    systemctl --user start sdp-pw-prometheus
    systemctl --user start sdp-pw-grafana
    systemctl --user start sdp-pw-alertmanager
    systemctl --user start sdp-pw-cadvisor
    systemctl --user start sdp-pw-node-exporter
    
    log_success "Servizi avviati"
}

# Ferma i servizi
stop_services() {
    log_info "Arresto servizi SDP.PW..."
    
    # Ferma in ordine inverso
    systemctl --user stop sdp-pw-node-exporter || true
    systemctl --user stop sdp-pw-cadvisor || true
    systemctl --user stop sdp-pw-alertmanager || true
    systemctl --user stop sdp-pw-grafana || true
    systemctl --user stop sdp-pw-prometheus || true
    systemctl --user stop sdp-pw-quality-svc || true
    systemctl --user stop sdp-pw-alerts-svc || true
    systemctl --user stop sdp-pw-gateway || true
    systemctl --user stop sdp-pw-keycloak || true
    systemctl --user stop sdp-pw-rabbitmq || true
    systemctl --user stop sdp-pw-postgres || true
    
    log_success "Servizi fermati"
}

# Riavvia i servizi
restart_services() {
    log_info "Riavvio servizi SDP.PW..."
    stop_services
    sleep 2
    start_services
}

# Mostra stato dei servizi
show_status() {
    log_info "Stato servizi SDP.PW:"
    echo ""
    
    # Lista servizi
    systemctl --user list-units --type=service --no-pager | grep sdp-pw || true
    systemctl --user list-units --type=service --no-pager | grep sdp-sensors || true
    systemctl --user list-units --type=service --no-pager | grep sdp-gateway || true
    
    echo ""
    log_info "Endpoint disponibili:"
    echo "  Gateway:        https://sdp.pw:8000"
    echo "  Keycloak:       https://sdp.pw:8443"
    echo "  RabbitMQ UI:    https://sdp.pw:15671"
    echo "  PostgreSQL:     sdp.pw:5432"
}

# Mostra log dei servizi
show_logs() {
    local service="$1"
    
    if [ -n "$service" ]; then
        log_info "Log servizio $service:"
        journalctl --user -u "sdp-pw-$service" -f
    else
        log_info "Log tutti i servizi SDP.PW:"
        journalctl --user -u "sdp-pw-*" -f
    fi
}

# Abilita i servizi all'avvio
enable_services() {
    log_info "Abilitazione servizi all'avvio..."
    
    systemctl --user enable sdp-pw-network
    systemctl --user enable sdp-pw-postgres
    systemctl --user enable sdp-pw-rabbitmq
    systemctl --user enable sdp-pw-keycloak
    systemctl --user enable sdp-pw-gateway
    systemctl --user enable sdp-pw-alerts-svc
    systemctl --user enable sdp-pw-quality-svc
    systemctl --user enable sdp-pw-prometheus
    systemctl --user enable sdp-pw-grafana
    systemctl --user enable sdp-pw-alertmanager
    systemctl --user enable sdp-pw-cadvisor
    systemctl --user enable sdp-pw-node-exporter
    
    log_success "Servizi abilitati all'avvio"
}

# Disabilita i servizi all'avvio
disable_services() {
    log_info "Disabilitazione servizi all'avvio..."
    
    systemctl --user disable sdp-pw-node-exporter || true
    systemctl --user disable sdp-pw-cadvisor || true
    systemctl --user disable sdp-pw-alertmanager || true
    systemctl --user disable sdp-pw-grafana || true
    systemctl --user disable sdp-pw-prometheus || true
    systemctl --user disable sdp-pw-quality-svc || true
    systemctl --user disable sdp-pw-alerts-svc || true
    systemctl --user disable sdp-pw-gateway || true
    systemctl --user disable sdp-pw-keycloak || true
    systemctl --user disable sdp-pw-rabbitmq || true
    systemctl --user disable sdp-pw-postgres || true
    systemctl --user disable sdp-pw-network || true
    
    log_success "Servizi disabilitati all'avvio"
}

# Compila le immagini Podman
build_images() {
    log_info "Compilazione immagini Podman..."
    
    # Compila RabbitMQ
    log_info "Compilazione RabbitMQ..."
    podman build -t sdp.pw/rabbitmq:latest "$PROJECT_ROOT/services/rabbitmq/"
    
    # Compila Postgres
    log_info "Compilazione Postgres..."
    podman build -t sdp.pw/postgres:latest "$PROJECT_ROOT/services/postgres/"
    
    # Compila Keycloak
    log_info "Compilazione Keycloak..."
    podman build -t sdp.pw/keycloak:latest "$PROJECT_ROOT/services/keycloak/"
    
    # Compila Gateway
    log_info "Compilazione Gateway..."
    podman build -t sdp.pw/gateway:latest "$PROJECT_ROOT/services/gateway/"
    
    # Compila Quality Service
    log_info "Compilazione Quality Service..."
    podman build -t sdp.pw/quality-svc:latest "$PROJECT_ROOT/services/quality-svc/"
    
    # Compila Alerts Service
    log_info "Compilazione Alerts Service..."
    podman build -t sdp.pw/alerts-svc:latest "$PROJECT_ROOT/services/alerts-svc/"
    
    # Compila PostgreSQL Exporter
    log_info "Compilazione PostgreSQL Exporter..."
    podman build -t sdp.pw/postgres-exporter:latest "$PROJECT_ROOT/services/postgres-exporter/"
    
    # Compila RabbitMQ Exporter
    log_info "Compilazione RabbitMQ Exporter..."
    podman build -t sdp.pw/rabbitmq-exporter:latest "$PROJECT_ROOT/services/rabbitmq-exporter/"
    
    log_info "Rinominazione immagini a sdp.pw/..."
    USE_SDP_PW_REGISTRY=true "$PROJECT_ROOT/scripts/fix-image-names.sh"
    
    log_success "Immagini compilate"
}

# Pulisce container e immagini
clean_all() {
    log_info "Pulizia container, immagini e file systemd..."
    
    log_info "Arresto e rimozione di tutti i container Podman (sdp-pw-*)..."
    # Stop containers first so networks can be removed
    podman ps -a --format "{{.Names}}" | grep "^sdp-pw-" | xargs -r podman stop -t 0
    podman ps -a --format "{{.Names}}" | grep "^sdp-pw-" | xargs -r podman rm -f
    
    # Rimuove e disabilita i quadlets da systemd (ora che i container sono andati, le reti si possono fermare)
    uninstall_quadlets
    
    log_info "Rimozione immagini Podman (sdp.pw/*)..."
    podman images --format "{{.Repository}}:{{.Tag}}" | grep "^sdp.pw/" | xargs -r podman rmi -f
    
    # Pulisce volumi associati al progetto
    log_info "Pulizia volumi Podman (sdp-pw-*)..."
    podman volume ls --format "{{.Name}}" | grep "^sdp-pw-" | xargs -r podman volume rm -f
    
    # Pulizia extra reti orfane
    log_info "Pulizia eventuali reti orfane..."
    podman network rm sdp-infrastructure sdp-services sdp-sensors sdp_pw_infrastructure sdp_pw_services sdp_pw_sensors 2>/dev/null || true
    
    log_success "Pulizia completata"
}

# Main
case "${1:-help}" in
    install)
        install_quadlets
        ;;
    uninstall)
        uninstall_quadlets
        ;;
    start)
        start_services
        ;;
    stop)
        stop_services
        ;;
    restart)
        restart_services
        ;;
    status)
        show_status
        ;;
    logs)
        show_logs "$2"
        ;;
    enable)
        enable_services
        ;;
    disable)
        disable_services
        ;;
    build)
        build_images
        ;;
    clean)
        clean_all
        ;;
    help|--help|-h)
        show_help
        ;;
    *)
        log_error "Comando sconosciuto: $1"
        echo ""
        show_help
        exit 1
        ;;
esac

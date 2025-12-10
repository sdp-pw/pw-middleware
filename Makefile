# Makefile per SDP.PW Middleware
# Gestisce tutti i servizi del middleware asincrono sicuro

.PHONY: help build up down logs clean status restart purge-orphans

# Variabili
COMPOSE_FILE = podman-compose.yml
PROJECT_NAME = sdp_pw

# Target di default
help:
	@echo "Comandi disponibili per SDP.PW Middleware:"
	@echo ""
	@echo "  build              - Compila tutte le immagini Podman"
	@echo "  up                 - Avvia tutti i servizi"
	@echo "  down               - Ferma tutti i servizi"
	@echo "  restart            - Riavvia tutti i servizi"
	@echo "  logs               - Mostra log di tutti i servizi"
	@echo "  logs-<service>     - Mostra log di un servizio specifico"
	@echo "  status             - Mostra stato di tutti i servizi"
	@echo "  clean              - Pulisce container e volumi (preserva immagini sdp.pw/*)"
	@echo "  clean-all          - Pulisce tutto incluso immagini buildate"
	@echo "  clean-volumes      - Pulisce solo i volumi"
	@echo "  clean-images       - Pulisce immagini non utilizzate (preserva sdp.pw/*)"
	@echo "  clean-images-all   - Pulisce tutte le immagini incluso sdp.pw/*"
	@echo "  purge-orphans      - Rimuove immagini orfane (tag <none>)"
	@echo ""
	@echo "  build-<service>    - Compila immagine di un servizio specifico"
	@echo "  up-<service>       - Avvia un servizio specifico"
	@echo "  down-<service>     - Ferma un servizio specifico"
	@echo "  rm-<service>       - Elimina un container specifico (ferma e rimuove)"
	@echo "  restart-<service>  - Riavvia un servizio specifico"
	@echo ""
	@echo "  setup              - Setup iniziale (build + up)"
	@echo "  test               - Esegue test di integrazione"
	@echo "  monitor            - Apre dashboard di monitoring"
	@echo ""
	@echo "  install-quadlets   - Installa services-quadlets systemd"
	@echo "  start-quadlets     - Avvia servizi con services-quadlets (3 reti)"
	@echo "  stop-quadlets      - Ferma servizi con services-quadlets"
	@echo "  status-quadlets    - Mostra stato servizi con services-quadlets"
	@echo "  logs-quadlets      - Mostra log servizi con services-quadlets"
	@echo "  enable-quadlets    - Abilita servizi all'avvio"
	@echo "  disable-quadlets   - Disabilita servizi all'avvio"
	@echo "  build-quadlets     - Compila immagini per services-quadlets"
	@echo "  clean-quadlets     - Pulisce services-quadlets"
	@echo ""
	@echo "  build-sensors      - Compila immagine sensori"
	@echo "  generate-sensors   - Genera quadlets per tutti i sensori"
	@echo "  up-sensors         - Avvia tutti i sensori"
	@echo "  stop-sensors       - Ferma tutti i sensori"
	@echo "  restart-sensors    - Riavvia tutti i sensori"
	@echo "  status-sensors     - Mostra stato dei sensori"
	@echo "  logs-sensors       - Mostra log dei sensori"
	@echo ""
	@echo "Servizi disponibili:"
	@echo "  postgres, rabbitmq, keycloak, gateway, quality-svc, alerts-svc, prometheus, grafana"

# ===========================================
# Comandi principali
# ===========================================

# Compila tutte le immagini
# Le immagini <none> create sono layer intermedi normali per build multi-stage
# e vengono mantenute per velocizzare i rebuild successivi
build:
	@echo "Compilazione immagini Podman..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) build
	@echo ""
	@echo "Finito"

# Verifica e configura certificati TLS per gateway
check-gateway-certs:
	@echo "Verifica certificati TLS per gateway..."
	@if [ ! -f config/certs/gateway/server.crt ] || [ ! -f config/certs/gateway/server.key ]; then \
		echo "Certificati gateway non trovati. Generazione certificati..."; \
		cd config/certs && FORCE=1 ./generate.sh || echo "Errore generazione certificati"; \
	fi
	@echo "Certificati gateway verificati"

# Avvia tutti i servizi
up: check-gateway-certs
	@echo "Avvio servizi SDP.PW Middleware..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) up -d --build
	@echo "Servizi avviati. Verifica con: make status"
	@echo ""
	@echo "Verifica HTTPS gateway:"
	@echo "  curl -k https://localhost:8000/health"

# Ferma tutti i servizi
down:
	@echo "Arresto servizi SDP.PW Middleware..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) down

# Riavvia tutti i servizi
restart: down up

# Mostra log di tutti i servizi
logs:
	@echo "Log di tutti i servizi..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) logs -f

# Mostra stato di tutti i servizi
status:
	@echo "Stato servizi SDP.PW Middleware:"
	@echo ""
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) ps
	@echo ""
	@echo "Endpoint disponibili:"
	@echo "Gateway:        https://localhost:8000 (HTTP fallback: http://localhost:8000)"
	@echo "Keycloak:       https://localhost:8443"
	@echo "RabbitMQ UI:    http://localhost:15672"
	@echo "Prometheus:     http://localhost:9090"
	@echo "Grafana:        http://localhost:3000"
	@echo "PostgreSQL:     localhost:5432"

# ===========================================
# Comandi per servizi specifici
# ===========================================

# Compila immagine di un servizio specifico
build-%:
	@echo "Compilazione immagine $*..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) build $*

# Avvia un servizio specifico
up-%:
	@echo "Avvio servizio $*..."
	@CONTAINER_NAME="sdp-pw-$*"; \
	# Se il container esiste già (anche fermo), rimuovilo prima di ricrearlo
	if podman ps -a --format "{{.Names}}" | grep -q "^$$CONTAINER_NAME$$"; then \
		echo "Container $$CONTAINER_NAME già esistente, rimozione..."; \
		podman stop $$CONTAINER_NAME 2>/dev/null || true; \
		podman rm -f $$CONTAINER_NAME 2>/dev/null || true; \
	fi; \
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) up -d $*

# Ferma un servizio specifico
down-%:
	@echo "Arresto servizio $*..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) stop $*

# Elimina un container specifico (ferma e rimuove)
rm-%:
	@echo "Eliminazione container $*..."
	@CONTAINER_NAME="sdp-pw-$*"; \
	if podman ps -a --format "{{.Names}}" | grep -q "^$$CONTAINER_NAME$$"; then \
		echo "Fermo container $$CONTAINER_NAME..."; \
		podman stop $$CONTAINER_NAME 2>/dev/null || true; \
		echo "Rimozione container $$CONTAINER_NAME..."; \
		podman rm -f $$CONTAINER_NAME 2>/dev/null || true; \
		echo "✓ Container $$CONTAINER_NAME eliminato"; \
	else \
		echo "Container $$CONTAINER_NAME non trovato"; \
	fi; \
	# Verifica che il container sia stato rimosso
	if podman ps -a --format "{{.Names}}" | grep -q "^$$CONTAINER_NAME$$"; then \
		echo "⚠ ATTENZIONE: Container $$CONTAINER_NAME ancora presente, tentativo forzato..."; \
		podman rm -f $$CONTAINER_NAME --force 2>/dev/null || true; \
	fi

# Riavvia un servizio specifico
restart-%: down-% up-%

# Mostra log di un servizio specifico
logs-%:
	@echo "Log servizio $*..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) logs -f $*

# ===========================================
# Comandi di utilità
# ===========================================

# Setup iniziale
setup: build up
	@echo "Setup completato!"
	@echo "Verifica stato: make status"
	@echo "Apri dashboard: make monitor"

# Crea marker per Keycloak dopo primo avvio (per abilitare --optimized)
mark-keycloak-ready:
	@echo "Creazione marker per Keycloak..."
	@./scripts/mark-keycloak-ready.sh || echo "WARNING: Impossibile creare marker. Keycloak potrebbe non essere ancora pronto."

# Test di integrazione
test:
	@echo "Esecuzione test di integrazione..."
	@echo "Test Gateway..."
	@curl -f -k https://localhost:8000/health || curl -f http://localhost:8000/health || echo "Gateway non risponde"
	@echo "Test Keycloak..."
	@curl -f http://sdp.pw:8080/health/ready || echo "Keycloak non risponde"
	@echo "Test RabbitMQ..."
	@curl -f http://sdp.pw:15672/api/overview || echo "RabbitMQ non risponde"
	@echo "Test Prometheus..."
	@curl -f http://sdp.pw:9090/-/healthy || echo "Prometheus non risponde"
	@echo "Test Grafana..."
	@curl -f http://sdp.pw:3000/api/health || echo "Grafana non risponde"

# Apre dashboard di monitoring
monitor:
	@echo "Apertura dashboard di monitoring..."
	@echo "Grafana: http://sdp.pw:3000 (admin/admin)"
	@echo "Prometheus: http://sdp.pw:9090"
	@echo "RabbitMQ: http://sdp.pw:15672 (admin/admin)"
	@echo "Keycloak: http://sdp.pw:8080 (admin/admin)"

# ===========================================
# Comandi di pulizia
# ===========================================

# Pulisce tutto (preserva immagini sdp.pw/*)
clean:
	@echo "Pulizia completa (preservando immagini buildate)..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) down -v
	@echo "Pulizia container e volumi completata"
	@echo "Per pulizia completa delle immagini usa: make clean-all"

# Pulisce tutto incluso le immagini buildate
clean-all:
	@echo "Pulizia completa incluso immagini..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) down -v
	# Pulizia dei sensori
	$(MAKE) -C sensors clean
	# Rimuove TUTTE le immagini non in uso (compresi tag sdp.pw/*)
	podman system prune -a -f
	# Forza anche la rimozione di eventuali immagini rimaste (inclusi dangling e specifiche persistenti)
	podman image prune -a -f || true
	podman rmi docker.io/kbudde/rabbitmq-exporter:latest 2>/dev/null || true
	@echo "Pulizia completa terminata"

# Pulisce solo i volumi
clean-volumes:
	@echo "Pulizia volumi..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) down -v
	@echo "Volumi puliti"

# Pulisce solo le immagini non utilizzate (preserva immagini sdp.pw/*)
clean-images:
	@echo "Pulizia immagini non utilizzate (preservando immagini sdp.pw/*)..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) down
	@echo "Rimozione immagini dangling (non utilizzate)..."
	@podman image prune -f --filter "dangling=true" || true
	@echo "Immagini sdp.pw/* preservate per sviluppo rapido"
	@echo "Per rimuovere anche immagini sdp.pw/* usa: make clean-images-all"

# Pulisce anche le immagini sdp.pw/*
clean-images-all:
	@echo "Pulizia completa immagini..."
	podman-compose -f $(COMPOSE_FILE) -p $(PROJECT_NAME) down
	podman image prune -f
	@echo "Tutte le immagini pulite"

# Rimuove immagini orfane (tag <none>)
# NOTA: Queste immagini vengono ricreate al prossimo make build perché sono
# layer intermedi necessari per i build multi-stage. Rimuoverle rallenta i rebuild.
purge-orphans:
	@echo "Rimozione immagini orfane (tag <none>)..."
	@echo "ATTENZIONE: Queste immagini verranno ricreate al prossimo make build"
	@echo "perché sono layer intermedi necessari per i build multi-stage."
	@echo ""
	@ORPHANS=$$(podman images -f "dangling=true" -q); \
	if [ -z "$$ORPHANS" ]; then \
		echo "Nessuna immagine orfana trovata"; \
	else \
		echo "Immagini orfane trovate:"; \
		podman images -f "dangling=true"; \
		echo ""; \
		read -p "Vuoi rimuoverle comunque? (y/N): " -n 1 -r; \
		echo; \
		if [[ $$REPLY =~ ^[Yy]$$ ]]; then \
			podman rmi $$ORPHANS 2>/dev/null || true; \
			echo "Immagini orfane rimosse"; \
			echo "NOTA: Verranno ricreate al prossimo make build"; \
		else \
			echo "Operazione annullata"; \
		fi \
	fi

# ===========================================
# Comandi di sviluppo
# ===========================================

# Avvia solo i servizi di base
dev-base: up-postgres up-rabbitmq up-keycloak
	@echo "Servizi di base avviati per sviluppo"

# Avvia servizi di monitoring
dev-monitor: up-prometheus up-grafana
	@echo "Servizi di monitoring avviati"

# Avvia servizi di applicazione
dev-app: up-gateway up-quality-svc up-alerts-svc
	@echo "Servizi di applicazione avviati"

# ===========================================
# Comandi di debug
# ===========================================

# Debug connessioni
debug-connections:
	@echo "Debug connessioni..."
	@echo "PostgreSQL:"
	@podman exec sdp-pw-postgres pg_isready -U postgres || echo "PostgreSQL non connesso"
	@echo "RabbitMQ:"
	@podman exec sdp-pw-rabbitmq rabbitmq-diagnostics ping || echo "RabbitMQ non connesso"
	@echo "Keycloak:"
	@curl -f http://sdp.pw:8080/health/ready || echo "Keycloak non connesso"

# Debug logs
debug-logs:
	@echo "Debug logs recenti..."
	@echo "=== Gateway ==="
	@podman logs sdp-pw-gateway --tail 10
	@echo "=== Quality Service ==="
	@podman logs sdp-pw-quality-svc --tail 10
	@echo "=== Alerts Service ==="
	@podman logs sdp-pw-alerts-svc --tail 10

# ===========================================
# Comandi per Services-Quadlets (systemd)
# ===========================================

# Installa services-quadlets
install-quadlets:
	@echo "Installazione services-quadlets..."
	./scripts/manage-quadlets.sh install

# Rimuove services-quadlets
uninstall-quadlets:
	@echo "Rimozione services-quadlets..."
	./scripts/manage-quadlets.sh uninstall

# Avvia servizi con services-quadlets
start-quadlets:
	@echo "Avvio servizi con services-quadlets..."
	./scripts/manage-quadlets.sh start

# Ferma servizi con services-quadlets
stop-quadlets:
	@echo "Arresto servizi con services-quadlets..."
	./scripts/manage-quadlets.sh stop

# Riavvia servizi con services-quadlets
restart-quadlets:
	@echo "Riavvio servizi con services-quadlets..."
	./scripts/manage-quadlets.sh restart

# Mostra stato servizi con services-quadlets
status-quadlets:
	@echo "Stato servizi con services-quadlets..."
	./scripts/manage-quadlets.sh status

# Mostra log servizi con services-quadlets
logs-quadlets:
	@echo "Log servizi con services-quadlets..."
	./scripts/manage-quadlets.sh logs

# Abilita servizi all'avvio
enable-quadlets:
	@echo "Abilitazione servizi all'avvio..."
	./scripts/manage-quadlets.sh enable

# Disabilita servizi all'avvio
disable-quadlets:
	@echo "Disabilitazione servizi all'avvio..."
	./scripts/manage-quadlets.sh disable

# Compila immagini per services-quadlets
build-quadlets:
	@echo "Compilazione immagini per services-quadlets..."
	./scripts/manage-quadlets.sh build

# Pulisce services-quadlets
clean-quadlets:
	@echo "Pulizia services-quadlets..."
	./scripts/manage-quadlets.sh clean

# ===========================================
# Comandi di backup
# ===========================================

# Backup database
backup-db:
	@echo "Backup database..."
	@mkdir -p backups
	podman exec sdp-pw-postgres pg_dump -U postgres sdp_pw > backups/sdp_pw_$(shell date +%Y%m%d_%H%M%S).sql
	@echo "Backup completato in backups/"

# Restore database
restore-db:
	@echo "Restore database..."
	@ls -la backups/
	@echo "Inserisci il nome del file di backup:"
	@read file; podman exec -i sdp-pw-postgres psql -U postgres sdp_pw < backups/$$file
	@echo "Restore completato"

# ===========================================
# Comandi per Sensori
# ===========================================

# Compila immagine sensori
build-sensors:
	@echo "Compilazione immagine sensori..."
	@cd sensors && make build
	@echo "Immagine sensori creata"

# Genera quadlets per tutti i sensori dalla configurazione
generate-sensors:
	@echo "Generazione quadlets per sensori..."
	@cd sensors && make generate-quadlets
	@echo "Quadlets generati in sensors/quadlets/"

# Avvia tutti i sensori
up-sensors: generate-sensors
	@echo "Avvio tutti i sensori..."
	@cd sensors && ./scripts/generate-quadlets.sh start config/sensors-config.yaml
	@echo "Sensori avviati"

# Ferma tutti i sensori
stop-sensors:
	@echo "Arresto tutti i sensori..."
	@cd sensors && ./scripts/generate-quadlets.sh stop config/sensors-config.yaml 2>/dev/null || true
	@echo "Sensori fermati"

# Riavvia tutti i sensori
restart-sensors: stop-sensors up-sensors

# Mostra stato dei sensori
status-sensors:
	@echo "Stato sensori:"
	@echo ""
	@echo "Container attivi:"
	@podman ps --filter "name=sensor-" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}" 2>/dev/null || echo "Nessun container sensore trovato"
	@echo ""
	@echo "Servizi systemd:"
	@systemctl --user list-units --type=service --no-pager --no-legend | grep "sensor-" || echo "Nessun servizio sensore trovato"
	@echo ""
	@ACTIVE=$$(podman ps --filter "name=sensor-" --format "{{.Names}}" 2>/dev/null | wc -l); \
	echo "Sensori attivi: $$ACTIVE"

# Mostra log dei sensori
logs-sensors:
	@echo "Log sensori (ultimi 20 righe per sensore):"
	@for container in $$(podman ps --filter "name=sensor-" --format "{{.Names}}" 2>/dev/null); do \
		echo ""; \
		echo "=== $$container ==="; \
		podman logs $$container --tail 20 2>/dev/null || echo "Nessun log disponibile"; \
	done
	@if [ -z "$$(podman ps --filter "name=sensor-" --format "{{.Names}}" 2>/dev/null)" ]; then \
		echo "Nessun sensore attivo"; \
	fi

# Mostra log di un sensore specifico
logs-sensor-%:
	@echo "Log sensore $*:"
	@podman logs sensor-$* --tail 50 -f 2>/dev/null || echo "Sensore $* non trovato o non in esecuzione"

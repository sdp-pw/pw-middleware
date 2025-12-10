# Makefile per sdp.pw::sensors

.PHONY: build clean clean-containers clean-services run help generate-quadlets

# Variabili
BINARY_NAME=sensors-sim
CONTAINER_TAG=sensors:latest
CONFIG_PATH=config/sensors-config.yaml

# Target di default
help:
	@echo "Comandi disponibili:"
	@echo "  build              - Costruisce il container sensore Python"
	@echo "  generate-quadlets  - Genera quadlets per tutti i sensori dalla configurazione"
	@echo "  clean              - Pulisce file temporanei, quadlets, container e immagini"
	@echo "  clean-containers   - Pulisce solo i container sensori (mantiene immagine)"
	@echo "  clean-services     - Pulisce solo i servizi systemd (mantiene quadlets e immagine)"
	@echo "  run-sensor         - Esegue un singolo sensore (richiede SENSOR_ID e SENSOR_TYPE)"
	@echo "  dev                - Verifica dipendenze e testa localmente"

# Costruisce il container Python
build:
	@echo "Build container Python..."
	@podman build -f Containerfile -t $(CONTAINER_TAG) .

# Pulisce i file temporanei, container e immagini
clean:
	@echo "Pulizia file temporanei..."
	@rm -rf build/
	@rm -f src/sensors 2>/dev/null || true
	@rm -f src/$(BINARY_NAME) 2>/dev/null || true
	@echo "Pulizia servizi systemd..."
	@for service in $$(systemctl --user list-units --type=service --no-pager --no-legend | grep "sensor-" | awk '{print $$1}'); do \
		echo "Fermando e disabilitando $$service..."; \
		systemctl --user stop $$service 2>/dev/null || true; \
		systemctl --user disable $$service 2>/dev/null || true; \
	done
	@echo "Pulizia quadlets generati..."
	@rm -f *.container
	@rm -f manage-sensors.sh
	@rm -rf quadlets/
	@echo "Pulizia container podman..."
	@podman rm -f $$(podman ps -a --filter "name=sensor-" --format "{{.Names}}" 2>/dev/null) 2>/dev/null || true
	@echo "Pulizia immagini podman..."
	@podman rmi -f $(CONTAINER_TAG) 2>/dev/null || true
	@echo "Ricarica systemd..."
	@systemctl --user daemon-reload 2>/dev/null || true
	@echo "Pulizia completata"

# Pulisce solo i container sensori (mantiene immagine)
clean-containers:
	@echo "Pulizia container sensori..."
	@podman rm -f $(shell podman ps -a --filter "name=sensor-" --format "{{.Names}}" 2>/dev/null) 2>/dev/null || true
	@echo "Container sensori puliti"

# Pulisce solo i servizi systemd (mantiene quadlets e immagine)
clean-services:
	@echo "Pulizia servizi systemd..."
	@for service in $$(systemctl --user list-units --type=service --no-pager --no-legend | grep "sensor-" | awk '{print $$1}'); do \
		echo "Fermando e disabilitando $$service..."; \
		systemctl --user stop $$service 2>/dev/null || true; \
		systemctl --user disable $$service 2>/dev/null || true; \
	done
	@systemctl --user daemon-reload 2>/dev/null || true
	@echo "Servizi systemd puliti"

# Genera quadlets per tutti i sensori dalla configurazione
generate-quadlets:
	@echo "Generazione quadlets per sensori dalla configurazione..."
	@./scripts/generate-quadlets.sh generate $(CONFIG_PATH)

# Esegue un singolo sensore
run-sensor: build
	@if [ -z "$(SENSOR_ID)" ] || [ -z "$(SENSOR_TYPE)" ]; then \
		echo "SENSOR_ID e SENSOR_TYPE sono obbligatori"; \
		echo "Uso: make run-sensor SENSOR_ID=TEMP-001 SENSOR_TYPE=telemetry"; \
		exit 1; \
	fi
	@echo "Esecuzione sensore $(SENSOR_ID) ($(SENSOR_TYPE))..."
	@podman run --rm -it \
		-v $(PWD)/$(CONFIG_PATH):/app/config/sensors-config.yaml:ro \
		-v $(PWD)/../config/certs:/certs:ro \
		$(CONTAINER_TAG) --sensor-id=$(SENSOR_ID) --sensor-type=$(SENSOR_TYPE) --config=/app/config/sensors-config.yaml

# Esegue un singolo sensore direttamente (senza container)
run-direct: dev
	@if [ -z "$(SENSOR_ID)" ] || [ -z "$(SENSOR_TYPE)" ]; then \
		echo "SENSOR_ID e SENSOR_TYPE sono obbligatori"; \
		echo "Uso: make run-direct SENSOR_ID=TEMP-001 SENSOR_TYPE=telemetry"; \
		exit 1; \
	fi
	@echo "Esecuzione diretta sensore $(SENSOR_ID) ($(SENSOR_TYPE))..."
	@python3 main.py --sensor-id=$(SENSOR_ID) --sensor-type=$(SENSOR_TYPE) --config=$(CONFIG_PATH)

# Esegue un sensore in modalità solo log (senza RabbitMQ/Keycloak)
run-log: dev
	@if [ -z "$(SENSOR_ID)" ] || [ -z "$(SENSOR_TYPE)" ]; then \
		echo "SENSOR_ID e SENSOR_TYPE sono obbligatori"; \
		echo "Uso: make run-log SENSOR_ID=TEMP-001 SENSOR_TYPE=telemetry"; \
		exit 1; \
	fi
	@echo "Esecuzione sensore $(SENSOR_ID) ($(SENSOR_TYPE)) in modalità solo log..."
	@python3 main.py --sensor-id=$(SENSOR_ID) --sensor-type=$(SENSOR_TYPE) --config=config/sensors-minimal.yaml

# Sviluppo locale (verifica dipendenze e testa senza container)
dev:
	@echo "Sviluppo locale..."
	@python3 --version || (echo "Python 3 non trovato" && exit 1)
	@python3 -m pip install -q -r requirements.txt || echo "Errore installazione dipendenze"
	@echo "Dipendenze verificate"
	@echo "Per eseguire: python3 main.py --config $(CONFIG_PATH) --sensor-id=SENSOR-ID --sensor-type=telemetry"

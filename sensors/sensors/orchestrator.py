"""Orchestrator per gestire tutti i sensori."""
import logging
import signal
import sys
import time
from pathlib import Path
from typing import List, Optional

import yaml

from .types import (
    Config,
    GlobalConfig,
    HTTPConfig,
    KeycloakConfig,
    QualityConfig,
    SensorConfig,
    SensorType,
    AlarmLevel,
)
from .http_client import HTTPClient
from .jwt_client import JWTClient
from .keycloak import KeycloakClient
from .telemetry import TelemetrySensor
from .quality import QualitySensor

logger = logging.getLogger(__name__)


class Orchestrator:
    """Gestisce tutti i sensori."""

    def __init__(self):
        """Crea un nuovo orchestrator."""
        self.config: Optional[Config] = None
        self.telemetry_sensors: List[TelemetrySensor] = []
        self.quality_sensors: List[QualitySensor] = []
        self.http_client: Optional[HTTPClient] = None
        self.jwt_client: Optional[JWTClient] = None
        self.keycloak_client: Optional[KeycloakClient] = None
        self.running = False
        self._stop_requested = False

    def load_config(self, config_path: str) -> None:
        """Carica la configurazione da file.

        Args:
            config_path: Percorso al file di configurazione YAML

        Raises:
            Exception: Se il caricamento fallisce
        """
        logger.info(f"Caricamento configurazione da: {config_path}")

        try:
            with open(config_path, "r") as f:
                data = yaml.safe_load(f)
        except Exception as e:
            raise Exception(f"Errore lettura file configurazione: {e}")

        # Parse configurazione
        try:
            self.config = self._parse_config(data)
        except Exception as e:
            raise Exception(f"Errore parsing configurazione: {e}")

        logger.info(
            f"Configurazione caricata: {len(self.config.sensors['telemetry'])} sensori telemetria, "
            f"{len(self.config.sensors['quality'])} stazioni qualità"
        )

        # Inizializza client HTTP e JWT (obbligatori)
        self._init_http_client()
        self._init_jwt_client()

        # Inizializza Keycloak (opzionale)
        self._init_keycloak()

    def _parse_config(self, data: dict) -> Config:
        """Parse la configurazione YAML in strutture dati.

        Args:
            data: Dati YAML caricati

        Returns:
            Configurazione parsata
        """
        global_cfg = data["global"]
        http_cfg = global_cfg["http"]
        keycloak_cfg = global_cfg["keycloak"]

        # Parse sensori telemetria
        telemetry_configs = []
        for sensor_data in data["sensors"]["telemetry"]:
            telemetry_configs.append(
                SensorConfig(
                    id=sensor_data["id"],
                    type=SensorType(sensor_data["type"]),
                    line_id=sensor_data["line_id"],
                    station_id=sensor_data["station_id"],
                    interval_seconds=sensor_data["interval_seconds"],
                    base_value=sensor_data["base_value"],
                    noise_level=sensor_data["noise_level"],
                    trend_range=tuple(sensor_data["trend_range"]),
                    unit=sensor_data["unit"],
                    normal_range=tuple(sensor_data["normal_range"]),
                    warning_range=tuple(sensor_data["warning_range"]),
                    critical_range=tuple(sensor_data["critical_range"]),
                    alarm_enabled=sensor_data.get("alarm_enabled", False),
                )
            )

        # Parse stazioni qualità
        quality_configs = []
        for quality_data in data["sensors"]["quality"]:
            quality_configs.append(
                QualityConfig(
                    id=quality_data["id"],
                    line_id=quality_data["line_id"],
                    station_id=quality_data["station_id"],
                    interval_seconds=quality_data["interval_seconds"],
                    nc_probability=quality_data["nc_probability"],
                    nc_codes=quality_data["nc_codes"],
                    severities=quality_data["severities"],
                )
            )

        http_gateway_url = http_cfg.get("gateway_url") or global_cfg.get("gateway_url", "")
        if not http_gateway_url:
            raise Exception("HTTP Gateway non configurato")

        return Config(
            sensors={
                "telemetry": telemetry_configs,
                "quality": quality_configs,
            },
            global_config=GlobalConfig(
                gateway_url=global_cfg.get("gateway_url", ""),
                jwt_token=global_cfg.get("jwt_token", ""),
                simulation_duration_minutes=global_cfg.get("simulation_duration_minutes", 60),
                log_level=global_cfg.get("log_level", "INFO"),
                network_name=global_cfg.get("network_name", ""),
                http=HTTPConfig(
                    gateway_url=http_gateway_url,
                    timeout_seconds=http_cfg.get("timeout_seconds", 30),
                    retry_count=http_cfg.get("retry_count", 3),
                    use_jwt=http_cfg.get("use_jwt", False),
                    verify_tls=http_cfg.get("verify_tls", True),
                    ca_cert=http_cfg.get("ca_cert"),
                ),
                keycloak=KeycloakConfig(
                    base_url=keycloak_cfg.get("base_url", ""),
                    realm=keycloak_cfg.get("realm", ""),
                    client_id=keycloak_cfg.get("client_id", ""),
                    client_secret=keycloak_cfg.get("client_secret", ""),
                    client_secret_file=keycloak_cfg.get("client_secret_file"),
                    audience=keycloak_cfg.get("audience", ""),
                    verify_tls=keycloak_cfg.get("verify_tls", True),
                    ca_cert=keycloak_cfg.get("ca_cert"),
                ),
            ),
        )

    def _init_http_client(self) -> None:
        """Inizializza il client HTTP per il Gateway."""
        if not self.config:
            return

        if not self.config.global_config.http.gateway_url:
            logger.error("HTTP Gateway non configurato - OBBLIGATORIO")
            raise Exception("HTTP Gateway non configurato")

        http_cfg = self.config.global_config.http
        verify = http_cfg.ca_cert if http_cfg.ca_cert else http_cfg.verify_tls
        client = HTTPClient(
            http_cfg.gateway_url,
            self.config.global_config.jwt_token,
            "gateway-secret-key-123",  # Chiave fissa per HMAC
            verify=verify,
        )

        # Test connessione
        if not client.is_connected():
            logger.error(
                f"Gateway HTTP non raggiungibile: {self.config.global_config.http.gateway_url}"
            )
            raise Exception(
                f"Gateway HTTP non raggiungibile: {self.config.global_config.http.gateway_url}"
            )

        self.http_client = client
        logger.info(
            f"HTTP Client inizializzato (Gateway: {self.config.global_config.http.gateway_url})"
        )

    def _init_jwt_client(self) -> None:
        """Inizializza il client JWT per Keycloak."""
        if not self.config:
            return

        keycloak_cfg = self.config.global_config.keycloak
        if not self.config.global_config.http.use_jwt or not keycloak_cfg.base_url:
            logger.warning("JWT non configurato o Keycloak non disponibile")
            return
        verify = keycloak_cfg.ca_cert if keycloak_cfg.ca_cert else keycloak_cfg.verify_tls

        # Usa file secret se disponibile, altrimenti fallback a secret diretto
        if keycloak_cfg.client_secret_file:
            client = JWTClient(
                base_url=keycloak_cfg.base_url,
                realm=keycloak_cfg.realm,
                client_id=keycloak_cfg.client_id,
                client_secret=keycloak_cfg.client_secret,  # Passa anche il secret come fallback
                client_secret_file=keycloak_cfg.client_secret_file,
                audience=keycloak_cfg.audience,
                verify=verify,
            )
            logger.info(f"JWTClient configurato con file secret: {keycloak_cfg.client_secret_file}")
        else:
            client = JWTClient(
                base_url=keycloak_cfg.base_url,
                realm=keycloak_cfg.realm,
                client_id=keycloak_cfg.client_id,
                client_secret=keycloak_cfg.client_secret,
                audience=keycloak_cfg.audience,
                verify=verify,
            )
            logger.info("JWTClient configurato con secret diretto")

        # Test connessione
        if not client.is_connected():
            logger.warning(f"Keycloak non raggiungibile: {keycloak_cfg.base_url}")
            return  # Non bloccare l'esecuzione

        # Prova a ottenere un token
        try:
            client.get_valid_token()
        except Exception as e:
            logger.warning(f"Errore ottenimento token JWT: {e}")
            return  # Non bloccare l'esecuzione

        self.jwt_client = client
        logger.info(f"JWT Client inizializzato (Keycloak: {keycloak_cfg.base_url})")

    def _init_keycloak(self) -> None:
        """Inizializza il client Keycloak."""
        if not self.config:
            return

        if not self.config.global_config.keycloak.base_url:
            logger.warning("Keycloak non configurato, autenticazione disabilitata")
            return

        keycloak_cfg = self.config.global_config.keycloak
        client = KeycloakClient(
            {
                "base_url": keycloak_cfg.base_url,
                "realm": keycloak_cfg.realm,
                "client_id": keycloak_cfg.client_id,
                "client_secret": keycloak_cfg.client_secret,
            }
        )

        # Testa la connessione
        try:
            client.get_access_token()
        except Exception as e:
            logger.warning(f"Errore test connessione Keycloak: {e}")
            return

        self.keycloak_client = client
        logger.info(f"Keycloak inizializzato (realm: {keycloak_cfg.realm})")

    def _create_telemetry_sensors(self) -> None:
        """Crea i sensori di telemetria."""
        if not self.config:
            return

        for config in self.config.sensors["telemetry"]:
            sensor = TelemetrySensor(config)

            # Imposta i client HTTP e JWT (obbligatori)
            if self.http_client:
                sensor.set_http_client(self.http_client)
            else:
                logger.error(f"Client HTTP non disponibile per sensore {config.id}")
                raise Exception("Client HTTP non disponibile")

            if self.jwt_client:
                sensor.set_jwt_client(self.jwt_client)
            else:
                logger.warning(f"Client JWT non disponibile per sensore {config.id}")

            self.telemetry_sensors.append(sensor)
            logger.info(f"Creato sensore telemetria: {config.id} ({config.type})")

    def _create_quality_sensors(self) -> None:
        """Crea i sensori di qualità."""
        if not self.config:
            return

        for config in self.config.sensors["quality"]:
            sensor = QualitySensor(config)

            # Imposta i client HTTP e JWT (obbligatori)
            if self.http_client:
                sensor.set_http_client(self.http_client)
            else:
                logger.error(f"Client HTTP non disponibile per sensore {config.id}")
                raise Exception("Client HTTP non disponibile")

            if self.jwt_client:
                sensor.set_jwt_client(self.jwt_client)
            else:
                logger.warning(f"Client JWT non disponibile per sensore {config.id}")

            self.quality_sensors.append(sensor)
            logger.info(
                f"Creata stazione qualità: {config.id} (NC Prob: {config.nc_probability * 100:.1f}%)"
            )

    def _start_sensors(self) -> None:
        """Avvia tutti i sensori."""
        # Avvia sensori telemetria
        for sensor in self.telemetry_sensors:
            try:
                sensor.start()
            except Exception as e:
                raise Exception(f"Errore avvio sensore {sensor.config.id}: {e}")

        # Avvia sensori qualità
        for sensor in self.quality_sensors:
            try:
                sensor.start()
            except Exception as e:
                raise Exception(f"Errore avvio stazione {sensor.config.id}: {e}")

        self.running = True
        logger.info(
            f"Tutti i sensori avviati: {len(self.telemetry_sensors)} telemetria, "
            f"{len(self.quality_sensors)} qualità"
        )

    def _stop_sensors(self) -> None:
        """Ferma tutti i sensori."""
        logger.info("Arresto di tutti i sensori...")

        # Ferma sensori telemetria
        for sensor in self.telemetry_sensors:
            if sensor.is_running():
                try:
                    sensor.stop()
                except Exception as e:
                    logger.error(f"Errore arresto sensore {sensor.config.id}: {e}")

        # Ferma sensori qualità
        for sensor in self.quality_sensors:
            if sensor.is_running():
                try:
                    sensor.stop()
                except Exception as e:
                    logger.error(f"Errore arresto stazione {sensor.config.id}: {e}")

        self.running = False
        logger.info("Tutti i sensori arrestati")

        # Chiudi connessioni
        if self.keycloak_client:
            self.keycloak_client.close()

    def _setup_signal_handling(self) -> None:
        """Configura la gestione dei segnali."""
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

    def _signal_handler(self, signum, frame):
        """Gestore segnali."""
        logger.info(f"Ricevuto segnale di arresto: {signum}")
        self._stop_requested = True

    def run(self) -> None:
        """Esegue l'orchestrator."""
        if not self.config:
            raise Exception("Configurazione non caricata")

        logger.info("Avvio Simulatore Sensori Industriali")
        logger.info(
            f"⏰ Durata simulazione: {self.config.global_config.simulation_duration_minutes} minuti"
        )

        # Crea sensori
        self._create_telemetry_sensors()
        self._create_quality_sensors()

        # Avvia sensori
        self._start_sensors()

        # Configura gestione segnali
        self._setup_signal_handling()

        # Avvia timer di durata simulazione
        duration = self.config.global_config.simulation_duration_minutes * 60
        start_time = time.time()

        # Attendi stop o timeout
        try:
            while not self._stop_requested:
                elapsed = time.time() - start_time
                if elapsed >= duration:
                    logger.info(
                        f"⏰ Simulazione completata dopo {self.config.global_config.simulation_duration_minutes} minuti"
                    )
                    break
                time.sleep(1)
        except KeyboardInterrupt:
            logger.info("Ricevuto segnale di arresto")

        # Ferma tutti i sensori
        self._stop_sensors()

        logger.info("Simulazione terminata")

    def run_single_sensor(self, sensor_id: str, sensor_type: str) -> None:
        """Esegue un singolo sensore specificato.

        Args:
            sensor_id: ID del sensore
            sensor_type: Tipo sensore ('telemetry' o 'quality')

        Raises:
            Exception: Se il sensore non è trovato o l'avvio fallisce
        """
        if not self.config:
            raise Exception("Configurazione non caricata")

        logger.info(f"Avvio sensore individuale: {sensor_id} ({sensor_type})")

        # Crea sensori
        self._create_telemetry_sensors()
        self._create_quality_sensors()

        # Trova e avvia il sensore specifico
        target_sensor = None
        found = False

        if sensor_type == "telemetry":
            for sensor in self.telemetry_sensors:
                if sensor.config.id == sensor_id:
                    target_sensor = sensor
                    found = True
                    break
        elif sensor_type == "quality":
            for sensor in self.quality_sensors:
                if sensor.config.id == sensor_id:
                    target_sensor = sensor
                    found = True
                    break

        if not found:
            raise Exception(
                f"Sensore {sensor_id} di tipo {sensor_type} non trovato nella configurazione"
            )

        # Avvia il sensore specifico
        try:
            target_sensor.start()
        except Exception as e:
            raise Exception(f"Errore avvio sensore {sensor_id}: {e}")

        self.running = True
        logger.info(f"Sensore {sensor_id} avviato con successo")

        # Configura gestione segnali
        self._setup_signal_handling()

        # Avvia timer di durata simulazione
        duration = self.config.global_config.simulation_duration_minutes * 60
        start_time = time.time()

        # Attendi stop o timeout
        try:
            while not self._stop_requested:
                elapsed = time.time() - start_time
                if elapsed >= duration:
                    logger.info(
                        f"⏰ Simulazione completata dopo {self.config.global_config.simulation_duration_minutes} minuti"
                    )
                    break
                time.sleep(1)
        except KeyboardInterrupt:
            logger.info("Ricevuto segnale di arresto")

        # Ferma il sensore
        try:
            target_sensor.stop()
        except Exception as e:
            logger.error(f"Errore arresto sensore {sensor_id}: {e}")

        self.running = False
        logger.info(f"Sensore {sensor_id} terminato")

    def get_status(self) -> dict:
        """Restituisce lo stato dell'orchestrator.

        Returns:
            Dizionario con lo stato
        """
        telemetry_running = sum(1 for s in self.telemetry_sensors if s.is_running())
        quality_running = sum(1 for s in self.quality_sensors if s.is_running())

        return {
            "running": self.running,
            "telemetry_total": len(self.telemetry_sensors),
            "telemetry_running": telemetry_running,
            "quality_total": len(self.quality_sensors),
            "quality_running": quality_running,
            "config_loaded": self.config is not None
            and len(self.config.sensors.get("telemetry", [])) > 0,
        }

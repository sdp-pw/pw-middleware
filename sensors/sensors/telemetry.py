"""Sensore di telemetria."""
import logging
import math
import random
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Optional

from .types import AlarmLevel, SensorConfig, TelemetryReading
from .http_client import HTTPClient
from .jwt_client import JWTClient

logger = logging.getLogger(__name__)


class TelemetrySensor:
    """Rappresenta un sensore di telemetria."""

    def __init__(self, config: SensorConfig):
        """Crea un nuovo sensore di telemetria.

        Args:
            config: Configurazione del sensore
        """
        self.config = config
        self.rand = random.Random()
        self.rand.seed(int(time.time() * 1_000_000))
        self.stop_event = threading.Event()
        self.running = False
        self.http_client: Optional[HTTPClient] = None
        self.jwt_client: Optional[JWTClient] = None
        self.thread: Optional[threading.Thread] = None

    def set_http_client(self, client: HTTPClient) -> None:
        """Imposta il client HTTP per il sensore.

        Args:
            client: Client HTTP
        """
        self.http_client = client

    def set_jwt_client(self, client: JWTClient) -> None:
        """Imposta il client JWT per il sensore.

        Args:
            client: Client JWT
        """
        self.jwt_client = client

    def _check_alarm_conditions(self, value: float) -> tuple[AlarmLevel, Optional[str]]:
        """Controlla le condizioni di allarme.

        Args:
            value: Valore misurato

        Returns:
            Tupla (livello allarme, messaggio opzionale)
        """
        if not self.config.alarm_enabled:
            return AlarmLevel.NORMAL, None

        if (
            value < self.config.critical_range[0]
            or value > self.config.critical_range[1]
        ):
            msg = (
                f"Valore {value:.2f}{self.config.unit} fuori range critico "
                f"[{self.config.critical_range[0]:.2f}, {self.config.critical_range[1]:.2f}]"
            )
            return AlarmLevel.CRITICAL, msg
        elif (
            value < self.config.warning_range[0]
            or value > self.config.warning_range[1]
        ):
            msg = (
                f"Valore {value:.2f}{self.config.unit} fuori range warning "
                f"[{self.config.warning_range[0]:.2f}, {self.config.warning_range[1]:.2f}]"
            )
            return AlarmLevel.WARNING, msg
        elif (
            value < self.config.normal_range[0]
            or value > self.config.normal_range[1]
        ):
            msg = (
                f"Valore {value:.2f}{self.config.unit} fuori range normale "
                f"[{self.config.normal_range[0]:.2f}, {self.config.normal_range[1]:.2f}]"
            )
            return AlarmLevel.INFO, msg

        return AlarmLevel.NORMAL, None

    def _generate_reading(self) -> TelemetryReading:
        """Genera una lettura simulata.

        Returns:
            Lettura di telemetria
        """
        # Genera rumore gaussiano
        noise = self.rand.gauss(0, self.config.noise_level)

        # Genera trend uniforme
        trend = self.rand.uniform(
            self.config.trend_range[0], self.config.trend_range[1]
        )

        # Calcola valore base
        base_value = self.config.base_value + noise + trend

        # Applica logiche specifiche per tipo di sensore
        sensor_type = self.config.type.value
        
        if sensor_type == "temperature":
            # Temperatura: variazione ciclica giornaliera
            hour = time.localtime().tm_hour
            daily_cycle = 5.0 * math.sin(2 * math.pi * hour / 24.0)
            value = base_value + daily_cycle
        elif sensor_type == "humidity":
            # Umidità: inversamente correlata alla temperatura
            value = max(0, min(100, base_value - noise * 0.5))
        elif sensor_type == "air_quality":
            # Qualità aria: valori AQI (0-500)
            value = max(0, min(500, base_value))
        elif sensor_type == "gas_presence":
            # Presenza gas: principalmente 0, occasionali picchi
            if self.rand.random() < 0.05:  # 5% probabilità di rilevamento
                value = self.rand.random() * 50.0  # Picchi fino a 50 ppm
            else:
                value = 0.0
        elif sensor_type == "pressure":
            # Pressione: variazione lenta e continua
            value = base_value + self.rand.random() * 0.1 - 0.05
        elif sensor_type == "vibration":
            # Vibrazione: rumore più pronunciato
            value = max(0, base_value + self.rand.gauss(0, self.config.noise_level * 2))
        elif sensor_type == "decibel":
            # Decibel: variazione con pattern giornaliero
            hour = time.localtime().tm_hour
            work_hours = 8 <= hour <= 18
            if work_hours:
                value = base_value + self.rand.random() * 10.0  # +10dB durante lavoro
            else:
                value = base_value - self.rand.random() * 5.0  # -5dB fuori orario
            value = max(0, min(120, value))
        elif sensor_type == "flood_control":
            # Controllo allagamenti: principalmente 0, occasionali rilevamenti
            if self.rand.random() < 0.02:  # 2% probabilità di allagamento
                value = self.rand.random() * 20.0  # Livello acqua fino a 20mm
            else:
                value = 0.0
        elif sensor_type == "energy_consumption":
            # Consumo energetico: pattern giornaliero
            hour = time.localtime().tm_hour
            work_hours = 8 <= hour <= 18
            if work_hours:
                value = base_value + self.rand.random() * 5.0  # +5kW durante lavoro
            else:
                value = base_value * 0.3 + self.rand.random() * 2.0  # 30% consumo base
            value = max(0, value)
        else:
            # Tipo sconosciuto, usa valore base
            value = base_value

        # Arrotonda a 2 decimali
        value = round(value * 100) / 100

        # Controlla condizioni di allarme
        alarm_level, alarm_message = self._check_alarm_conditions(value)

        return TelemetryReading(
            line_id=self.config.line_id,
            station_id=self.config.station_id,
            sensor_id=self.config.id,
            metric=sensor_type,
            value=value,
            unit=self.config.unit,
            alarm_level=alarm_level,
            alarm_message=alarm_message,
            normal_range=self.config.normal_range,
            warning_range=self.config.warning_range,
            critical_range=self.config.critical_range,
        )

    def _create_message(self, reading: TelemetryReading) -> dict:
        """Crea un messaggio conforme all'API Gateway.

        Args:
            reading: Lettura di telemetria

        Returns:
            Messaggio formattato conforme all'API Gateway
        """
        trace_id = str(uuid.uuid4())

        # Crea routing key coerente con il contratto <dominio>.<sottodominio>.<evento>
        routing_key = f"telemetry.machine.{reading.metric}.created"

        # Crea payload conforme allo schema MessagePayload del Gateway
        payload = {
            "line_id": reading.line_id,
            "station_id": reading.station_id,
            "metric": reading.metric,
            "value": reading.value,
            "unit": reading.unit,
        }

        # Crea messaggio conforme all'API Gateway (MessageRequest)
        # Il Gateway aggiungerà message_id, occurred_at, schema_version, x-signature, etc.
        message = {
            "payload": payload,
            "message_type": routing_key,
            "trace_id": trace_id,
        }

        return message

    def _send_to_gateway(self, reading: TelemetryReading) -> None:
        """Invia la lettura al gateway.

        Args:
            reading: Lettura da inviare

        Raises:
            Exception: Se l'invio fallisce
        """
        message = self._create_message(reading)

        # Log della lettura con trace_id
        trace_id = message.get("trace_id", "unknown")
        logger.info(
            f"[{self.config.id}] {reading.metric}: {reading.value:.2f}{reading.unit} "
            f"({reading.alarm_level.value}) trace_id={trace_id}"
        )

        if reading.alarm_level != AlarmLevel.NORMAL and reading.alarm_message:
            logger.warning(
                f"[{self.config.id}] ALLARME: {reading.alarm_message} trace_id={trace_id}"
            )

        # Verifica che il client HTTP sia configurato
        if self.http_client is None:
            logger.error(
                f"[{self.config.id}] Client HTTP non configurato trace_id={trace_id}"
            )
            raise Exception("Client HTTP non configurato")

        # Verifica connessione al Gateway
        if not self.http_client.is_connected():
            logger.error(
                f"[{self.config.id}] Gateway HTTP non raggiungibile trace_id={trace_id}"
            )
            raise Exception("Gateway HTTP non raggiungibile")

        # Aggiorna token JWT se necessario
        if self.jwt_client is not None:
            try:
                token = self.jwt_client.get_valid_token()
                self.http_client.set_jwt_token(token)
            except Exception as e:
                logger.warning(
                    f"[{self.config.id}] Errore ottenimento token JWT: {e} trace_id={trace_id}"
                )
                raise Exception(f"Errore ottenimento token JWT: {e}")

        # Invia messaggio al Gateway
        # Estrai il payload dal messaggio completo (il Gateway si aspetta solo il payload)
        routing_key = f"telemetry.machine.{reading.metric}.created"
        try:
            # Passa il messaggio completo, send_message estrarrà il payload
            self.http_client.send_message(routing_key, message)
        except Exception as e:
            logger.error(
                f"[{self.config.id}] Errore invio HTTP Gateway: {e} trace_id={trace_id}"
            )
            raise

    def _run(self) -> None:
        """Loop principale del sensore."""
        while not self.stop_event.is_set():
            try:
                reading = self._generate_reading()
                self._send_to_gateway(reading)
            except Exception as e:
                logger.error(
                    f"[{self.config.id}] Errore invio: {e}",
                    exc_info=True
                )

            # Attendi l'intervallo o lo stop
            if self.stop_event.wait(self.config.interval_seconds):
                break

    def start(self) -> None:
        """Avvia il sensore.

        Raises:
            Exception: Se il sensore è già in esecuzione
        """
        if self.running:
            raise Exception(f"Sensore {self.config.id} già in esecuzione")

        self.running = True
        self.stop_event.clear()
        logger.info(
            f"Avvio sensore {self.config.id} ({self.config.type}) - "
            f"Intervallo: {self.config.interval_seconds}s"
        )

        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        """Ferma il sensore.

        Raises:
            Exception: Se il sensore non è in esecuzione
        """
        if not self.running:
            raise Exception(f"Sensore {self.config.id} non in esecuzione")

        self.running = False
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
        logger.info(f"Arresto sensore {self.config.id}")

    def is_running(self) -> bool:
        """Restituisce lo stato del sensore.

        Returns:
            True se il sensore è in esecuzione, False altrimenti
        """
        return self.running

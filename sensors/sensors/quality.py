"""Sensore di qualità."""
import logging
import random
import threading
import time
import uuid
from typing import Optional

from .types import QualityConfig, QualityEvent
from .http_client import HTTPClient
from .jwt_client import JWTClient

logger = logging.getLogger(__name__)


class QualitySensor:
    """Rappresenta un sensore di qualità."""

    def __init__(self, config: QualityConfig):
        """Crea un nuovo sensore di qualità.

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

    def _generate_lot_id(self) -> str:
        """Genera un ID lotto simulato.

        Returns:
            ID lotto formato LOT-YYYY-MM-DD-HHHMM
        """
        now = time.localtime()
        return (
            f"LOT-{now.tm_year}-{now.tm_mon:02d}-{now.tm_mday:02d}-"
            f"{now.tm_hour * 60 + now.tm_min:03d}"
        )

    def _generate_event(self) -> Optional[QualityEvent]:
        """Genera un evento di qualità.

        Returns:
            Evento di qualità o None se non c'è non conformità
        """
        # Controlla se generare un evento di non conformità
        if self.rand.random() >= self.config.nc_probability:
            return None  # Nessun evento

        # Seleziona codice NC casuale
        nc_code = self.rand.choice(self.config.nc_codes)

        # Seleziona severità casuale
        severity = self.rand.choice(self.config.severities)

        # Genera valori simulati basati sul codice
        if nc_code == "DIM_OUT_OF_TOL":
            measured_value = 12.0 + self.rand.random() * 2.0  # 12.0-14.0
            spec_range = [12.5, 13.5]
        elif nc_code == "SURFACE_DEFECT":
            measured_value = 0.5 + self.rand.random() * 0.5  # 0.5-1.0
            spec_range = [0.0, 0.3]
        elif nc_code == "MATERIAL_HARDNESS":
            measured_value = 45.0 + self.rand.random() * 10.0  # 45.0-55.0
            spec_range = [48.0, 52.0]
        elif nc_code == "COLOR_VARIATION":
            measured_value = 2.5 + self.rand.random() * 1.0  # 2.5-3.5
            spec_range = [2.8, 3.2]
        elif nc_code == "WEIGHT_DEVIATION":
            measured_value = 150.0 + self.rand.random() * 20.0  # 150.0-170.0
            spec_range = [155.0, 165.0]
        else:
            measured_value = 10.0 + self.rand.random() * 5.0
            spec_range = [11.0, 14.0]

        return QualityEvent(
            line_id=self.config.line_id,
            station_id=self.config.station_id,
            lot_id=self._generate_lot_id(),
            code=nc_code,
            severity=severity,
            measured_value=measured_value,
            spec_range=tuple(spec_range),
        )

    def _create_message(self, event: QualityEvent) -> dict:
        """Crea un messaggio conforme all'API Gateway.

        Args:
            event: Evento di qualità

        Returns:
            Messaggio formattato conforme all'API Gateway
        """
        trace_id = str(uuid.uuid4())

        # Crea routing key
        routing_key = "qa.nc.created"

        # Crea payload conforme allo schema del Gateway
        # Nota: Il Gateway si aspetta payload con campi specifici per qualità
        payload = {
            "lot_id": event.lot_id,
            "station_id": event.station_id,
            "line_id": event.line_id,  # Aggiunto per completezza
            "code": event.code,
            "severity": event.severity,
            "measured_value": event.measured_value,
            "spec_range": list(event.spec_range),
        }

        # Crea messaggio conforme all'API Gateway (MessageRequest)
        # Il Gateway aggiungerà message_id, occurred_at, schema_version, x-signature, etc.
        message = {
            "payload": payload,
            "message_type": routing_key,
            "trace_id": trace_id,
        }

        return message

    def _send_to_gateway(self, event: QualityEvent) -> None:
        """Invia l'evento al gateway.

        Args:
            event: Evento da inviare

        Raises:
            Exception: Se l'invio fallisce
        """
        message = self._create_message(event)

        # Log dell'evento con trace_id
        trace_id = message.get("trace_id", "unknown")
        logger.info(
            f"[{self.config.id}] NC: {event.code} ({event.severity}) - "
            f"Valore: {event.measured_value:.2f} trace_id={trace_id}"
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
        routing_key = "qa.nc.created"
        try:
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
                event = self._generate_event()
                if event is not None:
                    self._send_to_gateway(event)
                else:
                    logger.info(f"[{self.config.id}] Controllo qualità OK")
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
            f"Avvio stazione qualità {self.config.id} - "
            f"Intervallo: {self.config.interval_seconds}s, "
            f"NC Prob: {self.config.nc_probability * 100:.1f}%"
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
        logger.info(f"Arresto stazione qualità {self.config.id}")

    def is_running(self) -> bool:
        """Restituisce lo stato del sensore.

        Returns:
            True se il sensore è in esecuzione, False altrimenti
        """
        return self.running

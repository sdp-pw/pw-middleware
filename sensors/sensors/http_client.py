"""Client HTTP per comunicazione con il Gateway."""
import json
import logging
import os
import time
from pathlib import Path
from typing import Optional, Union
import requests

logger = logging.getLogger(__name__)


class HTTPClient:
    """Gestisce la comunicazione HTTP con il Gateway."""

    def __init__(
        self,
        base_url: str,
        jwt_token: str,
        secret_key: str,
        verify: Union[bool, str, None] = True,
    ):
        """Inizializza il client HTTP.

        Args:
            base_url: URL base del Gateway
            jwt_token: Token JWT iniziale
            secret_key: Chiave segreta per HMAC (non usata attualmente)
            verify: bool o path CA per TLS
        """
        self.base_url = base_url.rstrip('/')
        self.jwt_token = jwt_token
        self.secret_key = secret_key
        self.http_client = requests.Session()
        self.http_client.timeout = 30
        self.http_client.verify = self._resolve_verify(verify)

    def send_message(self, routing_key: str, message: dict) -> None:
        """Invia un messaggio al Gateway.

        Args:
            routing_key: Chiave di routing AMQP
            message: Messaggio completo da inviare (deve contenere payload, message_type, trace_id)

        Raises:
            Exception: Se l'invio fallisce
        """
        # Estrai payload, message_type e trace_id dal messaggio
        # Il messaggio può essere già nel formato corretto o contenere un payload nested
        if "payload" in message and isinstance(message["payload"], dict):
            # Il messaggio ha già la struttura corretta con payload nested
            payload = message["payload"]
            message_type = message.get("message_type", routing_key)
            trace_id = message.get("trace_id", self._generate_trace_id())
        else:
            # Il messaggio è il payload stesso
            payload = message
            message_type = routing_key
            trace_id = self._generate_trace_id()
        
        # Crea la richiesta conforme all'API Gateway
        request = {
            "routing_key": routing_key,
            "payload": payload,
            "message_type": message_type,
            "trace_id": trace_id,
        }

        # Serializza la richiesta
        request_body = json.dumps(request)

        # Crea la richiesta HTTP
        url = f"{self.base_url}/publish/{routing_key}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.jwt_token}",
            "User-Agent": "SDP-Sensor/1.0",
        }

        # Invia la richiesta
        logger.info(f"Invio messaggio a Gateway: {url}")
        try:
            resp = self.http_client.post(url, data=request_body, headers=headers)
            resp.raise_for_status()

            # Parse della risposta
            response = resp.json()

            # Verifica successo
            if not response.get("success", False):
                error = response.get("error", "Unknown error")
                raise Exception(f"Errore Gateway: {error}")

            logger.info(f"Messaggio inviato con successo: {response.get('message_id')}")
        except requests.exceptions.RequestException as e:
            raise Exception(f"Errore invio richiesta: {e}")

    def is_connected(self) -> bool:
        """Verifica se il Gateway è raggiungibile.

        Returns:
            True se il Gateway risponde, False altrimenti
        """
        try:
            url = f"{self.base_url}/health"
            resp = self.http_client.get(url, timeout=5)
            return resp.status_code == 200
        except Exception:
            return False

    def set_jwt_token(self, token: str) -> None:
        """Aggiorna il token JWT.

        Args:
            token: Nuovo token JWT
        """
        self.jwt_token = token

    def get_jwt_token(self) -> str:
        """Restituisce il token JWT corrente.

        Returns:
            Token JWT corrente
        """
        return self.jwt_token

    @staticmethod
    def _generate_trace_id() -> str:
        """Genera un ID di tracciamento unico.

        Returns:
            Trace ID generato
        """
        return f"trace-{int(time.time() * 1_000_000_000)}"

    @staticmethod
    def _resolve_verify(verify: Union[bool, str, None]) -> Union[bool, str]:
        """Determina il parametro verify per requests con fallback su variabile d'ambiente."""
        # Priorità a variabile d'ambiente per CA custom
        env_ca = os.environ.get("SENSORS_CA_CERT")
        if env_ca:
            path = Path(env_ca)
            if path.exists():
                return str(path)
            logger.warning(f"CA da SENSORS_CA_CERT non trovata: {str(path)}, TLS senza verifica")
            return False

        if isinstance(verify, str):
            path = Path(verify)
            if path.exists():
                return str(path)
            logger.warning(f"CA non trovata: {str(path)}, TLS senza verifica")
            return False

        return bool(verify)

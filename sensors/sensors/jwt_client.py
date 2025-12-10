"""Client JWT per autenticazione con Keycloak."""
import json
import logging
import os
import time
from pathlib import Path
from threading import Lock
from typing import Optional, Union
import requests

logger = logging.getLogger(__name__)


class JWTClient:
    """Gestisce l'autenticazione JWT con Keycloak."""

    def __init__(
        self,
        base_url: str,
        realm: str,
        client_id: str,
        client_secret: Optional[str] = None,
        client_secret_file: Optional[str] = None,
        audience: str = "",
        verify: Optional[str] = None,
    ):
        """Inizializza il client JWT.

        Args:
            base_url: URL base di Keycloak
            realm: Nome del realm
            client_id: ID del client
            client_secret: Secret del client (opzionale se si usa file)
            client_secret_file: Path al file con il secret (opzionale)
            audience: Audience del token
            verify: bool o path CA per TLS
        """
        self.base_url = base_url.rstrip('/')
        self.realm = realm
        self.client_id = client_id
        self._fallback_secret = client_secret or ""  # Salva il secret di fallback
        self.client_secret = client_secret or ""  # Inizializza con il secret di fallback
        self.client_secret_file = client_secret_file
        self.audience = audience
        self.http_client = requests.Session()
        self.http_client.timeout = 30
        resolved_verify = self._resolve_verify(verify)
        self.http_client.verify = resolved_verify
        logger.debug(f"JWTClient verify configurato: {resolved_verify} (type: {type(resolved_verify)})")
        self.token: Optional[str] = None
        self.token_expiry: Optional[float] = None
        self.last_secret_check: float = time.time()
        self.secret_mutex = Lock()

        # Carica secret iniziale dal file se disponibile, altrimenti usa fallback
        if self.client_secret_file:
            self._reload_secret()
            # Se il file non esiste o è vuoto, usa il secret di fallback
            if not self.client_secret and self._fallback_secret:
                logger.info(f"File secret non disponibile all'avvio, uso secret di fallback")
                self.client_secret = self._fallback_secret

    def get_valid_token(self) -> str:
        """Restituisce un token valido, rinnovandolo se necessario.

        Returns:
            Token JWT valido

        Raises:
            Exception: Se non è possibile ottenere il token
        """
        # Controlla se è necessario ricaricare il secret
        if self._should_check_secret():
            self._reload_secret()
        
        # Se il secret è ancora vuoto dopo il reload, usa il fallback
        if not self.client_secret and self._fallback_secret:
            logger.debug("Secret vuoto dopo reload, uso secret di fallback")
            self.client_secret = self._fallback_secret

        # Se il token è valido, restituiscilo
        if self.token and self.token_expiry and time.time() < self.token_expiry:
            return self.token

        # Rinnova il token
        return self._refresh_token()

    def _refresh_token(self) -> str:
        """Rinnova il token JWT.

        Returns:
            Nuovo token JWT

        Raises:
            Exception: Se il refresh fallisce
        """
        # Crea la richiesta (Keycloak richiede application/x-www-form-urlencoded)
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        
        # Aggiungi audience solo se specificata
        if self.audience:
            data["audience"] = self.audience

        # Crea la richiesta HTTP
        url = f"{self.base_url}/realms/{self.realm}/protocol/openid-connect/token"
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "SDP-Sensor/1.0",
        }

        # Invia la richiesta (usa data invece di json per form-urlencoded)
        logger.info(f"Richiesta token JWT a Keycloak: {url}")
        logger.debug(f"Client ID: {self.client_id}, Secret length: {len(self.client_secret) if self.client_secret else 0}")
        try:
            resp = self.http_client.post(url, data=data, headers=headers)
            resp.raise_for_status()

            # Parse della risposta
            response = resp.json()

            # Verifica errori
            if "error" in response:
                error_desc = response.get("error_description", "")
                raise Exception(f"Errore Keycloak: {response['error']} - {error_desc}")

            # Salva il token
            self.token = response["access_token"]
            expires_in = response.get("expires_in", 3600)
            self.token_expiry = time.time() + expires_in - 60  # 60s di margine

            logger.info(
                f"Token JWT ottenuto con successo "
                f"(scade: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.token_expiry))})"
            )
            return self.token
        except Exception as e:
            logger.error(f"Errore durante il refresh del token JWT: {e}")
            raise

    @staticmethod
    def _resolve_verify(verify: Optional[str]) -> Union[bool, str]:
        """Determina verify per requests con fallback su env."""
        env_ca = os.environ.get("SENSORS_CA_CERT")
        if env_ca:
            path = Path(env_ca)
            if path.exists():
                return str(path)
            logger.warning(f"CA da SENSORS_CA_CERT non trovata: {str(path)}, TLS senza verifica")
            return False

        if verify is None:
            return True

        if isinstance(verify, str):
            path = Path(verify)
            if path.exists():
                logger.debug(f"Usando certificato CA: {str(path)}")
                return str(path)
            logger.warning(f"CA Keycloak non trovata: {str(path)}, TLS senza verifica")
            return False

        return bool(verify)

    def _should_check_secret(self) -> bool:
        """Verifica se è il momento di controllare il file secret.

        Returns:
            True se è necessario controllare il file
        """
        return time.time() - self.last_secret_check > 30  # Controlla ogni 30 secondi

    def _reload_secret(self) -> None:
        """Ricarica il secret dal file."""
        if not self.client_secret_file:
            return  # Nessun file secret configurato

        with self.secret_mutex:
            try:
                # Leggi il file secret
                secret_path = Path(self.client_secret_file)
                if not secret_path.exists():
                    logger.warning(f"File secret non trovato: {self.client_secret_file}, uso secret di fallback")
                    # Se il file non esiste, usa il secret di fallback
                    if self._fallback_secret:
                        logger.debug(f"Imposto secret di fallback (length: {len(self._fallback_secret)})")
                        self.client_secret = self._fallback_secret
                        self.last_secret_check = time.time()
                    else:
                        logger.warning(f"Nessun secret di fallback disponibile")
                    return

                new_secret = secret_path.read_text().strip()
                if not new_secret:
                    logger.warning(f"File secret vuoto: {self.client_secret_file}, uso secret di fallback")
                    # Se il file è vuoto, usa il secret di fallback
                    if self._fallback_secret:
                        self.client_secret = self._fallback_secret
                        self.last_secret_check = time.time()
                    return

                # Aggiorna solo se il secret è cambiato
                if new_secret != self.client_secret:
                    old_secret_preview = (
                        self.client_secret[:10] if self.client_secret else "N/A"
                    )
                    self.client_secret = new_secret
                    self.last_secret_check = time.time()

                    logger.info(
                        f"Secret aggiornato da file: {new_secret[:10]}... "
                        f"(era: {old_secret_preview}...)"
                    )

                    # Invalida il token corrente per forzare il refresh
                    self.token = None
                    self.token_expiry = None
            except Exception as e:
                logger.warning(f"Errore lettura file secret {self.client_secret_file}: {e}")

    def is_connected(self) -> bool:
        """Verifica se Keycloak è raggiungibile.

        Returns:
            True se Keycloak risponde, False altrimenti
        """
        try:
            url = f"{self.base_url}/realms/{self.realm}"
            resp = self.http_client.get(url, timeout=5)
            return resp.status_code == 200
        except Exception:
            return False

    def get_token_info(self) -> dict:
        """Restituisce informazioni sul token corrente.

        Returns:
            Dizionario con informazioni sul token
        """
        expires_at_str = ""
        expires_in = 0
        if self.token_expiry:
            expires_at_str = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(self.token_expiry)
            )
            expires_in = max(0, self.token_expiry - time.time())

        return {
            "has_token": self.token is not None,
            "expires_at": expires_at_str,
            "is_valid": self.token is not None
            and self.token_expiry is not None
            and time.time() < self.token_expiry,
            "expires_in": expires_in,
        }

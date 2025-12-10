"""Client Keycloak alternativo usando OAuth2."""
import json
import logging
import time
from typing import Optional
import requests
from requests.auth import HTTPBasicAuth

logger = logging.getLogger(__name__)


class KeycloakClient:
    """Gestisce l'autenticazione con Keycloak usando OAuth2."""

    def __init__(self, config: dict):
        """Inizializza il client Keycloak.

        Args:
            config: Configurazione Keycloak (KeycloakConfig)
        """
        self.base_url = config["base_url"].rstrip('/')
        self.realm = config["realm"]
        self.client_id = config["client_id"]
        self.client_secret = config["client_secret"]
        self.token_url = (
            f"{self.base_url}/realms/{self.realm}/protocol/openid-connect/token"
        )
        self.http_client = requests.Session()
        self.http_client.timeout = 30
        self.token: Optional[str] = None
        self.expires_at: Optional[float] = None

    def get_token(self) -> dict:
        """Ottiene un token di accesso da Keycloak.

        Returns:
            Token OAuth2

        Raises:
            Exception: Se non è possibile ottenere il token
        """
        # Se abbiamo un token valido, restituiscilo
        if self.token and self.expires_at and time.time() < self.expires_at:
            return {"access_token": self.token, "expires_at": self.expires_at}

        # Ottieni nuovo token
        data = {
            "grant_type": "client_credentials",
            "scope": "openid profile email",
        }
        auth = HTTPBasicAuth(self.client_id, self.client_secret)

        try:
            resp = self.http_client.post(self.token_url, data=data, auth=auth)
            resp.raise_for_status()

            token_data = resp.json()
            self.token = token_data["access_token"]
            expires_in = token_data.get("expires_in", 3600)
            self.expires_at = time.time() + expires_in

            logger.info(
                f"Token Keycloak ottenuto "
                f"(scade: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.expires_at))})"
            )
            return {"access_token": self.token, "expires_at": self.expires_at}
        except requests.exceptions.RequestException as e:
            raise Exception(f"Errore ottenimento token: {e}")

    def get_access_token(self) -> str:
        """Restituisce solo l'access token come stringa.

        Returns:
            Access token

        Raises:
            Exception: Se non è possibile ottenere il token
        """
        token_data = self.get_token()
        return token_data["access_token"]

    def validate_token(self) -> bool:
        """Verifica se il token è valido.

        Returns:
            True se il token è valido, False altrimenti
        """
        return self.token is not None and self.expires_at is not None and time.time() < self.expires_at

    def refresh_token(self) -> None:
        """Forza il refresh del token."""
        self.token = None
        self.expires_at = None
        self.get_token()

    def get_user_info(self) -> dict:
        """Ottiene informazioni sull'utente dal token.

        Returns:
            Informazioni utente

        Raises:
            Exception: Se non è possibile ottenere le informazioni
        """
        token = self.get_access_token()

        # URL per userinfo endpoint
        user_info_url = (
            f"{self.base_url}/realms/{self.realm}/protocol/openid-connect/userinfo"
        )

        headers = {"Authorization": f"Bearer {token}"}

        try:
            resp = self.http_client.get(user_info_url, headers=headers)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.RequestException as e:
            raise Exception(f"Errore richiesta userinfo: {e}")

    def close(self) -> None:
        """Chiude il client (nessuna operazione necessaria)."""
        self.token = None
        self.expires_at = None

#!/usr/bin/env python3
"""
Gateway FastAPI per SDP.PW Middleware
Servizio di gateway che riceve messaggi HTTP e li invia a RabbitMQ
"""

import logging
import os
import time
import hashlib
import uuid
import ssl
import asyncio
from contextlib import asynccontextmanager
from typing import Dict, Any, Optional
from datetime import datetime, timedelta, timezone

import aio_pika
import structlog
import httpx
import asyncpg
from fastapi import FastAPI, HTTPException, Depends, status, Request, Response
from fastapi import Request as HTTPRequest
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ConfigDict
from pydantic_settings import BaseSettings
from jose import JWTError, jwt
from jose.exceptions import JWTClaimsError, ExpiredSignatureError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.backends import default_backend
import base64
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

# Import admin router
from admin import admin_router

# Configurazione logging
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer()
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger(__name__)

# Configurazione
class Settings(BaseSettings):
    """Configurazione dell'applicazione"""
    
    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False
    # Usa Field con validation_alias per mappare variabili d'ambiente con nomi diversi
    gateway_tls_enabled: bool = Field(
        default=False,
        validation_alias="GATEWAY_TLS_ENABLED",
        serialization_alias="gateway_tls_enabled"
    )
    gateway_tls_certfile: Optional[str] = Field(
        default=None,
        validation_alias="GATEWAY_TLS_CERTFILE",
        serialization_alias="gateway_tls_certfile"
    )
    gateway_tls_keyfile: Optional[str] = Field(
        default=None,
        validation_alias="GATEWAY_TLS_KEYFILE",
        serialization_alias="gateway_tls_keyfile"
    )
    
    model_config = ConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        populate_by_name=True,  # Permette di usare sia alias che nome campo
        case_sensitive=False  # Case-insensitive per variabili d'ambiente
    )
    
    # RabbitMQ
    rabbitmq_url: str = "amqps://admin:admin@sdp-pw-rabbitmq:5671/"
    rabbitmq_exchange: str = "factory.events"
    rabbitmq_secret_key: str = "gateway-secret-key-123"
    rabbitmq_tls_enabled: bool = True
    rabbitmq_ca_cert: Optional[str] = None
    rabbitmq_client_cert: Optional[str] = None
    rabbitmq_client_key: Optional[str] = None
    
    # Keycloak
    keycloak_url: str = "https://sdp-pw-keycloak:8443"
    keycloak_realm: str = "sdp-pw"
    keycloak_client_id: str = "gateway-client"
    keycloak_client_secret: str = "gateway-secret"
    keycloak_ca_cert: Optional[str] = None
    
    # Database
    database_url: str = "postgresql://postgres:postgres@sdp.pw:5432/sdp_pw"
    database_ssl_enabled: bool = False
    database_ca_cert: Optional[str] = None

settings = Settings()

# Metriche Prometheus
PUBLISH_TOTAL = Counter(
    "gateway_publish_total",
    "Totale richieste di publish gestite dal gateway",
    ["routing_key", "status", "client_id"]
)
PUBLISH_LATENCY_SECONDS = Histogram(
    "gateway_publish_latency_seconds",
    "Latenza del percorso publish dal Gateway a RabbitMQ",
    ["routing_key", "status", "client_id"]
)

gateway_tls_env = os.getenv("GATEWAY_TLS_ENABLED", "").lower()
if gateway_tls_env in ("true", "1", "yes", "on"):
    settings.gateway_tls_enabled = True
    certfile_env = os.getenv("GATEWAY_TLS_CERTFILE")
    keyfile_env = os.getenv("GATEWAY_TLS_KEYFILE")
    if certfile_env:
        settings.gateway_tls_certfile = certfile_env
    if keyfile_env:
        settings.gateway_tls_keyfile = keyfile_env

# Gestione JWT e Keycloak
class JWTManager:
    """Gestore JWT e validazione con Keycloak"""
    
    def __init__(self):
        self.keycloak_url = settings.keycloak_url
        self.realm = settings.keycloak_realm
        self.client_id = settings.keycloak_client_id
        self.client_secret = settings.keycloak_client_secret
        self.audience = "middleware"
        self.jwks_cache = {}
        self.jwks_cache_time = 0
        self.cache_duration = 300
    
    async def get_public_key(self, kid: str) -> str:
        """Ottiene la chiave pubblica da Keycloak per validare JWT"""
        try:
            # Controlla cache
            if time.time() - self.jwks_cache_time < self.cache_duration and kid in self.jwks_cache:
                return self.jwks_cache[kid]
            
            # Ottieni JWKS da Keycloak
            jwks_url = f"{self.keycloak_url}/realms/{self.realm}/protocol/openid-connect/certs"
            
            verify = settings.keycloak_ca_cert if settings.keycloak_ca_cert else True
            async with httpx.AsyncClient(verify=verify) as client:
                response = await client.get(jwks_url)
                response.raise_for_status()
                jwks = response.json()
            
            # Cerca la chiave con il kid specificato
            for key in jwks.get("keys", []):
                if key.get("kid") == kid:
                    # Converte JWK in formato PEM
                    public_key = self._jwk_to_pem(key)
                    self.jwks_cache[kid] = public_key
                    self.jwks_cache_time = time.time()
                    return public_key
            
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Chiave pubblica non trovata per kid: {kid}"
            )
            
        except httpx.RequestError as e:
            logger.error("Errore connessione Keycloak", error=str(e))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Servizio Keycloak non disponibile"
            )
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Errore ottenimento chiave pubblica", error=str(e))
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Errore validazione token"
            )
    
    def _jwk_to_pem(self, jwk: dict) -> str:
        """Converte JWK in formato PEM"""
        try:
            # Estrai i componenti della chiave RSA dal JWK
            n = base64.urlsafe_b64decode(jwk['n'] + '=='[: (4 - len(jwk['n']) % 4) % 4])
            e = base64.urlsafe_b64decode(jwk['e'] + '=='[: (4 - len(jwk['e']) % 4) % 4])
            
            # Converti e in intero
            e_int = int.from_bytes(e, 'big')
            n_int = int.from_bytes(n, 'big')
            
            # Crea oggetto RSA PublicKey
            public_numbers = rsa.RSAPublicNumbers(e_int, n_int)
            public_key = public_numbers.public_key(default_backend())
            
            # Serializza in formato PEM
            pem = public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
            
            return pem.decode('utf-8')
        except Exception as e:
            logger.error("Errore conversione JWK a PEM", error=str(e), jwk_keys=list(jwk.keys()))
            raise ValueError(f"Errore conversione JWK a PEM: {e}")
    
    async def validate_token(self, token: str) -> Dict[str, Any]:
        """Valida un token JWT"""
        try:
            # Decodifica header per ottenere kid
            unverified_header = jwt.get_unverified_header(token)
            kid = unverified_header.get("kid")
            
            if not kid:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token JWT non valido: kid mancante"
                )
            
            # Ottieni chiave pubblica
            public_key = await self.get_public_key(kid)
            
            # Valida token
            payload = jwt.decode(
                token,
                public_key,
                algorithms=["RS256"],
                options={"verify_aud": False},
                issuer=f"{self.keycloak_url}/realms/{self.realm}"
            )
            
            # Verifica scadenza
            exp = payload.get("exp")
            if exp and datetime.fromtimestamp(exp, tz=timezone.utc) < datetime.now(timezone.utc):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token JWT scaduto"
                )
            
            # Verifica audience
            # Keycloak con Client Credentials può impostare aud al client_id invece del parametro audience
            aud = payload.get("aud")
            azp = payload.get("azp")
            client_id = payload.get("client_id", azp)
            
            # Log per debug
            logger.debug(f"Validazione audience - aud: {aud}, azp: {azp}, client_id: {client_id}, atteso: {self.audience}")
            
            # Accetta sia "middleware" che il client_id come audience valida
            valid_audiences = [self.audience, "sensor-client", "gateway-client"]
            
            # Se l'audience è il client_id stesso, accettalo
            if aud == client_id and client_id in ["sensor-client", "gateway-client"]:
                logger.debug(f"Token con audience uguale a client_id valido: {client_id}")
            elif aud is None:
                # Se non c'è audience, accetta se il client_id è valido
                if client_id in ["sensor-client", "gateway-client"]:
                    logger.debug(f"Token senza audience ma con client_id valido: {client_id}")
                else:
                    logger.warning(f"Token senza audience e client_id non valido: {client_id}")
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail=f"Token JWT non valido: audience mancante e client_id non valido ({client_id})"
                    )
            elif isinstance(aud, list):
                # Se è un array, verifica se contiene almeno un audience valido
                if not any(a in valid_audiences or a == client_id for a in aud):
                    logger.warning(f"Token con audience array non valido: {aud}, client_id: {client_id}")
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail=f"Token JWT non valido: audience errata (atteso uno di: {valid_audiences}, trovato: {aud})"
                    )
            elif aud not in valid_audiences and aud != client_id:
                logger.warning(f"Token con audience non valido: {aud}, client_id: {client_id}, validi: {valid_audiences}")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Token JWT non valido: audience errata (atteso uno di: {valid_audiences}, trovato: {aud})"
                )
            
            logger.info("Token JWT validato con successo", user=payload.get("sub"))
            return payload
            
        except ExpiredSignatureError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token JWT scaduto"
            )
        except JWTClaimsError as e:
            logger.warning("Claim JWT non valido", error=str(e))
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token JWT non valido: claim errata"
            )
        except JWTError as e:
            error_msg = str(e)
            logger.warning(f"Errore validazione JWT: {error_msg}")
            # Se l'errore è relativo all'audience, fornisci un messaggio più dettagliato
            if "audience" in error_msg.lower() or "aud" in error_msg.lower():
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Token JWT non valido: audience errata ({error_msg})"
                )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Token JWT non valido: {error_msg}"
            )
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Errore validazione token", error=str(e))
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Errore interno validazione token"
            )

# Istanza globale JWT Manager
jwt_manager = JWTManager()

# Gestione Database PostgreSQL
class DatabaseManager:
    """Gestore connessione e operazioni PostgreSQL"""
    
    def __init__(self):
        self.pool = None
        self.connected = False
    
    async def connect(self):
        """Connette al database PostgreSQL"""
        try:
            ssl_ctx = None
            if settings.database_ssl_enabled:
                ssl_ctx = ssl.create_default_context(cafile=settings.database_ca_cert)
            
            # Crea pool di connessioni
            self.pool = await asyncpg.create_pool(
                settings.database_url, 
                ssl=ssl_ctx,
                min_size=5,
                max_size=20
            )
            self.connected = True
            logger.info("Connesso al database PostgreSQL (Pool inizializzato)")
        except Exception as e:
            logger.error("Errore connessione database", error=str(e))
            self.connected = False
            raise
    
    async def disconnect(self):
        """Disconnette dal database"""
        if self.pool:
            await self.pool.close()
            self.connected = False
            logger.info("Disconnesso dal database PostgreSQL")
    
    async def check_message_processed(self, message_id: str) -> bool:
        """Verifica se un messaggio è già stato processato"""
        try:
            async with self.pool.acquire() as conn:
                query = "SELECT 1 FROM processed_messages WHERE message_id = $1"
                result = await conn.fetchval(query, message_id)
                return result is not None
        except Exception as e:
            logger.error("Errore verifica messaggio processato", error=str(e))
            return False
    
    async def mark_message_processed(self, message_id: str, routing_key: str, 
                                   message_type: str, trace_id: str, 
                                   payload_hash: str, processed_by: str) -> bool:
        """Marca un messaggio come processato"""
        try:
            async with self.pool.acquire() as conn:
                query = """
                    INSERT INTO processed_messages 
                    (message_id, routing_key, message_type, trace_id, payload_hash, processed_by)
                    VALUES ($1, $2, $3, $4, $5, $6)
                    ON CONFLICT (message_id) DO NOTHING
                """
                await conn.execute(
                    query, message_id, routing_key, message_type, 
                    trace_id, payload_hash, processed_by
                )
                return True
        except Exception as e:
            logger.error("Errore marcatura messaggio processato", error=str(e))
            return False
    
    async def log_security_audit(self, event_type: str, event_source: str,
                                user_id: str, client_id: str, ip_address: str,
                                user_agent: str, message_id: str, routing_key: str,
                                action: str, result: str, details: Dict[str, Any] = None):
        """Logga evento di sicurezza"""
        try:
            async with self.pool.acquire() as conn:
                query = """
                    INSERT INTO gw_security_audit 
                    (event_type, event_source, user_id, client_id, ip_address, 
                     user_agent, message_id, routing_key, action, result, details)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                """
                await conn.execute(
                    query, event_type, event_source, user_id, client_id,
                    ip_address, user_agent, message_id, routing_key,
                    action, result, details
                )
        except asyncpg.InterfaceError as e:
            logger.warning("Errore interfaccia DB in audit (possibile sovraccarico)", error=str(e))
        except Exception as e:
            logger.error("Errore log security audit", error=str(e))
    
    async def log_message_audit(self, message_id: str, routing_key: str,
                               message_type: str, trace_id: str, payload_hash: str,
                               payload_size: int, source_ip: str, user_id: str,
                               client_id: str, status: str, error_message: str = None,
                               processing_time_ms: int = None):
        """Logga audit messaggio"""
        try:
            async with self.pool.acquire() as conn:
                query = """
                    INSERT INTO gw_message_audit 
                    (message_id, routing_key, message_type, trace_id, payload_hash,
                     payload_size, source_ip, user_id, client_id, gateway_timestamp,
                     status, error_message, processing_time_ms)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                """
                await conn.execute(
                    query, message_id, routing_key, message_type, trace_id,
                    payload_hash, payload_size, source_ip, user_id, client_id,
                    datetime.now(timezone.utc), status, error_message, processing_time_ms
                )
        except asyncpg.InterfaceError as e:
            logger.warning("Errore interfaccia DB in message audit (possibile sovraccarico)", error=str(e))
        except Exception as e:
            logger.error("Errore log message audit", error=str(e))

    async def get_message_stats(self):
        """Recupera statistiche sui messaggi di oggi"""
        try:
            async with self.pool.acquire() as conn:
                query = """
                    SELECT 
                        routing_key,
                        COUNT(*) as total_messages,
                        COUNT(CASE WHEN status = 'processed' THEN 1 END) as processed_messages,
                        COUNT(CASE WHEN status = 'error' THEN 1 END) as error_messages,
                        AVG(processing_time_ms) as avg_processing_time_ms
                    FROM gw_message_audit 
                    WHERE DATE(created_at) = CURRENT_DATE
                    GROUP BY routing_key
                    ORDER BY total_messages DESC
                """
                return await conn.fetch(query)
        except Exception as e:
            logger.error("Errore query statistiche messaggi", error=str(e))
            raise

    async def get_database_stats(self):
        """Recupera statistiche generali del database"""
        try:
            async with self.pool.acquire() as conn:
                queries = {
                    "total_processed_messages": "SELECT COUNT(*) FROM processed_messages",
                    "total_message_audit": "SELECT COUNT(*) FROM gw_message_audit",
                    "total_security_audit": "SELECT COUNT(*) FROM gw_security_audit",
                    "messages_today": "SELECT COUNT(*) FROM gw_message_audit WHERE DATE(created_at) = CURRENT_DATE",
                    "errors_today": "SELECT COUNT(*) FROM gw_message_audit WHERE status = 'error' AND DATE(created_at) = CURRENT_DATE"
                }
                
                stats = {}
                for key, query in queries.items():
                    result = await conn.fetchval(query)
                    stats[key] = result
                return stats
        except Exception as e:
            logger.error("Errore query statistiche database", error=str(e))
            raise
    
    def generate_payload_hash(self, payload: Dict[str, Any]) -> str:
        """Genera hash del payload per idempotenza"""
        payload_str = str(sorted(payload.items()))
        return hashlib.sha256(payload_str.encode()).hexdigest()

# Istanza globale Database Manager
db_manager = DatabaseManager()

# Modelli Pydantic
class MessageRequest(BaseModel):
    """Richiesta di invio messaggio"""
    routing_key: str = Field(..., description="Chiave di routing RabbitMQ")
    payload: Dict[str, Any] = Field(..., description="Payload del messaggio (struttura libera)")
    message_type: str = Field(..., description="Tipo di messaggio")
    trace_id: str = Field(..., description="ID di tracciamento")

class MessageResponse(BaseModel):
    """Risposta di invio messaggio"""
    success: bool = Field(..., description="Successo dell'operazione")
    message_id: str = Field(..., description="ID del messaggio")
    routing_key: str = Field(..., description="Chiave di routing")
    timestamp: str = Field(..., description="Timestamp di invio")

class ErrorResponse(BaseModel):
    """Risposta standard per errori"""
    success: bool = Field(default=False, description="Sempre false per errori")
    error: str = Field(..., description="Codice errore")
    detail: str = Field(..., description="Descrizione dettagliata errore")
    trace_id: Optional[str] = Field(None, description="ID tracciamento")
    timestamp: str = Field(..., description="Timestamp errore")

# Gestione connessione RabbitMQ
class RabbitMQManager:
    """Gestore connessione RabbitMQ con aio_pika"""
    
    def __init__(self):
        self.connection: Optional[aio_pika.Connection] = None
        self.channel: Optional[aio_pika.Channel] = None
        self.exchange: Optional[aio_pika.Exchange] = None
        self.connected = False
        self._lock = asyncio.Lock()
    
    async def connect(self):
        """Connette a RabbitMQ"""
        if self.connected and self.connection and not self.connection.is_closed:
            return

        async with self._lock:
            # Doppio check dentro il lock
            if self.connected and self.connection and not self.connection.is_closed:
                return

            try:
                logger.info("Connessione a RabbitMQ in corso...")
                
                ssl_context = None
                if settings.rabbitmq_tls_enabled:
                    ssl_context = ssl.create_default_context(cafile=settings.rabbitmq_ca_cert)
                    if settings.rabbitmq_client_cert and settings.rabbitmq_client_key:
                        ssl_context.load_cert_chain(
                            certfile=settings.rabbitmq_client_cert,
                            keyfile=settings.rabbitmq_client_key
                        )
                
                self.connection = await aio_pika.connect_robust(
                    settings.rabbitmq_url,
                    ssl_context=ssl_context
                )
                
                self.channel = await self.connection.channel()
                self.exchange = await self.channel.declare_exchange(
                    settings.rabbitmq_exchange, 
                    aio_pika.ExchangeType.TOPIC, 
                    durable=True
                )
                
                self.connected = True
                logger.info("Connesso a RabbitMQ", exchange=settings.rabbitmq_exchange)
                
            except Exception as e:
                logger.error("Errore connessione RabbitMQ", error=str(e))
                self.connected = False
                raise
    
    async def disconnect(self):
        """Disconnette da RabbitMQ"""
        if self.connection and not self.connection.is_closed:
            await self.connection.close()
            self.connected = False
            logger.info("Disconnesso da RabbitMQ")
    
    async def publish_message(self, routing_key: str, message: Dict[str, Any]) -> str:
        """Pubblica un messaggio su RabbitMQ"""
        if not self.connected or not self.channel or self.connection.is_closed:
            await self.connect()
        
        try:
            import json
            import uuid
            
            # Genera ID messaggio
            message_id = str(uuid.uuid4())
            
            # Aggiungi header di sicurezza
            message["message_id"] = message_id
            message["x-signature"] = self._generate_hmac_signature(message_id, message)
            message["x-encrypted"] = False
            
            # Pubblica
            msg = aio_pika.Message(
                body=json.dumps(message).encode(),
                content_type="application/json",
                message_id=message_id,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                headers={
                    "x-signature": message["x-signature"],
                    "x-encrypted": message["x-encrypted"],
                    "schema-version": "1.0",
                    "trace-id": message.get("trace_id", "")
                }
            )
            
            await self.exchange.publish(msg, routing_key=routing_key)
            
            logger.info("Messaggio pubblicato", 
                       message_id=message_id, 
                       routing_key=routing_key)
            
            return message_id
            
        except Exception as e:
            logger.error("Errore pubblicazione messaggio", error=str(e))
            # Prova a riconnettere al prossimo tentativo se l'errore è di connessione
            if self.connection and self.connection.is_closed:
                 self.connected = False
            raise
    
    def _generate_hmac_signature(self, message_id: str, message: Dict[str, Any]) -> str:
        """Genera firma HMAC per il messaggio"""
        import hmac
        import hashlib
        import json
        
        # Crea stringa da firmare
        data = message_id + json.dumps(message, sort_keys=True)
        
        # Genera firma HMAC
        signature = hmac.new(
            settings.rabbitmq_secret_key.encode(),
            data.encode(),
            hashlib.sha256
        ).hexdigest()
        
        return signature

# Istanza globale del gestore RabbitMQ
rabbitmq_manager = RabbitMQManager()

# Gestione lifecycle dell'applicazione
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Gestisce il ciclo di vita dell'applicazione"""
    # Startup
    logger.info("Avvio Gateway SDP.PW")
    
    # Connessione database
    try:
        await db_manager.connect()
        logger.info("Database PostgreSQL connesso")
    except Exception as e:
        logger.error("Errore connessione database", error=str(e))
        # Non bloccare l'avvio se il database non è disponibile
    
    # Connessione RabbitMQ
    await rabbitmq_manager.connect()
    
    yield
    
    # Shutdown
    logger.info("Arresto Gateway SDP.PW")
    await rabbitmq_manager.disconnect()
    await db_manager.disconnect()

# Creazione app FastAPI
app = FastAPI(
    title="SDP.PW Gateway",
    description="Gateway per middleware SDP.PW - Invio messaggi HTTP a RabbitMQ",
    version="1.0.0",
    lifespan=lifespan
)

# Middleware CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include admin router
app.include_router(admin_router)

# Security
security = HTTPBearer()

# Dependency per autenticazione
async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """Valida token JWT"""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token di autorizzazione mancante"
        )
    
    try:
        # Valida token con Keycloak
        payload = await jwt_manager.validate_token(credentials.credentials)
        
        return {
            "user": payload.get("sub", "unknown"),
            "roles": payload.get("realm_access", {}).get("roles", []),
            "client_id": payload.get("azp", "unknown"),
            "audience": payload.get("aud", []),
            "expires_at": datetime.fromtimestamp(payload.get("exp", 0), tz=timezone.utc).isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Errore autenticazione", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Errore autenticazione"
        )

# Endpoints
@app.get("/")
async def root():
    """Endpoint di root"""
    return {
        "service": "SDP.PW Gateway",
        "version": "1.0.0",
        "status": "running"
    }

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "rabbitmq_connected": rabbitmq_manager.connected,
        "database_connected": db_manager.connected,
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

@app.get("/auth/me")
async def get_current_user_info(current_user: dict = Depends(get_current_user)):
    """Ottiene informazioni sull'utente corrente"""
    return {
        "user": current_user["user"],
        "roles": current_user["roles"],
        "client_id": current_user["client_id"],
        "audience": current_user["audience"],
        "expires_at": current_user["expires_at"]
    }

@app.get("/auth/test")
async def test_authentication():
    """Test endpoint per verificare connessione Keycloak"""
    try:
        # Test connessione Keycloak
        jwks_url = f"{settings.keycloak_url}/realms/{settings.keycloak_realm}/protocol/openid-connect/certs"
        
        verify = settings.keycloak_ca_cert if settings.keycloak_ca_cert else True
        async with httpx.AsyncClient(verify=verify) as client:
            response = await client.get(jwks_url)
            response.raise_for_status()
            jwks = response.json()
        
        return {
            "status": "success",
            "keycloak_url": settings.keycloak_url,
            "realm": settings.keycloak_realm,
            "keys_available": len(jwks.get("keys", [])),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error("Errore test Keycloak", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Keycloak non disponibile: {str(e)}"
        )

@app.get("/stats/messages")
async def get_message_stats():
    """Ottiene statistiche messaggi dal database"""
    if not db_manager.connected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database non disponibile"
        )
    
    try:
        # Statistiche messaggi processati oggi
        stats = await db_manager.get_message_stats()
        
        return {
            "status": "success",
            "date": datetime.now(timezone.utc).date().isoformat(),
            "statistics": [dict(row) for row in stats],
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error("Errore statistiche messaggi", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore recupero statistiche: {str(e)}"
        )

@app.get("/stats/database")
async def get_database_stats():
    """Ottiene statistiche database"""
    if not db_manager.connected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database non disponibile"
        )
    
    try:
        # Statistiche generali database
        stats = await db_manager.get_database_stats()
        
        return {
            "status": "success",
            "database_stats": stats,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
    except Exception as e:
        logger.error("Errore statistiche database", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore recupero statistiche database: {str(e)}"
        )

@app.post("/publish/{routing_key}", response_model=MessageResponse, responses={
    400: {"model": ErrorResponse, "description": "Richiesta malformata"},
    401: {"model": ErrorResponse, "description": "Token JWT mancante o invalido"},
    500: {"model": ErrorResponse, "description": "Errore interno del server"},
    503: {"model": ErrorResponse, "description": "Servizio dipendente non disponibile"}
})
async def publish_message(
    routing_key: str,
    request: MessageRequest,
    http_request: HTTPRequest,
    current_user: dict = Depends(get_current_user)
):
    """Pubblica un messaggio su RabbitMQ con idempotenza"""
    start_time = time.time()
    message_id = str(uuid.uuid4())
    
    try:
        client_id = current_user.get("client_id", "unknown")
        PUBLISH_TOTAL.labels(routing_key=routing_key, status="received", client_id=client_id).inc()
        # Converte payload in dict (se è un modello Pydantic, usa model_dump, altrimenti copia dict)
        if hasattr(request.payload, "model_dump"):
            message_dict = request.payload.model_dump()
        elif isinstance(request.payload, dict):
            message_dict = request.payload.copy()
        else:
            message_dict = dict(request.payload)
            
        message_dict["trace_id"] = request.trace_id
        message_dict["message_type"] = request.message_type
        
        # Genera hash del payload per idempotenza
        payload_hash = db_manager.generate_payload_hash(message_dict)
        
        # Verifica idempotenza
        if await db_manager.check_message_processed(message_id):
            logger.warning("Messaggio già processato", message_id=message_id)
            return MessageResponse(
                success=True,
                message_id=message_id,
                routing_key=routing_key,
                timestamp=str(datetime.now(timezone.utc).isoformat())
            )
        
        # Pubblica messaggio su RabbitMQ
        published_message_id = await rabbitmq_manager.publish_message(routing_key, message_dict)
        
        # Marca messaggio come processato
        await db_manager.mark_message_processed(
            message_id=published_message_id,
            routing_key=routing_key,
            message_type=request.message_type,
            trace_id=request.trace_id,
            payload_hash=payload_hash,
            processed_by=current_user.get("user", "unknown")
        )
        
        # Ottieni IP reale e User-Agent dalla richiesta HTTP
        source_ip = "127.0.0.1"
        user_agent = "SDP-Sensor/1.0"
        if http_request:
            # Ottieni IP reale (considera proxy headers)
            if http_request.client:
                source_ip = http_request.client.host
            # Verifica header X-Forwarded-For per proxy/load balancer
            forwarded_for = http_request.headers.get("X-Forwarded-For")
            if forwarded_for:
                source_ip = forwarded_for.split(",")[0].strip()
            # Ottieni User-Agent
            user_agent = http_request.headers.get("User-Agent", "SDP-Sensor/1.0")
        
        # Log audit messaggio
        processing_time_ms = int((time.time() - start_time) * 1000)
        await db_manager.log_message_audit(
            message_id=published_message_id,
            routing_key=routing_key,
            message_type=request.message_type,
            trace_id=request.trace_id,
            payload_hash=payload_hash,
            payload_size=len(str(message_dict)),
            source_ip=source_ip,
            user_id=current_user.get("user", "unknown"),
            client_id=current_user.get("client_id", "unknown"),
            status="processed",
            processing_time_ms=processing_time_ms
        )
        
        # Log security audit
        await db_manager.log_security_audit(
            event_type="message_published",
            event_source="gateway",
            user_id=current_user.get("user", "unknown"),
            client_id=current_user.get("client_id", "unknown"),
            ip_address=source_ip,
            user_agent=user_agent,
            message_id=published_message_id,
            routing_key=routing_key,
            action="publish",
            result="success"
        )
        
        duration = time.time() - start_time
        client_id = current_user.get("client_id", "unknown")
        PUBLISH_TOTAL.labels(routing_key=routing_key, status="success", client_id=client_id).inc()
        PUBLISH_LATENCY_SECONDS.labels(routing_key=routing_key, status="success", client_id=client_id).observe(duration)
        
        logger.info("Messaggio pubblicato con successo", 
                   message_id=published_message_id, 
                   routing_key=routing_key,
                   processing_time_ms=processing_time_ms)
        
        return MessageResponse(
            success=True,
            message_id=published_message_id,
            routing_key=routing_key,
            timestamp=str(datetime.now(timezone.utc).isoformat())
        )
        
    except Exception as e:
        duration = time.time() - start_time
        processing_time_ms = int(duration * 1000)
        client_id = current_user.get("client_id", "unknown")
        PUBLISH_TOTAL.labels(routing_key=routing_key, status="error", client_id=client_id).inc()
        PUBLISH_LATENCY_SECONDS.labels(routing_key=routing_key, status="error", client_id=client_id).observe(duration)
        
        # Ottieni IP reale e User-Agent dalla richiesta HTTP (anche per errori)
        source_ip = "127.0.0.1"
        user_agent = "SDP-Sensor/1.0"
        if http_request:
            if http_request.client:
                source_ip = http_request.client.host
            forwarded_for = http_request.headers.get("X-Forwarded-For")
            if forwarded_for:
                source_ip = forwarded_for.split(",")[0].strip()
            user_agent = http_request.headers.get("User-Agent", "SDP-Sensor/1.0")
        
        # Log errori
        await db_manager.log_message_audit(
            message_id=message_id,
            routing_key=routing_key,
            message_type=request.message_type,
            trace_id=request.trace_id,
            payload_hash=db_manager.generate_payload_hash(message_dict),
            payload_size=len(str(message_dict)),
            source_ip=source_ip,
            user_id=current_user.get("user", "unknown"),
            client_id=current_user.get("client_id", "unknown"),
            status="error",
            error_message=str(e),
            processing_time_ms=processing_time_ms
        )
        
        # Log security audit per errore
        import json
        await db_manager.log_security_audit(
            event_type="message_publish_failed",
            event_source="gateway",
            user_id=current_user.get("user", "unknown"),
            client_id=current_user.get("client_id", "unknown"),
            ip_address=source_ip,
            user_agent=user_agent,
            message_id=message_id,
            routing_key=routing_key,
            action="publish",
            result="error",
            details=json.dumps({"error": str(e)})
        )
        
        logger.error("Errore pubblicazione messaggio", 
                    error=str(e), 
                    message_id=message_id,
                    trace_id=request.trace_id,
                    processing_time_ms=processing_time_ms)
        
        # Determina codice errore appropriato
        error_code = "INTERNAL_ERROR"
        status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
        
        if "rabbitmq" in str(e).lower() or "connection" in str(e).lower():
            error_code = "SERVICE_UNAVAILABLE"
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        elif "validation" in str(e).lower() or "invalid" in str(e).lower():
            error_code = "BAD_REQUEST"
            status_code = status.HTTP_400_BAD_REQUEST
        
        raise HTTPException(
            status_code=status_code,
            detail=f"Errore pubblicazione messaggio: {str(e)}"
        )

@app.get("/metrics")
async def metrics():
    """Endpoint per metriche Prometheus"""
    data = generate_latest()
    return Response(content=data, media_type=CONTENT_TYPE_LATEST)

if __name__ == "__main__":
    import uvicorn
    import os
    
    # Debug: log configurazione TLS
    # Leggi anche direttamente da env per debug
    gateway_tls_env_raw = os.getenv("GATEWAY_TLS_ENABLED", "NOT_SET")
    certfile_env_raw = os.getenv("GATEWAY_TLS_CERTFILE", "NOT_SET")
    keyfile_env_raw = os.getenv("GATEWAY_TLS_KEYFILE", "NOT_SET")
    
    logger.info("Configurazione TLS Gateway",
                tls_enabled=settings.gateway_tls_enabled,
                tls_enabled_env=gateway_tls_env_raw,
                certfile=settings.gateway_tls_certfile,
                certfile_env=certfile_env_raw,
                keyfile=settings.gateway_tls_keyfile,
                keyfile_env=keyfile_env_raw,
                certfile_exists=os.path.exists(settings.gateway_tls_certfile) if settings.gateway_tls_certfile else False,
                keyfile_exists=os.path.exists(settings.gateway_tls_keyfile) if settings.gateway_tls_keyfile else False)
    
    ssl_certfile = settings.gateway_tls_certfile if settings.gateway_tls_enabled else None
    ssl_keyfile = settings.gateway_tls_keyfile if settings.gateway_tls_enabled else None

    if settings.gateway_tls_enabled and (not ssl_certfile or not ssl_keyfile):
        logger.warning("TLS attivo ma cert/key mancanti: fallback a HTTP",
                       certfile=ssl_certfile, keyfile=ssl_keyfile,
                       certfile_exists=os.path.exists(ssl_certfile) if ssl_certfile else False,
                       keyfile_exists=os.path.exists(ssl_keyfile) if ssl_keyfile else False)
        ssl_certfile = None
        ssl_keyfile = None
    elif settings.gateway_tls_enabled:
        # Verifica che i file esistano
        if not os.path.exists(ssl_certfile):
            logger.error("Certificato TLS non trovato", path=ssl_certfile)
            ssl_certfile = None
        if not os.path.exists(ssl_keyfile):
            logger.error("Chiave TLS non trovata", path=ssl_keyfile)
            ssl_keyfile = None
        if not ssl_certfile or not ssl_keyfile:
            logger.warning("TLS disabilitato per file mancanti")
            ssl_certfile = None
            ssl_keyfile = None

    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
        reload=settings.debug,
    )

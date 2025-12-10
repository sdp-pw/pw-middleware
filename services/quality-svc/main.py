#!/usr/bin/env python3
"""
Quality Service - SDP.PW Middleware
Servizio specializzato per elaborazione non-conformità di qualità
Consuma messaggi qa.# da RabbitMQ e salva risultati su PostgreSQL
"""

import asyncio
import json
import logging
import os
import signal
import sys
import time
import ssl
import threading
from datetime import datetime
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field

import pika
import pika.exceptions
import structlog
import asyncpg
from prometheus_client import Counter, Histogram, start_http_server
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings

# Configurazione logging strutturato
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
    """Configurazione del servizio"""
    
    # RabbitMQ
    rabbitmq_url: str = "amqps://admin:admin@sdp-pw-rabbitmq:5671/"
    rabbitmq_exchange: str = "factory.events"
    queue_name: str = "quality.q"
    routing_key: str = "qa.#"
    rabbitmq_tls_enabled: bool = True
    rabbitmq_ca_cert: Optional[str] = None
    rabbitmq_client_cert: Optional[str] = None
    rabbitmq_client_key: Optional[str] = None
    
    # Database
    database_url: str = "postgresql://sdp_user:sdp_password@postgres:5432/sdp_db?sslmode=require"
    database_ssl_enabled: bool = True
    database_ca_cert: Optional[str] = None
    
    # Service
    service_name: str = "quality-svc"
    log_level: str = "INFO"
    
    # Metrics
    metrics_host: str = "0.0.0.0"
    metrics_port: int = 9001
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()

# Metriche Prometheus
QUALITY_MESSAGES_TOTAL = Counter(
    "quality_messages_total",
    "Conteggio messaggi elaborati dal quality service",
    ["result"]
)
QUALITY_PROCESSING_SECONDS = Histogram(
    "quality_message_processing_seconds",
    "Latenza elaborazione messaggi quality",
    ["result"]
)

# Modelli Pydantic
class QualityMessagePayload(BaseModel):
    """Payload messaggio qualità"""
    lot_id: str
    station_id: str
    code: str
    severity: str
    measured_value: float
    spec_range: List[float]
    description: Optional[str] = None

class QualityMessage(BaseModel):
    """Messaggio completo da RabbitMQ"""
    message_id: str
    routing_key: str
    message_type: str
    trace_id: str
    payload: QualityMessagePayload
    timestamp: datetime

# Gestione Database PostgreSQL
class DatabaseManager:
    """Gestore connessione e operazioni PostgreSQL"""
    
    def __init__(self):
        self.pool = None
        self.connected = False
    
    async def connect(self):
        """Connette al database PostgreSQL e verifica/crea tabelle necessarie"""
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
            
            # Verifica/crea tabella qa_quality_non_conformities se non esiste
            await self.ensure_quality_table()
        except Exception as e:
            logger.error("Errore connessione database", error=str(e))
            self.connected = False
            raise
    
    async def ensure_quality_table(self):
        """Verifica e crea la tabella qa_quality_non_conformities se non esiste"""
        try:
            async with self.pool.acquire() as conn:
                # Verifica se la tabella esiste
                table_check = """
                    SELECT EXISTS (
                        SELECT FROM information_schema.tables 
                        WHERE table_schema = 'public' 
                        AND table_name = 'qa_quality_non_conformities'
                    );
                """
                table_exists = await conn.fetchval(table_check)
                
                if not table_exists:
                    logger.warning("Tabella qa_quality_non_conformities non trovata, creazione in corso...")
                    create_table = """
                        CREATE TABLE qa_quality_non_conformities (
                            id SERIAL PRIMARY KEY,
                            message_id VARCHAR(255) NOT NULL,
                            lot_id VARCHAR(100) NOT NULL,
                            station_id VARCHAR(100) NOT NULL,
                            code VARCHAR(100) NOT NULL,
                            severity VARCHAR(50) NOT NULL,
                            measured_value NUMERIC,
                            spec_range_min NUMERIC,
                            spec_range_max NUMERIC,
                            description TEXT,
                            status VARCHAR(50) DEFAULT 'open',
                            assigned_to VARCHAR(255),
                            resolution_notes TEXT,
                            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                            updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                        );
                    """
                    await conn.execute(create_table)
                    
                    # Crea indici
                    indexes = [
                        "CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_lot_id ON qa_quality_non_conformities(lot_id);",
                        "CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_station_id ON qa_quality_non_conformities(station_id);",
                        "CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_code ON qa_quality_non_conformities(code);",
                        "CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_severity ON qa_quality_non_conformities(severity);",
                        "CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_status ON qa_quality_non_conformities(status);",
                        "CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_created_at ON qa_quality_non_conformities(created_at);"
                    ]
                    for index_sql in indexes:
                        await conn.execute(index_sql)
                    
                    logger.info("Tabella qa_quality_non_conformities creata con successo")
                else:
                    logger.info("Tabella qa_quality_non_conformities verificata")
        except Exception as e:
            logger.error("Errore verifica/creazione tabella qa_quality_non_conformities", error=str(e))
            # Non bloccare l'avvio se la tabella esiste già ma c'è un errore di verifica
    
    async def disconnect(self):
        """Disconnette dal database"""
        if self.pool:
            await self.pool.close()
            self.connected = False
            logger.info("Disconnesso dal database PostgreSQL")
    
    async def check_message_processed(self, message_id: str) -> bool:
        """Verifica se un messaggio è già stato processato (idempotenza)"""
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
    
    async def save_non_conformity(self, message_id: str, lot_id: str, station_id: str,
                                 code: str, severity: str, measured_value: float,
                                 spec_range_min: Optional[float], spec_range_max: Optional[float],
                                 description: Optional[str], status: str,
                                 assigned_to: Optional[str] = None) -> int:
        """Salva o aggiorna non-conformità su database"""
        try:
            async with self.pool.acquire() as conn:
                # Verifica se esiste già (idempotenza)
                existing_query = "SELECT id FROM qa_quality_non_conformities WHERE message_id = $1"
                existing_id = await conn.fetchval(existing_query, message_id)
                
                if existing_id:
                    # Aggiorna esistente
                    update_query = """
                        UPDATE qa_quality_non_conformities
                        SET severity = $2, status = $3, assigned_to = $4, updated_at = NOW()
                        WHERE message_id = $1
                    """
                    await conn.execute(
                        update_query, message_id, severity, status, assigned_to
                    )
                    logger.info("Non-conformità aggiornata", message_id=message_id)
                    return existing_id
                else:
                    # Crea nuova
                    insert_query = """
                        INSERT INTO qa_quality_non_conformities 
                        (message_id, lot_id, station_id, code, severity, measured_value,
                         spec_range_min, spec_range_max, description, status, assigned_to,
                         created_at, updated_at)
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, NOW(), NOW())
                        RETURNING id
                    """
                    nc_id = await conn.fetchval(
                        insert_query, message_id, lot_id, station_id, code, severity,
                        measured_value, spec_range_min, spec_range_max, description,
                        status, assigned_to
                    )
                    logger.info("Non-conformità salvata", message_id=message_id, id=nc_id)
                    return nc_id
        except Exception as e:
            logger.error("Errore salvataggio non-conformità", error=str(e))
            raise
    
    async def get_stats(self) -> Dict[str, Any]:
        """Ottiene statistiche del servizio"""
        try:
            async with self.pool.acquire() as conn:
                total = await conn.fetchval(
                    "SELECT COUNT(*) FROM qa_quality_non_conformities"
                )
                high = await conn.fetchval(
                    "SELECT COUNT(*) FROM qa_quality_non_conformities WHERE severity = 'HIGH'"
                )
                medium = await conn.fetchval(
                    "SELECT COUNT(*) FROM qa_quality_non_conformities WHERE severity = 'MEDIUM'"
                )
                low = await conn.fetchval(
                    "SELECT COUNT(*) FROM qa_quality_non_conformities WHERE severity = 'LOW'"
                )
                open_status = await conn.fetchval(
                    "SELECT COUNT(*) FROM qa_quality_non_conformities WHERE status = 'open'"
                )
                resolved = await conn.fetchval(
                    "SELECT COUNT(*) FROM qa_quality_non_conformities WHERE status = 'resolved'"
                )
                
                return {
                    "total_nc": total,
                    "high_severity": high,
                    "medium_severity": medium,
                    "low_severity": low,
                    "open_status": open_status,
                    "resolved_status": resolved,
                    "service_name": settings.service_name
                }
        except Exception as e:
            logger.error("Errore recupero statistiche", error=str(e))
            return {}

# Quality Service
class QualityService:
    """Servizio per elaborazione non-conformità qualità"""
    
    def __init__(self):
        self.db_manager = DatabaseManager()
        self.rabbitmq_connection: Optional[pika.BlockingConnection] = None
        self.rabbitmq_channel: Optional[pika.channel.Channel] = None
        self.running = False
        self.stop_event = asyncio.Event()
    
    async def start(self):
        """Avvia il servizio"""
        logger.info("Avvio Quality Service", service_name=settings.service_name)
        
        # Connessione database
        await self.db_manager.connect()
        
        # Connessione RabbitMQ
        await self.connect_rabbitmq()
        
        # Setup consumer
        await self.setup_consumer()
        
        self.running = True
        logger.info("Quality Service avviato con successo")
        
        # Avvia consumo messaggi
        await self.consume_messages()
    
    async def stop(self):
        """Ferma il servizio con shutdown pulito"""
        logger.info("Arresto Quality Service")
        
        self.running = False
        self.stop_event.set()
        
        # Ferma consumo messaggi
        try:
            if self.rabbitmq_channel and self.rabbitmq_channel.is_open:
                self.rabbitmq_channel.stop_consuming()
        except Exception as e:
            logger.warning("Errore fermata consumo messaggi", error=str(e))
        
        # Chiudi connessioni RabbitMQ
        try:
            if self.rabbitmq_connection and not self.rabbitmq_connection.is_closed:
                self.rabbitmq_connection.close()
        except Exception as e:
            logger.warning("Errore chiusura connessione RabbitMQ", error=str(e))
        
        # Chiudi connessione database
        try:
            await self.db_manager.disconnect()
        except Exception as e:
            logger.warning("Errore disconnessione database", error=str(e))
        
        logger.info("Quality Service arrestato")
    
    async def connect_rabbitmq(self, max_retries: int = 3, retry_delay: int = 5):
        """Connette a RabbitMQ con retry automatico"""
        for attempt in range(max_retries):
            try:
                logger.info("Connessione RabbitMQ...", attempt=attempt + 1, max_retries=max_retries)
                
                parameters = pika.URLParameters(settings.rabbitmq_url)
                # Timeout connessione
                parameters.connection_attempts = 3
                parameters.retry_delay = 2
                
                if settings.rabbitmq_tls_enabled:
                    context = ssl.create_default_context(cafile=settings.rabbitmq_ca_cert)
                    if settings.rabbitmq_client_cert and settings.rabbitmq_client_key:
                        context.load_cert_chain(
                            certfile=settings.rabbitmq_client_cert,
                            keyfile=settings.rabbitmq_client_key
                        )
                    parameters.ssl_options = pika.SSLOptions(context)
                
                self.rabbitmq_connection = pika.BlockingConnection(parameters)
                self.rabbitmq_channel = self.rabbitmq_connection.channel()
                
                logger.info("RabbitMQ connesso")
                return
            except Exception as e:
                logger.warning("Errore connessione RabbitMQ", 
                             error=str(e), 
                             attempt=attempt + 1,
                             max_retries=max_retries)
                
                if attempt < max_retries - 1:
                    await asyncio.sleep(retry_delay)
                    continue
                else:
                    logger.error("Impossibile connettersi a RabbitMQ dopo tutti i tentativi")
                    raise
    
    async def setup_consumer(self):
        """Configura il consumer RabbitMQ"""
        try:
            logger.info("Setup consumer RabbitMQ...")
            
            # Dichiara exchange
            self.rabbitmq_channel.exchange_declare(
                exchange=settings.rabbitmq_exchange,
                exchange_type='topic',
                durable=True
            )
            
            self.rabbitmq_channel.queue_declare(
                queue=settings.queue_name,
                durable=True,
                arguments={
                    'x-message-ttl': 3600000,  # 1 ora in millisecondi
                    'x-dead-letter-exchange': 'factory.events.dlx',
                    'x-dead-letter-routing-key': 'quality.dlq'
                }
            )
            
            # Binding queue all'exchange
            self.rabbitmq_channel.queue_bind(
                exchange=settings.rabbitmq_exchange,
                queue=settings.queue_name,
                routing_key=settings.routing_key
            )
            
            logger.info("Consumer configurato", 
                       queue=settings.queue_name, 
                       routing_key=settings.routing_key)
        except Exception as e:
            logger.error("Errore setup consumer", error=str(e))
            raise
    
    async def consume_messages(self):
        """Consuma messaggi da RabbitMQ con gestione riconnessione"""
        logger.info("Avvio consumo messaggi...")
        
        def callback(ch, method, properties, body):
            """Callback per elaborazione messaggio"""
            asyncio.create_task(self.process_message(ch, method, properties, body))
        
        # Configura consumer con prefetch per bilanciare carico
        self.rabbitmq_channel.basic_qos(prefetch_count=10)
        
        # Configura consumer
        self.rabbitmq_channel.basic_consume(
            queue=settings.queue_name,
            on_message_callback=callback,
            auto_ack=False
        )
        
        # Avvia consumo in thread separato con retry su riconnessione
        def consume_loop():
            while self.running:
                try:
                    self.rabbitmq_channel.start_consuming()
                except pika.exceptions.ConnectionClosed:
                    if self.running:
                        logger.warning("Connessione RabbitMQ chiusa, tentativo riconnessione...")
                        try:
                            asyncio.run(self.connect_rabbitmq())
                            asyncio.run(self.setup_consumer())
                            # Riconfigura consumer dopo riconnessione
                            self.rabbitmq_channel.basic_qos(prefetch_count=10)
                            self.rabbitmq_channel.basic_consume(
                                queue=settings.queue_name,
                                on_message_callback=callback,
                                auto_ack=False
                            )
                        except Exception as e:
                            logger.error("Errore riconnessione RabbitMQ", error=str(e))
                            if self.running:
                                time.sleep(5)  # Attesa prima retry
                    else:
                        break
                except Exception as e:
                    logger.error("Errore consumo messaggi", error=str(e))
                    if self.running:
                        time.sleep(5)  # Attesa prima retry
        
        consume_thread = threading.Thread(target=consume_loop, daemon=True)
        consume_thread.start()
        
        # Attendi stop event
        await self.stop_event.wait()
        
        # Ferma consumo
        try:
            if self.rabbitmq_channel and self.rabbitmq_channel.is_open:
                self.rabbitmq_channel.stop_consuming()
        except Exception as e:
            logger.warning("Errore fermata consumo", error=str(e))
    
    async def process_message(self, channel, method, properties, body):
        """Elabora un singolo messaggio"""
        start_time = time.time()
        message_id = "unknown"
        
        try:
            # Parse messaggio
            message_data = json.loads(body.decode('utf-8'))
            quality_msg = QualityMessage(**message_data)
            
            message_id = quality_msg.message_id
            logger.info("Elaborazione messaggio", 
                       message_id=message_id, 
                       routing_key=quality_msg.routing_key)
            
            # Verifica idempotenza
            if await self.db_manager.check_message_processed(message_id):
                logger.info("Messaggio già processato, skip", message_id=message_id)
                QUALITY_MESSAGES_TOTAL.labels(result="duplicate").inc()
                QUALITY_PROCESSING_SECONDS.labels(result="duplicate").observe(time.time() - start_time)
                channel.basic_ack(delivery_tag=method.delivery_tag)
                return
            
            # Elabora non-conformità
            status, assigned_to = self.apply_business_rules(quality_msg.payload)
            
            # Calcola range specifiche
            spec_range_min = None
            spec_range_max = None
            if len(quality_msg.payload.spec_range) >= 2:
                spec_range_min = quality_msg.payload.spec_range[0]
                spec_range_max = quality_msg.payload.spec_range[1]
            
            # Salva su database
            nc_id = await self.db_manager.save_non_conformity(
                message_id=message_id,
                lot_id=quality_msg.payload.lot_id,
                station_id=quality_msg.payload.station_id,
                code=quality_msg.payload.code,
                severity=quality_msg.payload.severity,
                measured_value=quality_msg.payload.measured_value,
                spec_range_min=spec_range_min,
                spec_range_max=spec_range_max,
                description=quality_msg.payload.description,
                status=status,
                assigned_to=assigned_to
            )
            
            # Marca messaggio come processato
            payload_hash = self.generate_payload_hash(quality_msg.payload.model_dump())
            await self.db_manager.mark_message_processed(
                message_id=message_id,
                routing_key=quality_msg.routing_key,
                message_type=quality_msg.message_type,
                trace_id=quality_msg.trace_id,
                payload_hash=payload_hash,
                processed_by=settings.service_name
            )
            
            # Acknowledge messaggio
            channel.basic_ack(delivery_tag=method.delivery_tag)
            
            processing_time = (time.time() - start_time) * 1000
            QUALITY_MESSAGES_TOTAL.labels(result="success").inc()
            QUALITY_PROCESSING_SECONDS.labels(result="success").observe(processing_time / 1000.0)
            logger.info("Non-conformità elaborata",
                       message_id=message_id,
                       code=quality_msg.payload.code,
                       severity=quality_msg.payload.severity,
                       processing_time_ms=processing_time)
            
        except json.JSONDecodeError as e:
            logger.error("Errore parsing messaggio", error=str(e))
            QUALITY_MESSAGES_TOTAL.labels(result="parse_error").inc()
            QUALITY_PROCESSING_SECONDS.labels(result="parse_error").observe(time.time() - start_time)
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        except Exception as e:
            logger.error("Errore elaborazione messaggio", 
                        message_id=message_id, 
                        error=str(e))
            QUALITY_MESSAGES_TOTAL.labels(result="error").inc()
            QUALITY_PROCESSING_SECONDS.labels(result="error").observe(time.time() - start_time)
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
    
    def apply_business_rules(self, payload: QualityMessagePayload) -> tuple[str, Optional[str]]:
        """Applica regole di business per determinare status e assegnazione"""
        status = "open"
        assigned_to = None
        
        # Regola 1: Severità HIGH o CRITICAL richiede assegnazione immediata
        if payload.severity in ("HIGH", "CRITICAL"):
            assigned_to = "quality-manager"
            status = "assigned"
        
        # Regola 2: Severità MEDIUM richiede review
        elif payload.severity == "MEDIUM":
            status = "pending_review"
        
        # Regola 3: Severità LOW va in monitoring
        elif payload.severity == "LOW":
            status = "monitoring"
        
        # Regola 4: Valori fuori range critici - escalation automatica
        if len(payload.spec_range) >= 2:
            spec_min, spec_max = payload.spec_range[0], payload.spec_range[1]
            if payload.measured_value < spec_min or payload.measured_value > spec_max:
                if payload.severity == "LOW":
                    # Escalation automatica
                    return "pending_review", None
        
        return status, assigned_to
    
    def generate_payload_hash(self, payload: Dict[str, Any]) -> str:
        """Genera hash del payload per idempotenza"""
        import hashlib
        payload_str = json.dumps(payload, sort_keys=True)
        return hashlib.sha256(payload_str.encode()).hexdigest()

async def main():
    """Funzione principale"""
    # Crea servizio
    service = QualityService()
    
    # Avvia endpoint metriche Prometheus
    start_http_server(settings.metrics_port, addr=settings.metrics_host)
    logger.info("Endpoint metriche avviato",
                host=settings.metrics_host,
                port=settings.metrics_port)
    
    # Gestione segnali di sistema
    def signal_handler(sig, frame):
        logger.info("Segnale di stop ricevuto")
        asyncio.create_task(service.stop())
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    try:
        # Avvia servizio
        await service.start()
    except KeyboardInterrupt:
        logger.info("Interruzione da tastiera")
    except Exception as e:
        logger.error("Errore avvio servizio", error=str(e))
        sys.exit(1)
    finally:
        # Stampa statistiche finali
        stats = await service.db_manager.get_stats()
        logger.info("Statistiche finali", **stats)

if __name__ == "__main__":
    asyncio.run(main())

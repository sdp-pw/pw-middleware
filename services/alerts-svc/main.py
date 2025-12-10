#!/usr/bin/env python3
"""
Alerts Service - SDP.PW Middleware
Servizio specializzato per rilevamento anomalie in telemetria
Consuma messaggi telemetry.# da RabbitMQ e rileva anomalie
"""

import asyncio
import json
import logging
import math
import os
import signal
import sys
import time
import ssl
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field
from collections import deque

import aio_pika
import structlog
import asyncpg
from prometheus_client import Counter, Histogram, start_http_server, Gauge
from pydantic import BaseModel, Field, ConfigDict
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
    # Default: amqps:// per TLS (porta 5671), sovrascrivibile via RABBITMQ_URL
    rabbitmq_url: str = "amqps://admin:admin@sdp-pw-rabbitmq:5671/"
    rabbitmq_exchange: str = "factory.events"
    queue_name: str = "alerts.q"
    routing_key: str = "telemetry.#"
    rabbitmq_tls_enabled: bool = True
    rabbitmq_ca_cert: Optional[str] = None
    rabbitmq_client_cert: Optional[str] = None
    rabbitmq_client_key: Optional[str] = None
    
    # Database
    # Default: postgresql:// con sslmode=require per TLS, hostname 'postgres' (nome servizio nella rete)
    database_url: str = "postgresql://sdp_user:sdp_password@postgres:5432/sdp_db?sslmode=require"
    database_ssl_enabled: bool = True
    database_ca_cert: Optional[str] = None
    
    # Anomaly Detection
    z_score_threshold: float = 2.5
    window_size: int = 50
    
    # Metrics
    metrics_host: str = "0.0.0.0"
    metrics_port: int = 9002
    
    # Service
    service_name: str = "alerts-svc"
    log_level: str = "INFO"
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()

# Metriche Prometheus
ALERTS_MESSAGES_TOTAL = Counter(
    "alerts_messages_total",
    "Conteggio messaggi telemetria elaborati",
    ["result"]
)
ALERTS_PROCESSING_SECONDS = Histogram(
    "alerts_message_processing_seconds",
    "Latenza elaborazione messaggi telemetria",
    ["result"]
)
ALERTS_ANOMALIES_TOTAL = Counter(
    "alerts_anomalies_total",
    "Conteggio anomalie rilevate"
)

TELEMETRY_SENSOR_VALUE = Gauge(
    "telemetry_sensor_value",
    "Ultimo valore ricevuto da un sensore di telemetria",
    ["line_id", "station_id", "metric"]
)

# Modelli Pydantic
class TelemetryMessagePayload(BaseModel):
    """Payload messaggio telemetria"""
    line_id: str
    station_id: str
    metric: str
    value: float
    unit: str

class TelemetryMessage(BaseModel):
    """Messaggio completo da RabbitMQ"""
    model_config = ConfigDict(extra='ignore')
    
    message_id: str
    routing_key: str
    message_type: str
    trace_id: str
    payload: TelemetryMessagePayload
    timestamp: datetime

@dataclass
class MetricStats:
    """Statistiche per rilevamento anomalie"""
    values: deque = field(default_factory=lambda: deque(maxlen=settings.window_size))
    mean: float = 0.0
    std_dev: float = 0.0
    count: int = 0
    last_update: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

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
            
            # Verifica/crea tabella al_detected_anomalies se non esiste
            await self.ensure_anomalies_table()
        except Exception as e:
            logger.error("Errore connessione database", error=str(e))
            self.connected = False
            raise
    
    async def ensure_anomalies_table(self):
        """Verifica e crea la tabella al_detected_anomalies se non esiste"""
        try:
            async with self.pool.acquire() as conn:
                # Verifica se la tabella esiste
                table_check = """
                    SELECT EXISTS (
                        SELECT FROM information_schema.tables 
                        WHERE table_schema = 'public' 
                        AND table_name = 'al_detected_anomalies'
                    );
                """
                table_exists = await conn.fetchval(table_check)
                
                if not table_exists:
                    logger.warning("Tabella al_detected_anomalies non trovata, creazione in corso...")
                    create_table = """
                        CREATE TABLE al_detected_anomalies (
                            id SERIAL PRIMARY KEY,
                            message_id VARCHAR(255) NOT NULL,
                            line_id VARCHAR(100) NOT NULL,
                            station_id VARCHAR(100) NOT NULL,
                            metric VARCHAR(100) NOT NULL,
                            value NUMERIC NOT NULL,
                            unit VARCHAR(50),
                            anomaly_type VARCHAR(100) NOT NULL,
                            anomaly_score NUMERIC NOT NULL,
                            threshold_min NUMERIC,
                            threshold_max NUMERIC,
                            z_score NUMERIC,
                            description TEXT,
                            status VARCHAR(50) DEFAULT 'active',
                            acknowledged_by VARCHAR(255),
                            acknowledged_at TIMESTAMP WITH TIME ZONE,
                            resolved_at TIMESTAMP WITH TIME ZONE,
                            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                        );
                    """
                    await conn.execute(create_table)
                    
                    # Crea indici
                    indexes = [
                        "CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_line_id ON al_detected_anomalies(line_id);",
                        "CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_station_id ON al_detected_anomalies(station_id);",
                        "CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_metric ON al_detected_anomalies(metric);",
                        "CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_type ON al_detected_anomalies(anomaly_type);",
                        "CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_status ON al_detected_anomalies(status);",
                        "CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_created_at ON al_detected_anomalies(created_at);"
                    ]
                    for index_sql in indexes:
                        await conn.execute(index_sql)
                    
                    logger.info("Tabella al_detected_anomalies creata con successo")
                else:
                    logger.info("Tabella al_detected_anomalies verificata")
        except Exception as e:
            logger.error("Errore verifica/creazione tabella al_detected_anomalies", error=str(e))
    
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
    
    async def save_anomaly(self, message_id: str, line_id: str, station_id: str,
                          metric: str, value: float, unit: str,
                          anomaly_type: str, anomaly_score: float,
                          z_score: float, description: str) -> int:
        """Salva o aggiorna anomalia su database"""
        try:
            async with self.pool.acquire() as conn:
                # Verifica se esiste già (idempotenza)
                existing_query = "SELECT id FROM al_detected_anomalies WHERE message_id = $1"
                existing_id = await conn.fetchval(existing_query, message_id)
                
                if existing_id:
                    # Aggiorna esistente
                    update_query = """
                        UPDATE al_detected_anomalies
                        SET anomaly_score = $2, z_score = $3, description = $4, updated_at = NOW()
                        WHERE message_id = $1
                    """
                    await conn.execute(
                        update_query, message_id, anomaly_score, z_score, description
                    )
                    logger.info("Anomalia aggiornata", message_id=message_id)
                    return existing_id
                else:
                    # Crea nuova
                    insert_query = """
                        INSERT INTO al_detected_anomalies 
                        (message_id, line_id, station_id, metric, value, unit,
                         anomaly_type, anomaly_score, z_score, description, status,
                         created_at)
                        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'active', NOW())
                        RETURNING id
                    """
                    anomaly_id = await conn.fetchval(
                        insert_query, message_id, line_id, station_id, metric, value,
                        unit, anomaly_type, anomaly_score, z_score, description
                    )
                    logger.info("Anomalia salvata", message_id=message_id, id=anomaly_id)
                    return anomaly_id
        except Exception as e:
            logger.error("Errore salvataggio anomalia", error=str(e))
            raise
    
    async def get_stats(self) -> Dict[str, Any]:
        """Ottiene statistiche del servizio"""
        try:
            async with self.pool.acquire() as conn:
                total = await conn.fetchval(
                    "SELECT COUNT(*) FROM al_detected_anomalies"
                )
                active = await conn.fetchval(
                    "SELECT COUNT(*) FROM al_detected_anomalies WHERE status = 'active'"
                )
                acknowledged = await conn.fetchval(
                    "SELECT COUNT(*) FROM al_detected_anomalies WHERE status = 'acknowledged'"
                )
                resolved = await conn.fetchval(
                    "SELECT COUNT(*) FROM al_detected_anomalies WHERE status = 'resolved'"
                )
                
                return {
                    "total_anomalies": total,
                    "active_anomalies": active,
                    "acknowledged_anomalies": acknowledged,
                    "resolved_anomalies": resolved,
                    "service_name": settings.service_name
                }
        except Exception as e:
            logger.error("Errore recupero statistiche", error=str(e))
            return {}

# Alerts Service
class AlertsService:
    """Servizio per rilevamento anomalie"""
    
    def __init__(self):
        self.db_manager = DatabaseManager()
        self.metric_stats: Dict[str, MetricStats] = {}
        self.stats_lock = asyncio.Lock() # Usiamo asyncio.Lock ora
        self.stop_event = asyncio.Event()
    
    async def start(self):
        """Avvia il servizio"""
        logger.info("Avvio Alerts Service", service_name=settings.service_name)
        
        # Connessione database
        await self.db_manager.connect()
        
        # Avvia consumo RabbitMQ
        await self.consume()
    
    async def stop(self):
        """Ferma il servizio con shutdown pulito"""
        logger.info("Arresto Alerts Service")
        self.stop_event.set()
        
        # Chiudi connessione database
        try:
            await self.db_manager.disconnect()
        except Exception as e:
            logger.warning("Errore disconnessione database", error=str(e))
        
        logger.info("Alerts Service arrestato")
    
    async def consume(self):
        """Loop di consumo messaggi con aio-pika"""
        while not self.stop_event.is_set():
            try:
                logger.info("Connessione a RabbitMQ...")
                
                # Configurazione SSL
                ssl_context = None
                if settings.rabbitmq_tls_enabled:
                    ssl_context = ssl.create_default_context(cafile=settings.rabbitmq_ca_cert)
                    if settings.rabbitmq_client_cert and settings.rabbitmq_client_key:
                        ssl_context.load_cert_chain(
                            certfile=settings.rabbitmq_client_cert,
                            keyfile=settings.rabbitmq_client_key
                        )
                
                # Connessione
                connection = await aio_pika.connect_robust(
                    settings.rabbitmq_url,
                    ssl_context=ssl_context
                )
                
                async with connection:
                    logger.info("Connesso a RabbitMQ")
                    
                    # Canale con prefetch
                    channel = await connection.channel()
                    await channel.set_qos(prefetch_count=10)
                    
                    # Dichiarazione exchange e coda
                    exchange = await channel.declare_exchange(
                        settings.rabbitmq_exchange, 
                        aio_pika.ExchangeType.TOPIC, 
                        durable=True
                    )
                    
                    queue = await channel.declare_queue(
                        settings.queue_name,
                        durable=True,
                        arguments={
                            'x-message-ttl': 3600000,
                            'x-dead-letter-exchange': 'factory.events.dlx',
                            'x-dead-letter-routing-key': 'alerts.dlq'
                        }
                    )
                    
                    await queue.bind(exchange, routing_key=settings.routing_key)
                    
                    logger.info("Consumer avviato", queue=settings.queue_name)
                    
                    # Loop di consumo messaggi
                    async with queue.iterator() as queue_iter:
                        async for message in queue_iter:
                            if self.stop_event.is_set():
                                break
                                
                            async with message.process():
                                await self.process_message(message)
            
            except asyncio.CancelledError:
                logger.info("Consumo interrotto")
                break
            except Exception as e:
                logger.error("Errore nel loop di consumo RabbitMQ", error=str(e))
                await asyncio.sleep(5) # Attesa prima di riconnettersi

    async def process_message(self, message: aio_pika.IncomingMessage):
        """Elabora un singolo messaggio"""
        start_time = time.time()
        message_id = "unknown"
        
        try:
            # Parse messaggio
            body_data = json.loads(message.body.decode('utf-8'))
            
            # Debug per confermare che il codice è aggiornato
            logger.info("DEBUG: process_message flat data", data_keys=list(body_data.keys()))

            # Costruisci il dizionario strutturato per Pydantic
            # Il messaggio arriva "piatto" dal gateway, ma il modello lo aspetta annidato
            full_message_data = {
                "message_id": body_data.get("message_id", "unknown"),
                "routing_key": message.routing_key,
                "message_type": body_data.get("message_type", "unknown"),
                "trace_id": body_data.get("trace_id", "unknown"),
                "timestamp": datetime.now(timezone.utc),
                "payload": body_data # Passa tutto il body come payload
            }
            
            # Debug per confermare la struttura
            logger.info("DEBUG: full_message_data structure", keys=list(full_message_data.keys()))

            telemetry_msg = TelemetryMessage(**full_message_data)
            
            message_id = telemetry_msg.message_id
            
            # Set the new telemetry_sensor_value gauge
            TELEMETRY_SENSOR_VALUE.labels(
                line_id=telemetry_msg.payload.line_id,
                station_id=telemetry_msg.payload.station_id,
                metric=telemetry_msg.payload.metric
            ).set(telemetry_msg.payload.value)
            
            # Rileva anomalie
            anomalies = await self.detect_anomalies(telemetry_msg)
            
            # Salva anomalie su database
            for anomaly in anomalies:
                await self.db_manager.save_anomaly(
                    message_id=anomaly['message_id'],
                    line_id=anomaly['line_id'],
                    station_id=anomaly['station_id'],
                    metric=anomaly['metric'],
                    value=anomaly['value'],
                    unit=anomaly['unit'],
                    anomaly_type=anomaly['anomaly_type'],
                    anomaly_score=anomaly['anomaly_score'],
                    z_score=anomaly['z_score'],
                    description=anomaly['description']
                )
            
            # Marca messaggio come processato
            payload_hash = self.generate_payload_hash(telemetry_msg.payload.model_dump())
            await self.db_manager.mark_message_processed(
                message_id=message_id,
                routing_key=message.routing_key,
                message_type=telemetry_msg.message_type,
                trace_id=telemetry_msg.trace_id,
                payload_hash=payload_hash,
                processed_by=settings.service_name
            )
            
            # Nota: aio-pika gestisce l'ACK automaticamente se usiamo "async with message.process():"
            # Non serve chiamare message.ack() esplicitamente se non c'è errore.
            
            processing_time = (time.time() - start_time) * 1000
            ALERTS_MESSAGES_TOTAL.labels(result="success").inc()
            ALERTS_PROCESSING_SECONDS.labels(result="success").observe(processing_time / 1000.0)
            
            if len(anomalies) > 0:
                ALERTS_ANOMALIES_TOTAL.inc(len(anomalies))
                logger.info("Anomalie rilevate",
                           message_id=message_id,
                           count=len(anomalies),
                           processing_time_ms=processing_time)
            
        except json.JSONDecodeError as e:
            logger.error("Errore parsing messaggio", error=str(e))
            ALERTS_MESSAGES_TOTAL.labels(result="parse_error").inc()
            ALERTS_PROCESSING_SECONDS.labels(result="parse_error").observe(time.time() - start_time)
            # message.process() gestirà l'ACK/NACK in base all'eccezione, ma qui vogliamo scartarlo
            # Se solleviamo eccezione, aio-pika farà requeue (default) o nack.
            # Per scartare (dead letter), dovremmo chiamare message.reject(requeue=False)
            # Ma siamo dentro un context manager che proverà a fare ack/nack all'uscita.
            # Se l'errore è grave (parsing), meglio loggare e lasciare che il context manager gestisca
            # o fare reject esplicito e sopprimere l'errore per non fare requeue infinito.
            await message.reject(requeue=False)
            
        except Exception as e:
            logger.error("Errore elaborazione messaggio",
                        message_id=message_id,
                        error=str(e))
            ALERTS_MESSAGES_TOTAL.labels(result="error").inc()
            ALERTS_PROCESSING_SECONDS.labels(result="error").observe(time.time() - start_time)
            # Lasciamo che l'eccezione salga così aio-pika fa NACK/Requeue
            raise e
    
    async def detect_anomalies(self, msg: TelemetryMessage) -> List[Dict[str, Any]]:
        """Rileva anomalie nel messaggio di telemetria"""
        payload = msg.payload
        metric_key = f"{payload.line_id}_{payload.station_id}_{payload.metric}"
        
        # Aggiorna statistiche
        await self.update_metric_stats(metric_key, payload.value)
        
        # Ottieni statistiche per la metrica
        async with self.stats_lock:
            stats = self.metric_stats.get(metric_key)
        
        if not stats or stats.count < 10:  # Serve almeno 10 valori per calcolare Z-score
            return []
        
        anomalies = []
        
        # Calcola Z-score
        if stats.std_dev > 0:
            z_score = (payload.value - stats.mean) / stats.std_dev
        else:
            return []
        
        # Rileva anomalia se Z-score supera soglia
        if abs(z_score) > settings.z_score_threshold:
            anomaly_type = "high_value" if z_score > settings.z_score_threshold else "low_value"
            description = self.generate_anomaly_description(
                payload.value, payload.unit, stats.mean, stats.std_dev, z_score, anomaly_type
            )
            
            anomaly = {
                'message_id': msg.message_id,
                'line_id': payload.line_id,
                'station_id': payload.station_id,
                'metric': payload.metric,
                'value': payload.value,
                'unit': payload.unit,
                'anomaly_type': anomaly_type,
                'anomaly_score': abs(z_score),
                'z_score': z_score,
                'description': description
            }
            
            anomalies.append(anomaly)
        
        return anomalies
    
    async def update_metric_stats(self, metric_key: str, value: float):
        """Aggiorna le statistiche per una metrica"""
        async with self.stats_lock:
            if metric_key not in self.metric_stats:
                self.metric_stats[metric_key] = MetricStats()
            
            stats = self.metric_stats[metric_key]
            stats.values.append(value)
            stats.count = len(stats.values)
            stats.mean = self.calculate_mean(list(stats.values))
            stats.std_dev = self.calculate_std_dev(list(stats.values), stats.mean)
            stats.last_update = datetime.now(timezone.utc)
    
    def calculate_mean(self, values: List[float]) -> float:
        """Calcola la media"""
        if len(values) == 0:
            return 0.0
        return sum(values) / len(values)
    
    def calculate_std_dev(self, values: List[float], mean: float) -> float:
        """Calcola la deviazione standard"""
        if len(values) < 2:
            return 0.0
        
        sum_squared_diffs = sum((v - mean) ** 2 for v in values)
        variance = sum_squared_diffs / (len(values) - 1)
        return math.sqrt(variance)
    
    def generate_anomaly_description(self, value: float, unit: str, mean: float,
                                    std_dev: float, z_score: float,
                                    anomaly_type: str) -> str:
        """Genera una descrizione per l'anomalia"""
        if anomaly_type == "high_value":
            return f"Valore anomalo alto: {value:.2f}{unit} (media: {mean:.2f}{unit}, Z-score: {z_score:.2f})"
        elif anomaly_type == "low_value":
            return f"Valore anomalo basso: {value:.2f}{unit} (media: {mean:.2f}{unit}, Z-score: {z_score:.2f})"
        else:
            return f"Anomalia rilevata: {value:.2f}{unit} (Z-score: {z_score:.2f})"
    
    def generate_payload_hash(self, payload: Dict[str, Any]) -> str:
        """Genera hash del payload per idempotenza"""
        import hashlib
        payload_str = json.dumps(payload, sort_keys=True)
        return hashlib.sha256(payload_str.encode()).hexdigest()

async def main():
    # Crea servizio
    service = AlertsService()
    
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
        # Mantieni attivo finché non viene stoppato
        while service.stop_event.is_set() is False:
            await asyncio.sleep(1)
            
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

-- ===========================================
-- Schema Database PostgreSQL - SDP.PW Middleware
-- ===========================================
-- File: services/postgres/init.sql
-- Descrizione: Crea tutti i database necessari per i servizi
--
-- Database creati:
--   - keycloak_db: per Keycloak Identity Provider
--   - sdp_db: per Gateway, Quality Service, Alerts Service
-- ===========================================

-- ===========================================
-- Creazione database necessari per i servizi
-- ===========================================

-- Nota: Il database sdp_pw non viene più creato automaticamente
-- perché POSTGRES_DB non è più impostato nel podman-compose-tls.yml
-- Se necessario rimuoverlo manualmente, eseguire:
-- DROP DATABASE IF EXISTS sdp_pw;

-- Database per Keycloak Identity Provider
-- Usa postgres/postgres per semplicità in sviluppo/test
-- NOTA: CREATE DATABASE non può essere eseguito dentro un blocco DO o transazione
-- Creiamo direttamente - durante l'inizializzazione iniziale i database non esistono ancora
CREATE DATABASE keycloak_db;

-- Database per servizi middleware (Gateway, Quality Service, Alerts Service)
CREATE DATABASE sdp_db;

-- Utente per servizi middleware (quality-svc, alerts-svc)
-- Questo comando è idempotente e non causa errori se l'utente esiste già
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sdp_user') THEN
        CREATE USER sdp_user WITH PASSWORD 'sdp_password';
    END IF;
END $$;

-- Concedi privilegi
GRANT ALL PRIVILEGES ON DATABASE sdp_db TO sdp_user;

-- Connessione al database
\c sdp_db;

-- ===========================================
-- TABELLE CONDIVISE (senza prefisso)
-- ===========================================

-- Tabella per tracciare messaggi processati (idempotenza)
-- Condivisa da Gateway, Quality Service e Alerts Service
CREATE TABLE IF NOT EXISTS processed_messages (
    message_id VARCHAR(255) PRIMARY KEY,
    routing_key VARCHAR(255) NOT NULL,
    message_type VARCHAR(255) NOT NULL,
    trace_id VARCHAR(255),
    payload_hash VARCHAR(64) NOT NULL,
    processed_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    processed_by VARCHAR(255) NOT NULL,
    status VARCHAR(50) DEFAULT 'processed',
    retry_count INTEGER DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indici per performance
CREATE INDEX IF NOT EXISTS idx_processed_messages_routing_key ON processed_messages(routing_key);
CREATE INDEX IF NOT EXISTS idx_processed_messages_processed_at ON processed_messages(processed_at);
CREATE INDEX IF NOT EXISTS idx_processed_messages_status ON processed_messages(status);
CREATE INDEX IF NOT EXISTS idx_processed_messages_trace_id ON processed_messages(trace_id);

-- ===========================================
-- TABELLE GATEWAY (prefisso gw_)
-- ===========================================

-- Tabella per audit di sicurezza
CREATE TABLE IF NOT EXISTS gw_security_audit (
    id SERIAL PRIMARY KEY,
    event_type VARCHAR(100) NOT NULL,
    event_source VARCHAR(100) NOT NULL,
    user_id VARCHAR(255),
    client_id VARCHAR(255),
    ip_address INET,
    user_agent TEXT,
    message_id VARCHAR(255),
    routing_key VARCHAR(255),
    action VARCHAR(100) NOT NULL,
    result VARCHAR(50) NOT NULL,
    details JSONB,
    timestamp TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indici per audit
CREATE INDEX IF NOT EXISTS idx_gw_security_audit_event_type ON gw_security_audit(event_type);
CREATE INDEX IF NOT EXISTS idx_gw_security_audit_timestamp ON gw_security_audit(timestamp);
CREATE INDEX IF NOT EXISTS idx_gw_security_audit_user_id ON gw_security_audit(user_id);
CREATE INDEX IF NOT EXISTS idx_gw_security_audit_client_id ON gw_security_audit(client_id);
CREATE INDEX IF NOT EXISTS idx_gw_security_audit_message_id ON gw_security_audit(message_id);

-- Tabella per audit messaggi
CREATE TABLE IF NOT EXISTS gw_message_audit (
    id SERIAL PRIMARY KEY,
    message_id VARCHAR(255) NOT NULL,
    routing_key VARCHAR(255) NOT NULL,
    message_type VARCHAR(255) NOT NULL,
    trace_id VARCHAR(255),
    payload_hash VARCHAR(64) NOT NULL,
    payload_size INTEGER,
    source_ip INET,
    user_id VARCHAR(255),
    client_id VARCHAR(255),
    gateway_timestamp TIMESTAMP WITH TIME ZONE,
    rabbitmq_timestamp TIMESTAMP WITH TIME ZONE,
    consumer_timestamp TIMESTAMP WITH TIME ZONE,
    status VARCHAR(50) NOT NULL,
    error_message TEXT,
    processing_time_ms INTEGER,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indici per message audit
CREATE INDEX IF NOT EXISTS idx_gw_message_audit_message_id ON gw_message_audit(message_id);
CREATE INDEX IF NOT EXISTS idx_gw_message_audit_routing_key ON gw_message_audit(routing_key);
CREATE INDEX IF NOT EXISTS idx_gw_message_audit_timestamp ON gw_message_audit(created_at);
CREATE INDEX IF NOT EXISTS idx_gw_message_audit_status ON gw_message_audit(status);
CREATE INDEX IF NOT EXISTS idx_gw_message_audit_trace_id ON gw_message_audit(trace_id);

-- Tabella per configurazione servizi
CREATE TABLE IF NOT EXISTS gw_service_config (
    id SERIAL PRIMARY KEY,
    service_name VARCHAR(100) NOT NULL,
    config_key VARCHAR(100) NOT NULL,
    config_value TEXT NOT NULL,
    config_type VARCHAR(50) DEFAULT 'string',
    description TEXT,
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(service_name, config_key)
);

-- Indici per service config
CREATE INDEX IF NOT EXISTS idx_gw_service_config_service_name ON gw_service_config(service_name);
CREATE INDEX IF NOT EXISTS idx_gw_service_config_key ON gw_service_config(config_key);
CREATE INDEX IF NOT EXISTS idx_gw_service_config_active ON gw_service_config(is_active);

-- Tabella per metriche di sistema
CREATE TABLE IF NOT EXISTS gw_system_metrics (
    id SERIAL PRIMARY KEY,
    metric_name VARCHAR(100) NOT NULL UNIQUE,
    metric_value NUMERIC NOT NULL,
    metric_unit VARCHAR(50),
    tags JSONB,
    timestamp TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indici per system metrics
CREATE INDEX IF NOT EXISTS idx_gw_system_metrics_name ON gw_system_metrics(metric_name);
CREATE INDEX IF NOT EXISTS idx_gw_system_metrics_timestamp ON gw_system_metrics(timestamp);

-- ===========================================
-- TABELLE QUALITY SERVICE (prefisso qa_)
-- ===========================================

-- Tabella per non-conformità
CREATE TABLE IF NOT EXISTS qa_quality_non_conformities (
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

-- Indici per quality non conformities
CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_lot_id ON qa_quality_non_conformities(lot_id);
CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_station_id ON qa_quality_non_conformities(station_id);
CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_code ON qa_quality_non_conformities(code);
CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_severity ON qa_quality_non_conformities(severity);
CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_status ON qa_quality_non_conformities(status);
CREATE INDEX IF NOT EXISTS idx_qa_quality_nc_created_at ON qa_quality_non_conformities(created_at);

-- ===========================================
-- TABELLE ALERTS SERVICE (prefisso al_)
-- ===========================================

-- Tabella per anomalie rilevate
CREATE TABLE IF NOT EXISTS al_detected_anomalies (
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

-- Indici per detected anomalies
CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_line_id ON al_detected_anomalies(line_id);
CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_station_id ON al_detected_anomalies(station_id);
CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_metric ON al_detected_anomalies(metric);
CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_type ON al_detected_anomalies(anomaly_type);
CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_status ON al_detected_anomalies(status);
CREATE INDEX IF NOT EXISTS idx_al_detected_anomalies_created_at ON al_detected_anomalies(created_at);

-- ===========================================
-- FUNZIONI E TRIGGER
-- ===========================================

-- Funzione per aggiornare updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Trigger per updated_at
CREATE TRIGGER update_processed_messages_updated_at 
    BEFORE UPDATE ON processed_messages 
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_gw_service_config_updated_at 
    BEFORE UPDATE ON gw_service_config 
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ===========================================
-- VISTE PER REPORTING
-- ===========================================

-- Vista per statistiche messaggi
CREATE OR REPLACE VIEW gw_message_stats AS
SELECT 
    routing_key,
    message_type,
    COUNT(*) as total_messages,
    COUNT(CASE WHEN status = 'processed' THEN 1 END) as processed_messages,
    COUNT(CASE WHEN status = 'error' THEN 1 END) as error_messages,
    AVG(processing_time_ms) as avg_processing_time_ms,
    MIN(created_at) as first_message,
    MAX(created_at) as last_message
FROM gw_message_audit
GROUP BY routing_key, message_type;

-- Vista per statistiche qualità
CREATE OR REPLACE VIEW qa_quality_stats AS
SELECT 
    lot_id,
    station_id,
    COUNT(*) as total_nc,
    COUNT(CASE WHEN severity = 'HIGH' THEN 1 END) as high_severity_nc,
    COUNT(CASE WHEN severity = 'MEDIUM' THEN 1 END) as medium_severity_nc,
    COUNT(CASE WHEN severity = 'LOW' THEN 1 END) as low_severity_nc,
    COUNT(CASE WHEN status = 'open' THEN 1 END) as open_nc,
    COUNT(CASE WHEN status = 'resolved' THEN 1 END) as resolved_nc
FROM qa_quality_non_conformities
GROUP BY lot_id, station_id;

-- Vista per statistiche anomalie
CREATE OR REPLACE VIEW al_anomaly_stats AS
SELECT 
    line_id,
    station_id,
    metric,
    COUNT(*) as total_anomalies,
    COUNT(CASE WHEN status = 'active' THEN 1 END) as active_anomalies,
    COUNT(CASE WHEN status = 'acknowledged' THEN 1 END) as acknowledged_anomalies,
    COUNT(CASE WHEN status = 'resolved' THEN 1 END) as resolved_anomalies,
    AVG(anomaly_score) as avg_anomaly_score,
    MAX(anomaly_score) as max_anomaly_score
FROM al_detected_anomalies
GROUP BY line_id, station_id, metric;

-- ===========================================
-- DATI INIZIALI
-- ===========================================

-- Inserimento configurazioni di base (idempotente)
INSERT INTO gw_service_config (service_name, config_key, config_value, config_type, description) VALUES
('gateway', 'jwt_validation_enabled', 'true', 'boolean', 'Abilita validazione JWT'),
('gateway', 'hmac_validation_enabled', 'true', 'boolean', 'Abilita validazione HMAC'),
('gateway', 'audit_enabled', 'true', 'boolean', 'Abilita audit messaggi'),
('quality-svc', 'anomaly_detection_enabled', 'true', 'boolean', 'Abilita rilevamento anomalie'),
('quality-svc', 'z_score_threshold', '2.5', 'numeric', 'Soglia Z-Score per anomalie'),
('alerts-svc', 'alert_retention_days', '30', 'integer', 'Giorni di retention per alert'),
('alerts-svc', 'max_anomaly_score', '3.0', 'numeric', 'Score massimo per anomalie')
ON CONFLICT (service_name, config_key) DO NOTHING;

-- Inserimento metriche di sistema iniziali (idempotente)
INSERT INTO gw_system_metrics (metric_name, metric_value, metric_unit, tags) VALUES
('database_initialized', 1, 'count', '{"version": "1.0", "timestamp": "2025-01-02T10:00:00Z"}'),
('schema_version', 1, 'version', '{"major": 1, "minor": 0, "patch": 0}')
ON CONFLICT (metric_name) DO NOTHING;

-- ===========================================
-- PERMESSI E SICUREZZA
-- ===========================================

-- Concedi permessi all'utente sdp_user
-- Permesso di creare oggetti nello schema public
GRANT CREATE ON SCHEMA public TO sdp_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO sdp_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO sdp_user;
-- Permessi su oggetti esistenti
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO sdp_user;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO sdp_user;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO sdp_user;

-- Concedi permessi per le viste
GRANT SELECT ON gw_message_stats TO sdp_user;
GRANT SELECT ON qa_quality_stats TO sdp_user;
GRANT SELECT ON al_anomaly_stats TO sdp_user;

-- ===========================================
-- COMMENTI E DOCUMENTAZIONE
-- ===========================================

COMMENT ON DATABASE sdp_db IS 'Database per SDP.PW Middleware - Audit, Idempotenza e Configurazione';
COMMENT ON TABLE processed_messages IS 'Tabella condivisa per idempotenza - traccia messaggi processati da tutti i servizi';
COMMENT ON TABLE gw_security_audit IS 'Tabella Gateway - audit di sicurezza e autenticazione';
COMMENT ON TABLE gw_message_audit IS 'Tabella Gateway - audit di tutti i messaggi processati';
COMMENT ON TABLE gw_service_config IS 'Tabella Gateway - configurazione dinamica dei servizi';
COMMENT ON TABLE gw_system_metrics IS 'Tabella Gateway - metriche di sistema e performance';
COMMENT ON TABLE qa_quality_non_conformities IS 'Tabella Quality Service - non-conformità di qualità';
COMMENT ON TABLE al_detected_anomalies IS 'Tabella Alerts Service - anomalie rilevate dal sistema';

-- ===========================================
-- FINE SCRIPT
-- ===========================================

-- Log di completamento
INSERT INTO gw_system_metrics (metric_name, metric_value, metric_unit, tags) VALUES
('schema_initialization_completed', 1, 'count', '{"timestamp": "2025-01-02T10:00:00Z", "tables_created": 7, "views_created": 3}');

-- Messaggio di conferma
DO $$
BEGIN
    RAISE NOTICE '========================================';
    RAISE NOTICE 'Schema PostgreSQL SDP.PW inizializzato con successo!';
    RAISE NOTICE '========================================';
    RAISE NOTICE 'Database creati:';
    RAISE NOTICE '  - keycloak_db (per Keycloak)';
    RAISE NOTICE '  - sdp_db (per Gateway, Quality Service, Alerts Service)';
    RAISE NOTICE '';
    RAISE NOTICE 'Utenti creati:';
    RAISE NOTICE '  - postgres (superuser, usato da Keycloak in sviluppo/test)';
    RAISE NOTICE '  - sdp_user (per servizi middleware)';
    RAISE NOTICE '';
    RAISE NOTICE 'Schema sdp_db:';
    RAISE NOTICE '  - Tabelle create: 7';
    RAISE NOTICE '  - Viste create: 3';
    RAISE NOTICE '  - Funzioni create: 1';
    RAISE NOTICE '  - Trigger creati: 2';
    RAISE NOTICE '========================================';
END $$;
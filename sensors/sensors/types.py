"""Tipi e strutture dati per i sensori."""
from dataclasses import dataclass
from typing import List, Optional, Tuple, Dict, Any
from enum import Enum


class SensorType(str, Enum):
    """Tipo di sensore."""
    TEMPERATURE = "temperature"
    HUMIDITY = "humidity"
    AIR_QUALITY = "air_quality"
    GAS_PRESENCE = "gas_presence"
    PRESSURE = "pressure"
    VIBRATION = "vibration"
    DECIBEL = "decibel"
    FLOOD_CONTROL = "flood_control"
    ENERGY_CONSUMPTION = "energy_consumption"


class AlarmLevel(str, Enum):
    """Livello di allarme."""
    NORMAL = "NORMAL"
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


@dataclass
class SensorConfig:
    """Configurazione di un sensore."""
    id: str
    type: SensorType
    line_id: str
    station_id: str
    interval_seconds: int
    base_value: float
    noise_level: float
    trend_range: Tuple[float, float]
    unit: str
    normal_range: Tuple[float, float]
    warning_range: Tuple[float, float]
    critical_range: Tuple[float, float]
    alarm_enabled: bool


@dataclass
class QualityConfig:
    """Configurazione di una stazione di qualità."""
    id: str
    line_id: str
    station_id: str
    interval_seconds: int
    nc_probability: float
    nc_codes: List[str]
    severities: List[str]


@dataclass
class HTTPConfig:
    """Configurazione HTTP per il Gateway."""
    gateway_url: str
    timeout_seconds: int
    retry_count: int
    use_jwt: bool
    verify_tls: bool
    ca_cert: Optional[str]


@dataclass
class KeycloakConfig:
    """Configurazione Keycloak."""
    base_url: str
    realm: str
    client_id: str
    client_secret: str
    client_secret_file: Optional[str]
    audience: str
    verify_tls: bool
    ca_cert: Optional[str]


@dataclass
class GlobalConfig:
    """Configurazione globale."""
    gateway_url: str
    jwt_token: str
    simulation_duration_minutes: int
    log_level: str
    network_name: str
    http: HTTPConfig
    keycloak: KeycloakConfig


@dataclass
class Config:
    """Configurazione completa."""
    sensors: Dict[str, List[Any]]
    global_config: GlobalConfig


@dataclass
class TelemetryReading:
    """Lettura di telemetria."""
    line_id: str
    station_id: str
    sensor_id: str
    metric: str
    value: float
    unit: str
    alarm_level: AlarmLevel
    alarm_message: Optional[str]
    normal_range: Tuple[float, float]
    warning_range: Tuple[float, float]
    critical_range: Tuple[float, float]


@dataclass
class QualityEvent:
    """Evento di qualità."""
    line_id: str
    station_id: str
    lot_id: str
    code: str
    severity: str
    measured_value: float
    spec_range: Tuple[float, float]


@dataclass
class Message:
    """Messaggio completo da inviare al gateway."""
    message_id: str
    message_type: str
    occurred_at: str
    schema_version: str
    trace_id: str
    x_signature: str
    x_encrypted: bool
    payload: dict

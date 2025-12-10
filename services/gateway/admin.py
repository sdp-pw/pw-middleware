"""
Admin Endpoints - SDP.PW Gateway
File: services/gateway/admin.py
"""

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from pydantic import BaseModel
from typing import Dict, Any, Optional
import asyncio
import logging
from datetime import datetime, timedelta, timezone
import json
import os

# Configurazione logging
logger = logging.getLogger(__name__)

# Router admin
admin_router = APIRouter(prefix="/admin", tags=["admin"])

# Modelli Pydantic
class SecretRotationRequest(BaseModel):
    new_secret: str
    force: bool = False
    notify_sensors: bool = True

class SecretRotationResponse(BaseModel):
    status: str
    message: str
    old_secret: Optional[str] = None
    new_secret: Optional[str] = None
    timestamp: datetime
    sensors_notified: int = 0

class SecretStatusResponse(BaseModel):
    current_secret: str
    last_rotation: Optional[datetime]
    next_rotation: Optional[datetime]
    rotation_count: int
    sensors_using_current: int

class SensorNotificationRequest(BaseModel):
    sensor_id: str
    new_secret: str
    action: str  # "rotate", "verify", "status"

# Stato globale per tracking rotazioni
rotation_state = {
    "current_secret": None,
    "last_rotation": None,
    "rotation_count": 0,
    "sensors_notified": 0,
    "rotation_history": []
}

# Cache per sensori attivi
active_sensors = set()

# Funzioni di utilità
def validate_admin_token(token: str) -> bool:
    """Valida token admin per accesso endpoint"""
    # Implementazione semplificata - in produzione usare JWT validation
    admin_tokens = os.getenv("GATEWAY_ADMIN_TOKENS", "admin-token-123").split(",")
    return token in admin_tokens

def get_admin_token(request) -> str:
    """Estrae token admin dalla richiesta"""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization header required")
    return auth_header[7:]

# Endpoint per rotazione secret
@admin_router.post("/rotate-secret", response_model=SecretRotationResponse)
async def rotate_secret(
    request: SecretRotationRequest,
    background_tasks: BackgroundTasks,
    token: str = Depends(get_admin_token)
):
    """
    Ruota il secret per i sensori
    """
    # Valida token admin
    if not validate_admin_token(token):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    
    logger.info(f"Secret rotation requested: {request.new_secret[:10]}...")
    
    try:
        # Salva secret precedente
        old_secret = rotation_state["current_secret"]
        
        # Aggiorna stato
        rotation_state["current_secret"] = request.new_secret
        rotation_state["last_rotation"] = datetime.now(timezone.utc)
        rotation_state["rotation_count"] += 1
        
        # Aggiungi alla cronologia
        rotation_state["rotation_history"].append({
            "timestamp": datetime.now(timezone.utc),
            "old_secret": old_secret,
            "new_secret": request.new_secret,
            "forced": request.force
        })
        
        # Mantieni solo ultimi 10 elementi
        if len(rotation_state["rotation_history"]) > 10:
            rotation_state["rotation_history"] = rotation_state["rotation_history"][-10:]
        
        # Notifica sensori in background
        sensors_notified = 0
        if request.notify_sensors:
            background_tasks.add_task(notify_all_sensors, request.new_secret)
            sensors_notified = len(active_sensors)
        
        logger.info(f"Secret rotated successfully: {request.new_secret[:10]}...")
        
        return SecretRotationResponse(
            status="success",
            message="Secret rotated successfully",
            old_secret=old_secret,
            new_secret=request.new_secret,
            timestamp=datetime.now(timezone.utc),
            sensors_notified=sensors_notified
        )
        
    except Exception as e:
        logger.error(f"Error rotating secret: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Secret rotation failed: {str(e)}")

@admin_router.get("/secret-status", response_model=SecretStatusResponse)
async def get_secret_status(token: str = Depends(get_admin_token)):
    """
    Ottieni stato attuale del secret
    """
    # Valida token admin
    if not validate_admin_token(token):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    
    # Calcola prossima rotazione
    next_rotation = None
    if rotation_state["last_rotation"]:
        next_rotation = rotation_state["last_rotation"] + timedelta(hours=24)
    
    return SecretStatusResponse(
        current_secret=rotation_state["current_secret"] or "Not set",
        last_rotation=rotation_state["last_rotation"],
        next_rotation=next_rotation,
        rotation_count=rotation_state["rotation_count"],
        sensors_using_current=len(active_sensors)
    )

@admin_router.post("/notify-sensor")
async def notify_sensor(
    request: SensorNotificationRequest,
    token: str = Depends(get_admin_token)
):
    """
    Notifica un sensore specifico del cambio secret
    """
    # Valida token admin
    if not validate_admin_token(token):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    
    try:
        # Aggiungi sensore alla lista attiva
        active_sensors.add(request.sensor_id)
        
        # Simula notifica sensore
        logger.info(f"Notifying sensor {request.sensor_id}: {request.action}")
        
        # In un'implementazione reale, qui invieresti una notifica
        # al sensore specifico (es. via HTTP, message queue, etc.)
        
        return {
            "status": "success",
            "message": f"Sensor {request.sensor_id} notified",
            "action": request.action,
            "timestamp": datetime.now(timezone.utc)
        }
        
    except Exception as e:
        logger.error(f"Error notifying sensor {request.sensor_id}: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Notification failed: {str(e)}")

@admin_router.get("/sensors")
async def get_active_sensors(token: str = Depends(get_admin_token)):
    """
    Ottieni lista sensori attivi
    """
    # Valida token admin
    if not validate_admin_token(token):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    
    return {
        "active_sensors": list(active_sensors),
        "count": len(active_sensors),
        "timestamp": datetime.now(timezone.utc)
    }

@admin_router.post("/sensors/{sensor_id}/register")
async def register_sensor(
    sensor_id: str,
    token: str = Depends(get_admin_token)
):
    """
    Registra un sensore come attivo
    """
    # Valida token admin
    if not validate_admin_token(token):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    
    active_sensors.add(sensor_id)
    logger.info(f"Sensor {sensor_id} registered")
    
    return {
        "status": "success",
        "message": f"Sensor {sensor_id} registered",
        "timestamp": datetime.now(timezone.utc)
    }

@admin_router.delete("/sensors/{sensor_id}")
async def unregister_sensor(
    sensor_id: str,
    token: str = Depends(get_admin_token)
):
    """
    Deregistra un sensore
    """
    # Valida token admin
    if not validate_admin_token(token):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    
    active_sensors.discard(sensor_id)
    logger.info(f"Sensor {sensor_id} unregistered")
    
    return {
        "status": "success",
        "message": f"Sensor {sensor_id} unregistered",
        "timestamp": datetime.now(timezone.utc)
    }

@admin_router.get("/rotation-history")
async def get_rotation_history(
    limit: int = 10,
    token: str = Depends(get_admin_token)
):
    """
    Ottieni cronologia rotazioni secret
    """
    # Valida token admin
    if not validate_admin_token(token):
        raise HTTPException(status_code=401, detail="Invalid admin token")
    
    history = rotation_state["rotation_history"][-limit:]
    
    return {
        "rotation_history": history,
        "count": len(history),
        "timestamp": datetime.now(timezone.utc)
    }

# Funzioni di supporto
async def notify_all_sensors(new_secret: str):
    """
    Notifica tutti i sensori attivi del nuovo secret
    """
    logger.info(f"Notifying {len(active_sensors)} sensors of new secret")
    
    for sensor_id in active_sensors:
        try:
            # Simula notifica sensore
            logger.info(f"Notifying sensor {sensor_id}")
            
            # In un'implementazione reale, qui invieresti una notifica
            # al sensore specifico (es. via HTTP, message queue, etc.)
            
            await asyncio.sleep(0.1)  # Simula delay
            
        except Exception as e:
            logger.error(f"Error notifying sensor {sensor_id}: {str(e)}")
    
    logger.info("All sensors notified")

async def cleanup_inactive_sensors():
    """
    Pulisce sensori inattivi dalla lista
    """
    # Implementazione semplificata - in produzione usare heartbeat
    logger.info("Cleaning up inactive sensors")
    
    # Rimuovi sensori inattivi da più di 1 ora
    # (implementazione semplificata)
    pass

# Endpoint per health check admin
@admin_router.get("/health")
async def admin_health():
    """
    Health check per endpoint admin
    """
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc),
        "active_sensors": len(active_sensors),
        "rotation_count": rotation_state["rotation_count"]
    }
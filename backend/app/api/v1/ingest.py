from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.deps import DB, CurrentDevice
from app.core.config import get_settings
from app.db.session import utcnow
from app.schemas import DeviceConfigOut, HeartbeatIn, IngestResponse, ReadingBatch
from app.services import alerts as alert_svc
from app.services.ingestion import IngestAuthError, process_batch

router = APIRouter(prefix="/ingest", tags=["ingestion (devices)"])


@router.post("/readings", response_model=IngestResponse)
def ingest_readings(batch: ReadingBatch, device: CurrentDevice, db: DB):
    if len(batch.readings) > get_settings().max_batch_size:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Batch too large")
    try:
        return process_batch(db, device, batch.readings)
    except IngestAuthError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from None


@router.post("/heartbeat", status_code=204)
def heartbeat(body: HeartbeatIn, device: CurrentDevice, db: DB):
    if body.device_serial != device.serial:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Serial does not match credentials")
    was_offline = device.status == "OFFLINE"
    device.last_seen_at = utcnow()
    device.status = "ONLINE"
    if body.battery_pct is not None:
        device.battery_pct = body.battery_pct
    if was_offline:
        alert_svc.auto_resolve_technical(db, device.patient_id, ("DISCONNECTED",), "Auto-resolved: device heartbeat resumed")
    db.commit()


@router.get("/config", response_model=DeviceConfigOut)
def device_config(device: CurrentDevice):
    cfg = device.patient.monitoring_config
    return DeviceConfigOut(
        device_serial=device.serial,
        patient_mrn=device.patient.mrn,
        interval_seconds=cfg.interval_seconds,
        glucose_enabled=cfg.glucose_enabled,
        monitoring_status=cfg.status,
    )

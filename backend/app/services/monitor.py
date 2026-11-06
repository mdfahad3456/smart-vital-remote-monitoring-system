"""Background sensor-connection monitor.

A device that sends neither readings nor heartbeats within its patient's heartbeat timeout is
marked OFFLINE and a TECHNICAL alert ("sensor disconnected") is raised. Silence is therefore
never mistaken for a stable patient, and a disconnection is never reported as a clinical event.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import session_factory, utcnow
from app.models import Device, MonitoringConfig
from app.services import alerts as alert_svc
from app.services import audit

log = logging.getLogger("smartvitals.monitor")


def check_connections(db: Session, now: datetime | None = None) -> list[str]:
    """Mark silent devices OFFLINE and raise technical alerts. Returns serials newly marked offline."""
    now = now or utcnow()
    rows = db.execute(
        select(Device, MonitoringConfig)
        .join(MonitoringConfig, MonitoringConfig.patient_id == Device.patient_id)
        .where(Device.status == "ONLINE", MonitoringConfig.status == "ACTIVE")
    ).all()
    offline = []
    for device, cfg in rows:
        if device.last_seen_at is None or now - device.last_seen_at <= timedelta(seconds=cfg.heartbeat_timeout_seconds):
            continue
        device.status = "OFFLINE"
        silent = int((now - device.last_seen_at).total_seconds())
        alert_svc.raise_technical(
            db,
            device.patient,
            "DISCONNECTED",
            f"No contact: no readings or heartbeat from {device.serial} for {silent}s (timeout {cfg.heartbeat_timeout_seconds}s). "
            "Device off, out of range or network outage. Patient status unknown, not a clinical classification.",
            now=now,
        )
        audit.record(db, "DEVICE_OFFLINE", resource_type="device", resource_id=device.serial, details={"silent_seconds": silent})
        offline.append(device.serial)
    db.commit()
    return offline


async def monitor_loop(stop: asyncio.Event) -> None:
    interval = get_settings().monitor_interval_seconds
    while not stop.is_set():
        try:
            db = session_factory()()
            try:
                marked = check_connections(db)
                if marked:
                    log.warning("Devices offline: %s", marked)
            finally:
                db.close()
        except Exception:  # noqa: BLE001 - the monitor must survive transient DB errors
            log.exception("Connection monitor iteration failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass

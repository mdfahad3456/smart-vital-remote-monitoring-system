from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser, accessible_patient_ids_query
from app.db.session import utcnow
from app.models import Alert, AlertEvent, Device, Patient, Prediction, SensorReading
from app.schemas import DashboardSummary

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=DashboardSummary)
def summary(user: CurrentUser, db: DB):
    ids_q = accessible_patient_ids_query(db, user)
    since = utcnow() - timedelta(hours=1)
    risk = dict(db.execute(select(Patient.risk_category, func.count()).where(Patient.id.in_(ids_q)).group_by(Patient.risk_category)).all())
    active = db.execute(
        select(Alert.alert_type, Alert.severity, func.count())
        .where(Alert.patient_id.in_(ids_q), Alert.status != "RESOLVED")
        .group_by(Alert.alert_type, Alert.severity)
    ).all()
    counts = {(t, s): n for t, s, n in active}
    devices = dict(db.execute(select(Device.status, func.count()).where(Device.patient_id.in_(ids_q)).group_by(Device.status)).all())
    readings_hour = db.scalar(select(func.count(SensorReading.id)).where(SensorReading.patient_id.in_(ids_q), SensorReading.received_at >= since)) or 0
    cls = dict(
        db.execute(
            select(Prediction.predicted_class, func.count())
            .where(Prediction.patient_id.in_(ids_q), Prediction.created_at >= since)
            .group_by(Prediction.predicted_class)
        ).all()
    )
    events = db.execute(
        select(AlertEvent, Alert, Patient)
        .join(Alert, Alert.id == AlertEvent.alert_id)
        .join(Patient, Patient.id == Alert.patient_id)
        .where(Alert.patient_id.in_(ids_q))
        .order_by(AlertEvent.created_at.desc())
        .limit(15)
    ).all()
    recent = [
        {
            "time": e.created_at,
            "event": e.event_type,
            "alert_type": a.alert_type,
            "severity": a.severity,
            "patient_id": str(p.id),
            "patient_mrn": p.mrn,
            "patient_name": p.synthetic_name,
            "message": a.message[:160],
        }
        for e, a, p in events
    ]
    return DashboardSummary(
        total_patients=sum(risk.values()),
        risk_counts={k: int(risk.get(k, 0)) for k in ("LOW", "MEDIUM", "HIGH")},
        active_critical_alerts=counts.get(("CLINICAL", "CRITICAL"), 0),
        active_warning_alerts=counts.get(("CLINICAL", "WARNING"), 0),
        active_technical_alerts=sum(n for (t, _), n in counts.items() if t == "TECHNICAL"),
        devices_online=int(devices.get("ONLINE", 0)),
        devices_offline=int(devices.get("OFFLINE", 0)),
        readings_last_hour=int(readings_hour),
        classification_counts_last_hour={k: int(cls.get(k, 0)) for k in ("NORMAL", "WARNING", "CRITICAL")},
        recent_activity=recent,
    )

"""Patient creation, risk calculation and serialisation."""
from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import device_key_for
from app.db.session import utcnow
from app.models import (
    Alert,
    Clinician,
    Condition,
    Device,
    MonitoringConfig,
    Patient,
    PatientCondition,
    PatientThreshold,
    Prediction,
    SensorReading,
)
from app.services.thresholds import default_rows_for
from smartvitals_core.risk import CONDITIONS, DIABETES_CODES, assess


def ensure_conditions(db: Session) -> dict[str, Condition]:
    existing = {c.code: c for c in db.scalars(select(Condition))}
    for code, meta in CONDITIONS.items():
        if code not in existing:
            c = Condition(code=code, name=meta["name"], risk_weight=meta["risk_weight"])
            db.add(c)
            existing[code] = c
    db.flush()
    return existing


def set_conditions(db: Session, patient: Patient, codes: list[str]) -> None:
    conds = ensure_conditions(db)
    unknown = set(codes) - conds.keys()
    if unknown:
        raise ValueError(f"Unknown condition codes: {sorted(unknown)}. Valid: {sorted(conds)}")
    patient.condition_links = [PatientCondition(condition_id=conds[c].id, condition=conds[c]) for c in sorted(set(codes))]


def recalculate_risk(patient: Patient) -> None:
    score, cat = assess(patient.condition_codes, patient.age, patient.prior_admissions_12m)
    patient.risk_score, patient.risk_category, patient.risk_calculated_at = score, cat, utcnow()


def next_mrn(db: Session) -> str:
    n = db.scalar(select(func.count(Patient.id))) or 0
    while True:
        n += 1
        mrn = f"SV-{n:04d}"
        if not db.scalar(select(Patient.id).where(Patient.mrn == mrn)):
            return mrn


def create_patient(
    db: Session,
    *,
    synthetic_name: str,
    age: int,
    sex: str | None,
    condition_codes: list[str],
    prior_admissions_12m: int,
    clinician_id: uuid.UUID | None,
    baseline: dict,
    history_notes: str | None = None,
    interval_seconds: int = 5,
    mrn: str | None = None,
    device_serial: str | None = None,
) -> tuple[Patient, Device, str]:
    if clinician_id is not None and db.get(Clinician, clinician_id) is None:
        raise ValueError("Assigned clinician does not exist")
    patient = Patient(
        mrn=mrn or next_mrn(db),
        synthetic_name=synthetic_name,
        age=age,
        sex=sex,
        prior_admissions_12m=prior_admissions_12m,
        assigned_clinician_id=clinician_id,
        history_notes=history_notes,
        is_synthetic=True,
        **{f"baseline_{k}": v for k, v in baseline.items() if v is not None},
    )
    db.add(patient)
    set_conditions(db, patient, condition_codes)
    db.flush()
    recalculate_risk(patient)
    glucose = bool(set(condition_codes) & DIABETES_CODES)
    patient.monitoring_config = MonitoringConfig(
        interval_seconds=interval_seconds,
        glucose_enabled=glucose,
        persistence_count=2,
        alert_cooldown_minutes=15,
        heartbeat_timeout_seconds=max(30, interval_seconds * 6),
    )
    for row in default_rows_for(glucose):
        patient.thresholds.append(PatientThreshold(**row, reason="Default (NEWS2/NICE/ADA-derived)"))
    serial = device_serial or f"DEV-{patient.mrn.split('-')[1]}"
    device = Device(serial=serial, patient_id=patient.id)
    patient.devices.append(device)
    db.flush()
    return patient, device, device_key_for(serial)


def latest_readings(db: Session, patient_ids: list) -> dict:
    """Latest reading (and its prediction) per patient using one window-function query."""
    if not patient_ids:
        return {}
    rn = func.row_number().over(partition_by=SensorReading.patient_id, order_by=SensorReading.measured_at.desc()).label("rn")
    sub = select(SensorReading.id, rn).where(SensorReading.patient_id.in_(patient_ids)).subquery()
    rows = db.execute(
        select(SensorReading, Prediction)
        .join(sub, sub.c.id == SensorReading.id)
        .outerjoin(Prediction, Prediction.reading_id == SensorReading.id)
        .where(sub.c.rn == 1)
    ).all()
    return {r.patient_id: (r, p) for r, p in rows}


def open_alerts_by_patient(db: Session, patient_ids: list) -> dict:
    out: dict = {}
    if not patient_ids:
        return out
    for a in db.scalars(select(Alert).where(Alert.patient_id.in_(patient_ids), Alert.status != "RESOLVED")):
        out.setdefault(a.patient_id, []).append({"id": a.id, "alert_type": a.alert_type, "severity": a.severity, "status": a.status})
    return out


def latest_dict(reading: SensorReading | None, pred: Prediction | None) -> dict | None:
    if reading is None:
        return None
    return {
        "reading_id": reading.id,
        "measured_at": reading.measured_at,
        "received_at": reading.received_at,
        **reading.values(),
        "quality_status": reading.quality_status,
        "quality_detail": reading.quality_detail,
        "classification": pred.predicted_class if pred else None,
        "source": pred.source if pred else None,
        "probabilities": pred.probabilities if pred else None,
        "explanation": pred.explanation if pred else None,
        "anomaly_flag": pred.anomaly_flag if pred else None,
        "threshold_breaches": pred.threshold_breaches if pred else None,
    }


def summary_dict(p: Patient, latest: tuple | None, open_alerts: list) -> dict:
    dev = p.devices[0] if p.devices else None
    return {
        "id": p.id,
        "mrn": p.mrn,
        "synthetic_name": p.synthetic_name,
        "age": p.age,
        "sex": p.sex,
        "condition_codes": p.condition_codes,
        "risk_category": p.risk_category,
        "risk_score": p.risk_score,
        "assigned_clinician": {"id": p.assigned_clinician.id, "full_name": p.assigned_clinician.full_name} if p.assigned_clinician else None,
        "device_status": dev.status if dev else None,
        "device_last_seen_at": dev.last_seen_at if dev else None,
        "monitoring_status": p.monitoring_config.status if p.monitoring_config else "ACTIVE",
        "latest": latest_dict(*latest) if latest else None,
        "open_alerts": open_alerts,
        "is_synthetic": p.is_synthetic,
    }


def detail_dict(db: Session, p: Patient) -> dict:
    latest = latest_readings(db, [p.id]).get(p.id)
    d = summary_dict(p, latest, open_alerts_by_patient(db, [p.id]).get(p.id, []))
    dev = p.devices[0] if p.devices else None
    cfg = p.monitoring_config
    d.update(
        prior_admissions_12m=p.prior_admissions_12m,
        history_notes=p.history_notes,
        baseline=p.baseline(),
        risk_calculated_at=p.risk_calculated_at,
        device_serial=dev.serial if dev else None,
        battery_pct=dev.battery_pct if dev else None,
        interval_seconds=cfg.interval_seconds,
        glucose_enabled=cfg.glucose_enabled,
    )
    return d

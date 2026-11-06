"""Database-backed alert management applying the shared alert policy (smartvitals_core.alerting)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import utcnow
from app.models import Alert, AlertEvent, Patient, PatientAlertStateRow, Prediction, SensorReading, User
from smartvitals_core import alerting
from smartvitals_core.vitals import CLASSES, VITAL_LABELS

OPEN_STATUSES = ("OPEN", "ACKNOWLEDGED")


def get_state(db: Session, patient_id) -> PatientAlertStateRow:
    st = db.get(PatientAlertStateRow, patient_id)
    if st is None:
        st = PatientAlertStateRow(patient_id=patient_id)
        db.add(st)
        db.flush()
    return st


def open_alert(db: Session, patient_id, alert_type: str) -> Alert | None:
    return db.scalars(
        select(Alert).where(Alert.patient_id == patient_id, Alert.alert_type == alert_type, Alert.status.in_(OPEN_STATUSES))
    ).first()


def _vitals_snapshot(reading: SensorReading) -> dict:
    return {k: v for k, v in reading.values().items() if v is not None}


def _fmt(v: str, x: float) -> str:
    unit = {"heart_rate": " bpm", "spo2": "%", "systolic_bp": " mmHg", "diastolic_bp": " mmHg", "temperature_c": " °C", "glucose_mg_dl": " mg/dL"}[v]
    return f"{VITAL_LABELS[v].split(' (')[0]} {x:g}{unit}"


def build_message(severity: str, reading: SensorReading, pred: Prediction) -> str:
    parts = [f"{severity} alert ({pred.source.replace('_', ' ').lower()} classification {pred.predicted_class})"]
    vals = reading.values()
    drivers = []
    if pred.hard_limit_breaches:
        drivers += [f"{_fmt(v, vals[v])} beyond hard safety limit" for v in pred.hard_limit_breaches if vals.get(v) is not None]
    if pred.threshold_breaches:
        drivers += [f"{_fmt(v, vals[v])} ({lvl.lower()} threshold)" for v, lvl in pred.threshold_breaches.items() if vals.get(v) is not None and v not in (pred.hard_limit_breaches or [])]
    if pred.explanation:
        shown = {d.split(" ")[0] for d in drivers}
        for e in pred.explanation:
            label = _fmt(e["vital"], e["value"])
            if label.split(" ")[0] not in shown:
                drivers.append(f"{label} (model driver)")
    if pred.ml_class and pred.probabilities:
        parts.append(f"model {pred.ml_class} (P(critical)={pred.probabilities.get('CRITICAL', 0):.2f})" + (" [rule fallback]" if pred.is_fallback else ""))
    if drivers:
        parts.append("; ".join(drivers[:4]))
    return " — ".join(parts)


def _event(db: Session, alert: Alert, kind: str, actor: User | None = None, details: dict | None = None) -> None:
    db.add(AlertEvent(alert_id=alert.id, event_type=kind, actor_user_id=actor.id if actor else None, details=details))


def apply_clinical(
    db: Session,
    patient: Patient,
    reading: SensorReading,
    pred: Prediction,
    hard_limit: bool,
    now: datetime | None = None,
) -> str:
    """Run the alert policy for one classified reading and persist the outcome. Returns the action."""
    now = now or utcnow()
    cfg = patient.monitoring_config
    st = get_state(db, patient.id)
    current = open_alert(db, patient.id, "CLINICAL")
    state = alerting.PatientAlertState(
        consecutive_warning_or_above=st.consecutive_warning_or_above,
        consecutive_critical=st.consecutive_critical,
        open_severity=current.severity if current else None,
        last_resolved_at=st.last_clinical_resolved_at.timestamp() if st.last_clinical_resolved_at else None,
    )
    cls = CLASSES.index(pred.predicted_class)
    decision = alerting.decide(
        state,
        cls,
        hard_limit,
        now.timestamp(),
        persistence=cfg.persistence_count if cfg else 2,
        cooldown_s=(cfg.alert_cooldown_minutes if cfg else 15) * 60,
    )
    st.consecutive_warning_or_above = state.consecutive_warning_or_above
    st.consecutive_critical = state.consecutive_critical
    delayed = reading.quality_status == "LATE"

    if decision.action == alerting.CREATE:
        alert = Alert(
            patient_id=patient.id,
            clinician_id=patient.assigned_clinician_id,
            trigger_reading_id=reading.id,
            alert_type="CLINICAL",
            severity=decision.severity,
            status="OPEN",
            reason_code="HARD_LIMIT" if hard_limit else ("THRESHOLD" if pred.source == "THRESHOLD" else "ML"),
            message=build_message(decision.severity, reading, pred) + (" — DELAYED DATA" if delayed else ""),
            vitals_snapshot=_vitals_snapshot(reading),
            measured_at=reading.measured_at,
            is_delayed_data=delayed,
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(alert)
        db.flush()
        _event(db, alert, "CREATED", details={"reason": decision.reason, "reading_id": reading.id})
    elif decision.action == alerting.ESCALATE and current is not None:
        current.severity = "CRITICAL"
        current.message = build_message("CRITICAL", reading, pred) + (" — DELAYED DATA" if delayed else "")
        current.vitals_snapshot = _vitals_snapshot(reading)
        current.trigger_reading_id = reading.id
        current.measured_at = reading.measured_at
        current.last_seen_at = now
        current.occurrence_count += 1
        current.status = "OPEN"  # an escalation needs fresh attention even if the warning was acknowledged
        _event(db, current, "ESCALATED", details={"reason": decision.reason, "reading_id": reading.id})
    elif decision.action == alerting.UPDATE and current is not None:
        current.last_seen_at = now
        current.occurrence_count += 1
        if cls >= CLASSES.index(current.severity):
            current.vitals_snapshot = _vitals_snapshot(reading)
            current.measured_at = reading.measured_at
            current.trigger_reading_id = reading.id
            current.message = build_message(current.severity, reading, pred) + (" — DELAYED DATA" if delayed else "")
    return decision.action


def raise_technical(db: Session, patient: Patient, reason_code: str, message: str, now: datetime | None = None, reading_id: int | None = None) -> str:
    now = now or utcnow()
    current = open_alert(db, patient.id, "TECHNICAL")
    if current is not None:
        current.last_seen_at = now
        current.occurrence_count += 1
        if current.reason_code != reason_code:
            current.message = f"{current.message} | {message}"
        return alerting.UPDATE
    alert = Alert(
        patient_id=patient.id,
        clinician_id=patient.assigned_clinician_id,
        trigger_reading_id=reading_id,
        alert_type="TECHNICAL",
        severity="WARNING",
        status="OPEN",
        reason_code=reason_code,
        message=message,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(alert)
    db.flush()
    _event(db, alert, "CREATED", details={"reason": reason_code})
    return alerting.CREATE


def auto_resolve_technical(db: Session, patient_id, reason_codes: tuple[str, ...], note: str, now: datetime | None = None) -> bool:
    current = open_alert(db, patient_id, "TECHNICAL")
    if current is None or current.reason_code not in reason_codes:
        return False
    current.status = "RESOLVED"
    current.resolved_at = now or utcnow()
    current.resolution_note = note
    _event(db, current, "RESOLVED", details={"auto": True, "note": note})
    return True


def acknowledge(db: Session, alert: Alert, user: User, note: str | None) -> None:
    if alert.status != "OPEN":
        raise ValueError(f"Alert is {alert.status}; only OPEN alerts can be acknowledged")
    alert.status = "ACKNOWLEDGED"
    alert.acknowledged_by = user.id
    alert.acknowledged_at = utcnow()
    _event(db, alert, "ACKNOWLEDGED", actor=user, details={"note": note} if note else None)


def resolve(db: Session, alert: Alert, user: User, note: str | None) -> None:
    if alert.status == "RESOLVED":
        raise ValueError("Alert is already resolved")
    now = utcnow()
    alert.status = "RESOLVED"
    alert.resolved_by = user.id
    alert.resolved_at = now
    alert.resolution_note = note
    _event(db, alert, "RESOLVED", actor=user, details={"note": note} if note else None)
    if alert.alert_type == "CLINICAL":
        st = get_state(db, alert.patient_id)
        st.last_clinical_resolved_at = now
        st.consecutive_warning_or_above = 0
        st.consecutive_critical = 0

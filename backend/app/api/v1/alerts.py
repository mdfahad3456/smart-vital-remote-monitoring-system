from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CurrentUser, StaffUser, accessible_patient_ids_query, client_ip, load_accessible_patient
from app.models import Alert, User
from app.schemas import AlertAction, AlertOut
from app.services import alerts as svc
from app.services import audit

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _out(a: Alert, names: dict, with_events: bool = False) -> AlertOut:
    return AlertOut(
        id=a.id,
        patient_id=a.patient_id,
        patient_mrn=a.patient.mrn,
        patient_name=a.patient.synthetic_name,
        clinician_id=a.clinician_id,
        clinician_name=a.clinician.full_name if a.clinician else None,
        alert_type=a.alert_type,
        severity=a.severity,
        status=a.status,
        reason_code=a.reason_code,
        message=a.message,
        vitals_snapshot=a.vitals_snapshot,
        measured_at=a.measured_at,
        is_delayed_data=a.is_delayed_data,
        first_seen_at=a.first_seen_at,
        last_seen_at=a.last_seen_at,
        occurrence_count=a.occurrence_count,
        acknowledged_at=a.acknowledged_at,
        acknowledged_by_name=names.get(a.acknowledged_by),
        resolved_at=a.resolved_at,
        resolved_by_name=names.get(a.resolved_by),
        resolution_note=a.resolution_note,
        events=a.events if with_events else [],
    )


def _names(db, alerts) -> dict:
    ids = {x for a in alerts for x in (a.acknowledged_by, a.resolved_by) if x}
    return {u.id: u.username for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


@router.get("", response_model=list[AlertOut])
def list_alerts(
    user: CurrentUser,
    db: DB,
    status_: str | None = Query(default=None, alias="status", pattern="^(OPEN|ACKNOWLEDGED|RESOLVED|ACTIVE)$"),
    severity: str | None = Query(default=None, pattern="^(WARNING|CRITICAL)$"),
    alert_type: str | None = Query(default=None, pattern="^(CLINICAL|TECHNICAL)$"),
    patient_id: uuid.UUID | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
):
    q = select(Alert).where(Alert.patient_id.in_(accessible_patient_ids_query(db, user)))
    if status_ == "ACTIVE":
        q = q.where(Alert.status != "RESOLVED")
    elif status_:
        q = q.where(Alert.status == status_)
    if severity:
        q = q.where(Alert.severity == severity)
    if alert_type:
        q = q.where(Alert.alert_type == alert_type)
    if patient_id:
        q = q.where(Alert.patient_id == patient_id)
    alerts = list(db.scalars(q.options(selectinload(Alert.patient), selectinload(Alert.clinician)).order_by(Alert.last_seen_at.desc()).limit(limit)))
    names = _names(db, alerts)
    return [_out(a, names) for a in alerts]


def _load(db, user, alert_id: uuid.UUID, request: Request) -> Alert:
    a = db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found")
    load_accessible_patient(db, user, a.patient_id, request, "VIEW_ALERT")
    return a


@router.get("/{alert_id}", response_model=AlertOut)
def get_alert(alert_id: uuid.UUID, user: CurrentUser, request: Request, db: DB):
    a = _load(db, user, alert_id, request)
    return _out(a, _names(db, [a]), with_events=True)


@router.post("/{alert_id}/acknowledge", response_model=AlertOut)
def acknowledge(alert_id: uuid.UUID, body: AlertAction, user: StaffUser, request: Request, db: DB):
    a = _load(db, user, alert_id, request)
    try:
        svc.acknowledge(db, a, user, body.note)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    audit.record(db, "ALERT_ACKNOWLEDGED", user, "alert", a.id, ip=client_ip(request), details={"note": body.note})
    db.commit()
    return _out(a, _names(db, [a]), with_events=True)


@router.post("/{alert_id}/resolve", response_model=AlertOut)
def resolve(alert_id: uuid.UUID, body: AlertAction, user: StaffUser, request: Request, db: DB):
    a = _load(db, user, alert_id, request)
    try:
        svc.resolve(db, a, user, body.note)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    audit.record(db, "ALERT_RESOLVED", user, "alert", a.id, ip=client_ip(request), details={"note": body.note})
    db.commit()
    return _out(a, _names(db, [a]), with_events=True)

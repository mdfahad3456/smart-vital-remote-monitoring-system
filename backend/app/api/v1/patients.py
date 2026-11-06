from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DB, AdminUser, CurrentUser, StaffUser, accessible_patient_ids_query, client_ip, load_accessible_patient
from app.db.session import utcnow
from app.models import Clinician, Patient, PatientThreshold, Prediction, SensorReading, User
from app.schemas import (
    AssignmentUpdate,
    MonitoringConfigOut,
    MonitoringConfigUpdate,
    PatientCreate,
    PatientCreated,
    PatientDetail,
    PatientSummary,
    PatientUpdate,
    ReadingOut,
    ThresholdOut,
    ThresholdsUpdate,
)
from app.services import audit
from app.services import patients as svc
from app.services import thresholds as thr_svc
from smartvitals_core.risk import DIABETES_CODES

router = APIRouter(prefix="/patients", tags=["patients"])


def _load_patients(db, ids_query):
    return list(
        db.scalars(
            select(Patient)
            .where(Patient.id.in_(ids_query))
            .options(selectinload(Patient.devices), selectinload(Patient.assigned_clinician), selectinload(Patient.monitoring_config))
            .order_by(Patient.mrn)
        )
    )


@router.get("", response_model=list[PatientSummary])
def list_patients(user: CurrentUser, db: DB, risk: str | None = Query(default=None, pattern="^(LOW|MEDIUM|HIGH)$")):
    patients = _load_patients(db, accessible_patient_ids_query(db, user))
    if risk:
        patients = [p for p in patients if p.risk_category == risk]
    ids = [p.id for p in patients]
    latest = svc.latest_readings(db, ids)
    alerts = svc.open_alerts_by_patient(db, ids)
    return [svc.summary_dict(p, latest.get(p.id), alerts.get(p.id, [])) for p in patients]


@router.post("", response_model=PatientCreated, status_code=201)
def create_patient(body: PatientCreate, user: AdminUser, request: Request, db: DB):
    try:
        patient, device, key = svc.create_patient(
            db,
            synthetic_name=body.synthetic_name,
            age=body.age,
            sex=body.sex,
            condition_codes=body.condition_codes,
            prior_admissions_12m=body.prior_admissions_12m,
            clinician_id=body.assigned_clinician_id,
            baseline=body.baseline.model_dump(),
            history_notes=body.history_notes,
            interval_seconds=body.interval_seconds,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    audit.record(db, "PATIENT_CREATED", user, "patient", patient.id, ip=client_ip(request), details={"mrn": patient.mrn, "risk": patient.risk_category})
    db.commit()
    db.refresh(patient)
    return {**svc.detail_dict(db, patient), "device_key": key}


@router.get("/{patient_id}", response_model=PatientDetail)
def get_patient(patient_id: uuid.UUID, user: CurrentUser, request: Request, db: DB):
    p = load_accessible_patient(db, user, patient_id, request)
    audit.record(db, "VIEW_PATIENT", user, "patient", p.id, ip=client_ip(request))
    db.commit()
    return svc.detail_dict(db, p)


@router.patch("/{patient_id}", response_model=PatientDetail)
def update_patient(patient_id: uuid.UUID, body: PatientUpdate, user: AdminUser, request: Request, db: DB):
    p = load_accessible_patient(db, user, patient_id, request, "UPDATE_PATIENT")
    changes = body.model_dump(exclude_unset=True)
    try:
        if "condition_codes" in changes:
            svc.set_conditions(db, p, changes.pop("condition_codes"))
            p.monitoring_config.glucose_enabled = bool(set(body.condition_codes) & DIABETES_CODES)
        if "baseline" in changes:
            for k, v in changes.pop("baseline").items():
                if v is not None:
                    setattr(p, f"baseline_{k}", v)
        for k, v in changes.items():
            setattr(p, k, v)
        db.flush()
        svc.recalculate_risk(p)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    audit.record(db, "PATIENT_UPDATED", user, "patient", p.id, ip=client_ip(request), details={"fields": sorted(body.model_dump(exclude_unset=True))})
    db.commit()
    db.refresh(p)
    return svc.detail_dict(db, p)


@router.put("/{patient_id}/assignment", response_model=PatientDetail)
def assign_clinician(patient_id: uuid.UUID, body: AssignmentUpdate, user: AdminUser, request: Request, db: DB):
    p = load_accessible_patient(db, user, patient_id, request, "ASSIGN")
    if body.clinician_id is not None:
        c = db.get(Clinician, body.clinician_id)
        if c is None or not db.get(User, c.user_id).is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Clinician not found or inactive")
    old = p.assigned_clinician_id
    p.assigned_clinician_id = body.clinician_id
    audit.record(db, "PATIENT_ASSIGNED", user, "patient", p.id, ip=client_ip(request), details={"from": str(old) if old else None, "to": str(body.clinician_id) if body.clinician_id else None})
    db.commit()
    db.refresh(p)
    return svc.detail_dict(db, p)


@router.get("/{patient_id}/readings", response_model=list[ReadingOut])
def readings(
    patient_id: uuid.UUID,
    user: CurrentUser,
    request: Request,
    db: DB,
    start: datetime | None = Query(default=None, alias="from"),
    end: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=2000, ge=1, le=10000),
):
    p = load_accessible_patient(db, user, patient_id, request, "VIEW_READINGS")
    end = end or utcnow() + timedelta(minutes=5)
    start = start or end - timedelta(hours=24)
    if start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'from' must be before 'to'")
    rows = db.execute(
        select(SensorReading, Prediction)
        .outerjoin(Prediction, Prediction.reading_id == SensorReading.id)
        .where(SensorReading.patient_id == p.id, SensorReading.measured_at >= start, SensorReading.measured_at <= end)
        .order_by(SensorReading.measured_at.desc())
        .limit(limit)
    ).all()
    out = []
    for r, pr in reversed(rows):
        out.append(
            ReadingOut(
                id=r.id,
                measured_at=r.measured_at,
                received_at=r.received_at,
                **r.values(),
                quality_status=r.quality_status,
                quality_detail=r.quality_detail,
                classification=pr.predicted_class if pr else None,
                source=pr.source if pr else None,
                p_critical=(pr.probabilities or {}).get("CRITICAL") if pr else None,
                anomaly_flag=pr.anomaly_flag if pr else None,
            )
        )
    return out


@router.get("/{patient_id}/latest")
def latest(patient_id: uuid.UUID, user: CurrentUser, request: Request, db: DB):
    p = load_accessible_patient(db, user, patient_id, request, "VIEW_LATEST")
    lr = svc.latest_readings(db, [p.id]).get(p.id)
    return svc.latest_dict(*lr) if lr else None


@router.get("/{patient_id}/thresholds", response_model=list[ThresholdOut])
def get_thresholds(patient_id: uuid.UUID, user: CurrentUser, request: Request, db: DB):
    p = load_accessible_patient(db, user, patient_id, request, "VIEW_THRESHOLDS")
    rows = {t.vital: t for t in p.thresholds}
    names = {u.id: u.username for u in db.scalars(select(User).where(User.id.in_([t.set_by_user_id for t in p.thresholds if t.set_by_user_id])))}
    out = []
    for d in thr_svc.default_rows_for(p.monitoring_config.glucose_enabled):
        row: PatientThreshold | None = rows.get(d["vital"])
        if row is None:
            out.append(ThresholdOut(**d, is_default=True))
        else:
            out.append(
                ThresholdOut(
                    vital=row.vital,
                    warning_low=row.warning_low,
                    warning_high=row.warning_high,
                    critical_low=row.critical_low,
                    critical_high=row.critical_high,
                    reason=row.reason,
                    updated_at=row.updated_at,
                    set_by=names.get(row.set_by_user_id),
                    is_default=row.set_by_user_id is None,
                )
            )
    return out


@router.put("/{patient_id}/thresholds", response_model=list[ThresholdOut])
def put_thresholds(patient_id: uuid.UUID, body: ThresholdsUpdate, user: StaffUser, request: Request, db: DB):
    p = load_accessible_patient(db, user, patient_id, request, "UPDATE_THRESHOLDS")
    if any(t.vital == "GLUCOSE" for t in body.thresholds) and not p.monitoring_config.glucose_enabled:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Glucose is not monitored for this patient")
    before = {t.vital: [t.warning_low, t.warning_high, t.critical_low, t.critical_high] for t in p.thresholds}
    try:
        thr_svc.upsert(db, p, body.thresholds, user.id)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    audit.record(
        db,
        "THRESHOLDS_UPDATED",
        user,
        "patient",
        p.id,
        ip=client_ip(request),
        details={"before": {t.vital: before.get(t.vital) for t in body.thresholds}, "after": {t.vital: [t.warning_low, t.warning_high, t.critical_low, t.critical_high] for t in body.thresholds}},
    )
    db.commit()
    return get_thresholds(patient_id, user, request, db)


@router.get("/{patient_id}/monitoring-config", response_model=MonitoringConfigOut)
def get_config(patient_id: uuid.UUID, user: CurrentUser, request: Request, db: DB):
    return load_accessible_patient(db, user, patient_id, request, "VIEW_CONFIG").monitoring_config


@router.put("/{patient_id}/monitoring-config", response_model=MonitoringConfigOut)
def put_config(patient_id: uuid.UUID, body: MonitoringConfigUpdate, user: StaffUser, request: Request, db: DB):
    p = load_accessible_patient(db, user, patient_id, request, "UPDATE_CONFIG")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    for k, v in changes.items():
        setattr(p.monitoring_config, k, v)
    audit.record(db, "MONITORING_CONFIG_UPDATED", user, "patient", p.id, ip=client_ip(request), details=changes)
    db.commit()
    return p.monitoring_config

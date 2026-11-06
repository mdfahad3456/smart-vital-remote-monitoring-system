from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import func, select

from app.api.deps import DB, AdminUser, StaffUser, client_ip
from app.core.security import hash_password, validate_password_strength
from app.models import Clinician, Patient, User
from app.schemas import ClinicianCreate, ClinicianOut, ClinicianUpdate
from app.services import audit

router = APIRouter(prefix="/clinicians", tags=["clinicians"])


def _out(db, c: Clinician) -> ClinicianOut:
    n = db.scalar(select(func.count(Patient.id)).where(Patient.assigned_clinician_id == c.id, Patient.is_active.is_(True))) or 0
    u = db.get(User, c.user_id)
    return ClinicianOut(
        id=c.id,
        user_id=c.user_id,
        username=u.username,
        full_name=c.full_name,
        specialty=c.specialty,
        contact_extension=c.contact_extension,
        is_active=u.is_active,
        patient_count=n,
    )


@router.get("", response_model=list[ClinicianOut])
def list_clinicians(user: StaffUser, db: DB):
    """Admins see all clinicians; clinicians see the directory (names/extensions only, no patients)."""
    return [_out(db, c) for c in db.scalars(select(Clinician).order_by(Clinician.full_name))]


@router.post("", response_model=ClinicianOut, status_code=201)
def create_clinician(body: ClinicianCreate, user: AdminUser, request: Request, db: DB):
    try:
        validate_password_strength(body.password)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    if db.scalar(select(User.id).where(User.username == body.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already exists")
    u = User(username=body.username, email=body.email, password_hash=hash_password(body.password), role="CLINICIAN")
    db.add(u)
    db.flush()
    c = Clinician(user_id=u.id, full_name=body.full_name, specialty=body.specialty, contact_extension=body.contact_extension)
    db.add(c)
    db.flush()
    audit.record(db, "CLINICIAN_CREATED", user, "clinician", c.id, ip=client_ip(request), details={"username": body.username})
    db.commit()
    return _out(db, c)


@router.patch("/{clinician_id}", response_model=ClinicianOut)
def update_clinician(clinician_id: uuid.UUID, body: ClinicianUpdate, user: AdminUser, request: Request, db: DB):
    c = db.get(Clinician, clinician_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Clinician not found")
    changes = body.model_dump(exclude_unset=True)
    if "is_active" in changes:
        db.get(User, c.user_id).is_active = changes.pop("is_active")
    for k, v in changes.items():
        setattr(c, k, v)
    audit.record(db, "CLINICIAN_UPDATED", user, "clinician", c.id, ip=client_ip(request), details=body.model_dump(exclude_unset=True))
    db.commit()
    return _out(db, c)

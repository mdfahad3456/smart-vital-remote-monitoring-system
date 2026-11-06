"""Authentication and authorisation dependencies.

Object-level authorisation (OWASP API1:2023) is enforced in ONE place, ``load_accessible_patient``,
which every patient-scoped endpoint uses:
  * ADMIN      -> any patient
  * CLINICIAN  -> only patients currently assigned to them
  * PATIENT    -> only their own record
Denied attempts are written to the audit log.
"""
from __future__ import annotations

import uuid
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decode_access_token, verify_device_key
from app.db.session import get_db
from app.models import Clinician, Device, Patient, User
from app.services import audit

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token", auto_error=False)
DB = Annotated[Session, Depends(get_db)]


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def get_current_user(db: DB, token: Annotated[str | None, Depends(oauth2_scheme)]) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if not token:
        raise unauthorized
    try:
        payload = decode_access_token(token)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise unauthorized from None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: str):
    def checker(user: CurrentUser, request: Request, db: DB) -> User:
        if user.role not in roles:
            audit.record(db, "ACCESS_DENIED_ROLE", user, "endpoint", request.url.path, "DENIED", client_ip(request), {"required": list(roles)})
            db.commit()
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role for this operation")
        return user

    return checker


AdminUser = Annotated[User, Depends(require_roles("ADMIN"))]
StaffUser = Annotated[User, Depends(require_roles("ADMIN", "CLINICIAN"))]


def clinician_of(db: Session, user: User) -> Clinician | None:
    return db.scalars(select(Clinician).where(Clinician.user_id == user.id)).first()


def can_access(db: Session, user: User, patient: Patient) -> bool:
    if user.role == "ADMIN":
        return True
    if user.role == "CLINICIAN":
        c = clinician_of(db, user)
        return c is not None and patient.assigned_clinician_id == c.id
    if user.role == "PATIENT":
        return user.patient_id == patient.id
    return False


def load_accessible_patient(db: Session, user: User, patient_id: uuid.UUID, request: Request, action: str = "VIEW_PATIENT") -> Patient:
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Patient not found")
    if not can_access(db, user, patient):
        audit.record(db, "ACCESS_DENIED_PATIENT", user, "patient", patient_id, "DENIED", client_ip(request), {"attempted": action})
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this patient")
    return patient


def accessible_patient_ids_query(db: Session, user: User):
    """SELECT of patient ids visible to the user (used to scope list endpoints)."""
    q = select(Patient.id).where(Patient.is_active.is_(True))
    if user.role == "CLINICIAN":
        c = clinician_of(db, user)
        q = q.where(Patient.assigned_clinician_id == (c.id if c else None))
    elif user.role == "PATIENT":
        q = q.where(Patient.id == user.patient_id)
    return q


def get_device(
    db: DB,
    request: Request,
    x_device_serial: Annotated[str | None, Header()] = None,
    x_device_key: Annotated[str | None, Header()] = None,
) -> Device:
    """Device (gateway) authentication: per-device HMAC-derived key, separate from user accounts."""
    if not x_device_serial or not x_device_key or not verify_device_key(x_device_serial, x_device_key):
        audit.record(db, "DEVICE_AUTH_FAILED", None, "device", x_device_serial, "DENIED", client_ip(request), username="device")
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid device credentials")
    device = db.scalars(select(Device).where(Device.serial == x_device_serial)).first()
    if device is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown device")
    return device


CurrentDevice = Annotated[Device, Depends(get_device)]

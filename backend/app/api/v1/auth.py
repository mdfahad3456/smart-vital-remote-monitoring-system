from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentUser, client_ip, clinician_of
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, needs_rehash, validate_password_strength, verify_password
from app.db.session import utcnow
from app.models import User
from app.schemas import LoginRequest, TokenResponse, UserOut
from app.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])
GENERIC_FAIL = "Incorrect username or password"


def _authenticate(db, username: str, password: str, ip: str | None) -> TokenResponse:
    s = get_settings()
    user = db.scalars(select(User).where(User.username == username)).first()
    now = utcnow()
    if user is not None and user.locked_until is not None and user.locked_until > now:
        audit.record(db, "LOGIN_LOCKED", user, "user", user.id, "DENIED", ip)
        db.commit()
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked after repeated failed logins")
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        if user is not None:
            user.failed_login_count += 1
            if user.failed_login_count >= s.login_max_attempts:
                user.locked_until = now + timedelta(minutes=s.lockout_minutes)
                user.failed_login_count = 0
        audit.record(db, "LOGIN_FAILED", user, "user", user.id if user else None, "DENIED", ip, username=username[:64])
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, GENERIC_FAIL, headers={"WWW-Authenticate": "Bearer"})
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    token, expires = create_access_token(str(user.id), user.role)
    audit.record(db, "LOGIN_SUCCESS", user, "user", user.id, "SUCCESS", ip)
    db.commit()
    return TokenResponse(access_token=token, expires_in=expires, role=user.role, username=user.username)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: DB):
    return _authenticate(db, body.username, body.password, client_ip(request))


@router.post("/token", response_model=TokenResponse, include_in_schema=True, summary="OAuth2 password flow (used by Swagger UI)")
def token(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, db: DB):
    return _authenticate(db, form.username, form.password, client_ip(request))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser, db: DB):
    c = clinician_of(db, user)
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
        patient_id=user.patient_id,
        clinician_id=c.id if c else None,
        full_name=c.full_name if c else None,
        last_login_at=user.last_login_at,
    )


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)


@router.post("/change-password", status_code=204)
def change_password(body: PasswordChange, user: CurrentUser, request: Request, db: DB):
    if not verify_password(body.current_password, user.password_hash):
        audit.record(db, "PASSWORD_CHANGE_FAILED", user, "user", user.id, "DENIED", client_ip(request))
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    try:
        validate_password_strength(body.new_password)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    user.password_hash = hash_password(body.new_password)
    audit.record(db, "PASSWORD_CHANGED", user, "user", user.id, "SUCCESS", client_ip(request))
    db.commit()

"""Password hashing (Argon2id), JWT access tokens and device credentials."""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .config import get_settings

# argon2-cffi defaults follow RFC 9106 recommendations for Argon2id.
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def validate_password_strength(password: str) -> None:
    problems = []
    if len(password) < 10:
        problems.append("at least 10 characters")
    if not any(c.isdigit() for c in password):
        problems.append("a digit")
    if not any(c.isupper() for c in password) or not any(c.islower() for c in password):
        problems.append("upper- and lower-case letters")
    if problems:
        raise ValueError("Password must contain " + ", ".join(problems))


def create_access_token(user_id: str, role: str, expires_minutes: int | None = None) -> tuple[str, int]:
    s = get_settings()
    minutes = expires_minutes or s.jwt_expire_minutes
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "role": role, "iat": now, "exp": now + timedelta(minutes=minutes), "iss": "smartvitals"}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm), minutes * 60


def decode_access_token(token: str) -> dict:
    s = get_settings()
    return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm], issuer="smartvitals", options={"require": ["exp", "sub", "iat"]})


def device_key_for(serial: str) -> str:
    """Per-device secret derived with HMAC-SHA256 from a server-side secret.

    The key is never stored; the server re-derives it to verify a device. Provisioning tools (the
    simulator, or an administrator) obtain it once.
    """
    s = get_settings()
    return hmac.new(s.device_key_secret.encode(), serial.encode(), hashlib.sha256).hexdigest()[:40]


def verify_device_key(serial: str, key: str) -> bool:
    return hmac.compare_digest(device_key_for(serial), key or "")

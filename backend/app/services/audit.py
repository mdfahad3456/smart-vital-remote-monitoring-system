"""Append-only audit trail (UK GDPR accountability principle)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditLog, User


def record(
    db: Session,
    action: str,
    user: User | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    outcome: str = "SUCCESS",
    ip: str | None = None,
    details: dict | None = None,
    username: str | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            username=user.username if user else username,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            ip_address=ip,
            outcome=outcome,
            details=details,
        )
    )

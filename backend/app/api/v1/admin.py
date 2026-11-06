from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DB, AdminUser, StaffUser
from app.ml_runtime.model_service import model_service
from app.models import AuditLog
from app.schemas import AuditLogOut, ModelInfo

router = APIRouter(tags=["administration"])


@router.get("/audit-logs", response_model=list[AuditLogOut])
def audit_logs(
    user: AdminUser,
    db: DB,
    action: str | None = Query(default=None, max_length=64),
    outcome: str | None = Query(default=None, pattern="^(SUCCESS|DENIED|ERROR)$"),
    limit: int = Query(default=200, ge=1, le=2000),
):
    q = select(AuditLog)
    if action:
        q = q.where(AuditLog.action == action)
    if outcome:
        q = q.where(AuditLog.outcome == outcome)
    return list(db.scalars(q.order_by(AuditLog.created_at.desc()).limit(limit)))


@router.get("/model/info", response_model=ModelInfo)
def model_info(user: StaffUser):
    b = model_service.bundle
    return ModelInfo(
        loaded=model_service.available,
        version=b["version"] if b else None,
        algorithm=b["algorithm"] if b else None,
        critical_threshold=b.get("critical_threshold") if b else None,
        feature_count=len(b["feature_names"]) if b else None,
        anomaly_detector_loaded=model_service.iso is not None,
        metadata=model_service.metadata,
        fallback_mode=not model_service.available,
    )

"""Organization-scoped audit log for security-relevant actions."""

from datetime import datetime
import json

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import AuditLog
from app.security.context import AuthContext, get_auth_context, require_admin


router = APIRouter(tags=["audit-log"])


class AuditLogRead(BaseModel):
    id: int
    organization_id: int | None
    user_id: int | None
    action: str
    entity_type: str
    entity_id: int | None
    detail: dict[str, object]
    created_at: datetime


@router.get("/audit-log", response_model=list[AuditLogRead])
def list_audit_log(
    limit: int = Query(default=100, ge=1, le=500),
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> list[AuditLogRead]:
    require_admin(ctx)
    query = db.query(AuditLog)
    if ctx.organization_id is not None:
        query = query.filter(AuditLog.organization_id == ctx.organization_id)
    rows = query.order_by(AuditLog.id.desc()).limit(limit).all()
    result: list[AuditLogRead] = []
    for row in rows:
        try:
            detail = json.loads(row.detail_json or "{}")
        except Exception:
            detail = {}
        result.append(
            AuditLogRead(
                id=row.id,
                organization_id=row.organization_id,
                user_id=row.user_id,
                action=row.action,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                detail=detail if isinstance(detail, dict) else {},
                created_at=row.created_at,
            )
        )
    return result

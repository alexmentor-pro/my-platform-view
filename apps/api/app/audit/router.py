from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.deps import DB, Master
from app.models import AuditLog, User

router = APIRouter(tags=["audit"])


class AuditOut(BaseModel):
    id: int
    at: datetime
    user_id: int | None
    user_name: str | None
    action: str
    object_type: str
    object_id: int | None
    details: dict


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(
    db: DB,
    _: Master,
    user_id: int | None = None,
    before_id: int | None = None,
    limit: int = Query(default=100, le=500),
):
    stmt = (
        select(AuditLog, User.full_name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    )
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if before_id is not None:
        stmt = stmt.where(AuditLog.id < before_id)
    return [
        AuditOut(
            id=a.id,
            at=a.at,
            user_id=a.user_id,
            user_name=name,
            action=a.action,
            object_type=a.object_type,
            object_id=a.object_id,
            details=a.details or {},
        )
        for a, name in await db.execute(stmt)
    ]

"""Action log (stage 6.6): who did what. The caller commits."""

from app.models import AuditLog, User


def audit(db, user: User | None, action: str, obj_type: str = "", obj_id: int | None = None, **details):
    db.add(
        AuditLog(
            user_id=user.id if user else None,
            action=action,
            object_type=obj_type,
            object_id=obj_id,
            details=details,
        )
    )

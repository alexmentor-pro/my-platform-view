from datetime import UTC, datetime
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import token_hash
from app.models import AuthSession, Role, User

DB = Annotated[AsyncSession, Depends(get_db)]


def _aware(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; treat them as UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def current_user(
    db: DB,
    sid: Annotated[str | None, Cookie(alias=get_settings().session_cookie)] = None,
) -> User:
    if not sid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not_authenticated")
    row = (
        await db.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(AuthSession.token_hash == token_hash(sid))
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not_authenticated")
    session, user = row
    if _aware(session.expires_at) < datetime.now(UTC) or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "session_expired")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_roles(*roles: Role):
    async def dep(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
        return user

    return Depends(dep)


Staff = Annotated[User, require_roles(Role.master, Role.teacher)]
Master = Annotated[User, require_roles(Role.master)]

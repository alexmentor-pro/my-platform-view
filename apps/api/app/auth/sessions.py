from datetime import UTC, datetime, timedelta

from fastapi import Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import new_token, token_hash
from app.models import AuthSession, Role, User


async def start_session(db: AsyncSession, user: User, request: Request, response: Response) -> None:
    """Create a server-side session, set the cookie and commit."""
    s = get_settings()
    days = s.student_session_days if user.role == Role.student else s.session_days
    token = new_token()
    now = datetime.now(UTC)
    db.add(
        AuthSession(
            token_hash=token_hash(token),
            user_id=user.id,
            expires_at=now + timedelta(days=days),
            user_agent=(request.headers.get("user-agent") or "")[:300],
        )
    )
    user.last_login_at = now
    await db.commit()
    response.set_cookie(
        s.session_cookie,
        token,
        max_age=days * 86400,
        httponly=True,
        secure=s.is_prod,
        samesite="lax",
        path="/",
    )

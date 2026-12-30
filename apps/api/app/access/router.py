"""Student-facing endpoints. Everything a student opens goes through
`ActiveStudent`, which blocks access after the grace period (stage 2.5)."""

from typing import Annotated

from fastapi import Depends, HTTPException, status

from app.access import student_access
from app.auth.deps import DB, CurrentUser
from app.models import Role, User


async def active_student(user: CurrentUser, db: DB) -> User:
    if user.role != Role.student:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    a = await student_access(db, user)
    if not a.allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "access_expired")
    return user


ActiveStudent = Annotated[User, Depends(active_student)]

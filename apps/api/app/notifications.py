"""«Сдано»: the teacher sees when a student hands in homework (11.12.2026).

A bell in the teacher's menu shows hand-ins since the teacher last opened it; the list keeps the
last two weeks. Only the teacher's own students (the master sees all), as everywhere else.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.auth.deps import DB, Staff
from app.learn.outcomes import Outcome, outcomes
from app.models import Assignment, AssignmentMode, Attempt, Lesson, StudentProfile, User
from app.people.scope import scope_students

router = APIRouter(tags=["notifications"])
DAYS = 14
LIMIT = 30


class HandIn(BaseModel):
    attempt_id: int
    assignment_id: int
    student_id: int
    student_name: str
    lesson_title: str
    submitted_at: datetime
    score: float | None
    max_score: float | None
    outcome: Outcome | None = None  # right / wrong / not attempted
    new: bool


class HandIns(BaseModel):
    unseen: int
    items: list[HandIn]


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt and dt.tzinfo is None else dt


@router.get("/handins", response_model=HandIns)
async def handins(db: DB, user: Staff):
    since = datetime.now(UTC) - timedelta(days=DAYS)
    stmt = (
        select(Attempt, Assignment, Lesson, User)
        .join(Assignment, Assignment.id == Attempt.assignment_id)
        .join(Lesson, Lesson.id == Assignment.lesson_id)
        .join(User, User.id == Attempt.student_id)
        .join(StudentProfile, StudentProfile.user_id == User.id)
        .where(
            Assignment.mode == AssignmentMode.homework,
            Assignment.practice.is_(False),
            Attempt.submitted_at.is_not(None),
            Attempt.submitted_at >= since,
        )
        .order_by(Attempt.submitted_at.desc())
        .limit(LIMIT)
    )
    rows = (await db.execute(scope_students(stmt, user))).all()
    seen = _aware(user.handins_seen_at)
    counts = await outcomes(db, [t.id for t, *_ in rows])
    items = [
        HandIn(
            attempt_id=t.id,
            assignment_id=a.id,
            student_id=s.id,
            student_name=s.full_name,
            lesson_title=le.title,
            submitted_at=_aware(t.submitted_at),
            score=t.score,
            max_score=t.max_score,
            outcome=counts.get(t.id),
            new=seen is None or _aware(t.submitted_at) > seen,
        )
        for t, a, le, s in rows
    ]
    return HandIns(unseen=sum(i.new for i in items), items=items)


@router.post("/handins/seen", status_code=204)
async def handins_seen(db: DB, user: Staff):
    user.handins_seen_at = datetime.now(UTC)
    await db.commit()

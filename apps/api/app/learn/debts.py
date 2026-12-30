"""Homework not handed in (25.12.2026): how much of it is done, who owes it, «напомнить».

«filled» — every task is answered, but the student has not pressed «Сдать»: the student sees a
note about it, the teacher sees such work apart from the untouched one.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import or_, select

from app import reminders
from app.audit import audit
from app.auth.deps import DB, Staff
from app.content.blocks import is_complete
from app.content.homework import assignment_title, is_task
from app.content.router import assignment_for_staff, assignment_students
from app.core.clock import msk_day, msk_today
from app.models import Answer, Assignment, AssignmentMode, Attempt, GroupMember, User
from app.people.scope import not_found, scope_assignments

router = APIRouter(tags=["homework"])

DAYS = 30  # older debts are not listed: a lesson has long gone on


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def tasks_of(db, a: Assignment) -> list:
    """The tasks a hand-in waits for (as in learn/router.py submit): not word cards, not optional pages."""
    from app.learn.router import _assignment_blocks, optional_page

    pages, blocks, _ = await _assignment_blocks(db, a)
    optional = {p.id for p, _ in pages if optional_page(a, p)}
    return [b for b in blocks if is_task(b.type) and b.type != "cards" and b.page_id not in optional]


async def progress(db, a: Assignment, attempts: list[Attempt]) -> tuple[int, dict[int, int]]:
    """(how many tasks, attempt id → how many of them are complete). A task checked on its own is
    done even with empty fields: they cannot be filled in any more."""
    tasks = await tasks_of(db, a)
    values: dict[int, dict[int, dict]] = defaultdict(dict)
    checked: set[tuple[int, int]] = set()
    if attempts:
        rows = await db.execute(
            select(Answer.attempt_id, Answer.block_id, Answer.value, Answer.submitted_at).where(
                Answer.attempt_id.in_([t.id for t in attempts])
            )
        )
        for tid, bid, value, at in rows:
            values[tid][bid] = value
            if at is not None:
                checked.add((tid, bid))
    return len(tasks), {
        t.id: sum(
            1
            for b in tasks
            if (t.id, b.id) in checked or is_complete(b.type, b.content, values[t.id].get(b.id))
        )
        for t in attempts
    }


class Debt(BaseModel):
    assignment_id: int
    lesson_id: int
    lesson_title: str
    student_id: int
    student_name: str
    due_at: datetime | None
    days_late: int  # 0 — not due yet
    state: str  # not_started | in_progress | filled (all done, «Сдать» not pressed)
    done: int
    total: int
    nudged_at: datetime | None


@router.get("/homework/debts", response_model=list[Debt])
async def debts(db: DB, user: Staff):
    """Overdue homework of the last month, and work that is all done but not handed in (due or not)."""
    now = datetime.now(UTC)
    since = now - timedelta(days=DAYS)
    stmt = select(Assignment).where(
        Assignment.mode == AssignmentMode.homework,
        Assignment.practice.is_(False),
        or_(Assignment.due_at >= since, Assignment.due_at.is_(None) & (Assignment.created_at >= since)),
    )
    rows = list((await db.execute(scope_assignments(stmt, user))).scalars())
    nudged = await reminders.last_nudges(db, [a.id for a in rows])
    out = []
    for a in rows:
        attempts = {
            t.student_id: t
            for t in (await db.execute(select(Attempt).where(Attempt.assignment_id == a.id))).scalars()
        }
        late = a.due_at is not None and _aware(a.due_at) < now
        joined = {}
        if a.group_id:
            stmt = select(GroupMember.student_id, GroupMember.joined_at).where(
                GroupMember.group_id == a.group_id
            )
            joined = {sid: _aware(at) for sid, at in await db.execute(stmt)}
        waiting = [
            s
            for s in await assignment_students(db, a)
            if s.is_active
            and not (s.id in attempts and attempts[s.id].submitted_at)
            and (late or s.id in attempts)
            # came to the group after the deadline: owes nothing
            and not (late and s.id in joined and joined[s.id] > _aware(a.due_at))
        ]
        if not waiting:
            continue
        total, done = await progress(db, a, [attempts[s.id] for s in waiting if s.id in attempts])
        for s in waiting:
            n = done[attempts[s.id].id] if s.id in attempts else 0
            state = "filled" if total and n == total else "in_progress" if n else "not_started"
            if not late and state != "filled":
                continue
            out.append(
                Debt(
                    assignment_id=a.id,
                    lesson_id=a.lesson_id,
                    lesson_title=await assignment_title(db, a),
                    student_id=s.id,
                    student_name=s.full_name,
                    due_at=_aware(a.due_at) if a.due_at else None,
                    days_late=max(1, (msk_today() - msk_day(a.due_at)).days) if late else 0,
                    state=state,
                    done=n,
                    total=total,
                    nudged_at=nudged.get((a.id, s.id)),
                )
            )
    out.sort(key=lambda d: (d.state != "filled", -d.days_late, d.student_name))
    return out


class PracticeRow(BaseModel):
    assignment_id: int
    student_id: int
    student_name: str
    state: str  # not_started | in_progress | done
    since: datetime  # when the work was made (or got its fresh mistakes)
    done: int  # tasks
    total: int
    submitted_at: datetime | None
    score: float | None
    max_score: float | None
    finished: int  # works done in the last month, this one too


@router.get("/homework/practice", response_model=list[PracticeRow])
async def practice_state(db: DB, user: Staff):
    """«Работа над ошибками» on the teacher's home page: the latest work of every student. Those who
    have not done it come first, the longest waiting on top."""
    since = datetime.now(UTC) - timedelta(days=DAYS)
    stmt = scope_assignments(select(Assignment).where(Assignment.practice), user).order_by(Assignment.id)
    works: dict[int, list[Assignment]] = defaultdict(list)
    for a in (await db.execute(stmt)).scalars():
        works[a.student_id].append(a)
    students = (await db.execute(select(User).where(User.id.in_(works), User.is_active))).scalars().all()
    ids = [a.id for s in students for a in works[s.id]]
    rows = (await db.execute(select(Attempt).where(Attempt.assignment_id.in_(ids)))).scalars()
    attempts = {t.assignment_id: t for t in rows}
    out = []
    for s in students:
        a = works[s.id][-1]
        t = attempts.get(a.id)
        handed = [
            _aware(x.submitted_at)
            for w in works[s.id]
            if (x := attempts.get(w.id)) is not None and x.submitted_at is not None
        ]
        submitted = t is not None and t.submitted_at is not None
        if submitted and _aware(t.submitted_at) < since:
            continue
        total, done = await progress(db, a, [t] if t else [])
        n = done[t.id] if t else 0
        out.append(
            PracticeRow(
                assignment_id=a.id,
                student_id=s.id,
                student_name=s.full_name,
                state="done" if submitted else "in_progress" if n else "not_started",
                since=_aware(a.created_at),
                done=n,
                total=total,
                submitted_at=_aware(t.submitted_at) if submitted else None,
                score=t.score if submitted else None,
                max_score=t.max_score if submitted else None,
                finished=sum(at >= since for at in handed),
            )
        )
    waiting = sorted((r for r in out if r.state != "done"), key=lambda r: (r.since, r.student_name))
    ready = sorted((r for r in out if r.state == "done"), key=lambda r: r.submitted_at, reverse=True)
    return waiting + ready


class NudgeIn(BaseModel):
    student_id: int


@router.post("/homework/{assignment_id}/nudge")
async def nudge(assignment_id: int, data: NudgeIn, db: DB, user: Staff):
    a = await assignment_for_staff(db, user, assignment_id)
    s: User | None = next((x for x in await assignment_students(db, a) if x.id == data.student_id), None)
    if s is None or a.mode != AssignmentMode.homework:
        raise not_found()
    t = await db.scalar(select(Attempt).where(Attempt.assignment_id == a.id, Attempt.student_id == s.id))
    if t is not None and t.submitted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "already_submitted")
    at = await reminders.nudge(db, a, s, user)
    audit(db, user, "homework_nudged", "student", s.id, assignment=a.id)
    await db.commit()
    return {"at": at}

"""The monthly report to parents (README 9.6, automatic since 25.12.2026).

On the first days of a month the worker sums up the month before for every student and writes a
short text. The teacher reads it, edits it, sends it to the parents and ticks it off: the
platform sends parents nothing itself."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.audit import audit
from app.auth.deps import DB, Staff
from app.content.homework import assignment_title
from app.core.clock import MSK, msk_day, msk_today
from app.learn.outcomes import outcomes
from app.models import (
    Assignment,
    AssignmentMode,
    Attempt,
    GroupMember,
    LessonSlot,
    ParentReport,
    StudentProfile,
    User,
)
from app.people.scope import not_found, scope_students

router = APIRouter(tags=["parents"])

MONTHS = (
    "январь",
    "февраль",
    "март",
    "апрель",
    "май",
    "июнь",
    "июль",
    "август",
    "сентябрь",
    "октябрь",
    "ноябрь",
    "декабрь",
)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def bounds(month: str) -> tuple[datetime, datetime]:
    """'2026-12' → its first moment and the first moment of the next one, Moscow time."""
    try:
        first = date.fromisoformat(f"{month}-01")
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_month") from None
    nxt = (first + timedelta(days=32)).replace(day=1)
    return datetime.combine(first, time(), tzinfo=MSK), datetime.combine(nxt, time(), tzinfo=MSK)


def previous_month(day: date) -> str:
    return f"{day.replace(day=1) - timedelta(days=1):%Y-%m}"


async def month_figures(db, student_id: int, month: str) -> dict:
    start, end = bounds(month)
    now = datetime.now(UTC)
    groups = select(GroupMember.group_id).where(GroupMember.student_id == student_id)
    slots = (
        await db.execute(
            select(LessonSlot).where(
                or_(LessonSlot.student_id == student_id, LessonSlot.group_id.in_(groups)),
                LessonSlot.starts_at >= start,
                LessonSlot.starts_at < end,
                LessonSlot.ended_at.is_not(None),
            )
        )
    ).scalars()
    held = missed = 0
    for s in slots:
        if s.outcome in (None, "held"):
            if s.attendees is None or student_id in s.attendees:
                held += 1
            else:
                missed += 1
        elif s.outcome == "no_show":
            missed += 1
    works = (
        await db.execute(
            select(Assignment, Attempt)
            .outerjoin(Attempt, (Attempt.assignment_id == Assignment.id) & (Attempt.student_id == student_id))
            .where(
                or_(Assignment.student_id == student_id, Assignment.group_id.in_(groups)),
                Assignment.mode != AssignmentMode.lesson,
            )
        )
    ).all()
    given = done = on_time = practice = 0
    results, attempt_ids, missing = [], [], []
    for a, t in works:
        handed = _aware(t.submitted_at) if t and t.submitted_at else None
        if a.practice:
            practice += bool(handed and start <= handed < end)
            continue
        # a homework belongs to the month of its deadline, without one — to the month it was given
        at = _aware(a.due_at or a.created_at)
        if not start <= at < end or (at > now and not handed):
            continue
        given += 1
        if handed:
            done += 1
            on_time += a.due_at is None or handed <= _aware(a.due_at)
            attempt_ids.append(t.id)
            if t.max_score:
                results.append(100 * (t.score or 0) / t.max_score)
        else:
            missing.append(await assignment_title(db, a))
    counts = (await outcomes(db, attempt_ids)).values()
    return {
        "lessons_held": held,
        "lessons_missed": missed,
        "homework_given": given,
        "homework_done": done,
        "homework_on_time": on_time,
        "homework_missing": missing[:10],
        "avg_percent": round(sum(results) / len(results)) if results else None,
        "items_right": sum(c.right for c in counts),
        "practice_done": practice,
    }


def write_text(name: str, month: str, f: dict) -> str:
    """Plain facts for the parents; the teacher adds the words about the student."""
    y, m = month.split("-")
    out = [f"{name}: отчёт за {MONTHS[int(m) - 1]} {y}", ""]
    if f["lessons_held"] or f["lessons_missed"]:
        line = f"Занятий проведено: {f['lessons_held']}"
        out.append(line + (f", пропущено: {f['lessons_missed']}." if f["lessons_missed"] else "."))
    if f["homework_given"]:
        out.append(
            f"Домашние работы: сдано {f['homework_done']} из {f['homework_given']}, "
            f"вовремя {f['homework_on_time']}."
        )
    if f["avg_percent"] is not None:
        out.append(f"Средний результат за домашние работы: {f['avg_percent']}%.")
    if f["practice_done"]:
        out.append(f"Работ над ошибками сделано: {f['practice_done']}.")
    if f["homework_missing"]:
        out.append("Не сдано: " + "; ".join(f["homework_missing"]) + ".")
    return "\n".join(out)


def _empty(f: dict) -> bool:
    return not any(f[k] for k in ("lessons_held", "lessons_missed", "homework_given", "practice_done"))


async def prepare(db, month: str, user: User | None = None) -> int:
    """Reports of the month for the students who have none yet; those not sent and not edited are
    counted anew (a homework may be handed in late). Students with nothing that month are skipped."""
    stmt = select(User).join(StudentProfile, StudentProfile.user_id == User.id).where(User.is_active)
    if user is not None:
        stmt = scope_students(stmt, user)
    have = {
        r.student_id: r
        for r in (await db.execute(select(ParentReport).where(ParentReport.month == month))).scalars()
    }
    n = 0
    for u in (await db.execute(stmt)).scalars():
        r = have.get(u.id)
        if r is not None and (r.sent_at or r.data.get("edited")):
            continue
        f = await month_figures(db, u.id, month)
        if _empty(f):
            continue
        data = {**f, "text": write_text(u.full_name, month, f)}
        if r is None:
            db.add(ParentReport(student_id=u.id, month=month, data=data))
            n += 1
        else:
            r.data = data
    await db.commit()
    return n


async def prepare_last_month(db) -> int:
    """From the worker: once, on the first days of the month."""
    month = previous_month(msk_today())
    if msk_today().day > 5 or await db.scalar(
        select(ParentReport.id).where(ParentReport.month == month).limit(1)
    ):
        return 0
    return await prepare(db, month)


class ReportOut(BaseModel):
    id: int
    student_id: int
    student_name: str
    month: str
    data: dict
    created_at: datetime
    sent_at: datetime | None


def _stmt(user: User):
    stmt = (
        select(ParentReport, User.full_name)
        .join(User, User.id == ParentReport.student_id)
        .join(StudentProfile, StudentProfile.user_id == User.id)
    )
    return scope_students(stmt, user)


def _out(r: ParentReport, name: str) -> ReportOut:
    return ReportOut(
        id=r.id,
        student_id=r.student_id,
        student_name=name,
        month=r.month,
        data=r.data,
        created_at=_aware(r.created_at),
        sent_at=_aware(r.sent_at) if r.sent_at else None,
    )


@router.get("/parent-reports", response_model=list[ReportOut])
async def list_reports(db: DB, user: Staff, month: str | None = None):
    month = month or previous_month(msk_today())
    bounds(month)
    rows = await db.execute(_stmt(user).where(ParentReport.month == month).order_by(User.full_name))
    return [_out(r, name) for r, name in rows]


class PrepareIn(BaseModel):
    month: str = Field(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")


@router.post("/parent-reports", response_model=list[ReportOut])
async def prepare_reports(data: PrepareIn, db: DB, user: Staff):
    """«Подготовить»: also for the month not over yet, and to count anew."""
    if bounds(data.month)[0].date() > msk_day(datetime.now(UTC)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "future_month")
    await prepare(db, data.month, user)
    return await list_reports(db, user, data.month)


class ReportPatch(BaseModel):
    text: str | None = Field(default=None, min_length=1, max_length=5000)
    sent: bool | None = None


@router.patch("/parent-reports/{report_id}", response_model=ReportOut)
async def update_report(report_id: int, data: ReportPatch, db: DB, user: Staff):
    row = (await db.execute(_stmt(user).where(ParentReport.id == report_id))).first()
    if row is None:
        raise not_found()
    r, name = row
    if data.text is not None and data.text != r.data.get("text"):
        r.data = {**r.data, "text": data.text, "edited": True}
    if data.sent is not None:
        r.sent_at = datetime.now(UTC) if data.sent else None
        audit(
            db, user, "parent_report_sent" if data.sent else "parent_report_unsent", "student", r.student_id
        )
    await db.commit()
    return _out(r, name)

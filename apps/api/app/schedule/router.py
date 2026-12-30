"""Teacher's schedule (stage 6.3) and the staff dashboard.

A slot is one class: for a group or one student, at a time, optionally tied
to a lesson. Weekly repeats are stored as separate rows sharing `series`.

The page sends every occurrence as `starts` (it knows the teacher's time zone): picked
weekdays at one time, up to a date (e.g. the end of May). Lessons are tied to single
classes afterwards (PATCH), not to the whole series.

Since 25.12.2026 a class the platform saw taking place is marked held by itself (presence.py).
Otherwise time never ends a class (owner's decision 08.12.2026): a class stays on the schedule, the
teacher's home and the student's home until the teacher ends it by hand — «Закончить урок» on
the live panel or «закончить» in the schedule (`ended_at`). Past classes not ended yet are
listed together with the asked period.
"""

import secrets
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app import pay, reminders
from app.access.router import ActiveStudent
from app.audit import audit
from app.auth.deps import DB, Staff
from app.content.homework import MAX_EXTRA_LESSONS, unit_lesson_ids
from app.content.router import _visible_group, _visible_student, lesson_for, unit_for
from app.core.clock import MSK, msk_day, msk_today
from app.learn.outcomes import Outcome, outcomes
from app.models import (
    Assignment,
    AssignmentMode,
    Attempt,
    Group,
    GroupMember,
    Lesson,
    LessonSlot,
    Role,
    StudentProfile,
    User,
)
from app.people.scope import not_found, scope_assignments
from app.schedule import presence

router = APIRouter(tags=["schedule"])


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


MAX_SLOTS = 200  # one request: ~a school year of three classes a week


class SlotIn(BaseModel):
    group_id: int | None = None
    student_id: int | None = None
    starts_at: datetime | None = None
    # every occurrence (weekdays × weeks up to a date); one series when there are several
    starts: list[datetime] | None = Field(default=None, max_length=MAX_SLOTS)
    minutes: int = Field(default=60, ge=10, le=480)
    title: str = Field(default="", max_length=200)
    lesson_id: int | None = None
    extra_lesson_ids: list[int] | None = Field(default=None, max_length=MAX_EXTRA_LESSONS)
    repeat_weeks: int = Field(default=0, ge=0, le=40)  # with starts_at: extra weekly occurrences


class SlotPatch(BaseModel):
    starts_at: datetime | None = None
    minutes: int | None = Field(default=None, ge=10, le=480)
    title: str | None = Field(default=None, max_length=200)
    lesson_id: int | None = None
    # more lessons for the same class, in order (13.12.2026); [] — none
    extra_lesson_ids: list[int] | None = Field(default=None, max_length=MAX_EXTRA_LESSONS)


class SlotLesson(BaseModel):
    id: int
    title: str


class SlotHomework(BaseModel):
    """Homework due by this class: given to the same group / student, due (or, without a deadline,
    given) after their previous class and before this one ends."""

    assignment_id: int
    lesson_title: str
    due_at: datetime | None
    submitted: int  # students who handed it in
    total: int  # students it was given to


class SlotOut(BaseModel):
    id: int
    teacher_id: int
    teacher_name: str = ""
    group_id: int | None
    student_id: int | None
    target: str
    starts_at: datetime
    minutes: int
    title: str
    lesson_id: int | None
    lesson_title: str | None = None
    extra_lessons: list[SlotLesson] = []  # more lessons in the same class, in order
    assignment_id: int | None
    series: str | None
    call_url: str | None = None
    ended: bool = False
    outcome: str | None = None  # of an ended class: held | no_show | cancelled
    attendees: list[int] | None = None  # staff only: who was in the group on an ended class
    auto: bool = False  # staff only: marked held by the platform itself
    together: int = 0  # staff only: minutes a student and the teacher were together in the live lesson
    locked: bool = False  # staff only: settled by the master, so it cannot be changed
    homework: list[SlotHomework] = []  # staff only: homework due by this class (13.12.2026)


async def slot_out(db, s: LessonSlot) -> SlotOut:
    seen = (await presence.together(db, [s.id])).get(s.id, {})
    call_url = None
    if s.group_id:
        g = await db.get(Group, s.group_id)
        target = g.name if g else "?"
        call_url = g.call_url if g else None
    else:
        u = await db.get(User, s.student_id)
        target = u.full_name if u else "?"
        prof = await db.get(StudentProfile, s.student_id)
        call_url = prof.call_url if prof else None
    t = await db.get(User, s.teacher_id)
    le = await db.get(Lesson, s.lesson_id) if s.lesson_id else None
    extra = []
    for lid in s.extra_lesson_ids or []:
        x = await db.get(Lesson, lid)
        if x is not None:
            extra.append(SlotLesson(id=x.id, title=x.title))
    return SlotOut(
        id=s.id,
        teacher_id=s.teacher_id,
        teacher_name=t.full_name if t else "",
        group_id=s.group_id,
        student_id=s.student_id,
        target=target,
        starts_at=_aware(s.starts_at),
        minutes=s.minutes,
        title=s.title,
        lesson_id=s.lesson_id,
        lesson_title=le.title if le else None,
        extra_lessons=extra,
        assignment_id=s.assignment_id,
        series=s.series,
        call_url=call_url,
        ended=s.ended_at is not None,
        outcome=(s.outcome or "held") if s.ended_at is not None else None,
        attendees=s.attendees,
        auto=bool(s.auto_held),
        together=max(seen.values(), default=0),
        locked=s.payout_id is not None,
    )


async def attach_homework(db, rows: list[LessonSlot], outs: list[SlotOut]) -> None:
    """Fill `homework` of each class: homework (and tests) of the same group or student whose
    deadline day falls after the day of their previous class and no later than this class's day —
    or, without a deadline, that was given after the previous class and before this one ends. So every
    homework sits at the class it is due for, and a teacher sees at once what the class was set and
    who has handed it in."""
    if not rows:
        return
    groups = {s.group_id for s in rows if s.group_id}
    students = {s.student_id for s in rows if s.student_id}
    hw = (
        await db.execute(
            select(Assignment, Lesson.title)
            .join(Lesson, Lesson.id == Assignment.lesson_id)
            .where(
                Assignment.mode != AssignmentMode.lesson,
                Assignment.practice.is_(False),
                or_(Assignment.group_id.in_(groups or {0}), Assignment.student_id.in_(students or {0})),
            )
        )
    ).all()
    if not hw:
        return
    ids = [a.id for a, _ in hw]
    handed: dict[int, int] = defaultdict(int)
    for aid, _sid in (
        await db.execute(
            select(Attempt.assignment_id, Attempt.student_id)
            .where(Attempt.assignment_id.in_(ids), Attempt.submitted_at.is_not(None))
            .distinct()
        )
    ).all():
        handed[aid] += 1
    members: dict[int, int] = defaultdict(int)
    for (gid,) in (
        await db.execute(select(GroupMember.group_id).where(GroupMember.group_id.in_(groups or {0})))
    ).all():
        members[gid] += 1
    for s, out in zip(rows, outs, strict=True):
        same = LessonSlot.group_id == s.group_id if s.group_id else LessonSlot.student_id == s.student_id
        prev = await db.scalar(
            select(func.max(LessonSlot.starts_at)).where(same, LessonSlot.starts_at < s.starts_at)
        )
        lo = _aware(prev) if prev else None
        hi = _aware(s.starts_at) + timedelta(minutes=s.minutes)
        for a, title in hw:
            same_target = (a.group_id, a.student_id) == (s.group_id, s.student_id)
            if not same_target:
                continue
            if a.due_at is not None:
                # a deadline counts by its Moscow day (16.12.2026): «due 22 Dec 23:59» belongs to the
                # class of 22 Dec, not to the next one
                day = msk_day(a.due_at)
                fits = day <= msk_day(s.starts_at) and (lo is None or day > msk_day(lo))
            else:  # no deadline: given after the previous class, up to the end of this one
                key = _aware(a.created_at)
                fits = key <= hi and (lo is None or key > lo)
            if fits:
                out.homework.append(
                    SlotHomework(
                        assignment_id=a.id,
                        lesson_title=title,
                        due_at=_aware(a.due_at) if a.due_at else None,
                        submitted=handed[a.id],
                        total=members[s.group_id] if s.group_id else 1,
                    )
                )
        out.homework.sort(key=lambda h: (h.due_at is None, h.due_at or hi, h.assignment_id))


async def slot_for(db, user, slot_id: int) -> LessonSlot:
    s = await db.get(LessonSlot, slot_id)
    if s is None or (user.role != Role.master and s.teacher_id != user.id):
        raise not_found()
    return s


@router.get("/schedule", response_model=list[SlotOut])
async def list_slots(
    db: DB,
    user: Staff,
    start: datetime | None = None,
    end: datetime | None = None,
    teacher_id: int | None = None,
    exact: bool = False,
):
    """The classes of a period. Without `exact`, every earlier class nobody has ended yet comes
    too (the current week); with it, only the period — for looking back at past weeks and months."""
    start = start or datetime.now(UTC) - timedelta(days=1)
    end = end or start + timedelta(days=14)
    period = LessonSlot.starts_at >= start
    stmt = (
        select(LessonSlot)
        .where(LessonSlot.starts_at < end, period if exact else or_(period, LessonSlot.ended_at.is_(None)))
        .order_by(LessonSlot.starts_at)
    )
    if user.role != Role.master:
        stmt = stmt.where(LessonSlot.teacher_id == user.id)
    elif teacher_id is not None:
        stmt = stmt.where(LessonSlot.teacher_id == teacher_id)
    rows = list((await db.execute(stmt)).scalars())
    outs = [await slot_out(db, s) for s in rows]
    await attach_homework(db, rows, outs)
    return outs


@router.post("/schedule", response_model=list[SlotOut], status_code=201)
async def create_slots(data: SlotIn, db: DB, user: Staff):
    if (data.group_id is None) == (data.student_id is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "group_or_student")
    if data.group_id is not None:
        teacher_id = (await _visible_group(db, user, data.group_id)).teacher_id
    else:
        await _visible_student(db, user, data.student_id)
        teacher_id = (await db.get(StudentProfile, data.student_id)).teacher_id
    if data.lesson_id is not None:
        await lesson_for(db, user, data.lesson_id)
    extra: list[int] = []
    for lid in (data.extra_lesson_ids or []) if data.lesson_id is not None else []:
        if lid != data.lesson_id and lid not in extra:
            await lesson_for(db, user, lid)
            extra.append(lid)
    if data.starts:
        times = sorted({_aware(t) for t in data.starts})
    elif data.starts_at is not None:
        times = [_aware(data.starts_at) + timedelta(weeks=i) for i in range(data.repeat_weeks + 1)]
    else:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no_time")
    series = secrets.token_hex(8) if len(times) > 1 else None
    slots = [
        LessonSlot(
            teacher_id=teacher_id,
            group_id=data.group_id,
            student_id=data.student_id,
            starts_at=t,
            minutes=data.minutes,
            title=data.title,
            lesson_id=data.lesson_id,
            extra_lesson_ids=extra or None,
            series=series,
        )
        for t in times
    ]
    db.add_all(slots)
    await db.flush()
    audit(db, user, "slot_created", "slot", slots[0].id, count=len(slots))
    await db.commit()
    return [await slot_out(db, s) for s in slots]


class SlotUnitIn(BaseModel):
    unit_id: int
    add: bool = False  # after the lessons the class already has; otherwise instead of them


@router.post("/schedule/{slot_id}/unit", response_model=SlotOut)
async def take_unit(slot_id: int, data: SlotUnitIn, db: DB, user: Staff):
    """«Весь юнит» (25.12.2026): all lessons of a unit in one class, in the order of the course."""
    s = await slot_for(db, user, slot_id)
    unit, _ = await unit_for(db, user, data.unit_id)
    have = [s.lesson_id, *(s.extra_lesson_ids or [])] if data.add and s.lesson_id else []
    new = [lid for lid in await unit_lesson_ids(db, unit.id) if lid not in have]
    if not new:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unit_nothing_to_add")
    main, *extra = [*have, *new]
    if len(extra) > MAX_EXTRA_LESSONS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "too_many_lessons")
    return await update_slot(slot_id, SlotPatch(lesson_id=main, extra_lesson_ids=extra), db, user)


@router.patch("/schedule/{slot_id}", response_model=SlotOut)
async def update_slot(slot_id: int, data: SlotPatch, db: DB, user: Staff):
    s = await slot_for(db, user, slot_id)
    f = data.model_dump(exclude_unset=True)
    moved_to = None
    if "starts_at" in f:
        # one class moved to another day or time (25.12.2026); the rest of its series stays
        pay.ensure_unpaid(s, user)
        if f["starts_at"] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no_time")
        f["starts_at"] = _aware(f["starts_at"]).astimezone(UTC)
        was = _aware(s.starts_at)
        if f["starts_at"] != was:
            moved = {"from": was.isoformat(), "to": f["starts_at"].isoformat()}
            audit(db, user, "slot_moved", "slot", s.id, **moved)
            moved_to = f["starts_at"]
    if f.get("lesson_id") is not None:
        await lesson_for(db, user, f["lesson_id"])
    if "extra_lesson_ids" in f:
        main = f.get("lesson_id", s.lesson_id)
        extra: list[int] = []
        for lid in f["extra_lesson_ids"] or []:
            if lid != main and lid not in extra:
                await lesson_for(db, user, lid)
                extra.append(lid)
        f["extra_lesson_ids"] = extra or None
    if "lesson_id" in f and f["lesson_id"] != s.lesson_id:
        s.assignment_id = None  # another lesson: «Начать урок» starts it anew (the old one keeps its answers)
        if f["lesson_id"] is None:
            f["extra_lesson_ids"] = None
    for k, v in f.items():
        setattr(s, k, v)
    if "extra_lesson_ids" in f and s.assignment_id:
        # a lesson added to a class already started: the live lesson gets its pages at once
        a = await db.get(Assignment, s.assignment_id)
        if a is not None and a.mode == AssignmentMode.lesson:
            a.extra_lesson_ids = s.extra_lesson_ids
    if moved_to is not None:
        await presence.forget(db, s.id)
        await reminders.class_moved(db, s, user)
    await db.commit()
    return await slot_out(db, s)


async def with_following(db, s: LessonSlot) -> list[LessonSlot]:
    """The class and the later ones of its weekly series. Those already over stay: they are history
    (what the student has used up, what the teacher is paid for)."""
    if not s.series:
        return [s]
    later = select(LessonSlot).where(
        LessonSlot.series == s.series,
        LessonSlot.teacher_id == s.teacher_id,
        LessonSlot.starts_at > s.starts_at,
        LessonSlot.ended_at.is_(None),
    )
    return [s, *(await db.scalars(later.order_by(LessonSlot.starts_at))).all()]


class FollowingOut(BaseModel):
    count: int  # this class and the later ones of its series
    last: datetime
    with_lesson: int  # of them have a lesson attached


@router.get("/schedule/{slot_id}/following", response_model=FollowingOut)
async def following_slots(slot_id: int, db: DB, user: Staff):
    """What «это и все следующие» would delete: shown on the button before it is pressed."""
    all_ = await with_following(db, await slot_for(db, user, slot_id))
    return FollowingOut(
        count=len(all_), last=all_[-1].starts_at, with_lesson=sum(1 for x in all_ if x.lesson_id)
    )


@router.delete("/schedule/{slot_id}", status_code=204)
async def delete_slot(slot_id: int, db: DB, user: Staff, following: bool = False):
    """`following=true` also removes later classes of the same weekly series."""
    s = await slot_for(db, user, slot_id)
    victims = await with_following(db, s) if following else [s]
    for v in victims:
        pay.ensure_unpaid(v, user)
        await db.delete(v)
    audit(db, user, "slot_deleted", "slot", s.id, count=len(victims))
    await db.commit()


class StartOut(BaseModel):
    assignment_id: int | None
    call_url: str | None


@router.post("/schedule/{slot_id}/start", response_model=StartOut)
async def start_slot(slot_id: int, db: DB, user: Staff):
    """ "Начать урок" (README §9.1): open the call and start the live lesson.

    If the class has a lesson, a live-lesson assignment is created once and
    reused on repeated clicks.
    """
    s = await slot_for(db, user, slot_id)
    pay.ensure_unpaid(s, user)
    if s.assignment_id:
        a = await db.get(Assignment, s.assignment_id)
        if a is not None and a.ended_at is not None:
            # «Начать урок» again after «Закончить урок»: the same lesson goes on
            from app.live.router import set_ended

            await set_ended(db, user, a, False)
    if s.lesson_id and not s.assignment_id:
        # checked when it was tied to the class: the master may tie a lesson of any course
        lesson = await db.get(Lesson, s.lesson_id)
        source = lesson.source or {}
        if source.get("protected_paper") or source.get("teacher_reference"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "assign_whole_paper")
        a = Assignment(
            lesson_id=s.lesson_id,
            extra_lesson_ids=s.extra_lesson_ids,
            assigned_by=user.id,
            mode=AssignmentMode.lesson,
            group_id=s.group_id,
            student_id=s.student_id,
        )
        db.add(a)
        await db.flush()
        s.assignment_id = a.id
        audit(db, user, "lesson_started", "slot", s.id, assignment=a.id)
    pay.reopen_class(s)  # started again: the class is on
    await db.commit()
    out = await slot_out(db, s)
    return StartOut(assignment_id=s.assignment_id, call_url=out.call_url)


class SlotEndIn(BaseModel):
    on: bool = True


@router.post("/schedule/{slot_id}/end", response_model=SlotOut)
async def end_slot(slot_id: int, data: SlotEndIn, db: DB, user: Staff):
    """End a class by hand (or bring it back). With a live lesson it is «Закончить урок» too."""
    s = await slot_for(db, user, slot_id)
    pay.ensure_unpaid(s, user)
    a = await db.get(Assignment, s.assignment_id) if s.assignment_id else None
    if a is not None:
        from app.live.router import set_ended

        await set_ended(db, user, a, data.on)  # marks this class too and commits
    else:
        was = s.ended_at is not None
        if data.on:
            await pay.close_class(db, s)
        else:
            pay.reopen_class(s)
        if was != data.on:
            audit(db, user, "lesson_ended" if data.on else "lesson_resumed", "slot", s.id)
        await db.commit()
    await db.refresh(s)
    if not data.on:
        s.auto_held = False  # brought back by a person: the platform does not close it again
        await db.commit()
    return await slot_out(db, s)


class OutcomeIn(BaseModel):
    outcome: Literal["held", "no_show", "cancelled"]
    attendees: list[int] | None = Field(default=None, max_length=100)  # a group: who was there


@router.put("/schedule/{slot_id}/outcome", response_model=SlotOut)
async def set_outcome(slot_id: int, data: OutcomeIn, db: DB, user: Staff):
    """How the class went (25.12.2026). It ends the class; only a held one counts for money."""
    s = await slot_for(db, user, slot_id)
    pay.ensure_unpaid(s, user)
    if s.starts_at and data.outcome != "cancelled" and msk_day(s.starts_at) > msk_today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "future_class")
    a = await db.get(Assignment, s.assignment_id) if s.assignment_id else None
    if a is not None and a.ended_at is None:
        from app.live.router import set_ended

        await set_ended(db, user, a, True)
        await db.refresh(s)
    await pay.close_class(db, s, data.outcome)
    if s.group_id and data.attendees is not None:
        known = set(await pay.members(db, s)) | set(s.attendees or [])
        if not set(data.attendees) <= known:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_in_group")
        s.attendees = sorted(set(data.attendees))
    audit(db, user, "class_outcome", "slot", s.id, outcome=data.outcome, attendees=s.attendees)
    await db.commit()
    return await slot_out(db, s)


# ── all homework (16.12.2026) ────────────────────────────────────────────


class HomeworkRow(BaseModel):
    assignment_id: int
    lesson_id: int
    lesson_title: str
    mode: AssignmentMode
    group_id: int | None
    student_id: int | None
    target: str
    due_at: datetime | None
    created_at: datetime
    tasks: int | None  # homework of picked tasks: how many
    submitted: int
    total: int
    teacher_name: str = ""
    repeat_of: int | None = None  # the same lesson given to the same class / student the same day
    material_ids: list[int] = []  # materials of the bank attached to it


@router.get("/homework", response_model=list[HomeworkRow])
async def all_homework(db: DB, user: Staff, past_days: int = 0):
    """Homework and tests of the teacher's students (the master: everyone's), soonest deadline first:
    those still due (or without a deadline) and, with `past_days`, those due in the last days."""
    since = datetime.now(UTC) - timedelta(days=max(0, min(past_days, 365)))
    since = datetime.combine(msk_day(since), datetime.min.time(), tzinfo=MSK)
    stmt = (
        select(Assignment, Lesson.title)
        .join(Lesson, Lesson.id == Assignment.lesson_id)
        .where(
            Assignment.mode != AssignmentMode.lesson,
            Assignment.practice.is_(False),
            or_(Assignment.due_at.is_(None), Assignment.due_at >= since),
        )
    )
    rows = (await db.execute(scope_assignments(stmt, user))).all()
    ids = [a.id for a, _ in rows]
    handed: dict[int, int] = defaultdict(int)
    if ids:
        for aid, _sid in (
            await db.execute(
                select(Attempt.assignment_id, Attempt.student_id)
                .where(Attempt.assignment_id.in_(ids), Attempt.submitted_at.is_not(None))
                .distinct()
            )
        ).all():
            handed[aid] += 1
    out = []
    first: dict[tuple, int] = {}
    for a, title in sorted(rows, key=lambda r: _aware(r[0].created_at)):
        if a.group_id:
            g = await db.get(Group, a.group_id)
            target = g.name if g else "?"
            total = len(
                (
                    await db.execute(select(GroupMember.student_id).where(GroupMember.group_id == a.group_id))
                ).all()
            )
        else:
            u = await db.get(User, a.student_id)
            target = u.full_name if u else "?"
            total = 1
        key = (a.lesson_id, a.group_id, a.student_id, msk_day(a.created_at))
        teacher = await db.get(User, a.assigned_by)
        out.append(
            HomeworkRow(
                assignment_id=a.id,
                lesson_id=a.lesson_id,
                lesson_title=title,
                mode=a.mode,
                group_id=a.group_id,
                student_id=a.student_id,
                target=target,
                due_at=_aware(a.due_at) if a.due_at else None,
                created_at=_aware(a.created_at),
                tasks=len(a.block_ids) if a.block_ids else None,
                submitted=handed[a.id],
                total=total,
                teacher_name=teacher.full_name if teacher else "",
                repeat_of=first.get(key),
                material_ids=list(a.material_ids or []),
            )
        )
        first.setdefault(key, a.id)
    far = datetime.max.replace(tzinfo=UTC)
    out.sort(key=lambda r: (r.due_at or far, r.created_at))
    return out


# ── student side ─────────────────────────────────────────────────────────


@router.get("/my/schedule", response_model=list[SlotOut])
async def my_schedule(db: DB, user: ActiveStudent):
    now = datetime.now(UTC)
    groups = select(GroupMember.group_id).where(GroupMember.student_id == user.id)
    stmt = (
        select(LessonSlot)
        .where(
            or_(LessonSlot.student_id == user.id, LessonSlot.group_id.in_(groups)),
            LessonSlot.ended_at.is_(None),  # past classes stay until the teacher ends them
            LessonSlot.starts_at < now + timedelta(days=14),
        )
        .order_by(LessonSlot.starts_at)
    )
    out = []
    for s in (await db.execute(stmt)).scalars():
        o = await slot_out(db, s)
        o.teacher_id = 0  # students don't need staff ids
        o.attendees, o.locked, o.auto, o.together = None, False, False, 0
        if s.student_id:
            o.target = "Индивидуальное занятие"
        out.append(o)
    return out


# ── staff dashboard ──────────────────────────────────────────────────────


class RecentWork(BaseModel):
    assignment_id: int
    lesson_id: int
    lesson_title: str
    mode: AssignmentMode
    student_id: int
    student_name: str
    score: float | None
    max_score: float | None
    outcome: Outcome | None = None  # right / wrong / not attempted
    submitted_at: datetime


class DashboardOut(BaseModel):
    students: int
    groups: int
    upcoming: list[SlotOut]
    recent: list[RecentWork]
    open_live: list[dict]  # live lessons not ended yet («Закончить урок»), however old


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(db: DB, user: Staff):
    """Teacher's home (stage 6.3): next classes, fresh works, counts."""
    now = datetime.now(UTC)
    mine = user.role != Role.master
    n_students = (
        select(StudentProfile.user_id).join(User, User.id == StudentProfile.user_id).where(User.is_active)
    )
    n_groups = select(Group.id)
    if mine:
        n_students = n_students.where(StudentProfile.teacher_id == user.id)
        n_groups = n_groups.where(Group.teacher_id == user.id)
    students = len((await db.execute(n_students)).all())
    groups = len((await db.execute(n_groups)).all())

    slots = select(LessonSlot).where(
        LessonSlot.ended_at.is_(None),  # past classes stay until the teacher ends them
        LessonSlot.starts_at < now + timedelta(days=7),
    )
    if mine:
        slots = slots.where(LessonSlot.teacher_id == user.id)
    rows = list((await db.execute(slots.order_by(LessonSlot.starts_at).limit(20))).scalars())
    upcoming = [await slot_out(db, s) for s in rows]
    await attach_homework(db, rows, upcoming)

    works = (
        select(Attempt, Assignment, Lesson.title, User.full_name)
        .join(Assignment, Assignment.id == Attempt.assignment_id)
        .join(Lesson, Lesson.id == Assignment.lesson_id)
        .join(User, User.id == Attempt.student_id)
        .where(Attempt.submitted_at >= now - timedelta(days=14), Assignment.practice.is_(False))
        .order_by(Attempt.submitted_at.desc())
        .limit(30)
    )
    work_rows = (await db.execute(scope_assignments(works, user))).all()
    counts = await outcomes(db, [t.id for t, *_ in work_rows])
    recent = [
        RecentWork(
            assignment_id=a.id,
            lesson_id=a.lesson_id,
            lesson_title=title,
            mode=a.mode,
            student_id=t.student_id,
            student_name=name,
            score=t.score,
            max_score=t.max_score,
            outcome=counts.get(t.id),
            submitted_at=_aware(t.submitted_at),
        )
        for t, a, title, name in work_rows
    ]

    live = (
        select(Assignment, Lesson.title)
        .join(Lesson, Lesson.id == Assignment.lesson_id)
        .where(
            Assignment.mode == AssignmentMode.lesson,
            Assignment.ended_at.is_(None),  # «Закончить урок» takes it off …
            Assignment.id.not_in(  # … or the platform, once it has marked the class held
                select(LessonSlot.assignment_id).where(
                    LessonSlot.auto_held.is_(True), LessonSlot.assignment_id.is_not(None)
                )
            ),
        )
    )
    live = scope_assignments(live, user)
    open_live = [
        {"assignment_id": a.id, "lesson_title": title, "created_at": _aware(a.created_at).isoformat()}
        for a, title in await db.execute(live.order_by(Assignment.created_at.desc()))
    ]
    return DashboardOut(
        students=students, groups=groups, upcoming=upcoming, recent=recent, open_live=open_live
    )

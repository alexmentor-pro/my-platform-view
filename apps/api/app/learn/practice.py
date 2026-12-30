"""«Работа над ошибками» (25.12.2026): what a student got wrong comes back a few days later.

The worker makes a homework of its own (Assignment.practice) out of the questions the student
answered wrong in lessons and homework handed in 3–30 days ago: the latest mistakes first, about
five minutes of work (30.12.2026: only the wrong questions, not their whole tasks). One such work
at a time; a task comes back at most twice, and stops coming once it is answered right. While the
student has not touched it, it is made anew every night, so that fresh mistakes get in. It has no
deadline and is not a debt: teachers' homework lists, the bell and the debtors leave it out; the
teacher's home page shows apart who did it (`practice_state`).
Tests (mode=exam) and protected papers never give tasks to it; empty fields are not mistakes.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from app import reminders
from app.content.blocks import REGISTRY, grade, is_visible_to_student
from app.content.homework import as_given
from app.core.clock import MSK
from app.learn.outcomes import is_blank
from app.models import (
    Answer,
    Assignment,
    AssignmentMode,
    Attempt,
    Block,
    GroupMember,
    Lesson,
    Page,
    StudentProfile,
    User,
)

WAIT = timedelta(days=3)  # after the mistake, and between two works
WINDOW = timedelta(days=30)
TIMES = 2  # how many times one task may come back
MAX_TASKS = 5
MAX_ITEMS = 12  # questions in one work; a task with more mistakes than that comes alone
REFRESH_HOUR = 4  # Moscow time: nobody has the work open while its questions change


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _checked(b: Block, value: dict | None) -> tuple[bool, list[str]]:
    """(is anything answered, the questions answered wrong)"""
    items = grade(b.type, b.content, b.answer_key, value).items
    answered = [i for i, ok in items.items() if ok or not is_blank(b.type, value, i)]
    return bool(answered), [i for i in answered if not items[i]]


async def mistakes(db, student_id: int, now: datetime) -> list[tuple[Block, list[str] | None]]:
    """The tasks to give again, each with the questions to answer in it (None — all of them: the
    teacher has not shown the results, so the rest of the task must not give them away)."""
    groups = select(GroupMember.group_id).where(GroupMember.student_id == student_id)
    rows = await db.execute(
        select(Answer, Attempt, Assignment, Block, Page.layout, Lesson.source)
        .join(Attempt, Attempt.id == Answer.attempt_id)
        .join(Assignment, Assignment.id == Attempt.assignment_id)
        .join(Block, Block.id == Answer.block_id)
        .join(Page, Page.id == Block.page_id)
        .join(Lesson, Lesson.id == Page.lesson_id)
        .where(
            Attempt.student_id == student_id,
            Assignment.mode != AssignmentMode.exam,
            or_(Assignment.student_id == student_id, Assignment.group_id.in_(groups)),
            Answer.updated_at >= now - 2 * WINDOW,
        )
    )
    last: dict[int, tuple[datetime, Block, list[str], bool]] = {}
    times: Counter[int] = Counter()
    for ans, t, a, b, layout, source in rows:
        if a.practice:
            times[b.id] += 1
        at = ans.submitted_at or t.submitted_at
        if at is None or not REGISTRY[b.type].gradable or not is_visible_to_student(b.type, b.content):
            continue
        source = source or {}
        if source.get("protected_paper") or source.get("teacher_reference"):
            continue
        if (layout or {}).get("optional_practice") is True:
            continue
        answered, wrong = _checked(as_given(a, b), ans.value)
        if not answered:
            continue
        at = _aware(at)
        if b.id not in last or at > last[b.id][0]:
            shown = a.mode == AssignmentMode.lesson or a.show_results == "immediately"
            last[b.id] = (at, b, wrong, shown)
    due = [
        (at, b, wrong, shown)
        for at, b, wrong, shown in last.values()
        if wrong and now - WINDOW <= at <= now - WAIT and times[b.id] < TIMES
    ]
    out: list[tuple[Block, list[str] | None]] = []
    room = MAX_ITEMS
    for _, b, wrong, shown in sorted(due, key=lambda x: (x[0], x[1].id), reverse=True):
        if out and (len(wrong) > room or len(out) == MAX_TASKS):
            continue
        out.append((b, wrong if shown else None))
        room -= len(wrong)
    return out


async def make_practice(db, now: datetime | None = None) -> int:
    """A new work for every student who has mistakes to go over and no such work open; an untouched
    one gets the fresh mistakes."""
    if not (await reminders.settings(db))["practice"]:
        return 0
    now = now or datetime.now(UTC)
    students = (
        await db.execute(
            select(User.id, StudentProfile.teacher_id)
            .join(StudentProfile, StudentProfile.user_id == User.id)
            .where(User.is_active)
        )
    ).all()
    made = 0
    for sid, teacher_id in students:
        previous = await db.scalar(
            select(Assignment)
            .where(Assignment.practice, Assignment.student_id == sid)
            .order_by(Assignment.id.desc())
            .limit(1)
        )
        if previous is not None:
            t = await db.scalar(select(Attempt).where(Attempt.assignment_id == previous.id))
            if t is not None and t.submitted_at is not None:
                if now - _aware(t.submitted_at) < WAIT:
                    continue
                previous = None
            elif now.astimezone(MSK).hour != REFRESH_HOUR or (
                t is not None and await db.scalar(select(Answer.id).where(Answer.attempt_id == t.id).limit(1))
            ):
                continue
        found = await mistakes(db, sid, now)
        if not found:
            continue
        blocks = [b for b, _ in found]
        lessons = {
            pid: lid
            for pid, lid in await db.execute(
                select(Page.id, Page.lesson_id).where(Page.id.in_([b.page_id for b in blocks]))
            )
        }
        ids = list(dict.fromkeys(lessons[b.page_id] for b in blocks))
        what = {
            "lesson_id": ids[0],
            "extra_lesson_ids": ids[1:] or None,
            "block_ids": [b.id for b in blocks],
            "block_items": {str(b.id): items for b, items in found if items} or None,
        }
        if previous is None:
            a = Assignment(
                assigned_by=teacher_id,
                mode=AssignmentMode.homework,
                student_id=sid,
                show_results="immediately",
                practice=True,
                **what,
            )
            db.add(a)
        elif any(getattr(previous, k) != v for k, v in what.items()):
            a = previous
            for k, v in what.items():
                setattr(a, k, v)
            a.created_at = now
        else:
            continue
        await db.flush()
        await reminders.practice_given(db, a)
        made += 1
    await db.commit()
    return made

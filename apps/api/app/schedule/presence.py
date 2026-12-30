"""Was the class really held? (25.12.2026, the owner's rule)

A class was held if the teacher and the student were together in its live lesson (the lesson of the
course tied to the class) for ENOUGH. Being on the platform somewhere else does not count. Every open
live lesson reports through its socket; the time is added up for each person, and for a student also
the time together with the teacher of the class.

Half an hour after the class should have ended, the platform marks it held by itself if a student
was there together with the teacher for ENOUGH; in a group those students are the ones who came.
Nothing seen — nothing marked: the class may have been without the platform, so the teacher decides. A mark a
person has made is never changed, and the minutes stay visible next to it."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, true
from sqlalchemy.exc import IntegrityError

from app import pay
from app.core import db as dbmod
from app.models import ClassPresence, LessonSlot, Role

log = logging.getLogger(__name__)

BEFORE = timedelta(hours=1)  # the lesson may start earlier than planned …
LATE = timedelta(hours=3)  # … or later
AFTER = timedelta(minutes=30)  # when the platform marks the class
STILL_ON = timedelta(minutes=10)  # someone was there this recently: the class may be going on
GAP = 150  # seconds: a longer silence is an absence (a hidden tab reports about once a minute)
ENOUGH = 20 * 60  # seconds together that make a class (the owner, 25.12.2026)
LOOK_BACK = timedelta(days=3)
LONGEST = timedelta(hours=8)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _end(s: LessonSlot) -> datetime:
    return _aware(s.starts_at) + timedelta(minutes=s.minutes)


async def seen(db, assignment_id: int, user, now: datetime | None = None) -> None:
    """The person has this live lesson open right now."""
    now = now or datetime.now(UTC)
    who = LessonSlot.teacher_id == user.id if user.role != Role.student else true()
    rows = await db.execute(
        select(LessonSlot).where(
            LessonSlot.assignment_id == assignment_id,
            LessonSlot.ended_at.is_(None),
            LessonSlot.starts_at <= now + BEFORE,
            LessonSlot.starts_at > now - LONGEST - LATE,
            who,
        )
    )
    for s in rows.scalars().all():
        if now > _end(s) + LATE:
            continue
        row = await db.get(ClassPresence, (s.id, user.id))
        if row is None:
            db.add(ClassPresence(slot_id=s.id, user_id=user.id, last_at=now, online=0, together=0))
            continue
        passed = (now - _aware(row.last_at)).total_seconds()
        if passed <= 0:
            continue
        if passed <= GAP:
            row.online += round(passed)
            if user.role == Role.student:
                teacher = await db.get(ClassPresence, (s.id, s.teacher_id))
                if teacher and (now - _aware(teacher.last_at)).total_seconds() <= GAP:
                    row.together += round(passed)
        row.last_at = now


async def note(assignment_id: int, user) -> None:
    """From the live lesson's socket: it opened or said «ping» (every 25 seconds)."""
    try:
        async for db in dbmod.get_db():
            await seen(db, assignment_id, user)
            await db.commit()
    except IntegrityError:
        pass  # two tabs of the same person opened at once: one of them has been counted
    except Exception:  # noqa: BLE001 — never break the lesson
        log.exception("class presence failed")


async def together(db, slot_ids: list[int]) -> dict[int, dict[int, int]]:
    """slot → student → minutes there together with the teacher."""
    out: dict[int, dict[int, int]] = defaultdict(dict)
    if slot_ids:
        rows = await db.execute(
            select(ClassPresence).where(ClassPresence.slot_id.in_(slot_ids), ClassPresence.together > 0)
        )
        for r in rows.scalars():
            out[r.slot_id][r.user_id] = r.together // 60
    return out


async def forget(db, slot_id: int) -> None:
    """The class was moved: what was seen belongs to the old time."""
    await db.execute(delete(ClassPresence).where(ClassPresence.slot_id == slot_id))


async def mark_held(db, now: datetime | None = None) -> int:
    """The worker's job: classes that were seen to take place and nobody has marked."""
    now = now or datetime.now(UTC)
    rows = await db.execute(
        select(LessonSlot).where(
            LessonSlot.ended_at.is_(None),
            LessonSlot.auto_held.is_not(False),
            LessonSlot.starts_at > now - LOOK_BACK,
            LessonSlot.starts_at < now - AFTER,
        )
    )
    n = 0
    for s in rows.scalars().all():
        if _end(s) + AFTER > now:
            continue
        came = await db.execute(
            select(ClassPresence).where(ClassPresence.slot_id == s.id, ClassPresence.together > 0)
        )
        there = came.scalars().all()
        came = sorted(p.user_id for p in there if p.together >= ENOUGH)
        if not came or any(_aware(p.last_at) > now - STILL_ON for p in there):
            continue
        if s.group_id:
            s.attendees = came
        await pay.close_class(db, s, "held")
        s.auto_held = True
        n += 1
    await db.commit()
    return n

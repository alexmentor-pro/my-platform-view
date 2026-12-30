"""Reminders to students in Telegram, through their bot (25.12.2026).

  hw_new      a homework was given            (10 minutes later: time to notice a slip and undo it)
  hw_due      its deadline is tomorrow        (at 15:00 Moscow time, if it is not handed in)
  hw_nudge    the teacher pressed «напомнить»
  slot_moved  a class was moved               (10 minutes later, with the last time chosen)
  practice    «Работа над ошибками» is ready  (once per work, however often it is made anew)

The texts are in the bridge on the bots' server (infra/bot-bridge/bridge.py TEMPLATES): the
platform sends only the kind, a date and a link. TEXTS below is a copy for the master to read; a
test keeps the two the same. Nothing leaves at night: 10:00–21:00 Moscow time.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import MSK, msk_day, msk_today
from app.core.config import get_settings
from app.models import (
    AppSetting,
    Assignment,
    AssignmentMode,
    Attempt,
    BotMessage,
    GroupMember,
    LessonSlot,
    StudentProfile,
    User,
)

KEY = "automation"
DEFAULTS = {"reminders": False, "practice": True, "weekly_report": True}

TEXTS = {
    "hw_new": "Новая домашка 📚\nСдать до {when} (время московское).\n{url}",
    "hw_new_open": "Новая домашка 📚\n{url}",
    "hw_due": (
        "Завтра срок сдачи домашки: до {when} (время московское).\n{url}\n\n"
        "Если всё сделано, откройте её и нажмите «Сдать»."
    ),
    "hw_nudge": (
        "Преподаватель напоминает: домашка ещё не сдана.\n{url}\n\n"
        "Если всё сделано, откройте её и нажмите «Сдать»."
    ),
    "slot_moved": "Занятие перенесено.\nНовое время: {when} (московское).\nРасписание: {url}",
    "practice": "Работа над ошибками ✍️\nТолько те вопросы, где вы ошиблись: минут на пять.\n{url}",
}

DELAY = timedelta(minutes=10)
DAY_START, DAY_END, DUE_HOUR = 10, 21, 15
WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
NUDGE_EVERY = timedelta(hours=20)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def settings(db: AsyncSession) -> dict:
    row = await db.get(AppSetting, KEY)
    return {**DEFAULTS, **(row.value if row else {})}


async def on(db: AsyncSession) -> bool:
    return bool((await settings(db))["reminders"])


def link(path: str) -> str:
    return get_settings().public_url.rstrip("/") + path


def when(dt: datetime, weekday: bool = False) -> str:
    t = _aware(dt).astimezone(MSK)
    return (f"{WEEKDAYS[t.weekday()]} " if weekday else "") + f"{t:%d.%m, %H:%M}"


def daytime(t: datetime) -> datetime:
    """The moment itself, or the next morning if it falls at night."""
    m = t.astimezone(MSK)
    if m.hour < DAY_START:
        m = datetime.combine(m.date(), time(DAY_START), tzinfo=MSK)
    elif m.hour >= DAY_END:
        m = datetime.combine(m.date() + timedelta(days=1), time(DAY_START), tzinfo=MSK)
    return m.astimezone(UTC)


async def _people(db: AsyncSession, group_id: int | None, student_id: int | None):
    """Active students of the target, each with the bot that knows them."""
    from app.botsync.messages import bots_of, pick_bot

    ids = [student_id]
    if group_id:
        stmt = select(GroupMember.student_id).where(GroupMember.group_id == group_id)
        ids = list((await db.execute(stmt)).scalars())
    rows = (
        await db.execute(
            select(User, StudentProfile)
            .join(StudentProfile, StudentProfile.user_id == User.id)
            .where(User.id.in_(ids), User.is_active, StudentProfile.telegram_id.is_not(None))
        )
    ).all()
    known = await bots_of(db, [p.telegram_id for _, p in rows])
    out = []
    for u, p in rows:
        if bot := pick_bot(known.get(p.telegram_id, set()), p.exam_code):
            out.append((u, p.telegram_id, bot))
    return out


async def _handed_in(db: AsyncSession, assignment_id: int) -> set[int]:
    stmt = select(Attempt.student_id).where(
        Attempt.assignment_id == assignment_id, Attempt.submitted_at.is_not(None)
    )
    return set((await db.execute(stmt)).scalars())


async def _add(db: AsyncSession, person, kind: str, ref: str, path: str, at: datetime, data=None, actor=None):
    from app.botsync.messages import queue

    if await db.scalar(select(BotMessage.id).where(BotMessage.ref == ref)):
        return
    u, tg, bot = person
    queue(
        db,
        kind=kind,
        bot=bot,
        telegram_id=tg,
        student=u,
        url=link(path),
        actor=actor,
        data=data,
        ref=ref,
        not_before=at,
    )


async def homework_given(db: AsyncSession, a: Assignment, actor: User) -> None:
    if a.mode != AssignmentMode.homework or a.practice or not await on(db):
        return
    at = daytime(datetime.now(UTC) + DELAY)
    for p in await _people(db, a.group_id, a.student_id):
        await _add(db, p, "hw_new", f"hw_new:{a.id}:{p[0].id}", f"/a/{a.id}", at, actor=actor)


async def practice_given(db: AsyncSession, a: Assignment) -> None:
    """«Работа над ошибками» is ready or has fresh mistakes in it (app/learn/practice.py)."""
    from app.botsync.messages import PRACTICE_VERSION, bridge_ready

    if not await on(db) or not await bridge_ready(db, PRACTICE_VERSION):
        return
    at = daytime(datetime.now(UTC) + DELAY)
    for p in await _people(db, None, a.student_id):
        await _add(db, p, "practice", f"practice:{a.id}:{p[0].id}", f"/a/{a.id}", at)


async def class_moved(db: AsyncSession, s: LessonSlot, actor: User) -> None:
    now = datetime.now(UTC)
    if _aware(s.starts_at) <= now or s.ended_at is not None or not await on(db):
        return
    at = daytime(now + DELAY)
    if at >= _aware(s.starts_at):
        at = now  # the class is this very night or morning: better late in the evening than never
    # moved twice in a row: only the last time counts
    await db.execute(
        delete(BotMessage).where(BotMessage.ref.like(f"slot:{s.id}:%"), BotMessage.status == "queued")
    )
    for p in await _people(db, s.group_id, s.student_id):
        ref = f"slot:{s.id}:{int(now.timestamp())}:{p[0].id}"
        data = {"when": when(s.starts_at, weekday=True)}
        await _add(db, p, "slot_moved", ref, "/", at, data, actor)


async def queue_due(db: AsyncSession) -> int:
    """Homework due tomorrow and not handed in: one message a student, in the afternoon."""
    if not await on(db):
        return 0
    today = msk_today()
    tomorrow = today + timedelta(days=1)
    start = datetime.combine(tomorrow, time(), tzinfo=MSK)
    rows = (
        await db.execute(
            select(Assignment).where(
                Assignment.mode == AssignmentMode.homework,
                Assignment.practice.is_(False),
                Assignment.due_at >= start,
                Assignment.due_at < start + timedelta(days=1),
            )
        )
    ).scalars()
    at = datetime.combine(today, time(DUE_HOUR), tzinfo=MSK).astimezone(UTC)
    now = datetime.now(UTC)
    if now.astimezone(MSK).hour >= DAY_END:
        return 0  # too late to write today
    n = 0
    for a in rows:
        if now - _aware(a.created_at) < timedelta(hours=12):
            continue  # given today: «новая домашка» already names the deadline
        done = await _handed_in(db, a.id)
        for p in await _people(db, a.group_id, a.student_id):
            if p[0].id not in done:
                await _add(db, p, "hw_due", f"hw_due:{a.id}:{p[0].id}:{tomorrow}", f"/a/{a.id}", max(at, now))
                n += 1
    await db.commit()
    return n


async def nudge(db: AsyncSession, a: Assignment, student: User, actor: User) -> datetime:
    """«Напомнить»: returns when the message goes out. The caller commits."""
    if not await on(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "reminders_off")
    people = [p for p in await _people(db, None, student.id)]
    if not people:
        raise HTTPException(status.HTTP_409_CONFLICT, "no_telegram")
    now = datetime.now(UTC)
    last = await last_nudges(db, [a.id])
    if (at := last.get((a.id, student.id))) and now - at < NUDGE_EVERY:
        raise HTTPException(status.HTTP_409_CONFLICT, "reminded_recently")
    at = daytime(now)
    ref = f"hw_nudge:{a.id}:{student.id}:{int(now.timestamp())}"
    await _add(db, people[0], "hw_nudge", ref, f"/a/{a.id}", at, actor=actor)
    return at


async def last_nudges(db: AsyncSession, assignment_ids: list[int]) -> dict[tuple[int, int], datetime]:
    rows = await db.execute(
        select(BotMessage.ref, BotMessage.created_at)
        .where(BotMessage.kind == "hw_nudge", BotMessage.status != "failed")
        .order_by(BotMessage.id)
    )
    wanted = set(assignment_ids)
    out = {}
    for ref, at in rows:
        _, aid, sid, _ = ref.split(":")
        if int(aid) in wanted:
            out[(int(aid), int(sid))] = _aware(at)
    return out


async def drop_stale(db: AsyncSession) -> None:
    """Just before the queue is handed out: forget what is no longer true, fill in the dates."""
    from app.botsync.messages import REMINDERS

    now = datetime.now(UTC)
    rows = (
        await db.execute(
            select(BotMessage).where(
                BotMessage.kind.in_(REMINDERS), BotMessage.status == "queued", BotMessage.not_before <= now
            )
        )
    ).scalars()
    is_on = await on(db)
    for m in list(rows):
        kind, oid, *_ = (m.ref or "::").split(":")
        keep = is_on
        if keep and kind == "slot":
            s = await db.get(LessonSlot, int(oid))
            keep = s is not None and s.ended_at is None and _aware(s.starts_at) > now
        elif keep:
            a = await db.get(Assignment, int(oid))
            keep = a is not None and m.student_id not in await _handed_in(db, a.id)
            if keep and kind == "hw_due":
                keep = a.due_at is not None and msk_day(a.due_at) == msk_today() + timedelta(days=1)
            if keep and kind in ("hw_new", "hw_due") and a.due_at is not None:
                m.data = {"when": when(a.due_at)}
        if not keep:
            await db.delete(m)
    await db.flush()

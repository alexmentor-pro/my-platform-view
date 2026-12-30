"""The student's week as a checklist (25.12.2026): classes, homework, practice in the bot, vocabulary.

A tick is only what the platform knows. A class: the teacher's mark «проведено» (or the platform's own
one) and the student among those who came. Homework: handed in. The bot: its practice rounds, copied
every 5 minutes (read-only). Vocabulary: a finished round. One round of each kind makes a tick (the
owner's decision). What cannot be done this week (no homework set, no words to repeat, a cancelled
class) is not counted.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app import botsync
from app.access.router import ActiveStudent
from app.auth.deps import DB
from app.core.clock import MSK, msk_day, msk_today
from app.learn.router import my_assignments_stmt, my_attempt
from app.models import AssignmentMode, BotRow, GroupMember, Lesson, LessonSlot, StudentProfile, VocabSession
from app.vocab import service as vocab

router = APIRouter(prefix="/my", tags=["student"])

OLD = timedelta(days=30)  # older homework not handed in is no longer asked for (as in learn/debts.py)


class WeekClass(BaseModel):
    slot_id: int
    starts_at: datetime
    title: str
    # attended | missed | cancelled | held (nobody noted who came) | unmarked (over, no mark yet) | upcoming
    state: str
    assignment_id: int | None  # the live lesson, to open its tasks


class WeekHomework(BaseModel):
    assignment_id: int
    due_at: datetime | None
    done: bool
    late: bool


class WeekBot(BaseModel):
    grammar: int  # rounds this week
    vocab: int
    stale: bool  # nothing has come from the bot for long: the numbers may be old


class WeekVocab(BaseModel):
    rounds: int
    waiting: int  # words to repeat now, new ones too


class WeekOut(BaseModel):
    start: date
    end: date
    classes: list[WeekClass]
    homework: list[WeekHomework]
    bot: WeekBot | None  # ЕГЭ only: the IELTS bot keeps no record of practice
    vocab: WeekVocab
    done: int
    total: int


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def class_state(s: LessonSlot, student_id: int, now: datetime) -> str:
    if s.ended_at is None:
        over = _aware(s.starts_at) + timedelta(minutes=s.minutes) < now
        return "unmarked" if over else "upcoming"
    if s.outcome == "cancelled":
        return "cancelled"
    if s.outcome == "no_show":
        return "missed"
    if s.student_id:
        return "attended"
    if s.attendees is None:
        return "held"
    return "attended" if student_id in s.attendees else "missed"


async def _classes(db, student_id: int, lo: datetime, hi: datetime, now: datetime) -> list[WeekClass]:
    joined = {
        gid: msk_day(at)
        for gid, at in await db.execute(
            select(GroupMember.group_id, GroupMember.joined_at).where(GroupMember.student_id == student_id)
        )
    }
    rows = await db.execute(
        select(LessonSlot, Lesson.title)
        .outerjoin(Lesson, Lesson.id == LessonSlot.lesson_id)
        .where(
            or_(LessonSlot.student_id == student_id, LessonSlot.group_id.in_(list(joined))),
            LessonSlot.starts_at >= lo,
            LessonSlot.starts_at < hi,
        )
        .order_by(LessonSlot.starts_at)
    )
    out = []
    for s, lesson in rows:
        before = s.group_id is not None and msk_day(s.starts_at) < joined[s.group_id]
        if before and student_id not in (s.attendees or []):
            continue  # the group's class before the student joined it
        state = class_state(s, student_id, now)
        out.append(
            WeekClass(
                slot_id=s.id,
                starts_at=_aware(s.starts_at),
                title=s.title or lesson or "",
                state=state,
                assignment_id=s.assignment_id,
            )
        )
    return out


async def _homework(db, user, lo: datetime, hi: datetime, now: datetime) -> list[WeekHomework]:
    """Due this week or handed in this week, and what is still owed from before."""
    out = []
    for a in (await db.execute(await my_assignments_stmt(db, user))).scalars().all():
        if a.mode == AssignmentMode.lesson or a.practice:
            continue
        t = await my_attempt(db, a, user)
        handed = _aware(t.submitted_at) if t and t.submitted_at else None
        due = _aware(a.due_at) if a.due_at else None
        this_week = due is not None and lo <= due < hi
        if handed:
            wanted = this_week or lo <= handed < hi
        else:
            wanted = (due is None or due < hi) and (due or _aware(a.created_at)) >= now - OLD
        if wanted:
            late = handed is None and due is not None and due < now
            out.append(WeekHomework(assignment_id=a.id, due_at=due, done=handed is not None, late=late))
    far = datetime.max.replace(tzinfo=UTC)
    return sorted(out, key=lambda h: (h.done, h.due_at or far, h.assignment_id))


async def _bot(db, prof: StudentProfile | None, lo: datetime, hi: datetime) -> WeekBot | None:
    if prof is None or prof.exam_code != "ege" or prof.telegram_id is None:
        return None
    rows = await db.execute(
        select(BotRow.tbl, BotRow.data).where(
            BotRow.telegram_id == prof.telegram_id,
            BotRow.tbl.in_(("ege.students", "ege.practice_sessions")),
        )
    )
    known, n = False, {"grammar": 0, "vocab": 0}
    for tbl, d in rows:
        known = True
        at = botsync.parse_time(d.get("created_at"))
        if tbl == "ege.practice_sessions" and d.get("kind") in n and at and lo <= at < hi:
            n[d["kind"]] += 1
    if not known:
        return None  # the bot does not know this student
    return WeekBot(**n, stale=botsync.staleness(await botsync.state(db))[1])


@router.get("/week", response_model=WeekOut)
async def my_week(user: ActiveStudent, db: DB):
    now = datetime.now(UTC)
    today = msk_today()
    start = today - timedelta(days=today.weekday())
    lo = datetime.combine(start, datetime.min.time(), tzinfo=MSK).astimezone(UTC)
    hi = lo + timedelta(days=7)

    classes = await _classes(db, user.id, lo, hi, now)
    homework = await _homework(db, user, lo, hi, now)
    bot = await _bot(db, await db.get(StudentProfile, user.id), lo, hi)
    rounds = await db.scalar(
        select(func.count())
        .select_from(VocabSession)
        .where(
            VocabSession.student_id == user.id,
            VocabSession.finished_at >= lo,
            VocabSession.finished_at < hi,
        )
    )
    words = vocab.counts(await vocab.entries(db, user.id), now)
    voc = WeekVocab(rounds=rounds or 0, waiting=words["due"] + words["new"])

    ticks = [c.state == "attended" for c in classes if c.state not in ("cancelled", "held")]
    if homework:
        ticks.append(all(h.done for h in homework))
    if bot:
        ticks += [bot.grammar > 0, bot.vocab > 0]
    if voc.rounds or voc.waiting:
        ticks.append(voc.rounds > 0)
    return WeekOut(
        start=start,
        end=start + timedelta(days=6),
        classes=classes,
        homework=homework,
        bot=bot,
        vocab=voc,
        done=sum(ticks),
        total=len(ticks),
    )

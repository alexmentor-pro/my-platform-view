"""Season table of quizzes (27.12.2026): points for the place in every quiz of a group's lessons.

A group has one season: its first and last day, days without a quiz, the superfinal. The first
quiz finished in a class of such a day is written down (`quiz_results`): the score and the place
of everyone who answered at least one question. Playing it again changes nothing until the
teacher presses «Пересчитать»; a place can also be set by hand and then a recount keeps it.

Not counted: a quiz outside the schedule or before the class begins (a trial run), and one
stopped before half of its questions.

Points: 10 8 7 6 5 4 3 for places 1–7, 2 for everyone else who played, 0 for the absent. The
best `best` quizzes count; the superfinal counts always and twice, its quizzes (two halves) are
added up. Equal totals: the higher place in the superfinal.

  GET  /groups/{id}/season                          staff (own groups)
  PUT  /groups/{id}/season                          dates and rules
  POST /groups/{id}/season/{day}                    {"action": "recount" | "clear"}
  PUT  /groups/{id}/season/{day}/{student_id}       {"place": 1… | 0 — no points | null — as played}
  GET  /my/season                                   student: the table and own quizzes
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select

from app.access.router import ActiveStudent
from app.audit import audit
from app.auth.deps import DB, Staff
from app.content.homework import assignment_lesson_ids
from app.core.clock import msk_day
from app.live.quiz import places, points_for
from app.models import (
    Answer,
    Assignment,
    Attempt,
    Block,
    Group,
    GroupMember,
    LessonSlot,
    Page,
    QuizResult,
    QuizSeason,
    User,
)
from app.people.router import _get_group
from app.people.scope import not_found

router = APIRouter(tags=["season"])

PLACE_POINTS = (10, 8, 7, 6, 5, 4, 3)
PLAYED_POINTS = 2
FINAL_TIMES = 2


def place_points(place: int | None) -> int:
    if not place:
        return 0
    return PLACE_POINTS[place - 1] if place <= len(PLACE_POINTS) else PLAYED_POINTS


def _place(r: QuizResult) -> int | None:
    return r.manual_place if r.manual_place is not None else r.place


def in_season(s: QuizSeason, day: date) -> bool:
    if day == s.final_on:
        return True
    return s.starts_on <= day <= s.ends_on and day.isoformat() not in (s.skip or [])


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ── writing results down ─────────────────────────────────────────────────


async def _rows(db, s: QuizSeason, day: date) -> dict[int, QuizResult]:
    q = select(QuizResult).where(QuizResult.season_id == s.id, QuizResult.day == day)
    return {r.student_id: r for r in (await db.execute(q)).scalars()}


def _score(b: Block, value: dict | None, ids: list[str]) -> int | None:
    """None: not a single answer, the student did not play."""
    v = value or {}
    if not any(q in (v.get("items") or {}) for q in ids):
        return None
    return sum(points_for(b.content, b.answer_key, v, q) for q in ids)


def _write(db, s: QuizSeason, day: date, rows: dict[int, QuizResult], scores: dict[int, dict]) -> None:
    for sid, mine in scores.items():
        if sid not in rows:
            rows[sid] = QuizResult(season_id=s.id, day=day, student_id=sid)
            db.add(rows[sid])
        rows[sid].scores = {**(rows[sid].scores or {}), **mine}
    place = places({sid: sum(r.scores.values()) for sid, r in rows.items() if r.scores})
    for sid, r in rows.items():
        r.place = place.get(sid)


async def record(db, a: Assignment, b: Block, ids: list[str], values: dict[int, dict]) -> None:
    """A quiz of a live lesson is over (quiz.finish). Commits nothing."""
    if a.group_id is None:
        return
    s = await db.scalar(select(QuizSeason).where(QuizSeason.group_id == a.group_id))
    if s is None or 2 * len(ids) < len(b.content.get("questions", [])):
        return
    slot = await db.scalar(
        select(LessonSlot)
        .where(LessonSlot.assignment_id == a.id, LessonSlot.group_id == a.group_id)
        .order_by(LessonSlot.starts_at)
        .limit(1)
    )
    if slot is None or datetime.now(UTC) < _utc(slot.starts_at):
        return
    day = msk_day(slot.starts_at)
    if not in_season(s, day):
        return
    rows = await _rows(db, s, day)
    seen = {k for r in rows.values() for k in (r.scores or {})}
    if str(b.id) in seen or (seen and day != s.final_on):
        return
    scores = {sid: _score(b, v, ids) for sid, v in values.items()}
    _write(db, s, day, rows, {sid: {str(b.id): x} for sid, x in scores.items() if x is not None})


async def _slot_of(db, s: QuizSeason, day: date) -> LessonSlot | None:
    q = (
        select(LessonSlot)
        .where(LessonSlot.group_id == s.group_id, LessonSlot.assignment_id.is_not(None))
        .order_by(LessonSlot.starts_at)
    )
    return next((x for x in (await db.execute(q)).scalars() if msk_day(x.starts_at) == day), None)


async def recount(db, s: QuizSeason, day: date) -> None:
    """The results of the day anew, from the answers of the last game. Places set by hand stay."""
    slot = await _slot_of(db, s, day)
    a = await db.get(Assignment, slot.assignment_id) if slot else None
    found: dict[str, dict[int, int]] = {}
    if a is not None:
        q = (
            select(Block, Attempt.student_id, Answer.value)
            .join(Answer, Answer.block_id == Block.id)
            .join(Attempt, Attempt.id == Answer.attempt_id)
            .join(Page, Page.id == Block.page_id)
            .where(
                Attempt.assignment_id == a.id,
                Block.type == "quiz",
                Answer.item_key == "",
                Page.lesson_id.in_(await assignment_lesson_ids(db, a)),
            )
            .order_by(Page.position, Block.position)
        )
        for b, sid, value in await db.execute(q):
            x = _score(b, value, (value or {}).get("played") or [])
            if x is not None:
                found.setdefault(str(b.id), {})[sid] = x
    rows = await _rows(db, s, day)
    if day != s.final_on and len(found) > 1:
        # several quizzes in the lesson: the one that was written down, or the first
        old = {k for r in rows.values() for k in (r.scores or {})}
        keep = next((k for k in found if k in old), next(iter(found)))
        found = {keep: found[keep]}
    if not found:
        raise HTTPException(status.HTTP_409_CONFLICT, "no_finished_quiz")
    for r in rows.values():
        r.scores = None
    scores: dict[int, dict] = {}
    for bid, by in found.items():
        for sid, x in by.items():
            scores.setdefault(sid, {})[bid] = x
    _write(db, s, day, rows, scores)
    for r in rows.values():
        if not r.scores and r.manual_place is None:
            await db.delete(r)


# ── the table ────────────────────────────────────────────────────────────


class Cell(BaseModel):
    place: int | None  # 0: no points by the teacher's decision
    points: int
    score: int | None  # the points of the quiz itself
    manual: bool
    counted: bool  # False: not among the best ones


class Day(BaseModel):
    day: date
    final: bool
    played: bool


class SeasonRow(BaseModel):
    student_id: int
    name: str
    place: int
    total: int
    cells: dict[str, Cell]


class SeasonOut(BaseModel):
    title: str
    starts_on: date
    ends_on: date
    final_on: date | None
    skip: list[date]
    best: int
    days: list[Day]
    rows: list[SeasonRow]


async def table(db, s: QuizSeason) -> SeasonOut:
    members = list(
        await db.execute(
            select(User.id, User.full_name)
            .join(GroupMember, GroupMember.student_id == User.id)
            .where(GroupMember.group_id == s.group_id)
        )
    )
    results = [
        r
        for r in (await db.execute(select(QuizResult).where(QuizResult.season_id == s.id))).scalars()
        if in_season(s, r.day)
    ]
    slots = await db.execute(select(LessonSlot.starts_at).where(LessonSlot.group_id == s.group_id))
    planned = {d for (at,) in slots if in_season(s, d := msk_day(at))}
    played = {r.day for r in results}
    by: dict[int, dict[date, QuizResult]] = {}
    for r in results:
        by.setdefault(r.student_id, {})[r.day] = r

    rows, last = [], {}
    for sid, name in members:
        mine = by.get(sid, {})
        times = {d: FINAL_TIMES if d == s.final_on else 1 for d in mine}
        points = {d: place_points(_place(r)) * times[d] for d, r in mine.items()}
        usual = sorted((d for d in points if d != s.final_on), key=lambda d: (-points[d], d))
        counted = {*usual[: s.best], s.final_on}
        cells = {
            d.isoformat(): Cell(
                place=_place(r),
                points=points[d],
                score=sum(r.scores.values()) if r.scores else None,
                manual=r.manual_place is not None,
                counted=d in counted,
            )
            for d, r in mine.items()
        }
        total = sum(p for d, p in points.items() if d in counted)
        final = mine.get(s.final_on) if s.final_on else None
        last[sid] = (-total, (_place(final) if final else None) or 10**6)
        rows.append(SeasonRow(student_id=sid, name=name, place=0, total=total, cells=cells))
    order = sorted(last.values())
    for row in rows:
        row.place = order.index(last[row.student_id]) + 1
    rows.sort(key=lambda r: (r.place, r.name))
    return SeasonOut(
        title=s.title,
        starts_on=s.starts_on,
        ends_on=s.ends_on,
        final_on=s.final_on,
        skip=[date.fromisoformat(x) for x in s.skip or []],
        best=s.best,
        days=[Day(day=d, final=d == s.final_on, played=d in played) for d in sorted(planned | played)],
        rows=rows,
    )


# ── staff ────────────────────────────────────────────────────────────────


class SeasonIn(BaseModel):
    title: str = Field(default="", max_length=200)
    starts_on: date
    ends_on: date
    final_on: date | None = None
    skip: list[date] = Field(default=[], max_length=100)
    best: int = Field(default=12, ge=1, le=100)

    @model_validator(mode="after")
    def _dates(self):
        if self.ends_on < self.starts_on or (self.final_on and self.final_on <= self.ends_on):
            raise ValueError("bad_dates")
        return self


class DayIn(BaseModel):
    action: Literal["recount", "clear"]


class PlaceIn(BaseModel):
    place: int | None = Field(ge=0, le=500)


async def _season(db, user: User, group_id: int, day: date | None = None) -> QuizSeason:
    g = await _get_group(db, user, group_id)
    s = await db.scalar(select(QuizSeason).where(QuizSeason.group_id == g.id))
    if s is None or (day is not None and not in_season(s, day)):
        raise not_found()
    return s


@router.get("/groups/{group_id}/season", response_model=SeasonOut | None)
async def get_season(group_id: int, db: DB, user: Staff):
    g = await _get_group(db, user, group_id)
    s = await db.scalar(select(QuizSeason).where(QuizSeason.group_id == g.id))
    return await table(db, s) if s else None


@router.put("/groups/{group_id}/season", response_model=SeasonOut)
async def set_season(group_id: int, data: SeasonIn, db: DB, user: Staff):
    g = await _get_group(db, user, group_id)
    s = await db.scalar(select(QuizSeason).where(QuizSeason.group_id == g.id))
    if s is None:
        s = QuizSeason(group_id=g.id)
        db.add(s)
    f = data.model_dump()
    f["skip"] = sorted({d.isoformat() for d in data.skip})
    for k, v in f.items():
        setattr(s, k, v)
    audit(db, user, "quiz_season_set", "group", g.id, starts=str(s.starts_on), ends=str(s.ends_on))
    await db.commit()
    return await table(db, s)


@router.post("/groups/{group_id}/season/{day}", response_model=SeasonOut)
async def change_day(group_id: int, day: date, data: DayIn, db: DB, user: Staff):
    s = await _season(db, user, group_id, day)
    if data.action == "recount":
        await recount(db, s, day)
    else:
        await db.execute(delete(QuizResult).where(QuizResult.season_id == s.id, QuizResult.day == day))
    audit(db, user, f"quiz_season_{data.action}", "group", group_id, day=day.isoformat())
    await db.commit()
    return await table(db, s)


@router.put("/groups/{group_id}/season/{day}/{student_id}", response_model=SeasonOut)
async def set_place(group_id: int, day: date, student_id: int, data: PlaceIn, db: DB, user: Staff):
    s = await _season(db, user, group_id, day)
    member = await db.get(GroupMember, (group_id, student_id))
    if member is None:
        raise not_found()
    r = await db.get(QuizResult, (s.id, day, student_id))
    was = _place(r) if r else None
    if r is None and data.place is not None:
        r = QuizResult(season_id=s.id, day=day, student_id=student_id)
        db.add(r)
    if r is not None:
        r.manual_place = data.place
        r.changed_by = user.id
        if data.place is None and not r.scores:
            await db.delete(r)
    audit(
        db, user, "quiz_season_place", "student", student_id, day=day.isoformat(), was=was, place=data.place
    )
    await db.commit()
    return await table(db, s)


# ── student ──────────────────────────────────────────────────────────────


class MyRow(BaseModel):
    name: str
    place: int
    total: int
    me: bool


class MyQuiz(BaseModel):
    day: date
    final: bool
    place: int | None  # null: was not there
    points: int
    counted: bool


class MySeason(BaseModel):
    title: str
    best: int
    played: int  # without the superfinal
    total: int
    rows: list[MyRow]
    quizzes: list[MyQuiz]


@router.get("/my/season", response_model=list[MySeason])
async def my_season(user: ActiveStudent, db: DB):
    seasons = await db.execute(
        select(QuizSeason)
        .join(Group, Group.id == QuizSeason.group_id)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.student_id == user.id)
        .order_by(QuizSeason.id)
    )
    out = []
    for s in seasons.scalars():
        t = await table(db, s)
        days = [d for d in t.days if d.played]
        if not days:
            continue
        cells = next(r.cells for r in t.rows if r.student_id == user.id)
        out.append(
            MySeason(
                title=t.title,
                best=t.best,
                played=sum(not d.final for d in days),
                total=sum(not d.final for d in t.days),
                rows=[
                    MyRow(name=r.name, place=r.place, total=r.total, me=r.student_id == user.id)
                    for r in t.rows
                ],
                quizzes=[
                    MyQuiz(
                        day=d.day,
                        final=d.final,
                        place=(c.place or None) if c else None,
                        points=c.points if c else 0,
                        counted=c.counted if c else False,
                    )
                    for d in days
                    for c in [cells.get(d.day.isoformat())]
                ],
            )
        )
    return out

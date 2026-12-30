"""Quiz on a live lesson (26.12.2026), as in Kahoot / Wayground.

A `quiz` block holds questions with a time limit each. The teacher runs it from a separate
screen (/live/{aid}/quiz/{block} on the web, made to be shared over the video call): lobby →
question → right answer → leaderboard → … → final. Students see one question at a time and
never the questions ahead.

The run itself is live state (`state["quiz"]`: which question, the phase, its start and end);
answers are ordinary rows of `answers`, so a finished quiz stays in the student's lesson:
  value = {"items": {q: [option] | "text"}, "ms": {q: 4200}, "limit": {q: 20000}}
  and "played": [q, …] when the quiz is over
Points are counted from that and the key each time and are never sent before the question is
closed. Right answer: 1000, down to 500 at the last moment if the quiz counts speed.

HTTP
  GET  /live/{aid}/quiz              teacher: the running question, who answered, leaderboard
  POST /live/{aid}/quiz              teacher: start / next / close / board / extend / stop
  GET  /my/live/{aid}/quiz           student: the question on now, own answer, points and place
  PUT  /my/live/{aid}/quiz/answer    student: one answer per question, while its time runs
Sockets only say «the quiz moved on» (the usual "state" message); clients read the rest here,
so a question cannot leak through the shared channel.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.access.router import ActiveStudent
from app.auth.deps import DB, Staff
from app.content.blocks import quiz_right
from app.content.homework import assignment_lesson_ids
from app.content.router import assignment_for_staff, assignment_students
from app.learn.router import assignment_for_student, my_attempt
from app.live.bus import class_channel, get_bus, safe_publish, state_key, teacher_channel
from app.models import Answer, Assignment, AssignmentMode, Attempt, Block, Page
from app.people.scope import not_found

router = APIRouter(tags=["live"])

LEAD_IN = 3.0  # seconds the question is shown before the options and the clock
GRACE = 0.7  # an answer sent at the last moment still travels
MAX_POINTS = 1000
RUNNING = ("lobby", "question", "answer", "board")


def _bad(code: str, http: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> HTTPException:
    return HTTPException(http, code)


def _at(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def points_for(content: dict, key: dict, value: dict | None, qid: str) -> int:
    v = value or {}
    given = (v.get("items") or {}).get(qid)
    if given is None or not quiz_right(content, key, qid, given):
        return 0
    if not content.get("speed", True):
        return MAX_POINTS
    limit = float((v.get("limit") or {}).get(qid) or 0)
    ms = float((v.get("ms") or {}).get(qid) or 0)
    return round(MAX_POINTS * (1 - min(1.0, ms / limit) / 2)) if limit else MAX_POINTS


def closed_questions(content: dict, run: dict) -> list[str]:
    """Questions whose answers are already shown: only these count in points and places."""
    ids = [q["id"] for q in content.get("questions", [])]
    n = run.get("index", -1)
    return ids[: n + 1] if run.get("phase") in ("answer", "board", "final") else ids[: max(n, 0)]


def places(totals: dict[int, int]) -> dict[int, int]:
    """1, 2, 2, 4: equal points — the same place."""
    ordered = sorted(totals.values(), reverse=True)
    return {sid: ordered.index(p) + 1 for sid, p in totals.items()}


def _shown(key: dict, q: dict) -> dict:
    """The question for a screen; `multi`: it has several right options (how many — not said)."""
    return {**q, "multi": len((key.get("options") or {}).get(q["id"]) or []) > 1}


async def _live(db, user, aid: int) -> Assignment:
    a = await assignment_for_staff(db, user, aid)
    if a.mode != AssignmentMode.lesson:
        raise _bad("not_a_live_lesson")
    return a


async def _quiz_block(db, a: Assignment, block_id: int) -> Block:
    b = await db.get(Block, block_id)
    page = await db.get(Page, b.page_id) if b else None
    if b is None or b.type != "quiz" or page.lesson_id not in await assignment_lesson_ids(db, a):
        raise not_found()
    return b


async def _values(db, a: Assignment, block_id: int) -> dict[int, dict]:
    rows = await db.execute(
        select(Attempt.student_id, Answer.value)
        .join(Answer, Answer.attempt_id == Attempt.id)
        .where(Attempt.assignment_id == a.id, Answer.block_id == block_id, Answer.item_key == "")
    )
    return {sid: value or {} for sid, value in rows}


def _totals(b: Block, values: dict[int, dict], ids: list[str]) -> dict[int, int]:
    return {sid: sum(points_for(b.content, b.answer_key, v, q) for q in ids) for sid, v in values.items()}


async def _publish(a: Assignment, st: dict) -> None:
    await get_bus().set_state(state_key(a.id), st)
    for channel in (class_channel(a.id), teacher_channel(a.id)):
        await safe_publish(channel, {"type": "state", "state": st})


async def finish(db, a: Assignment, st: dict) -> None:
    """The quiz is over: its answers are handed in, so students find them in the lesson with the
    right ones. Commits nothing."""
    run = st.get("quiz")
    if not run or run.get("phase") not in RUNNING:
        return
    b = await db.get(Block, run["block_id"])
    if b is None:
        st["quiz"] = None
        return
    ids = [q["id"] for q in b.content.get("questions", [])][: run["index"] + 1]
    now = datetime.now(UTC)
    rows = await db.scalars(
        select(Answer)
        .join(Attempt, Attempt.id == Answer.attempt_id)
        .where(Attempt.assignment_id == a.id, Answer.block_id == b.id, Answer.item_key == "")
    )
    for ans in rows:
        ans.submitted_at = now
        # a quiz stopped early: the questions nobody saw stay closed (blocks.quiz_review)
        ans.value = {**(ans.value or {}), "played": ids}
        ans.points = float(sum(points_for(b.content, b.answer_key, ans.value, q) for q in ids))
    if ids:
        from app.live.season import record  # the season table is built on this module

        try:
            async with db.begin_nested():
                await record(db, a, b, ids, await _values(db, a, b.id))
        except IntegrityError:
            pass  # pressed twice: the other request has written it down
    # a quiz stopped before its first question leaves no table behind
    played = run["index"] >= 0
    st["quiz"] = {**run, "phase": "final", "seq": run["seq"] + 1} if played else None


# ── teacher ──────────────────────────────────────────────────────────────


class QuizIn(BaseModel):
    action: Literal["start", "next", "close", "board", "extend", "stop"]
    block_id: int | None = None  # start
    # the question the teacher's screen shows: a second press or a late timer of a question
    # that is already closed changes nothing
    index: int | None = None
    seconds: int = Field(default=10, ge=5, le=120)  # extend


class Row(BaseModel):
    student_id: int
    name: str
    points: int
    gained: int  # for the last closed question
    right: int
    place: int
    was: int  # the place before the last question


class TeacherQuiz(BaseModel):
    now: datetime  # the server's clock: the screens count down by it
    phase: str = ""  # "" — nothing is running
    block_id: int | None = None
    index: int = -1
    total: int = 0
    question: dict | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    correct: dict | None = None  # {options, texts, explanation}: only when the question is closed
    counts: dict[str, int] = {}  # option index / typed answer → students, only when closed
    answered: list[int] = []  # student ids
    rows: list[Row] = []


@router.get("/live/{aid}/quiz", response_model=TeacherQuiz)
async def teacher_quiz(aid: int, db: DB, user: Staff):
    a = await _live(db, user, aid)
    run = (await get_bus().get_state(state_key(a.id))).get("quiz")
    out = TeacherQuiz(now=datetime.now(UTC))
    b = await db.get(Block, run["block_id"]) if run else None
    if b is None:
        return out
    c, key = b.content, b.answer_key
    questions = c["questions"]
    values = await _values(db, a, b.id)
    done = closed_questions(c, run)
    students = await assignment_students(db, a)
    ids = {s.id for s in students}
    values = {**{sid: {} for sid in ids}, **{sid: v for sid, v in values.items() if sid in ids}}
    totals, before = _totals(b, values, done), _totals(b, values, done[:-1])
    place, was = places(totals), places(before)
    out.rows = sorted(
        (
            Row(
                student_id=s.id,
                name=s.full_name,
                points=totals[s.id],
                gained=totals[s.id] - before[s.id],
                right=sum(points_for(c, key, values[s.id], q) > 0 for q in done),
                place=place[s.id],
                was=was[s.id],
            )
            for s in students
        ),
        key=lambda r: (r.place, r.name),
    )
    out.phase, out.block_id, out.index, out.total = run["phase"], b.id, run["index"], len(questions)
    if not 0 <= run["index"] < len(questions):
        return out
    q = questions[run["index"]]
    out.question = _shown(key, q)
    out.starts_at, out.ends_at = _at(run["starts_at"]), _at(run["ends_at"])
    out.answered = [sid for sid, v in values.items() if q["id"] in (v.get("items") or {})]
    if q["id"] in done:
        out.correct = _solution(key, q["id"])
        for v in values.values():
            given = (v.get("items") or {}).get(q["id"])
            if given is None:
                continue
            for x in given if isinstance(given, list) else [given.strip().lower()]:
                out.counts[str(x)] = out.counts.get(str(x), 0) + 1
    return out


def _solution(key: dict, qid: str) -> dict:
    return {
        "options": (key.get("options") or {}).get(qid) or [],
        "texts": (key.get("texts") or {}).get(qid) or [],
        "explanation": (key.get("explanations") or {}).get(qid) or "",
    }


@router.post("/live/{aid}/quiz", response_model=TeacherQuiz)
async def run_quiz(aid: int, data: QuizIn, db: DB, user: Staff):
    a = await _live(db, user, aid)
    if a.ended_at is not None:
        raise _bad("lesson_ended", status.HTTP_409_CONFLICT)
    st = await get_bus().get_state(state_key(a.id))
    run = st.get("quiz")
    if data.action == "start":
        b = await _quiz_block(db, a, data.block_id or 0)
        if run and run["phase"] in RUNNING:
            if run["block_id"] == b.id:
                return await teacher_quiz(aid, db, user)
            await finish(db, a, st)
        # played again: a clean table
        mine = select(Attempt.id).where(Attempt.assignment_id == a.id)
        await db.execute(delete(Answer).where(Answer.block_id == b.id, Answer.attempt_id.in_(mine)))
        await db.commit()
        st["quiz"] = {"block_id": b.id, "phase": "lobby", "index": -1, "seq": 1 + (run or {}).get("seq", 0)}
        await _publish(a, st)
        return await teacher_quiz(aid, db, user)
    if not run or run["phase"] not in RUNNING:
        raise _bad("quiz_not_running", status.HTTP_409_CONFLICT)
    if data.index is not None and data.index != run["index"]:
        return await teacher_quiz(aid, db, user)
    b = await _quiz_block(db, a, run["block_id"])
    questions = b.content["questions"]
    if data.action == "next":
        if run["phase"] == "question":
            return await teacher_quiz(aid, db, user)  # close it first
        if run["index"] + 1 >= len(questions):
            await finish(db, a, st)
        else:
            q = questions[run["index"] + 1]
            start = datetime.now(UTC) + timedelta(seconds=LEAD_IN)
            run = {
                **run,
                "phase": "question",
                "index": run["index"] + 1,
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(seconds=q["seconds"])).isoformat(),
            }
            st["quiz"] = {**run, "seq": run["seq"] + 1}
    elif data.action == "close":
        if run["phase"] == "question":
            st["quiz"] = {**run, "phase": "answer", "seq": run["seq"] + 1}
    elif data.action == "board":
        if run["phase"] == "answer":
            st["quiz"] = {**run, "phase": "board", "seq": run["seq"] + 1}
    elif data.action == "extend":
        if run["phase"] == "question":
            end = _at(run["ends_at"]) + timedelta(seconds=data.seconds)
            st["quiz"] = {**run, "ends_at": end.isoformat(), "seq": run["seq"] + 1}
    else:
        await finish(db, a, st)
    await db.commit()
    await _publish(a, st)
    return await teacher_quiz(aid, db, user)


# ── student ──────────────────────────────────────────────────────────────


class StudentQuiz(BaseModel):
    now: datetime
    phase: str = ""
    block_id: int | None = None
    index: int = -1
    total: int = 0
    question: dict | None = None  # the web app shows the options when the clock starts
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    given: list[int] | str | None = None
    correct: dict | None = None  # when the question is closed
    gained: int = 0
    points: int = 0
    right: int = 0
    place: int | None = None
    players: int = 0


@router.get("/my/live/{aid}/quiz", response_model=StudentQuiz)
async def student_quiz(aid: int, user: ActiveStudent, db: DB):
    a = await assignment_for_student(db, user, aid)
    out = StudentQuiz(now=datetime.now(UTC))
    if a.mode != AssignmentMode.lesson:
        return out
    run = (await get_bus().get_state(state_key(a.id))).get("quiz")
    b = await db.get(Block, run["block_id"]) if run else None
    if b is None:
        return out
    c, key = b.content, b.answer_key
    questions = c["questions"]
    out.phase, out.block_id, out.index, out.total = run["phase"], b.id, run["index"], len(questions)
    values = await _values(db, a, b.id)
    mine = values.get(user.id) or {}
    done = closed_questions(c, run)
    if done:
        everyone = {s.id: values.get(s.id) or {} for s in await assignment_students(db, a)}
        totals = _totals(b, {**everyone, user.id: mine}, done)
        out.points, out.place, out.players = totals[user.id], places(totals)[user.id], len(totals)
        out.right = sum(points_for(c, key, mine, q) > 0 for q in done)
    if run["phase"] in ("question", "answer", "board") and 0 <= run["index"] < len(questions):
        q = questions[run["index"]]
        out.starts_at, out.ends_at = _at(run["starts_at"]), _at(run["ends_at"])
        out.question = _shown(key, q)
        out.given = (mine.get("items") or {}).get(q["id"])
        if q["id"] in done:
            out.correct = _solution(key, q["id"])
            out.gained = points_for(c, key, mine, q["id"])
    return out


class QuizAnswerIn(BaseModel):
    question: str = Field(max_length=64)
    value: list[int] | str


@router.put("/my/live/{aid}/quiz/answer", status_code=204)
async def quiz_answer(aid: int, data: QuizAnswerIn, user: ActiveStudent, db: DB):
    now = datetime.now(UTC)  # before any waiting for the database
    a = await assignment_for_student(db, user, aid)
    run = (await get_bus().get_state(state_key(a.id))).get("quiz")
    if a.mode != AssignmentMode.lesson or a.ended_at is not None or not run or run["phase"] != "question":
        raise _bad("quiz_closed", status.HTTP_409_CONFLICT)
    b = await db.get(Block, run["block_id"])
    q = b.content["questions"][run["index"]] if b else None
    start, end = _at(run["starts_at"]), _at(run["ends_at"])
    if q is None or q["id"] != data.question or now < start or now > end + timedelta(seconds=GRACE):
        raise _bad("quiz_closed", status.HTTP_409_CONFLICT)
    if q["options"]:
        value = sorted(set(data.value)) if isinstance(data.value, list) else []
        if not value or not all(0 <= x < len(q["options"]) for x in value):
            raise _bad("bad_answer")
    else:
        value = data.value.strip()[:200] if isinstance(data.value, str) else ""
        if not value:
            raise _bad("bad_answer")
    t = await my_attempt(db, a, user, create=True)
    ans = await db.scalar(
        select(Answer).where(Answer.attempt_id == t.id, Answer.block_id == b.id, Answer.item_key == "")
    )
    old = (ans.value if ans else None) or {}
    if q["id"] in (old.get("items") or {}):
        raise _bad("already_answered", status.HTTP_409_CONFLICT)
    new = {
        "items": {**(old.get("items") or {}), q["id"]: value},
        "ms": {**(old.get("ms") or {}), q["id"]: round((min(now, end) - start).total_seconds() * 1000)},
        "limit": {**(old.get("limit") or {}), q["id"]: round((end - start).total_seconds() * 1000)},
    }
    if ans is None:
        db.add(Answer(attempt_id=t.id, block_id=b.id, item_key="", value=new))
    else:
        ans.value = new
    await db.commit()
    # who has answered, not what: the teacher's screen is shared with the class
    await safe_publish(teacher_channel(a.id), {"type": "quiz_answer", "student_id": user.id})

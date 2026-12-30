"""Live lesson (README §7, stage 5).

A live lesson is an assignment with mode="lesson". Students answer through the
usual autosave (PUT /my/assignments/{id}/answers); every save is published to
the teacher channel. The teacher controls the class through /live/{id}/control;
students receive the new state over their WebSocket.

HTTP
  GET  /live/{aid}/snapshot      teacher: students (with page / online), gradable items, answers, state
  POST /live/{aid}/control       teacher: page (at a task) / lock / reveal / scripts / timer / spotlight
  POST /live/{aid}/hint          teacher: a private hint to one student
  POST /live/{aid}/goto          teacher: open a page (task) for one student
  POST /live/{aid}/end           teacher: finish the lesson (or go on with it: {"on": false})
WebSocket
  /live/{aid}/ws                 teacher: answer/submitted/join/leave/page/state events
  /my/live/{aid}/ws              student: receives state and own hints; sends "ping" and
                                 {"type": "page", "page": n} when it opens another page
On reconnect clients reload the snapshot / lesson, so nothing is lost.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import pay
from app.access import student_access
from app.audit import audit
from app.auth.deps import DB, Staff
from app.content.blocks import REGISTRY, grade, student_view
from app.content.evidence import auto_marks
from app.content.homework import (
    assignment_lesson_ids,
    assignment_pages,
    assignment_title,
    page_title,
    picked,
)
from app.content.router import assignment_for_staff, assignment_students
from app.core import db as dbmod
from app.core.config import get_settings
from app.core.media import private_path
from app.core.security import token_hash
from app.learn.router import assignment_for_student, optional_page, whole_work_submitted
from app.live.bus import (
    class_channel,
    get_bus,
    presence_key,
    safe_publish,
    state_key,
    teacher_channel,
)
from app.live.notes import marks_of, shown_answer, spotlight_key
from app.models import (
    Answer,
    Assignment,
    AssignmentMode,
    Attempt,
    AuthSession,
    Block,
    LessonSlot,
    Page,
    Role,
    User,
)
from app.people.scope import not_found
from app.schedule import presence

router = APIRouter(tags=["live"])
log = logging.getLogger("live")

# A student's socket pings every 25 s; after two missed pings the student is shown offline.
PRESENCE_TTL = 70
MAX_PAGE = 1000


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def _live_assignment(db, user, aid: int, view: bool = False) -> Assignment:
    """A live lesson; with `view` also a homework, which the panel only shows (answers as they
    are typed, handed in or not) — no paging, locking or revealing."""
    a = await assignment_for_staff(db, user, aid)
    if view and a.mode == AssignmentMode.homework:
        return a
    if a.mode != AssignmentMode.lesson:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_a_live_lesson")
    return a


# ── snapshot ─────────────────────────────────────────────────────────────


class LiveBlock(BaseModel):
    id: int
    page_index: int
    position: int = 0
    page_title: str
    type: str
    content: dict
    answer_key: dict
    items: list[str]  # gradable item ids in display order


class LiveStudent(BaseModel):
    id: int
    full_name: str
    submitted: bool
    answers: dict[int, dict]  # block_id -> {value, items, points, max_points, submitted, …}
    online: bool = False
    page: int | None = None  # the page the student has open (last reported)


class Snapshot(BaseModel):
    assignment_id: int
    lesson_title: str
    pages: list[str]
    blocks: list[LiveBlock]  # tasks with answers (gallery, table)
    # the rest of each page (texts, pictures, audio): with `blocks` it is the task as the
    # students see it, shown to the teacher above the answers
    extra_blocks: list[LiveBlock] = []
    layouts: list[dict] = []  # per page: column layout (as in the lesson player)
    homework_from: int | None = None  # index of the first page of the linked homework
    extra_lesson_ids: list[int] = []  # more lessons taken in this class (homework picked from it)
    ended: bool = False  # the teacher finished the lesson
    students: list[LiveStudent]
    state: dict
    hide_scripts: bool = False  # the assignment's setting; state["scripts_hidden"] overrides it
    has_scripts: bool = False  # the lesson has audioscripts the teacher can show / hide
    mode: str = "lesson"  # "homework": the panel only shows the answers
    lesson_id: int = 0  # for «Домашка из урока»: the homework goes to the same group / student
    group_id: int | None = None
    student_id: int | None = None
    picked: list[int] | None = None  # a homework made of picked tasks: their ids


def _item_ids(btype: str, content: dict, key: dict) -> list[str]:
    if btype == "gap_fill":
        return list(key.get("gaps", {}))
    if btype in ("choice", "short_answer"):
        return [i["id"] for i in content.get("items", [])]
    if btype == "matching":
        return [x["id"] for x in content.get("left", [])]
    if btype == "cards":
        return [c["id"] for c in content.get("cards", [])]
    return []


async def _pages(db, a: Assignment) -> list[Page]:
    """Pages in the order students see them: the index is the live "page" number.
    The lesson's linked homework follows its pages (app/content/homework.py)."""
    return [p for p, _ in await assignment_pages(db, a)]


def _presence(entry: dict | None) -> tuple[bool, int | None]:
    if not entry:
        return False, None
    online = time.time() - float(entry.get("at") or 0) < PRESENCE_TTL
    page = entry.get("page")
    return online, page if type(page) is int else None


@router.get("/live/{aid}/snapshot", response_model=Snapshot)
async def snapshot(aid: int, db: DB, user: Staff):
    a = await _live_assignment(db, user, aid, view=True)
    marked = await assignment_pages(db, a)
    pages = [p for p, _ in marked]
    page_index = {p.id: i for i, p in enumerate(pages)}
    optional = {p.id for p in pages if optional_page(a, p)}
    blocks = (
        (
            await db.execute(
                select(Block).where(Block.page_id.in_(page_index)).order_by(Block.position, Block.id)
            )
        )
        .scalars()
        .all()
        if pages
        else []
    )
    blocks = picked(a, sorted(blocks, key=lambda b: (page_index[b.page_id], b.position, b.id)))
    gradable = [b for b in blocks if REGISTRY[b.type].gradable or b.type in ("writing", "speaking", "cards")]
    titles, n = [], 0
    for i, (p, homework) in enumerate(marked):
        n = n + 1 if homework else 0
        titles.append(page_title(p, homework, n) or f"Страница {i + 1}")

    def live_block(b: Block) -> LiveBlock:
        return LiveBlock(
            id=b.id,
            page_index=page_index[b.page_id],
            position=b.position,
            page_title=titles[page_index[b.page_id]],
            type=b.type,
            content=b.content,
            answer_key=b.answer_key,
            items=_item_ids(b.type, b.content, b.answer_key),
        )

    out_blocks = [live_block(b) for b in gradable]
    gradable_ids = {b.id for b in gradable}
    extra = [live_block(b) for b in blocks if b.id not in gradable_ids]
    by_id = {b.id: b for b in gradable}
    students = await assignment_students(db, a)
    attempts = {
        t.student_id: t
        for t in (await db.execute(select(Attempt).where(Attempt.assignment_id == a.id))).scalars()
    }
    answers: dict[int, list[Answer]] = {}
    if attempts:
        rows = await db.execute(
            select(Answer).where(Answer.attempt_id.in_([t.id for t in attempts.values()]))
        )
        for ans in rows.scalars():
            answers.setdefault(ans.attempt_id, []).append(ans)
    presence = await get_bus().hgetall(presence_key(a.id))
    out_students = []
    for s in students:
        t = attempts.get(s.id)
        per: dict[int, dict] = {}
        whole = whole_work_submitted(a, t)
        for ans in answers.get(t.id, []) if t else []:
            b = by_id.get(ans.block_id)
            if b is None:
                continue
            g = grade(b.type, b.content, b.answer_key, ans.value)
            per[b.id] = {
                "value": ans.value,
                "items": g.items,
                "points": g.points,
                "max_points": g.max_points,
                "marks": ans.evidence_marks or {},
                "rev": ans.rev or 0,
                "notes": marks_of(ans),
                "auto": auto_marks(b.content, b.answer_key, ans.value) if b.type == "choice" else {},
                # handed in: this task on a live lesson, or the whole homework (optional pages go apart)
                "submitted": bool(ans.submitted_at) or (whole and b.page_id not in optional),
            }
        online, page = _presence(presence.get(str(s.id)))
        out_students.append(
            LiveStudent(
                id=s.id,
                full_name=s.full_name,
                submitted=whole,
                answers=per,
                online=online,
                page=page,
            )
        )
    return Snapshot(
        assignment_id=a.id,
        lesson_title=await assignment_title(db, a),
        extra_lesson_ids=list(a.extra_lesson_ids or []),
        pages=titles,
        blocks=out_blocks,
        extra_blocks=extra,
        layouts=[p.layout or {} for p in pages],
        homework_from=next((i for i, (_, hw) in enumerate(marked) if hw), None),
        students=out_students,
        state=with_end(a, await get_bus().get_state(state_key(a.id))),
        ended=a.ended_at is not None,
        # on a live lesson audioscripts start hidden: the teacher shows them after listening
        hide_scripts=bool(a.hide_scripts) or a.mode == AssignmentMode.lesson,
        has_scripts=any(b.type == "text" and (b.content or {}).get("script") for b in blocks),
        mode=a.mode.value,
        lesson_id=a.lesson_id,
        group_id=a.group_id,
        student_id=a.student_id,
        picked=list(a.block_ids) if a.block_ids else None,
    )


# ── control ──────────────────────────────────────────────────────────────


class ControlIn(BaseModel):
    action: Literal["page", "lock", "reveal", "scripts", "timer", "spotlight", "audio", "mark", "card"]
    # card: the speaking card to open (on) or hide again; page: the task to bring the class to
    block_id: int | None = None
    page: int | None = Field(default=None, ge=0)
    line: int | None = Field(default=None, ge=0, le=5000)  # page: a line of a text with several tasks
    on: bool | None = None
    minutes: float | None = Field(default=None, ge=0, le=180)
    # {block_id, value, label}; `students` — whose answer it is (a team essay: the team): then the class
    # sees it as it changes, with the teacher's marks
    spotlight: dict | None = None
    # teacher-controlled listening (16.12.2026): {block_id, playing, position}; null — students play
    # the audio themselves again
    audio: dict | None = None
    # the teacher marks a place in a shown audioscript / text (18.12.2026): {block_id, quote}
    # adds it, the same quote again removes it; {block_id} alone clears that block, null clears all
    mark: dict | None = None


MAX_MARKS = 30


@router.get("/live/{aid}/audio/{student_id}/{block_id}")
async def recording(aid: int, student_id: int, block_id: int, db: DB, user: Staff):
    """A student's spoken answer beside the task: before it is handed in, and where no review is made
    (the check is off in «ЕГЭ Extended» discussions). Live lessons and homework."""
    a = await _live_assignment(db, user, aid, view=True)
    value = await db.scalar(
        select(Answer.value)
        .join(Attempt, Attempt.id == Answer.attempt_id)
        .join(Block, Block.id == Answer.block_id)
        .where(
            Attempt.assignment_id == a.id,
            Attempt.student_id == student_id,
            Answer.block_id == block_id,
            Block.type == "speaking",
        )
    )
    name = (value or {}).get("media")
    if not name or not private_path(name).is_file():
        raise not_found()
    return FileResponse(private_path(name), headers={"Cache-Control": "private, no-store"})


@router.post("/live/{aid}/control")
async def control(aid: int, data: ControlIn, db: DB, user: Staff):
    a = await _live_assignment(db, user, aid)
    bus = get_bus()
    st = await bus.get_state(state_key(a.id))
    if data.action == "page":
        task = None
        if data.block_id is not None:
            b = await db.get(Block, data.block_id)
            pages = await _pages(db, a)
            if (
                b is None
                or (data.page or 0) >= len(pages)
                or b.page_id != pages[data.page or 0].id
                or (b.content or {}).get("teacher_only")  # students don't have this block
            ):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_block")
            task = {"block_id": b.id, "line": data.line if b.type == "text" else None}
        st["page"] = data.page or 0
        st["task"] = task
        # students follow every press, also of the page already set (someone went elsewhere)
        st["page_seq"] = int(st.get("page_seq") or 0) + 1
    elif data.action == "lock":
        st["locked"] = bool(data.on)
    elif data.action == "reveal":
        st["reveal"] = bool(data.on)
    elif data.action == "scripts":  # hide (on) / show (off) audioscripts for the class
        st["scripts_hidden"] = bool(data.on)
    elif data.action == "card":
        b = await db.get(Block, data.block_id or 0)
        page = await db.get(Page, b.page_id) if b else None
        if (
            b is None
            or b.type != "speaking"
            or not (b.content or {}).get("open_by_teacher")
            or page.lesson_id not in await assignment_lesson_ids(db, a)
        ):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_card")
        opened = [x for x in st.get("cards_open") or [] if x != b.id]
        st["cards_open"] = opened + [b.id] if data.on else opened
    elif data.action == "timer":
        st["timer_end"] = (
            (datetime.now(UTC) + timedelta(minutes=data.minutes)).isoformat() if data.minutes else None
        )
    elif data.action == "spotlight":
        if data.spotlight is not None:
            b = await db.get(Block, int(data.spotlight.get("block_id", 0)))
            page = await db.get(Page, b.page_id) if b else None
            if page is None or page.lesson_id not in await assignment_lesson_ids(db, a):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_spotlight")
            st["spotlight"] = {
                "block_id": b.id,
                "type": b.type,
                # shown to students: without the teacher's questions and unopened cards
                "content": student_view(b.type, b.content, opened=b.id in (st.get("cards_open") or [])),
                "value": data.spotlight.get("value") or {},
                "label": str(data.spotlight.get("label") or "")[:100],
            }
            known = {s.id for s in await assignment_students(db, a)}
            whose = [x for x in data.spotlight.get("students") or [] if x in known]
            await bus.set_state(spotlight_key(a.id), {"block_id": b.id, "students": whose})
            if whose:
                value, notes = await shown_answer(db, a, b, whose)
                st["spotlight"].update(value=value or st["spotlight"]["value"], notes=notes)
        else:
            st["spotlight"] = None
    elif data.action == "audio":
        if data.audio is not None:
            b = await db.get(Block, int(data.audio.get("block_id") or 0))
            page = await db.get(Page, b.page_id) if b else None
            if b is None or b.type != "audio" or page.lesson_id not in await assignment_lesson_ids(db, a):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_audio")
            try:
                position = max(0.0, min(float(data.audio.get("position") or 0), 6 * 3600))
            except (TypeError, ValueError):
                position = 0.0
            # every student's player follows: play / pause at this point; `at` lets a student who joins
            # later catch up with a playing record
            st["audio"] = {
                "block_id": b.id,
                "playing": bool(data.audio.get("playing")),
                "position": position,
                "at": datetime.now(UTC).isoformat(),
            }
        else:
            st["audio"] = None
    elif data.action == "mark":
        marks: dict[str, list[str]] = dict(st.get("marks") or {})
        if data.mark is None:
            marks = {}
        else:
            b = await db.get(Block, int(data.mark.get("block_id") or 0))
            page = await db.get(Page, b.page_id) if b else None
            if b is None or b.type != "text" or page.lesson_id not in await assignment_lesson_ids(db, a):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_mark")
            quote = str(data.mark.get("quote") or "").strip()
            # the teacher selects in the shown text: no ** / _ markers, any spacing
            flat = lambda s: " ".join(re.sub(r"\*\*|(?<!_)_(?!_)", "", s).split())  # noqa: E731
            if quote and flat(quote) not in flat((b.content or {}).get("text", "")):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_mark")
            key = str(b.id)
            have = list(marks.get(key) or [])
            if not quote:
                have = []
            elif quote in have:
                have.remove(quote)
            else:
                have = (have + [quote[:500]])[-MAX_MARKS:]
            if have:
                marks[key] = have
            else:
                marks.pop(key, None)
        st["marks"] = marks
    await bus.set_state(state_key(a.id), st)
    await safe_publish(class_channel(a.id), {"type": "state", "state": st})
    await safe_publish(teacher_channel(a.id), {"type": "state", "state": st})
    return st


# ── hint ─────────────────────────────────────────────────────────────────


class HintIn(BaseModel):
    student_id: int
    text: str = Field(min_length=1, max_length=500)
    block_id: int | None = None  # the task the hint is about (optional)


class HintOut(BaseModel):
    online: bool  # false: the student is not connected and will not see it


@router.post("/live/{aid}/hint", response_model=HintOut)
async def hint(aid: int, data: HintIn, db: DB, user: Staff):
    """A private hint: delivered only to this student's live socket, not stored."""
    a = await _live_assignment(db, user, aid)
    if data.student_id not in {s.id for s in await assignment_students(db, a)}:
        raise not_found()
    text = data.text.strip()
    if not text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "empty_hint")
    page = None
    if data.block_id is not None:
        b = await db.get(Block, data.block_id)
        index = {p.id: i for i, p in enumerate(await _pages(db, a))}
        if b is None or b.page_id not in index:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_block")
        page = index[b.page_id]
    await safe_publish(
        class_channel(a.id),
        {
            "type": "hint",
            "to": data.student_id,
            "text": text,
            "block_id": data.block_id,
            "page": page,
            "at": datetime.now(UTC).isoformat(),
        },
    )
    online, _ = _presence(await get_bus().hget(presence_key(a.id), str(data.student_id)))
    return HintOut(online=online)


# ── end: «Закончить урок» ────────────────────────────────────────────────


def with_end(a: Assignment, st: dict) -> dict:
    """The live state as students and the teacher see it: a finished lesson is closed for
    answers even if the bus lost its state (Redis keeps nothing on restart)."""
    if a.ended_at is not None:
        return {**st, "ended": True, "locked": True}
    return st


async def set_ended(db, user, a: Assignment, on: bool) -> dict:
    """Finish the live lesson (answers closed, off «Идут живые уроки») or go on with it.
    The caller commits nothing: this commits and tells the class."""
    bus = get_bus()
    st = await bus.get_state(state_key(a.id))
    was = a.ended_at is not None
    a.ended_at = datetime.now(UTC) if on else None
    st["ended"] = on
    if on:
        from app.live.quiz import finish as finish_quiz

        await finish_quiz(db, a, st)
        st.update(locked=True, timer_end=None, spotlight=None)
    elif was:
        st["locked"] = False
    if on != was:
        audit(db, user, "lesson_ended" if on else "lesson_resumed", "assignment", a.id)
    # the class(es) in the schedule this lesson was started from follow it
    slots = (await db.execute(select(LessonSlot).where(LessonSlot.assignment_id == a.id))).scalars()
    for s in slots:
        if on:
            await pay.close_class(db, s)
        else:
            pay.reopen_class(s)
    await db.commit()
    await bus.set_state(state_key(a.id), st)
    await safe_publish(class_channel(a.id), {"type": "state", "state": st})
    await safe_publish(teacher_channel(a.id), {"type": "state", "state": st})
    return st


class EndIn(BaseModel):
    on: bool = True


@router.post("/live/{aid}/end")
async def end_lesson(aid: int, data: EndIn, db: DB, user: Staff):
    a = await _live_assignment(db, user, aid)
    return await set_ended(db, user, a, data.on)


# ── goto: move one student ───────────────────────────────────────────────


class EvidenceIn(BaseModel):
    student_id: int
    block_id: int
    item: str = Field(min_length=1, max_length=64)
    ok: bool | None  # true — the quote proves the answer, false — not that place, null — clear


@router.put("/live/{aid}/evidence", status_code=204)
async def mark_evidence(aid: int, data: EvidenceIn, db: DB, user: Staff):
    """The teacher's verdict on a student's evidence quote in a reading task (10.12.2026).
    The student sees it at once; the other teachers' panels update too."""
    a = await _live_assignment(db, user, aid)
    if data.student_id not in {s.id for s in await assignment_students(db, a)}:
        raise not_found()
    t = await db.scalar(
        select(Attempt).where(Attempt.assignment_id == a.id, Attempt.student_id == data.student_id)
    )
    ans = (
        await db.scalar(select(Answer).where(Answer.attempt_id == t.id, Answer.block_id == data.block_id))
        if t
        else None
    )
    if ans is None or data.item not in ((ans.value or {}).get("evidence") or {}):
        raise not_found()
    marks = dict(ans.evidence_marks or {})
    if data.ok is None:
        marks.pop(data.item, None)
    else:
        marks[data.item] = data.ok
    ans.evidence_marks = marks or None
    await db.commit()
    msg = {"type": "evidence", "student_id": data.student_id, "block_id": data.block_id, "marks": marks}
    await safe_publish(class_channel(a.id), {**msg, "to": data.student_id})  # only that student
    await safe_publish(teacher_channel(a.id), msg)  # every teacher's panel


class GotoIn(BaseModel):
    student_id: int
    page: int = Field(ge=0)
    block_id: int | None = None  # scroll to this task on the page (optional)


@router.post("/live/{aid}/goto", response_model=HintOut)
async def goto(aid: int, data: GotoIn, db: DB, user: Staff):
    """Open a page for one student (finished early → the next task or the homework).
    Only this student's socket receives it; nothing is stored."""
    a = await _live_assignment(db, user, aid)
    if data.student_id not in {s.id for s in await assignment_students(db, a)}:
        raise not_found()
    pages = await _pages(db, a)
    if data.page >= len(pages):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_page")
    if data.block_id is not None:
        b = await db.get(Block, data.block_id)
        if b is None or b.page_id != pages[data.page].id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_block")
    await safe_publish(
        class_channel(a.id),
        {"type": "goto", "to": data.student_id, "page": data.page, "block_id": data.block_id},
    )
    online, _ = _presence(await get_bus().hget(presence_key(a.id), str(data.student_id)))
    return HintOut(online=online)


# ── presence: who is connected and on which page ─────────────────────────


# `conn` identifies one socket: when a student reloads the page or has two tabs,
# only the socket that reported last owns the entry, so an old socket closing
# does not mark a connected student offline.


async def _touch(aid: int, student_id: int, page: int | None, conn: str) -> None:
    try:
        await get_bus().hset(
            presence_key(aid), str(student_id), {"page": page, "at": time.time(), "conn": conn}
        )
    except Exception:  # noqa: BLE001 — presence is a nicety, never break the socket
        log.exception("live presence failed")


async def _known(aid: int, student_id: int) -> dict | None:
    try:
        return await get_bus().hget(presence_key(aid), str(student_id))
    except Exception:  # noqa: BLE001
        log.exception("live presence failed")
        return None


async def student_joined(aid: int, student_id: int, conn: str) -> None:
    page = (await _known(aid, student_id) or {}).get("page")
    await _touch(aid, student_id, page, conn)
    await safe_publish(teacher_channel(aid), {"type": "join", "student_id": student_id, "page": page})


async def student_left(aid: int, student_id: int, conn: str) -> None:
    known = await _known(aid, student_id)
    if known and known.get("conn") not in (None, conn):
        return  # a newer socket of the same student (reload, second tab) is still here
    with contextlib.suppress(Exception):
        await get_bus().hdel(presence_key(aid), str(student_id))
    await safe_publish(teacher_channel(aid), {"type": "leave", "student_id": student_id})


async def student_message(aid: int, student_id: int, conn: str, text: str) -> None:
    """A message from a student's socket: "ping" or {"type": "page", "page": n}."""
    if text == "ping":
        known = await _known(aid, student_id)
        if known is None:
            # the socket that owned the entry closed while this one stayed: announce again
            await student_joined(aid, student_id, conn)
        else:
            await _touch(aid, student_id, known.get("page"), conn)
        return
    if len(text) > 200:
        return
    try:
        msg = json.loads(text)
    except ValueError:
        return
    if not isinstance(msg, dict) or msg.get("type") != "page":
        return
    page = msg.get("page")
    if type(page) is not int or not 0 <= page < MAX_PAGE:
        return
    await _touch(aid, student_id, page, conn)
    await safe_publish(teacher_channel(aid), {"type": "page", "student_id": student_id, "page": page})


def for_student(msg: dict, student_id: int) -> bool:
    """Class-channel messages addressed to one student ("to") reach only that student."""
    return msg.get("to") in (None, student_id)


# ── WebSockets ───────────────────────────────────────────────────────────


async def _ws_user(ws: WebSocket, db) -> User | None:
    sid = ws.cookies.get(get_settings().session_cookie)
    if not sid:
        return None
    row = (
        await db.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(AuthSession.token_hash == token_hash(sid))
        )
    ).first()
    if row is None:
        return None
    session, user = row
    if _aware(session.expires_at) < datetime.now(UTC) or not user.is_active:
        return None
    return user


async def _pump(
    ws: WebSocket,
    channel: str,
    on_text: Callable[[str], Awaitable[None]] | None = None,
    accept: Callable[[dict], bool] | None = None,
) -> None:
    """Forward bus messages to the socket; stop as soon as the client leaves.

    `on_text` handles what the client sends (pings, page reports); `accept`
    drops bus messages that are not meant for this client."""

    async def reader():
        with contextlib.suppress(WebSocketDisconnect, RuntimeError, KeyError):
            while True:
                text = await ws.receive_text()
                if on_text is not None:
                    try:
                        await on_text(text)
                    except Exception:  # noqa: BLE001
                        log.exception("live client message failed")

    read_task = asyncio.create_task(reader())
    events = get_bus().subscribe(channel).__aiter__()
    try:
        while True:
            nxt = asyncio.ensure_future(events.__anext__())
            done, _ = await asyncio.wait({nxt, read_task}, return_when=asyncio.FIRST_COMPLETED)
            if read_task in done:
                nxt.cancel()
                break
            msg = nxt.result()
            if accept is not None and not accept(msg):
                continue
            try:
                await ws.send_json(msg)
            except (WebSocketDisconnect, RuntimeError):
                break
    finally:
        read_task.cancel()
        with contextlib.suppress(Exception):
            await events.aclose()


@router.websocket("/live/{aid}/ws")
async def teacher_ws(ws: WebSocket, aid: int):
    async for db in dbmod.get_db():
        user = await _ws_user(ws, db)
        ok = user is not None and user.role in (Role.master, Role.teacher)
        if ok:
            try:
                await _live_assignment(db, user, aid, view=True)
            except HTTPException:
                ok = False
    if not ok:
        await ws.close(code=4403)
        return
    await ws.accept()
    await ws.send_json({"type": "hello"})
    await presence.note(aid, user)
    await _pump(ws, teacher_channel(aid), on_text=lambda _text: presence.note(aid, user))


@router.websocket("/my/live/{aid}/ws")
async def student_ws(ws: WebSocket, aid: int):
    ok = False
    async for db in dbmod.get_db():
        user = await _ws_user(ws, db)
        if user is not None and user.role == Role.student and (await student_access(db, user)).allowed:
            try:
                a = await assignment_for_student(db, user, aid)
                ok = a.mode == AssignmentMode.lesson
            except HTTPException:
                ok = False
    if not ok:
        await ws.close(code=4403)
        return
    await ws.accept()
    sid, conn = user.id, uuid.uuid4().hex
    await student_joined(aid, sid, conn)
    await presence.note(aid, user)

    async def said(text: str) -> None:
        await student_message(aid, sid, conn, text)
        if text == "ping":
            await presence.note(aid, user)

    await ws.send_json({"type": "state", "state": with_end(a, await get_bus().get_state(state_key(aid)))})
    try:
        await _pump(
            ws,
            class_channel(aid),
            on_text=said,
            accept=lambda msg: for_student(msg, sid),
        )
    finally:
        await student_left(aid, sid, conn)

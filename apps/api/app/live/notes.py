"""The teacher writes in a student's answer and marks words in it on a live lesson (README 5.60).

Both may type at the same time. `Answer.rev` counts every change of an answer; who saves names the
one they started from. If the answer has changed since, the save is refused with the answer as it is
now (409, code "answer_changed"): the screen merges the two texts and saves again
(apps/web/src/lib/shared.ts), so nobody's words are lost.

`Answer.notes`:
  marks   {field: [[from, to, kind], …]}, kind: "mark" (yellow, the teacher marked it) or "edit"
          (green, the teacher wrote it; from == to where they took words out). Places are counted as
          browsers do, in UTF-16 units, and move along with the text, whoever changes it.
  handed  the answer as the student handed it in, kept when the teacher edits it afterwards: the AI
          check reads this one.
Fields of an answer: "text" of a writing task, the number of its box ("0", "1", …) if it has several,
the question of a short answer, the part of a team essay.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.deps import DB, Staff
from app.live.bus import class_channel, get_bus, safe_publish, state_key, teacher_channel
from app.models import Answer, Assignment, AssignmentMode, Attempt, Block
from app.people.scope import not_found

router = APIRouter(tags=["live"])

SHARED = ("writing", "short_answer", "team_writing")  # answers one writes in words
MAX_MARKS = 100
MAX_ANSWER = 20000
Mark = list  # [from, to, kind]


# ── the texts of an answer ───────────────────────────────────────────────


def texts_of(b: Block, value: dict | None) -> dict[str, str]:
    value = value or {}
    if b.type == "writing":
        if fields := b.content.get("draft_fields"):
            parts = value.get("parts") or []
            return {str(i): str(parts[i]) if i < len(parts) else "" for i in range(len(fields))}
        return {"text": str(value.get("text") or "")}
    if b.type == "short_answer":
        given = value.get("items") or {}
        return {i["id"]: str(given.get(i["id"]) or "") for i in b.content.get("items", [])}
    if b.type == "team_writing":  # only the parts this student holds
        return {p: str(x or "") for p, x in (value.get("parts") or {}).items()}
    return {}


def with_texts(b: Block, value: dict | None, new: dict[str, str]) -> dict:
    value = dict(value or {})
    if b.type == "writing":
        if b.content.get("draft_fields"):
            parts = list({**texts_of(b, value), **new}.values())
            return {**value, "parts": parts, "text": "\n\n".join(parts)}
        return {**value, **new}
    key = "items" if b.type == "short_answer" else "parts"
    return {**value, key: {**(value.get(key) or {}), **new}}


# ── places in a text that changes ────────────────────────────────────────


def _units(s: str) -> int:
    return len(s) + sum(c > "￿" for c in s)


def splices(old: str, new: str) -> list[tuple[int, int, int]]:
    """What has changed, as (place in the old text, units removed, units put in), left to right."""
    a, b = (re.findall(r"\s+|\w+|[^\w\s]", s) for s in (old, new))
    out, at, seen = [], 0, 0
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        at += _units("".join(a[seen:i1]))
        seen = i1
        if tag == "equal":
            continue
        x, y = "".join(a[i1:i2]), "".join(b[j1:j2])
        head = 0
        while head < min(len(x), len(y)) and x[head] == y[head]:
            head += 1
        tail = 0
        while tail < min(len(x), len(y)) - head and x[-1 - tail] == y[-1 - tail]:
            tail += 1
        cut = lambda s: _units(s[head : len(s) - tail])  # noqa: E731, B023
        out.append((at + _units(x[:head]), cut(x), cut(y)))
    return out


def _moved(place: int, changes: list[tuple[int, int, int]], *, end: bool) -> int:
    by = 0
    for at, gone, put in changes:
        if place < at or (place == at and (end or gone)):  # the rest is further on
            break
        if place < at + gone:  # it stood inside what was taken out
            return at + by + (0 if end else put)
        by += put - gone
    return place + by


def shift(marks: list[Mark], changes: list[tuple[int, int, int]]) -> list[Mark]:
    """The same marks after the changes: a mark grows with what is written inside it and goes away
    with the words it stood on. A place where words were taken out stays until somebody writes there."""
    out = []
    for f, t, kind in marks:
        point = f == t
        if point and any(at <= f <= at + gone for at, gone, _ in changes):
            continue
        f, t = _moved(f, changes, end=point), _moved(t, changes, end=True)
        if f < t or point:
            out.append([f, t, kind])
    return out


def _joined(marks: list[Mark]) -> list[Mark]:
    """Marks of one kind that overlap or touch become one."""
    out: list[Mark] = []
    for f, t, kind in sorted(marks, key=lambda m: (m[2], m[0], m[1])):
        if out and out[-1][2] == kind and f <= out[-1][1]:
            out[-1][1] = max(out[-1][1], t)
        else:
            out.append([f, t, kind])
    return sorted(out)[-MAX_MARKS:]


def written(old: str, new: str, changes: list[tuple[int, int, int]]) -> list[Mark]:
    """Green marks on what the teacher has changed, letter by letter: the screen paints the whole
    words (`whole` in shared.ts). Painted here, a word that new text touched for a moment while it was
    being typed would stay green. [p, p] is a place where words were taken out."""
    raw = {k: s.encode("utf-16-le", "surrogatepass") for k, s in (("old", old), ("new", new))}
    n = len(raw["new"]) // 2

    def cut(k: str, f: int, t: int) -> str:
        return raw[k][2 * f : 2 * t].decode("utf-16-le", "replace")

    out, moved = [], 0
    for at, gone, put in changes:
        f, t = at + moved, at + moved + put
        moved += put - gone
        inside = not put and not re.search(r"\s", cut("old", at, at + gone))
        if inside:  # letters taken out of a word: the rest of it
            while f > 0 and not cut("new", f - 1, f).isspace():
                f -= 1
            while t < n and not cut("new", t, t + 1).isspace():
                t += 1
        out.append([f, t, "edit"])
    return out


# ── what every save of an answer does ────────────────────────────────────


def marks_of(ans: Answer | None) -> dict[str, list[Mark]]:
    return ((ans.notes if ans else None) or {}).get("marks") or {}


def word(ans: Answer) -> dict:
    """The answer as it is now, for a screen that shows or edits it."""
    return {"rev": ans.rev or 0, "value": ans.value or {}, "notes": marks_of(ans)}


def check_rev(ans: Answer | None, rev: int | None) -> None:
    if rev is not None and ans is not None and (ans.rev or 0) != rev:
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "answer_changed", **word(ans)})


def set_value(b: Block, ans: Answer, value: dict, *, teacher: bool = False) -> None:
    """A new value of an answer: its number goes up and the marks move along with the words."""
    before, after = texts_of(b, ans.value), texts_of(b, value)
    if teacher or ans.notes:
        marks = {}
        for f, text in after.items():
            changes = splices(before.get(f, ""), text)
            kept = shift(marks_of(ans).get(f) or [], changes)
            if teacher:
                kept = _joined(kept + written(before.get(f, ""), text, changes))
            if kept:
                marks[f] = kept
        ans.notes = {**(ans.notes or {}), "marks": marks}
    ans.value = value
    ans.rev = (ans.rev or 0) + 1


def spotlight_key(aid: int) -> str:
    """Whose answer is shown to the class. Apart from the state, which every student gets: there the
    answer may be anonymous."""
    return f"live:{aid}:spotlight"


async def follow_spotlight(db, a: Assignment, b: Block, student_id: int) -> None:
    """The answer shown to the class changes on everybody's screen as it is being edited."""
    bus = get_bus()
    shown = await bus.get_state(spotlight_key(a.id))
    if shown.get("block_id") != b.id or student_id not in (shown.get("students") or []):
        return
    st = await bus.get_state(state_key(a.id))
    if not st.get("spotlight") or st["spotlight"].get("block_id") != b.id:
        return
    value, notes = await shown_answer(db, a, b, shown["students"])
    st["spotlight"] = {**st["spotlight"], "value": value, "notes": notes}
    await bus.set_state(state_key(a.id), st)
    for channel in (class_channel(a.id), teacher_channel(a.id)):
        await safe_publish(channel, {"type": "state", "state": st})


async def shown_answer(db, a: Assignment, b: Block, students: list[int]) -> tuple[dict, dict]:
    """The value and the marks of an answer for the spotlight; a team essay — put together."""
    if b.type == "team_writing":
        from app.live.team import _answers, _essay

        parts = _essay(b, students, await _answers(db, a, b.id))
        notes = {p: x.notes for p, x in parts.items() if x.notes}
        return {"parts": {p: x.text for p, x in parts.items()}}, notes
    ans = await student_answer(db, a, students[0], b.id)
    return (ans.value or {}, marks_of(ans)) if ans else ({}, {})


async def student_answer(db, a: Assignment, student_id: int, block_id: int, *, lock=False) -> Answer | None:
    q = (
        select(Answer)
        .join(Attempt, Attempt.id == Answer.attempt_id)
        .where(
            Attempt.assignment_id == a.id,
            Attempt.student_id == student_id,
            Answer.block_id == block_id,
            Answer.item_key == "",
        )
        .execution_options(populate_existing=True)
    )
    if lock:  # the student may be saving the same answer right now
        q = q.with_for_update(of=Answer)
    return await db.scalar(q)


# ── the teacher ──────────────────────────────────────────────────────────


class MarkIn(BaseModel):
    field: str = Field(max_length=64)
    start: int = Field(ge=0)
    end: int = Field(ge=1)
    on: bool = True  # false: take away every yellow mark this place touches


class TextIn(BaseModel):
    student_id: int
    block_id: int
    rev: int
    texts: dict[str, str] = {}  # only the boxes the teacher has changed
    mark: MarkIn | None = None  # a place in the text after that change
    clear: str | None = None  # take all the marks of this box away


class TextOut(BaseModel):
    rev: int
    value: dict
    notes: dict[str, list[tuple[int, int, Literal["mark", "edit"]]]]


@router.put("/live/{aid}/text", response_model=TextOut)
async def edit_answer(aid: int, data: TextIn, db: DB, user: Staff):
    """The teacher corrects a student's answer or marks words in it: the student sees it at once."""
    from app.content.router import assignment_for_staff, assignment_students
    from app.learn.router import answer_event

    a = await assignment_for_staff(db, user, aid)
    if a.mode != AssignmentMode.lesson:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_a_live_lesson")
    if data.student_id not in {s.id for s in await assignment_students(db, a)}:
        raise not_found()
    b = await db.get(Block, data.block_id)
    ans = await student_answer(db, a, data.student_id, data.block_id, lock=True)
    if b is None or ans is None or b.type not in SHARED:
        raise not_found()
    check_rev(ans, data.rev)
    now = texts_of(b, ans.value)
    new = {f: text for f, text in data.texts.items() if now.get(f) != text}
    if set(new) - set(now):
        raise not_found()
    if new:
        if ans.submitted_at and b.type == "short_answer":  # it has its points already
            raise HTTPException(status.HTTP_409_CONFLICT, "already_submitted")
        value = with_texts(b, ans.value, new)
        if len(str(value)) > MAX_ANSWER:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "answer_too_large")
        if ans.submitted_at and "handed" not in (ans.notes or {}):
            ans.notes = {**(ans.notes or {}), "handed": ans.value}
        set_value(b, ans, value, teacher=True)
        now = texts_of(b, ans.value)
    marks = {f: [list(m) for m in ms] for f, ms in marks_of(ans).items()}
    if (m := data.mark) is not None:
        if m.field not in now or not m.start < m.end <= _units(now[m.field]):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_mark")
        have = marks.get(m.field, [])
        if m.on:
            have = _joined([*have, [m.start, m.end, "mark"]])
        else:
            have = [x for x in have if x[2] != "mark" or x[1] <= m.start or x[0] >= m.end]
        marks[m.field] = have
    if data.clear is not None:
        marks.pop(data.clear, None)
    if data.mark is not None or data.clear is not None:
        ans.notes = {**(ans.notes or {}), "marks": {f: ms for f, ms in marks.items() if ms}}
        ans.rev = (ans.rev or 0) + 1
    out = word(ans)
    await db.commit()
    if b.type == "team_writing":
        from app.live.team import tell_team

        touched = {*new, data.clear, m.field if m else None}
        await tell_team(db, a, b, data.student_id, [f for f in now if f in touched])
    else:
        note = {"type": "answer_text", "student_id": data.student_id, "block_id": b.id, **out}
        await safe_publish(class_channel(a.id), {**note, "to": data.student_id})  # only that student
        event = answer_event(data.student_id, b, ans.value, handed_in=bool(ans.submitted_at))
        await safe_publish(teacher_channel(a.id), {**event, **note})  # the panels of all the teachers
    await follow_spotlight(db, a, b, data.student_id)
    return out

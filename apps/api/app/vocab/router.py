"""Personal vocabulary API (README stage 13).

Student: own dictionary, add words, «я его знаю», practice rounds (quick / AI).
Teacher: a student's dictionary and progress, add words, word lists for students
and groups, the group overview. Master: weekly AI rounds and new words a day.
Teachers see only their students (people/scope.py); others get 404.
"""

from __future__ import annotations

import random
import re
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select

from app.access.router import ActiveStudent
from app.ai import AiError
from app.audit import audit
from app.auth.deps import DB, Master, Staff
from app.models import (
    AppSetting,
    Exam,
    Group,
    GroupMember,
    Role,
    StudentProfile,
    StudentWord,
    User,
    VocabSession,
    VocabWord,
    WordList,
    WordListItem,
)
from app.people.scope import not_found, scope_groups, scope_students
from app.vocab import exercises as ex
from app.vocab import service as sv
from app.vocab import srs
from app.vocab.enrich import MAX_PASSAGE, enrich, translate_in_context

router = APIRouter(tags=["vocab"])


# ── shared shapes ────────────────────────────────────────────────────────


class WordIn(BaseModel):
    term: str = Field(min_length=1, max_length=sv.MAX_TERM)
    translation: str = Field(default="", max_length=300)
    example: str = Field(default="", max_length=1000)
    note: str = Field(default="", max_length=500)
    # The sentence the word was selected in (10.12.2026): AI translates it in that meaning,
    # and it is kept as the student's note.
    context: str = Field(default="", max_length=500)


class WordsIn(BaseModel):
    """Either `items` or `text` — lines «word = translation | example» (like the cards block)."""

    items: list[WordIn] = []
    text: str = Field(default="", max_length=50_000)


_SPLIT = re.compile(r"\s+[=—–]\s+|\s+-\s+|\t")


def parse_lines(text: str) -> list[WordIn]:
    out = []
    for line in (text or "").splitlines():
        line = line.strip().lstrip("-•*").strip()
        if not line:
            continue
        main, _, example = line.partition("|")
        parts = _SPLIT.split(main, maxsplit=1)
        term = parts[0].strip()
        if not term or len(term) > sv.MAX_TERM:
            continue
        out.append(
            WordIn(
                term=term,
                translation=(parts[1].strip() if len(parts) > 1 else "")[:300],
                example=example.strip()[:1000],
            )
        )
    return out


def words_from(data: WordsIn) -> list[WordIn]:
    items = list(data.items) + parse_lines(data.text)
    if not items:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no_words")
    if len(items) > 500:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "too_many_words")
    return items


async def summary(db, student_id: int, now: datetime) -> dict:
    await sv.introduce_new(db, student_id, now)
    items = await sv.entries(db, student_id)
    st = await sv.settings(db)
    used = await sv.ai_used_this_week(db, student_id)
    open_s = (
        await db.execute(
            select(VocabSession)
            .where(
                VocabSession.student_id == student_id,
                VocabSession.status.in_(("queued", "processing", "ready")),
                VocabSession.created_at >= now - timedelta(days=2),
            )
            .order_by(VocabSession.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return {
        **sv.counts(items, now),
        "streak": await sv.streak(db, student_id, now),
        "ai_limit": int(st["weekly_ai"]),
        "ai_left": max(0, int(st["weekly_ai"]) - used),
        "open_session": open_s.id if open_s else None,
    }


# ── student: dictionary ──────────────────────────────────────────────────


@router.get("/my/vocab")
async def my_vocab(db: DB, user: ActiveStudent):
    now = datetime.now(UTC)
    s = await summary(db, user.id, now)
    words = [sv.entry_out(sw, w, now) for sw, w in await sv.entries(db, user.id)]
    await db.commit()
    return {"summary": s, "words": words}


@router.get("/my/vocab/summary")
async def my_vocab_summary(db: DB, user: ActiveStudent):
    s = await summary(db, user.id, datetime.now(UTC))
    await db.commit()
    return s


async def _my_word(db, user: User, swid: int) -> tuple[StudentWord, VocabWord]:
    sw = await db.get(StudentWord, swid)
    if sw is None or sw.student_id != user.id:
        raise not_found()
    return sw, await db.get(VocabWord, sw.word_id)


class TranslateIn(BaseModel):
    term: str = Field(min_length=1, max_length=MAX_PASSAGE)
    context: str = Field(default="", max_length=500)


@router.post("/my/vocab/translate")
async def my_translate(data: TranslateIn, db: DB, user: ActiveStudent):
    """Instant translation: a word or phrase in the meaning of its sentence, or a whole sentence or
    short passage (22.12.2026). Cached per text and sentence."""
    term = " ".join(data.term.split())
    context = " ".join(data.context.split())
    try:
        return await translate_in_context(db, term, context, student_id=user.id)
    except AiError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "ai_unavailable") from None


@router.post("/my/vocab/words")
async def my_add_word(data: WordIn, db: DB, user: ActiveStudent):
    context = " ".join(data.context.split())
    w = None
    if context and data.translation:
        w = await sv.word_in_meaning(db, user.id, data.term, data.translation)
    try:
        w = w or await sv.find_or_create_word(
            db, data.term, data.translation, created_by=user.id, example=data.example
        )
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "empty_term") from None
    # translated on the page already: added at once, the worker fills the rest in that meaning
    if context and not w.translation and w.state == "pending":
        # selected on a page: fill it now, in the meaning of that sentence (the worker would
        # do it within a minute, but without the context); on an AI failure it stays pending
        try:
            await enrich(db, [w], {w.id: context})
        except AiError:
            pass
    note = data.note or (f"«{context}»" if context else "")
    sw, created = await sv.add_to_student(db, user.id, w, "student", added_by=user.id, note=note)
    if sw.status == "new":  # a word the student looked up is practised from today, past the daily limit
        srs.introduce(sw, datetime.now(UTC))
    await db.commit()
    return {**sv.entry_out(sw, w, datetime.now(UTC)), "created": created}


@router.post("/my/vocab/words/{swid}/known")
async def my_word_known(swid: int, db: DB, user: ActiveStudent):
    sw, w = await _my_word(db, user, swid)
    if sw.status in ("suggested", "learned"):
        raise HTTPException(status.HTTP_409_CONFLICT, "wrong_status")
    srs.mark_known(sw, datetime.now(UTC))
    await db.commit()
    return sv.entry_out(sw, w, datetime.now(UTC))


@router.post("/my/vocab/words/{swid}/accept")
async def my_word_accept(swid: int, db: DB, user: ActiveStudent):
    sw, w = await _my_word(db, user, swid)
    if sw.status != "suggested":
        raise HTTPException(status.HTTP_409_CONFLICT, "wrong_status")
    sw.status = "new"
    await sv.introduce_new(db, user.id)
    await db.commit()
    return sv.entry_out(sw, w, datetime.now(UTC))


@router.delete("/my/vocab/words/{swid}", status_code=204)
async def my_word_delete(swid: int, db: DB, user: ActiveStudent):
    """Own words and suggestions only; words from the teacher stay (use «я его знаю»)."""
    sw, _ = await _my_word(db, user, swid)
    if sw.status != "suggested" and sw.source != "student":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "teacher_word")
    await db.delete(sw)
    await db.commit()


# ── student: practice rounds ─────────────────────────────────────────────


class SessionIn(BaseModel):
    kind: str = Field(pattern="^(quick|ai)$")


def session_out(s: VocabSession) -> dict:
    done = s.status == "done"
    items = []
    for it in s.items or []:
        x = {
            "id": it["id"],
            "kind": it["kind"],
            "label": ex.LABELS.get(it["kind"], ""),
            "type": it["type"],
            "content": it["content"],
            "open": bool(it.get("open")),
        }
        items.append(x)
    out = {
        "id": s.id,
        "kind": s.kind,
        "status": s.status,
        "items": items,
        "answers": s.answers or {},
        "created_at": srs.aware(s.created_at),
        "finished_at": srs.aware(s.finished_at),
        "error": "ai_failed" if s.status == "failed" else "",
    }
    if done:
        r = s.results or {}
        out["results"] = r.get("items", {})
        out["changes"] = r.get("changes", [])
        out["check_failed"] = bool(r.get("check_failed"))
        out["score"], out["max_score"] = s.score, s.max_score
    return out


async def _my_session(db, user: User, session_id: int, lock: bool = False) -> VocabSession:
    # answers are merged into one JSON column: writers take the row lock (no lost answers)
    s = await db.get(VocabSession, session_id, with_for_update=lock)
    if s is None or s.student_id != user.id:
        raise not_found()
    return s


@router.post("/my/vocab/sessions")
async def start_session(data: SessionIn, db: DB, user: ActiveStudent):
    now = datetime.now(UTC)
    rng = random.Random()
    kind = data.kind
    if kind == "ai":
        st = await sv.settings(db)
        if await sv.ai_used_this_week(db, user.id) >= int(st["weekly_ai"]):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "vocab_limit")
        scheduled, extra = await ex.pick_words(db, user.id, now, with_extra=True)
        words = scheduled + extra
        if not words:
            raise HTTPException(status.HTTP_409_CONFLICT, "nothing_due")
        if all(srs.tier_for(sw.status, sw.stage) == "recognize" for sw, _ in words):
            kind = "quick"  # new words only: the easy part needs no AI and costs nothing
        else:
            pool = await ex.distractor_pool(db, {w.id for _, w in words})
            items = [ex.warmup(words)] + ex.easy_items(words, pool, rng, quick=False)
            s = VocabSession(
                student_id=user.id,
                kind="ai",
                status="queued",
                words=[sw.id for sw, _ in scheduled],
                items=ex.number([x for x in items if x]),
                results={"extra": [sw.id for sw, _ in extra]},
                created_at=now,
            )
            db.add(s)
            await db.commit()
            return session_out(s)
    scheduled, items = await ex.build_quick(db, user.id, now, rng)
    if not items:
        await db.commit()
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing_due")
    s = VocabSession(
        student_id=user.id,
        kind="quick",
        status="ready",
        words=[sw.id for sw, _ in scheduled],
        items=items,
        created_at=now,
    )
    db.add(s)
    await db.commit()
    return session_out(s)


@router.get("/my/vocab/sessions/{session_id}")
async def get_session(session_id: int, db: DB, user: ActiveStudent):
    return session_out(await _my_session(db, user, session_id))


class AnswerIn(BaseModel):
    item_id: str = Field(max_length=16)
    value: dict


@router.put("/my/vocab/sessions/{session_id}/answers", status_code=204)
async def save_session_answer(session_id: int, data: AnswerIn, db: DB, user: ActiveStudent):
    s = await _my_session(db, user, session_id, lock=True)
    if s.status == "done":
        raise HTTPException(status.HTTP_409_CONFLICT, "finished")
    if not any(it["id"] == data.item_id for it in s.items or []):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_item")
    if len(str(data.value)) > 5000:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "too_long")
    s.answers = {**(s.answers or {}), data.item_id: data.value}
    await db.commit()


class FinishIn(BaseModel):
    """The answers still on the page (the last ones may not have been saved yet)."""

    answers: dict[str, dict] = {}


@router.post("/my/vocab/sessions/{session_id}/finish")
async def finish_session(session_id: int, db: DB, user: ActiveStudent, data: FinishIn | None = None):
    s = await _my_session(db, user, session_id, lock=True)
    if s.status == "done":
        return session_out(s)
    if s.status in ("queued", "processing"):
        raise HTTPException(status.HTTP_409_CONFLICT, "not_ready")
    if data and data.answers:
        ids = {it["id"] for it in s.items or []}
        fresh = {k: v for k, v in data.answers.items() if k in ids and len(str(v)) <= 5000}
        s.answers = {**(s.answers or {}), **fresh}
    await ex.finish(db, s)
    await db.commit()
    return session_out(s)


# ── teacher: a student's dictionary ──────────────────────────────────────


async def _student(db, user: User, student_id: int) -> User:
    stmt = select(User).join(StudentProfile, StudentProfile.user_id == User.id).where(User.id == student_id)
    u = (await db.execute(scope_students(stmt, user))).scalar_one_or_none()
    if u is None:
        raise not_found()
    return u


async def _staff_word(db, user: User, swid: int) -> tuple[StudentWord, VocabWord]:
    sw = await db.get(StudentWord, swid)
    if sw is None:
        raise not_found()
    await _student(db, user, sw.student_id)
    return sw, await db.get(VocabWord, sw.word_id)


@router.get("/students/{student_id}/vocab")
async def student_vocab(student_id: int, db: DB, user: Staff):
    await _student(db, user, student_id)
    now = datetime.now(UTC)
    s = await summary(db, student_id, now)
    rows = await sv.entries(db, student_id)
    sessions = (
        await db.execute(
            select(VocabSession)
            .where(VocabSession.student_id == student_id, VocabSession.created_at >= now - timedelta(days=14))
            .order_by(VocabSession.id.desc())
        )
    ).scalars()
    hard = sorted(
        (x for x in rows if (x[0].wrong_count or 0) > 0),
        key=lambda x: (-(x[0].lapses or 0), -(x[0].wrong_count or 0), x[1].term.lower()),
    )[:10]
    await db.commit()
    return {
        "summary": s,
        "words": [sv.entry_out(sw, w, now) for sw, w in rows],
        "hard": [sv.entry_out(sw, w, now) for sw, w in hard],
        "sessions": [
            {
                "id": x.id,
                "kind": x.kind,
                "status": x.status,
                "created_at": srs.aware(x.created_at),
                "finished_at": srs.aware(x.finished_at),
                "score": x.score,
                "max_score": x.max_score,
                "words": len(x.words or []),
            }
            for x in sessions
        ],
    }


async def add_words_to_students(
    db, user: User, student_ids: list[int], words: list[WordIn], source: str
) -> int:
    n = 0
    for item in words:
        w = await sv.find_or_create_word(
            db, item.term, item.translation, created_by=user.id, example=item.example
        )
        for sid in student_ids:
            _, created = await sv.add_to_student(db, sid, w, source, added_by=user.id, note=item.note)
            n += created
    return n


@router.post("/students/{student_id}/vocab/words")
async def teacher_add_words(student_id: int, data: WordsIn, db: DB, user: Staff):
    await _student(db, user, student_id)
    n = await add_words_to_students(db, user, [student_id], words_from(data), "teacher")
    audit(db, user, "vocab_words_added", "student", student_id, count=n)
    await db.commit()
    return {"added": n}


class StudentWordPatch(BaseModel):
    note: str | None = Field(default=None, max_length=500)
    action: str | None = Field(default=None, pattern="^(known|reset|accept)$")


@router.patch("/vocab/student-words/{swid}")
async def teacher_patch_word(swid: int, data: StudentWordPatch, db: DB, user: Staff):
    sw, w = await _staff_word(db, user, swid)
    now = datetime.now(UTC)
    if data.note is not None:
        sw.note = sv.clean(data.note, 500)
    if data.action == "known" and sw.status not in ("suggested", "learned"):
        srs.mark_known(sw, now)
    elif data.action == "reset":
        srs.introduce(sw, now)
    elif data.action == "accept" and sw.status == "suggested":
        sw.status = "new"
    await db.commit()
    return sv.entry_out(sw, w, now)


@router.delete("/vocab/student-words/{swid}", status_code=204)
async def teacher_delete_word(swid: int, db: DB, user: Staff):
    sw, w = await _staff_word(db, user, swid)
    audit(db, user, "vocab_word_removed", "student", sw.student_id, term=w.term)
    await db.delete(sw)
    await db.commit()


class LexiconPatch(BaseModel):
    term: str | None = Field(default=None, min_length=1, max_length=sv.MAX_TERM)
    translation: str | None = Field(default=None, max_length=300)
    definition: str | None = Field(default=None, max_length=1000)
    example: str | None = Field(default=None, max_length=1000)


@router.patch("/vocab/words/{word_id}")
async def fix_word(word_id: int, data: LexiconPatch, db: DB, user: Staff):
    """Correct a shared entry (everyone who learns the word sees the fix)."""
    w = await db.get(VocabWord, word_id)
    if w is None:
        raise not_found()
    if user.role != Role.master:  # a teacher fixes words of their students or lists they can see
        mine = (
            await db.execute(
                scope_students(
                    select(StudentWord.id)
                    .join(StudentProfile, StudentProfile.user_id == StudentWord.student_id)
                    .where(StudentWord.word_id == word_id)
                    .limit(1),
                    user,
                )
            )
        ).first()
        listed = (
            await db.execute(
                select(WordListItem.list_id)
                .join(WordList, WordList.id == WordListItem.list_id)
                .where(
                    WordListItem.word_id == word_id, or_(WordList.owner_id == user.id, WordList.in_library)
                )
                .limit(1)
            )
        ).first()
        if not mine and not listed:
            raise not_found()
    for f in ("translation", "definition", "example"):
        v = getattr(data, f)
        if v is not None:
            setattr(w, f, sv.clean(v, 1000 if f != "translation" else 300))
    if data.term:
        w.term, w.key = sv.clean(data.term, sv.MAX_TERM), sv.word_key(data.term)
    if w.translation and w.state == "failed":
        w.state = "ready"
    audit(db, user, "vocab_word_fixed", "vocab_word", w.id)
    await db.commit()
    return {
        "id": w.id,
        "term": w.term,
        "translation": w.translation,
        "definition": w.definition,
        "example": w.example,
        "state": w.state,
    }


# ── teacher: word lists ──────────────────────────────────────────────────


def _visible_lists(user: User):
    stmt = select(WordList)
    if user.role != Role.master:
        stmt = stmt.where(or_(WordList.owner_id == user.id, WordList.in_library))
    return stmt


async def _list(db, user: User, list_id: int, edit: bool = False) -> WordList:
    wl = (await db.execute(_visible_lists(user).where(WordList.id == list_id))).scalar_one_or_none()
    if wl is None:
        raise not_found()
    if edit and user.role != Role.master and wl.owner_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    return wl


def list_out(wl: WordList, count: int) -> dict:
    return {
        "id": wl.id,
        "title": wl.title,
        "exam_code": wl.exam_code,
        "course_id": wl.course_id,
        "unit_id": wl.unit_id,
        "in_library": wl.in_library,
        "owner_id": wl.owner_id,
        "count": count,
    }


@router.get("/vocab/lists")
async def lists(db: DB, user: Staff):
    rows = (
        (
            await db.execute(
                _visible_lists(user).order_by(WordList.in_library.desc(), WordList.position, WordList.id)
            )
        )
        .scalars()
        .all()
    )
    counts = dict(
        (
            await db.execute(
                select(WordListItem.list_id, func.count())
                .where(WordListItem.list_id.in_([x.id for x in rows] or [0]))
                .group_by(WordListItem.list_id)
            )
        ).all()
    )
    return [list_out(x, counts.get(x.id, 0)) for x in rows]


@router.get("/vocab/lists/{list_id}")
async def get_list(list_id: int, db: DB, user: Staff):
    wl = await _list(db, user, list_id)
    words = (
        (
            await db.execute(
                select(VocabWord)
                .join(WordListItem, WordListItem.word_id == VocabWord.id)
                .where(WordListItem.list_id == wl.id)
                .order_by(WordListItem.position)
            )
        )
        .scalars()
        .all()
    )
    return {
        **list_out(wl, len(words)),
        "words": [
            {
                "id": w.id,
                "term": w.term,
                "translation": w.translation,
                "definition": w.definition,
                "example": w.example,
                "pos": w.pos,
                "state": w.state,
            }
            for w in words
        ],
    }


class ListIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    exam_code: str | None = None
    text: str = Field(default="", max_length=50_000)
    items: list[WordIn] = []


async def _fill_list(db, user: User, wl: WordList, words: list[WordIn]) -> None:
    await db.execute(delete(WordListItem).where(WordListItem.list_id == wl.id))
    seen = set()
    for i, item in enumerate(words):
        w = await sv.find_or_create_word(
            db, item.term, item.translation, created_by=user.id, example=item.example
        )
        if w.id in seen:
            continue
        seen.add(w.id)
        db.add(WordListItem(list_id=wl.id, word_id=w.id, position=i))


async def _check_exam(db, code: str | None) -> None:
    if code and await db.get(Exam, code) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_exam")


@router.post("/vocab/lists")
async def create_list(data: ListIn, db: DB, user: Staff):
    words = words_from(WordsIn(items=data.items, text=data.text))
    await _check_exam(db, data.exam_code)
    wl = WordList(owner_id=user.id, title=data.title.strip(), exam_code=data.exam_code)
    db.add(wl)
    await db.flush()
    await _fill_list(db, user, wl, words)
    await db.commit()
    return await get_list(wl.id, db, user)


@router.put("/vocab/lists/{list_id}")
async def update_list(list_id: int, data: ListIn, db: DB, user: Staff):
    wl = await _list(db, user, list_id, edit=True)
    await _check_exam(db, data.exam_code)
    wl.title = data.title.strip()
    wl.exam_code = data.exam_code
    if data.text.strip() or data.items:
        await _fill_list(db, user, wl, words_from(WordsIn(items=data.items, text=data.text)))
    await db.commit()
    return await get_list(wl.id, db, user)


@router.delete("/vocab/lists/{list_id}", status_code=204)
async def delete_list(list_id: int, db: DB, user: Staff):
    wl = await _list(db, user, list_id, edit=True)
    await db.delete(wl)
    await db.commit()


class AssignIn(BaseModel):
    student_ids: list[int] = []
    group_id: int | None = None


async def target_students(db, user: User, student_ids: list[int], group_id: int | None) -> list[int]:
    ids = []
    for sid in dict.fromkeys(student_ids):
        ids.append((await _student(db, user, sid)).id)
    if group_id is not None:
        g = (
            await db.execute(scope_groups(select(Group).where(Group.id == group_id), user))
        ).scalar_one_or_none()
        if g is None:
            raise not_found()
        members = (
            await db.execute(select(GroupMember.student_id).where(GroupMember.group_id == g.id))
        ).scalars()
        ids += [m for m in members if m not in ids]
    if not ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no_students")
    return ids


@router.post("/vocab/lists/{list_id}/assign")
async def assign_list(list_id: int, data: AssignIn, db: DB, user: Staff):
    wl = await _list(db, user, list_id)
    ids = await target_students(db, user, data.student_ids, data.group_id)
    n = 0
    for sid in ids:
        n += await sv.add_list_to_student(db, wl.id, sid, user.id)
    audit(db, user, "vocab_list_assigned", "word_list", wl.id, students=ids, added=n)
    await db.commit()
    return {"students": len(ids), "added": n}


# ── teacher: a group at a glance ─────────────────────────────────────────


@router.get("/groups/{group_id}/vocab")
async def group_vocab(group_id: int, db: DB, user: Staff):
    g = (await db.execute(scope_groups(select(Group).where(Group.id == group_id), user))).scalar_one_or_none()
    if g is None:
        raise not_found()
    now = datetime.now(UTC)
    rows = await db.execute(
        select(User.id, User.full_name)
        .join(GroupMember, GroupMember.student_id == User.id)
        .where(GroupMember.group_id == g.id)
        .order_by(User.full_name)
    )
    out = []
    for sid, name in rows.all():
        items = await sv.entries(db, sid)
        last = (
            await db.execute(select(func.max(VocabSession.finished_at)).where(VocabSession.student_id == sid))
        ).scalar()
        week = (
            await db.execute(
                select(func.count())
                .select_from(VocabSession)
                .where(VocabSession.student_id == sid, VocabSession.finished_at >= now - timedelta(days=7))
            )
        ).scalar()
        out.append(
            {
                "student_id": sid,
                "name": name,
                **sv.counts(items, now),
                "sessions_week": week or 0,
                "last_practice": srs.aware(last),
                "streak": await sv.streak(db, sid, now),
            }
        )
    return {"group_id": g.id, "name": g.name, "students": out}


# ── master: settings ─────────────────────────────────────────────────────


class VocabSettings(BaseModel):
    weekly_ai: int = Field(ge=0, le=100)
    new_per_day: int = Field(ge=1, le=100)


@router.get("/vocab/settings", response_model=VocabSettings)
async def get_settings_(db: DB, _: Staff):
    return VocabSettings(
        **{k: int(v) for k, v in (await sv.settings(db)).items() if k in VocabSettings.model_fields}
    )


@router.put("/vocab/settings", response_model=VocabSettings)
async def put_settings(data: VocabSettings, db: DB, user: Master):
    row = await db.get(AppSetting, "vocab")
    if row is None:
        db.add(AppSetting(key="vocab", value=data.model_dump()))
    else:
        row.value = {**row.value, **data.model_dump()}
    audit(db, user, "vocab_settings_set", "", None, **data.model_dump())
    await db.commit()
    return data

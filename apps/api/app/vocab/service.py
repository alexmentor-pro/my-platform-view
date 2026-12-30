"""Personal dictionary: the shared lexicon, adding words, today's queue, summaries."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.content.blocks import norm
from app.models import AppSetting, StudentProfile, StudentWord, VocabSession, VocabWord, WordListItem
from app.vocab import srs

DEFAULTS = {"weekly_ai": 5, "new_per_day": 10}
SOURCES = ("student", "teacher", "list", "notes", "mistake", "cards")
MAX_TERM = 120


async def settings(db) -> dict:
    row = await db.get(AppSetting, "vocab")
    return {**DEFAULTS, **(row.value if row else {})}


def clean(s: str | None, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def word_key(term: str) -> str:
    return norm(term)[:200]


# ── lexicon ──────────────────────────────────────────────────────────────


async def find_or_create_word(
    db, term: str, translation: str = "", *, created_by: int | None = None, **fields
) -> VocabWord:
    """One shared entry per word and meaning. Without a translation the first entry
    for the word is reused; with one, the entry with the same translation (or one
    still without a translation). Missing data is filled later by AI (state=pending)."""
    term, translation = clean(term, MAX_TERM), clean(translation)
    if not term:
        raise ValueError("empty_term")
    key = word_key(term)
    found = list(
        (await db.execute(select(VocabWord).where(VocabWord.key == key).order_by(VocabWord.id))).scalars()
    )
    if found and not translation:
        return next((w for w in found if w.state == "ready"), found[0])
    if found:
        t = norm(translation)
        same = next((w for w in found if norm(w.translation) == t), None)
        if same:
            return same
        blank = next((w for w in found if not w.translation), None)
        if blank:
            blank.translation = translation
            return blank
    w = VocabWord(
        term=term,
        key=key,
        translation=translation,
        pos=clean(fields.get("pos"), 40),
        ipa=clean(fields.get("ipa"), 120),
        definition=clean(fields.get("definition"), 1000),
        example=clean(fields.get("example"), 1000),
        forms=[clean(x, 80) for x in fields.get("forms") or [] if clean(x)][:12],
        collocations=[clean(x, 120) for x in fields.get("collocations") or [] if clean(x)][:12],
        created_by=created_by,
    )
    w.state = "ready" if (w.translation and (w.definition or w.example)) else "pending"
    db.add(w)
    await db.flush()
    return w


async def word_in_meaning(db, student_id: int, term: str, translation: str) -> VocabWord | None:
    """An entry for a word selected on a page with its translation in that sentence: the one the
    student already learns, else any with a shared variant («долгий» ~ «долгий, длительный»)."""
    found = list(
        (
            await db.execute(
                select(VocabWord)
                .where(VocabWord.key == word_key(clean(term, MAX_TERM)))
                .order_by(VocabWord.id)
            )
        ).scalars()
    )
    if not found:
        return None

    def variants(s: str) -> set[str]:
        return {norm(x) for x in re.split(r"[,;]", s or "") if norm(x)}

    want = variants(translation)
    same = [w for w in found if variants(w.translation) & want]
    mine = set(
        (
            await db.execute(
                select(StudentWord.word_id).where(
                    StudentWord.student_id == student_id, StudentWord.word_id.in_([w.id for w in found])
                )
            )
        ).scalars()
    )
    return next((w for w in [*same, *found] if w.id in mine), None) or next(iter(same), None)


# ── a student's dictionary ───────────────────────────────────────────────


async def add_to_student(
    db,
    student_id: int,
    word: VocabWord,
    source: str,
    *,
    added_by: int | None,
    source_ref: dict | None = None,
    note: str = "",
    status: str = "new",
) -> tuple[StudentWord, bool]:
    """Returns (entry, created). A word already in the dictionary stays as it is, except
    that a suggestion becomes a real word when someone adds it on purpose."""
    sw = (
        await db.execute(
            select(StudentWord).where(StudentWord.student_id == student_id, StudentWord.word_id == word.id)
        )
    ).scalar_one_or_none()
    if sw is not None:
        if sw.status == "suggested" and status != "suggested":
            sw.status, sw.source, sw.source_ref, sw.added_by = status, source, source_ref or {}, added_by
        if note and not sw.note:
            sw.note = clean(note)
        return sw, False
    sw = StudentWord(
        student_id=student_id,
        word_id=word.id,
        status=status,
        stage=0,
        source=source,
        source_ref=source_ref or {},
        note=clean(note),
        added_by=added_by,
        added_at=datetime.now(UTC),
    )
    db.add(sw)
    await db.flush()
    return sw, True


async def add_list_to_student(db, list_id: int, student_id: int, added_by: int | None) -> int:
    rows = await db.execute(
        select(VocabWord)
        .join(WordListItem, WordListItem.word_id == VocabWord.id)
        .where(WordListItem.list_id == list_id)
        .order_by(WordListItem.position)
    )
    n = 0
    for w in rows.scalars():
        _, created = await add_to_student(
            db, student_id, w, "list", added_by=added_by, source_ref={"list_id": list_id}
        )
        n += created
    return n


async def introduce_new(db, student_id: int, now: datetime | None = None) -> int:
    """Let today's share of new words into practice (settings.new_per_day)."""
    now = now or datetime.now(UTC)
    per_day = int((await settings(db))["new_per_day"])
    today = srs.day_start(now)
    done = (
        await db.execute(
            select(func.count())
            .select_from(StudentWord)
            .where(
                StudentWord.student_id == student_id,
                StudentWord.introduced_at >= today,
                StudentWord.status == "learning",
            )
        )
    ).scalar() or 0
    room = per_day - done
    if room <= 0:
        return 0
    waiting = list(
        (
            await db.execute(
                select(StudentWord).where(StudentWord.student_id == student_id, StudentWord.status == "new")
            )
        ).scalars()
    )
    waiting.sort(key=lambda sw: (srs.PRIORITY.get(sw.source, 9), srs.aware(sw.added_at), sw.id))
    for sw in waiting[:room]:
        srs.introduce(sw, now)
    return min(room, len(waiting))


async def student_exam(db, student_id: int) -> str:
    p = await db.get(StudentProfile, student_id)
    return (p.exam_code if p else None) or "ege"


async def ai_used_this_week(db, student_id: int) -> int:
    since = datetime.now(UTC) - timedelta(days=7)
    return (
        await db.execute(
            select(func.count())
            .select_from(VocabSession)
            .where(
                VocabSession.student_id == student_id,
                VocabSession.kind == "ai",
                VocabSession.created_at >= since,
                VocabSession.status != "failed",
            )
        )
    ).scalar() or 0


async def streak(db, student_id: int, now: datetime | None = None) -> int:
    """Days in a row (Moscow) with a finished practice, ending today or yesterday."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=90)
    rows = await db.execute(
        select(VocabSession.finished_at).where(
            VocabSession.student_id == student_id,
            VocabSession.finished_at.is_not(None),
            VocabSession.finished_at >= since,
        )
    )
    days = {srs.aware(x).astimezone(srs.MSK).date() for (x,) in rows}
    d = now.astimezone(srs.MSK).date()
    if d not in days:
        d -= timedelta(days=1)
    n = 0
    while d in days:
        n += 1
        d -= timedelta(days=1)
    return n


async def entries(db, student_id: int) -> list[tuple[StudentWord, VocabWord]]:
    rows = await db.execute(
        select(StudentWord, VocabWord)
        .join(VocabWord, VocabWord.id == StudentWord.word_id)
        .where(StudentWord.student_id == student_id)
        .order_by(StudentWord.added_at.desc(), StudentWord.id.desc())
    )
    return [(sw, w) for sw, w in rows]


def counts(items: list[tuple[StudentWord, VocabWord]], now: datetime) -> dict:
    c = {"total": 0, "due": 0, "new": 0, "learning": 0, "learned": 0, "suggested": 0, "overdue": 0}
    yesterday = srs.day_start(now)
    for sw, _ in items:
        if sw.status == "suggested":
            c["suggested"] += 1
            continue
        c["total"] += 1
        if sw.status == "new":
            c["new"] += 1
        elif sw.status == "learned":
            c["learned"] += 1
        else:
            c["learning"] += 1
        if srs.is_due(sw, now):
            c["due"] += 1
            if srs.aware(sw.due_at) < yesterday:
                c["overdue"] += 1
    return c


def entry_out(sw: StudentWord, w: VocabWord, now: datetime) -> dict:
    return {
        "id": sw.id,
        "word_id": w.id,
        "term": w.term,
        "translation": w.translation,
        "definition": w.definition,
        "example": w.example,
        "pos": w.pos,
        "ipa": w.ipa,
        "word_state": w.state,
        "note": sw.note,
        "status": sw.status,
        "stage": sw.stage,
        "due_at": srs.aware(sw.due_at),
        "due": srs.is_due(sw, now),
        "source": sw.source,
        "source_ref": sw.source_ref or {},
        "added_at": srs.aware(sw.added_at),
        "reviewed_at": srs.aware(sw.reviewed_at),
        "correct": sw.correct_count,
        "wrong": sw.wrong_count,
        "lapses": sw.lapses,
    }

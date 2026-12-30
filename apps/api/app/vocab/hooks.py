"""Where words come from besides the student and the teacher (agreed 2026-12-05):

- a word card marked «ещё учу» in a lesson → the student's dictionary, practised from today;
- lesson notes sent to students → the lesson's new vocabulary for every participant;
- a vocabulary mistake in an AI review of writing or speaking → a suggestion the student
  (or the teacher) adds with one click.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.models import Block, Recording, Review
from app.vocab import srs
from app.vocab.service import add_to_student, clean, find_or_create_word

MAX_SUGGESTED_WORDS = 6  # a correction longer than this is a sentence, not vocabulary
MAX_NOTES_TERM = 80


async def from_cards(db, student_id: int, b: Block, value: dict | None, assignment_id: int) -> int:
    learning = {str(x) for x in (value or {}).get("learning") or []} - {
        str(x) for x in (value or {}).get("known") or []
    }
    if not learning:
        return 0
    n = 0
    now = datetime.now(UTC)
    for c in b.content.get("cards", []):
        if c.get("id") not in learning or not clean(c.get("front")):
            continue
        w = await find_or_create_word(db, c["front"], c.get("back", ""), example=c.get("example", ""))
        sw, created = await add_to_student(
            db,
            student_id,
            w,
            "cards",
            added_by=student_id,
            source_ref={"block_id": b.id, "assignment_id": assignment_id},
        )
        if created:
            srs.introduce(sw, now)  # seen in class: practised from today
            n += 1
    return n


async def from_notes(db, rec: Recording, teacher_id: int) -> int:
    from app.recordings.notes import roster

    people = [sid for sid, _ in await roster(db, rec)]
    items = (rec.notes or {}).get("vocabulary") or []
    n = 0
    for it in items:
        term = clean(it.get("item"), 200)
        if not term or len(term) > MAX_NOTES_TERM:
            continue
        w = await find_or_create_word(
            db, term, clean(it.get("meaning")), created_by=teacher_id, example=clean(it.get("example"), 1000)
        )
        for sid in people:
            _, created = await add_to_student(
                db, sid, w, "notes", added_by=teacher_id, source_ref={"recording_id": rec.id}
            )
            n += created
    return n


async def from_review(db, r: Review, result: dict) -> int:
    n = 0
    for e in result.get("errors") or []:
        if e.get("type") != "vocabulary":
            continue
        term = clean(e.get("correction"), 120).strip(" .,!?;:\"'«»")
        if not term or len(term.split()) > MAX_SUGGESTED_WORDS or term.startswith("("):
            continue
        w = await find_or_create_word(db, term)
        _, created = await add_to_student(
            db,
            r.student_id,
            w,
            "mistake",
            added_by=None,
            status="suggested",
            source_ref={"review_id": r.id, "quote": clean(e.get("quote"), 200)},
            note=clean(e.get("explanation"), 300),
        )
        n += created
    return n

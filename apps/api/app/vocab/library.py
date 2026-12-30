"""Word lists of the shared library, taken from the bots' data (copied, read-only).

app/vocab/data/*.json:
  outcomes-int.json, outcomes-upper.json — the IELTS bot's vocab_seed*.json (Outcomes B1 / B2,
      16 units each: term, ipa, pos, translation, definition, example);
  ege-topics.json — words of the EGE bot's «Topic Vocabulary» (12 units of the EGE course);
  ege-verbs.json  — the EGE bot's «Common verbs» (verb_activator.py: patterns, word family).

`seed()` runs at every start (python -m app.cli seed-vocab) and only adds lists it has not
added before (WordList.source_key), so the master's edits and deletions stay.
Lists are owned by the first master and are in the library (every teacher sees them);
a list is linked to its course unit when a course with that title exists.
"""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from app.models import Course, Role, Unit, User, WordList, WordListItem
from app.vocab.service import find_or_create_word

DATA = Path(__file__).parent / "data"
FILES = ("ege-topics.json", "ege-verbs.json", "outcomes-int.json", "outcomes-upper.json")


def load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


async def seed(db, files: tuple[str, ...] = FILES) -> int:
    """Returns how many lists were added."""
    master = (
        await db.execute(select(User).where(User.role == Role.master).order_by(User.id).limit(1))
    ).scalar_one_or_none()
    if master is None:
        return 0
    have = set(
        (await db.execute(select(WordList.source_key).where(WordList.source_key.is_not(None)))).scalars()
    )
    added = 0
    for pos_base, name in enumerate(files):
        doc = load(name)
        course = None
        if doc.get("course"):
            course = (
                await db.execute(
                    select(Course).where(Course.title == doc["course"]).order_by(Course.id).limit(1)
                )
            ).scalar_one_or_none()
        for i, lst in enumerate(doc["lists"]):
            if lst["key"] in have:
                continue
            unit = None
            if course is not None and lst.get("unit_position"):
                unit = (
                    await db.execute(
                        select(Unit)
                        .where(Unit.course_id == course.id)
                        .order_by(Unit.position, Unit.id)
                        .offset(lst["unit_position"] - 1)
                        .limit(1)
                    )
                ).scalar_one_or_none()
            wl = WordList(
                owner_id=master.id,
                title=lst["title"],
                exam_code=doc.get("exam"),
                course_id=course.id if course else None,
                unit_id=unit.id if unit else None,
                in_library=True,
                source_key=lst["key"],
                position=pos_base * 100 + i,
            )
            db.add(wl)
            await db.flush()
            seen = set()
            for n, w in enumerate(lst["words"]):
                fields = {
                    k: w.get(k) for k in ("pos", "ipa", "definition", "example", "forms", "collocations")
                }
                word = await find_or_create_word(db, w["term"], w.get("translation", ""), **fields)
                if word.id in seen:
                    continue
                seen.add(word.id)
                db.add(WordListItem(list_id=wl.id, word_id=word.id, position=n))
            added += 1
        await db.commit()
    return added

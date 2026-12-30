"""«Сделано неверно» and «не приступал» apart (20.12.2026).

A homework can be handed in with unfinished tasks: empty fields count as mistakes in the score,
but the teacher sees them separately — a wrong answer and an untouched field mean different things.
Counted from the saved answers, so it also works for work handed in before. Writing and speaking
have no right / wrong here: an empty one adds 1 to «не приступал».
"""

from __future__ import annotations

from pydantic import BaseModel
from sqlalchemy import select

from app.content.blocks import REGISTRY, grade
from app.content.homework import as_given
from app.models import Answer, Assignment, AssignmentMode, Attempt, Block, Page

_FIELD = {"gap_fill": "gaps", "choice": "items", "short_answer": "items", "matching": "pairs"}


class Outcome(BaseModel):
    right: int = 0
    wrong: int = 0  # answered, but not correct
    blank: int = 0  # not attempted


def is_blank(btype: str, value: dict | None, item: str) -> bool:
    given = ((value or {}).get(_FIELD.get(btype, "")) or {}).get(item)
    return not given.strip() if isinstance(given, str) else not given


def add_block(out: Outcome, b: Block, value: dict | None) -> None:
    if b.type in ("writing", "speaking"):
        v = value or {}
        if not (v.get("media") if b.type == "speaking" else str(v.get("text") or "").strip()):
            out.blank += 1
        return
    if not REGISTRY[b.type].gradable:
        return
    for item, ok in grade(b.type, b.content, b.answer_key, value).items.items():
        if ok:
            out.right += 1
        elif is_blank(b.type, value, item):
            out.blank += 1
        else:
            out.wrong += 1


async def outcomes(db, attempt_ids: list[int]) -> dict[int, Outcome]:
    """attempt id → counts. Meant for handed-in work: handing in saves a row for every task."""
    if not attempt_ids:
        return {}
    out = {i: Outcome() for i in attempt_ids}
    rows = await db.execute(
        select(Answer, Block, Page.layout, Assignment)
        .join(Block, Block.id == Answer.block_id)
        .join(Page, Page.id == Block.page_id)
        .join(Attempt, Attempt.id == Answer.attempt_id)
        .join(Assignment, Assignment.id == Attempt.assignment_id)
        .where(Answer.attempt_id.in_(attempt_ids))
    )
    for ans, b, layout, a in rows:
        if a.mode != AssignmentMode.exam and (layout or {}).get("optional_practice") is True:
            continue  # optional pages are scored apart from the work (docs/optional-practice.md)
        add_block(out[ans.attempt_id], as_given(a, b), ans.value)
    return out

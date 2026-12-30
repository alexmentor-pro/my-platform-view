"""Page layouts: pages.layout = {"preset": "single" | "reading", "columns": {block id: "left" | "right"}}.

The web side (apps/web/src/blocks/layout.tsx) draws a «reading» page in two columns, the text on the
left and the tasks on the right, and always puts audioscripts (text blocks with content.script) under
everything else at full width, whatever the columns say.

  python -m app.cli reading-layout            — what would change on READING_PAGES (nothing is written)
  python -m app.cli reading-layout --apply    — text on the left, tasks on the right there
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Block, Course, Lesson, Page, Unit

PASSAGE_CHARS = 400  # a text this long is a passage to read; shorter ones are instructions to a task
LEFT_MEDIA = {"table", "image", "audio", "video"}


def is_passage(type_: str, content: dict) -> bool:
    return (
        type_ == "text"
        and not content.get("teacher_only")
        and not content.get("script")
        and len(content.get("text") or "") >= PASSAGE_CHARS
    )


def reading_layout(blocks: list[Any], left: set[int] | None = None) -> dict:
    """«reading» with every block's column written down. `left` (by default passages and media) goes
    to the left; the rest, tasks with their instructions, to the right.
    `blocks`: anything with id, type, content."""
    if left is None:
        left = {b.id for b in blocks if b.type in LEFT_MEDIA or is_passage(b.type, b.content)}
    return {"preset": "reading", "columns": {str(b.id): "left" if b.id in left else "right" for b in blocks}}


# Reading pages whose text was not on the left (06.12.2026): course title → how each passage starts.
# Found by text, not by id, so the same list works on the dev database and on the site.
READING_PAGES: dict[str, list[str]] = {
    "Outcomes Upper-Intermediate extra": [
        "1B - reading extra (IELTS style)",
        "Following my last post about a friend's Star Wars obsession",
        "**Making the World More Equal**",
        "**Email 1 (Greetings from Singapore)**",
        "**Riga-rous policing brings down crime**",
        "A — 14 Peaks",
        "This week we profile Tunde Onakoya",
        "**IELTS Reading Practice**",  # was on the right, next to the video script
    ],
    # gapped texts with multiple choice: the same kind of page is already «reading» elsewhere in the course
    "ЕГЭ — полный курс": [
        "The British film “Shakespeare in Love” **1** _______",
        "**Crisis in science education.**",
        "**1)** ________ a day goes by where I don't think about my goals",
        "(1) ________ every night, I (2) ________ a mantra",
        "Last month, I wrote to **1)** a few/few local television stations",
        "Being **1)** __________ in your work",
        "Most of the students I've met so far are **undergraduates**",
    ],
}


async def fix_reading_pages(
    db: AsyncSession, apply: bool, pages: dict[str, list[str]] | None = None
) -> list[dict]:
    """The passage on the left and everything else on the right, on every page (of every course with
    that title) where a listed passage is found. One line per passage and page: status «changed»
    (written only with `apply`), «ok» (already so) or «missing» (no such text in the course)."""
    out: list[dict] = []
    for title, starts in (READING_PAGES if pages is None else pages).items():
        rows = (
            await db.execute(
                select(Block, Page, Lesson, Unit)
                .join(Page, Block.page_id == Page.id)
                .join(Lesson, Page.lesson_id == Lesson.id)
                .join(Unit, Lesson.unit_id == Unit.id)
                .join(Course, Unit.course_id == Course.id)
                .where(Course.title == title, Block.type == "text")
            )
        ).all()
        for start in starts:
            hits = [
                (b, p, le, u)
                for b, p, le, u in rows
                if (b.content.get("text") or "").startswith(start)
                and not b.content.get("teacher_only")
                and not b.content.get("script")
            ]
            if not hits:
                out.append({"status": "missing", "course": title, "passage": start})
            for b, page, le, u in hits:
                blocks = (
                    (await db.execute(select(Block).where(Block.page_id == page.id).order_by(Block.position)))
                    .scalars()
                    .all()
                )
                new = reading_layout(list(blocks), left={b.id})
                old = page.layout or {}
                ok = old.get("preset") == "reading" and all(
                    (old.get("columns") or {}).get(k) == v for k, v in new["columns"].items()
                )
                out.append(
                    {
                        "status": "ok" if ok else "changed",
                        "course": title,
                        "passage": start,
                        "page_id": page.id,
                        "where": f"{u.title} / {le.title} / {page.title}",
                        "before": old.get("preset") or "single",
                        "right": sum(1 for v in new["columns"].values() if v == "right"),
                    }
                )
                if apply and not ok:
                    page.layout = new
    if apply:
        await db.commit()
    return out

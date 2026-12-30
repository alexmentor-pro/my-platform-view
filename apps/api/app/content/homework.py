"""A lesson's own homework (06.12.2026).

In the ЕГЭ course every unit has «Lesson 1–3» and «Homework 1–3»: Lesson.homework_id links
Lesson N to Homework N of the same unit (migration 0013 links them by title, the lesson
editor can change it). Both stay separate lessons: homework is assigned as before.

On a live lesson the homework's pages follow the lesson's ones («ДЗ · …»), so whoever
finishes early goes on with the homework. What a student answered there is copied into
their homework assignment of that homework lesson when they open it (`carry_over`).
"""

import re

from sqlalchemy import select

from app.models import Answer, Assignment, AssignmentMode, Attempt, Block, Lesson, Page, Unit

LESSON_RE = re.compile(r"^\s*lesson\s*0*(\d+)\s*$", re.I)
HOMEWORK_RE = re.compile(r"^\s*homework\s*0*(\d+)\s*$", re.I)
HW_PREFIX = "ДЗ · "
MAX_EXTRA_LESSONS = 20  # in one class after the main lesson: a whole unit fits (the longest has 12)
# answers worth carrying from the live lesson into the homework (a spoken answer is a file
# stored for that assignment, so it stays there)
CARRY = ("gap_fill", "choice", "matching", "short_answer", "writing", "cards")


def pairs_by_title(lessons: list[tuple[int, int, str]]) -> dict[int, int]:
    """[(id, unit_id, title)] → {lesson id: homework id} for «Lesson N» / «Homework N» of one unit."""
    les: dict[tuple[int, str], int] = {}
    hw: dict[tuple[int, str], int] = {}
    for lid, unit_id, title in lessons:
        if m := LESSON_RE.match(title or ""):
            les.setdefault((unit_id, m.group(1)), lid)
        elif m := HOMEWORK_RE.match(title or ""):
            hw.setdefault((unit_id, m.group(1)), lid)
    return {lid: hw[key] for key, lid in les.items() if key in hw}


async def link_by_title(db, unit_ids: list[int]) -> int:
    """Link «Lesson N» → «Homework N» where a lesson has no homework yet (imports, copies)."""
    if not unit_ids:
        return 0
    rows = (await db.execute(select(Lesson).where(Lesson.unit_id.in_(unit_ids)))).scalars().all()
    by_id = {le.id: le for le in rows}
    n = 0
    for lid, hid in pairs_by_title([(le.id, le.unit_id, le.title) for le in rows]).items():
        if by_id[lid].homework_id is None:
            by_id[lid].homework_id = hid
            n += 1
    return n


def is_task(btype: str) -> bool:
    """A block the student answers (as opposed to texts, pictures, audio)."""
    from app.content.blocks import REGISTRY

    return REGISTRY[btype].gradable or btype in ("writing", "speaking", "cards")


def as_given(a: Assignment, b: Block) -> Block:
    """The task as this assignment gives it. «Работа над ошибками» keeps only the questions the
    student got wrong: then it is a copy outside the session (nothing of it can be saved into the
    lesson), with `extra` for the student's page. Everything that shows or counts the answers of an
    assignment takes the task from here."""
    from app.content.blocks import only_items

    items = (a.block_items or {}).get(str(b.id))
    cut = only_items(b.type, b.content, b.answer_key or {}, items) if items else None
    if cut is None:
        return b
    copy = Block(id=b.id, page_id=b.page_id, position=b.position, type=b.type, version=b.version)
    copy.scoring = b.scoring
    copy.content, copy.answer_key, copy.extra = cut
    return copy


def picked(a: Assignment, blocks: list) -> list:
    """Homework of picked tasks: those tasks, and the texts / pictures / audio of their pages."""
    if not a.block_ids:
        return blocks
    chosen = set(a.block_ids)
    return [as_given(a, b) for b in blocks if b.id in chosen or not is_task(b.type)]


def main_lesson_ids(a: Assignment) -> list[int]:
    """The lesson of the assignment and the lessons taken in the same class after it."""
    ids = [a.lesson_id]
    for lid in a.extra_lesson_ids or []:
        if lid not in ids:
            ids.append(lid)
    return ids


def _staff_material(lesson: Lesson) -> bool:
    source = lesson.source or {}
    return bool(source.get("protected_paper") or source.get("teacher_reference"))


async def assignment_lesson_parts(db, a: Assignment) -> list[tuple[int, bool]]:
    """(lesson id, is homework) in the order of their pages: the lesson, the lessons taken in the
    same class (13.12.2026), then — on a live lesson or a homework picked from one — the linked
    homework of each of them."""
    primary = await db.get(Lesson, a.lesson_id)
    if primary is not None:
        source = primary.source or {}
        if source.get("teacher_reference"):
            return []
        if source.get("protected_paper"):
            return [(primary.id, False)] if a.mode == AssignmentMode.exam and not a.block_ids else []
    main = [a.lesson_id]
    for lid in main_lesson_ids(a)[1:]:
        lesson = await db.get(Lesson, lid)
        if lesson is not None and not _staff_material(lesson):
            main.append(lid)
    parts = [(lid, False) for lid in main]
    if a.mode == AssignmentMode.lesson or a.block_ids:
        for lid in main:
            le = await db.get(Lesson, lid)
            hid = le.homework_id if le is not None else None
            if hid and hid not in main and all(hid != x for x, _ in parts):
                candidate = await db.get(Lesson, hid)
                if candidate is not None and not _staff_material(candidate):
                    parts.append((hid, True))
    return parts


async def unit_lesson_ids(db, unit_id: int) -> list[int]:
    """The lessons a class takes with a whole unit, in order. Exam papers and teacher references are
    left out, and so is a homework linked to a lesson: its pages follow that lesson as «ДЗ · …»."""
    stmt = select(Lesson).where(Lesson.unit_id == unit_id).order_by(Lesson.position, Lesson.id)
    lessons = [le for le in (await db.execute(stmt)).scalars() if not _staff_material(le)]
    linked = {le.homework_id for le in lessons if le.homework_id != le.id}
    return [le.id for le in lessons if le.id not in linked]


async def assignment_title(db, a: Assignment) -> str:
    """«Lesson A + Lesson B» when several lessons are taken in one class; the unit's name when
    there are more than two, all of one unit."""
    if a.practice:  # tasks of many lessons, picked by the platform (app/learn/practice.py)
        return "Работа над ошибками"
    titles, units = [], set()
    for lid in main_lesson_ids(a):
        le = await db.get(Lesson, lid)
        if le is not None:
            titles.append(le.title)
            units.add(le.unit_id)
    if len(titles) > 2 and len(units) == 1:
        return (await db.get(Unit, units.pop())).title
    return " + ".join(titles)


async def assignment_lesson_ids(db, a: Assignment) -> list[int]:
    """The lessons whose pages the assignment shows (see assignment_lesson_parts)."""
    return [lid for lid, _ in await assignment_lesson_parts(db, a)]


async def assignment_pages(db, a: Assignment) -> list[tuple[Page, bool]]:
    """(page, is_homework) in the order students see them: the page index is the live «page».
    A homework of picked tasks keeps only the pages that hold one of them."""
    out: list[tuple[Page, bool]] = []
    for lid, homework in await assignment_lesson_parts(db, a):
        stmt = select(Page).where(Page.lesson_id == lid).order_by(Page.position, Page.id)
        out += [(p, homework) for p in (await db.execute(stmt)).scalars()]
    if a.block_ids and out:
        keep = set((await db.execute(select(Block.page_id).where(Block.id.in_(list(a.block_ids))))).scalars())
        out = [(p, hw) for p, hw in out if p.id in keep]
    return out


def page_title(p: Page, homework: bool, n: int) -> str:
    """Homework pages are marked «ДЗ · …» (`n`: the page's number within the homework)."""
    if not homework:
        return p.title
    return HW_PREFIX + (p.title or f"часть {n}")


async def carry_over(db, a: Assignment, student_id: int, t: Attempt | None) -> Attempt | None:
    """Homework assignment opened: copy what the student answered in this homework's pages on
    a live lesson into the blocks they have not answered here yet. Returns the attempt (created
    when there is something to copy); the caller commits."""
    if a.practice or a.mode != AssignmentMode.homework or (t is not None and t.submitted_at is not None):
        return t
    if a.block_ids:  # picked tasks: answers from a live lesson of this lesson (or one linked to it)
        main = main_lesson_ids(a)
        lessons = select(Lesson.id).where(Lesson.id.in_(main) | Lesson.homework_id.in_(main))
        blocks = select(Block.id).where(Block.id.in_(list(a.block_ids)), Block.type.in_(CARRY))
    else:
        lessons = select(Lesson.id).where(Lesson.homework_id == a.lesson_id)
        blocks = select(Block.id).where(
            Block.page_id.in_(select(Page.id).where(Page.lesson_id == a.lesson_id)), Block.type.in_(CARRY)
        )
    live_attempts = (
        select(Attempt.id)
        .join(Assignment, Assignment.id == Attempt.assignment_id)
        .where(
            Attempt.student_id == student_id,
            Assignment.mode == AssignmentMode.lesson,
            Assignment.lesson_id.in_(lessons),
        )
    )
    rows = (
        await db.execute(
            select(Answer)
            .where(Answer.attempt_id.in_(live_attempts), Answer.block_id.in_(blocks), Answer.item_key == "")
            .order_by(Answer.updated_at, Answer.id)
        )
    ).scalars()
    found = {r.block_id: r.value for r in rows if r.value}  # the latest live answer wins
    if not found:
        return t
    if t is None:
        t = Attempt(assignment_id=a.id, student_id=student_id)
        db.add(t)
        await db.flush()
    have = set((await db.execute(select(Answer.block_id).where(Answer.attempt_id == t.id))).scalars())
    for block_id, value in found.items():
        if block_id not in have:
            db.add(Answer(attempt_id=t.id, block_id=block_id, item_key="", value=value))
    return t

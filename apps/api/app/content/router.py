"""Courses → units → lessons → pages → blocks (staff side), assignments.

Access (README §4, §5):
  master  — every course, read/write;
  teacher — own courses read/write; courses the master opened to them read-only; library
            courses (in_library) read-only if they may author courses (User.can_author).
Anything else → 404.
"""

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app import reminders
from app.audit import audit
from app.auth.deps import DB, Staff
from app.content.blocks import BlockError, grade, validate_block
from app.content.homework import MAX_EXTRA_LESSONS, is_task
from app.content.transfer import remap_layout, remap_source
from app.learn.outcomes import Outcome, outcomes
from app.models import (
    Answer,
    Assignment,
    AssignmentMode,
    Attempt,
    Block,
    Course,
    Group,
    GroupMember,
    Lesson,
    Material,
    Page,
    Role,
    StudentProfile,
    Unit,
    User,
)
from app.people.scope import may_author, not_found, scope_assignments, scope_courses, scope_materials

router = APIRouter(tags=["content"])


# ── access helpers ───────────────────────────────────────────────────────


def can_write(user: User, c: Course) -> bool:
    return user.role == Role.master or c.owner_id == user.id


async def course_for(db, user: User, course_id: int, write: bool = False) -> Course:
    c = await db.scalar(scope_courses(select(Course).where(Course.id == course_id), user))
    if c is None:
        raise not_found()
    if write and not can_write(user, c):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "read_only_library_course")
    return c


async def unit_for(db, user, unit_id: int, write=False) -> tuple[Unit, Course]:
    u = await db.get(Unit, unit_id)
    if u is None:
        raise not_found()
    return u, await course_for(db, user, u.course_id, write)


async def lesson_for(db, user, lesson_id: int, write=False) -> tuple[Lesson, Course]:
    le = await db.get(Lesson, lesson_id)
    if le is None:
        raise not_found()
    _, c = await unit_for(db, user, le.unit_id, write)
    return le, c


async def page_for(db, user, page_id: int, write=False) -> tuple[Page, Course]:
    p = await db.get(Page, page_id)
    if p is None:
        raise not_found()
    _, c = await lesson_for(db, user, p.lesson_id, write)
    return p, c


async def block_for(db, user, block_id: int, write=False) -> tuple[Block, Course]:
    b = await db.get(Block, block_id)
    if b is None:
        raise not_found()
    _, c = await page_for(db, user, b.page_id, write)
    return b, c


async def _next_pos(db, col, where) -> int:
    return ((await db.execute(select(func.max(col)).where(where))).scalar() or 0) + 1


def bad_block(e: BlockError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"invalid_block: {e}")


# ── schemas ──────────────────────────────────────────────────────────────


class CourseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    exam_code: str | None = None
    in_library: bool = False
    theme: dict = {}


class CoursePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    exam_code: str | None = None
    in_library: bool | None = None
    theme: dict | None = None


class LessonBrief(BaseModel):
    id: int
    title: str
    position: int
    imported: bool = False
    reviewed: bool = True
    flags: int = 0
    homework_id: int | None = None  # the lesson's own homework (app/content/homework.py)


def lesson_brief(le: Lesson) -> "LessonBrief":
    src = le.source or {}
    return LessonBrief(
        id=le.id,
        title=le.title,
        position=le.position,
        imported=bool(src.get("sha256")),
        reviewed=bool(src.get("reviewed", True)),
        flags=len(src.get("flags") or {}),
        homework_id=le.homework_id,
    )


class UnitOut(BaseModel):
    id: int
    title: str
    position: int
    section: str = ""
    lessons: list[LessonBrief] = []


def unit_out(u: Unit, lessons: list[LessonBrief] | None = None) -> UnitOut:
    return UnitOut(id=u.id, title=u.title, position=u.position, section=u.section, lessons=lessons or [])


class CourseOut(BaseModel):
    id: int
    title: str
    exam_code: str | None
    owner_id: int
    in_library: bool
    theme: dict
    editable: bool
    units: list[UnitOut] | None = None


class TitleIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class TitlePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    position: int | None = None


class UnitPatch(TitlePatch):
    section: str | None = Field(default=None, max_length=100)  # "" or null — no section


class LessonPatch(TitlePatch):
    reviewed: bool | None = None  # imported lessons: the teacher confirmed the import
    homework_id: int | None = None  # a lesson of the same course; null — no homework


class BlockIn(BaseModel):
    type: str
    content: dict = {}
    answer_key: dict = {}
    position: int | None = None


class BlockPatch(BaseModel):
    content: dict | None = None
    answer_key: dict | None = None


class BlockOut(BaseModel):
    id: int
    type: str
    position: int
    content: dict
    answer_key: dict


class PageIn(BaseModel):
    title: str = ""
    layout: dict = {}


class PagePatch(BaseModel):
    title: str | None = None
    layout: dict | None = None
    position: int | None = None


class PageOut(BaseModel):
    id: int
    title: str
    position: int
    layout: dict
    blocks: list[BlockOut] = []


class LessonOut(BaseModel):
    id: int
    title: str
    unit_id: int
    course_id: int
    course_title: str
    editable: bool
    theme: dict
    pages: list[PageOut]
    source: dict = {}  # import info: file, reviewed, flags per block, source text per page
    homework_id: int | None = None  # the lesson's own homework (app/content/homework.py)


class ReorderIn(BaseModel):
    block_ids: list[int]


def course_out(c: Course, user: User, units=None) -> CourseOut:
    return CourseOut(
        id=c.id,
        title=c.title,
        exam_code=c.exam_code,
        owner_id=c.owner_id,
        in_library=c.in_library,
        theme=c.theme or {},
        editable=can_write(user, c),
        units=units,
    )


def block_out(b: Block) -> BlockOut:
    return BlockOut(id=b.id, type=b.type, position=b.position, content=b.content, answer_key=b.answer_key)


# ── courses ──────────────────────────────────────────────────────────────


@router.get("/courses", response_model=list[CourseOut])
async def list_courses(db: DB, user: Staff):
    stmt = scope_courses(select(Course).order_by(Course.title), user)
    return [course_out(c, user) for c in (await db.execute(stmt)).scalars()]


def _author(user: User) -> None:
    if not may_author(user):  # a hired teacher works with the courses opened to them
        raise HTTPException(status.HTTP_403_FORBIDDEN, "courses_by_master")


@router.post("/courses", response_model=CourseOut, status_code=201)
async def create_course(data: CourseIn, db: DB, user: Staff):
    _author(user)
    in_library = data.in_library and user.role == Role.master  # only master publishes to the library
    c = Course(
        owner_id=user.id, title=data.title, exam_code=data.exam_code, in_library=in_library, theme=data.theme
    )
    db.add(c)
    await db.commit()
    return course_out(c, user, units=[])


@router.get("/courses/{course_id}", response_model=CourseOut)
async def get_course(course_id: int, db: DB, user: Staff):
    c = await course_for(db, user, course_id)
    units = (
        await db.execute(select(Unit).where(Unit.course_id == c.id).order_by(Unit.position, Unit.id))
    ).scalars()
    units = list(units)
    lessons = (
        (
            await db.execute(
                select(Lesson)
                .where(Lesson.unit_id.in_([u.id for u in units]))
                .order_by(Lesson.position, Lesson.id)
            )
        )
        .scalars()
        .all()
        if units
        else []
    )
    by_unit: dict[int, list[LessonBrief]] = {}
    for le in lessons:
        by_unit.setdefault(le.unit_id, []).append(lesson_brief(le))
    out = [unit_out(u, by_unit.get(u.id)) for u in units]
    return course_out(c, user, units=out)


@router.patch("/courses/{course_id}", response_model=CourseOut)
async def update_course(course_id: int, data: CoursePatch, db: DB, user: Staff):
    c = await course_for(db, user, course_id, write=True)
    f = data.model_dump(exclude_unset=True)
    if "in_library" in f and user.role != Role.master:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only_master_publishes")
    if "in_library" in f and f["in_library"] != c.in_library:
        audit(db, user, "library_published" if f["in_library"] else "library_removed", "course", c.id)
    for k, v in f.items():
        setattr(c, k, v)
    await db.commit()
    return course_out(c, user)


class CopyIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)


@router.post("/courses/{course_id}/copy", response_model=CourseOut, status_code=201)
async def copy_course(course_id: int, data: CopyIn, db: DB, user: Staff):
    """Copy a (library) course into the user's own courses to edit freely (stage 6.4)."""
    _author(user)
    src = await course_for(db, user, course_id)
    c = Course(
        owner_id=user.id,
        title=data.title or f"{src.title} (копия)",
        exam_code=src.exam_code,
        in_library=False,
        theme=dict(src.theme or {}),
    )
    db.add(c)
    units = (await db.execute(select(Unit).where(Unit.course_id == src.id))).scalars().all()
    await db.flush()
    new_units = {
        u.id: Unit(course_id=c.id, title=u.title, position=u.position, section=u.section) for u in units
    }
    db.add_all(new_units.values())
    await db.flush()
    lessons = (
        (await db.execute(select(Lesson).where(Lesson.unit_id.in_(list(new_units))))).scalars().all()
        if units
        else []
    )
    new_lessons = {
        le.id: Lesson(unit_id=new_units[le.unit_id].id, title=le.title, position=le.position)
        for le in lessons
    }
    db.add_all(new_lessons.values())
    await db.flush()
    pages = (
        (await db.execute(select(Page).where(Page.lesson_id.in_(list(new_lessons))))).scalars().all()
        if lessons
        else []
    )
    new_pages = {
        p.id: Page(
            lesson_id=new_lessons[p.lesson_id].id,
            position=p.position,
            title=p.title,
            layout=dict(p.layout or {}),
        )
        for p in pages
    }
    db.add_all(new_pages.values())
    await db.flush()
    blocks = (
        (await db.execute(select(Block).where(Block.page_id.in_(list(new_pages))))).scalars().all()
        if pages
        else []
    )
    new_blocks = {
        b.id: Block(
            page_id=new_pages[b.page_id].id,
            position=b.position,
            type=b.type,
            version=b.version,
            content=b.content,
            answer_key=b.answer_key,
            scoring=b.scoring,
        )
        for b in blocks
    }
    db.add_all(new_blocks.values())
    await db.flush()
    # Import info and page columns are keyed by block / page id: remap them to the copies.
    block_ids = {old: b.id for old, b in new_blocks.items()}
    page_ids = {old: p.id for old, p in new_pages.items()}
    for p in new_pages.values():
        p.layout = remap_layout(p.layout, block_ids)
    for le in lessons:
        new_lessons[le.id].source = remap_source(le.source, page_ids, block_ids)
        if le.homework_id in new_lessons:
            new_lessons[le.id].homework_id = new_lessons[le.homework_id].id
    audit(db, user, "course_copied", "course", c.id, source_course=src.id, lessons=len(lessons))
    await db.commit()
    return course_out(c, user)


@router.delete("/courses/{course_id}", status_code=204)
async def delete_course(course_id: int, db: DB, user: Staff):
    c = await course_for(db, user, course_id, write=True)
    audit(db, user, "course_deleted", "course", c.id, title=c.title)
    await db.delete(c)
    await db.commit()


# ── units / lessons ──────────────────────────────────────────────────────


@router.post("/courses/{course_id}/units", response_model=UnitOut, status_code=201)
async def create_unit(course_id: int, data: TitleIn, db: DB, user: Staff):
    c = await course_for(db, user, course_id, write=True)
    u = Unit(
        course_id=c.id, title=data.title, position=await _next_pos(db, Unit.position, Unit.course_id == c.id)
    )
    db.add(u)
    await db.commit()
    return unit_out(u)


@router.patch("/units/{unit_id}", response_model=UnitOut)
async def update_unit(unit_id: int, data: UnitPatch, db: DB, user: Staff):
    u, _ = await unit_for(db, user, unit_id, write=True)
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(u, k, (v or "").strip() if k == "section" else v)
    await db.commit()
    return unit_out(u)


@router.delete("/units/{unit_id}", status_code=204)
async def delete_unit(unit_id: int, db: DB, user: Staff):
    u, _ = await unit_for(db, user, unit_id, write=True)
    await db.delete(u)
    await db.commit()


@router.post("/units/{unit_id}/lessons", response_model=LessonBrief, status_code=201)
async def create_lesson(unit_id: int, data: TitleIn, db: DB, user: Staff):
    u, _ = await unit_for(db, user, unit_id, write=True)
    le = Lesson(
        unit_id=u.id, title=data.title, position=await _next_pos(db, Lesson.position, Lesson.unit_id == u.id)
    )
    db.add(le)
    await db.flush()
    db.add(Page(lesson_id=le.id, position=1, title="", layout={"preset": "single"}))
    await db.commit()
    return lesson_brief(le)


async def _lesson_out(db, user, le: Lesson, c: Course) -> LessonOut:
    pages = (
        (await db.execute(select(Page).where(Page.lesson_id == le.id).order_by(Page.position, Page.id)))
        .scalars()
        .all()
    )
    blocks = (
        (
            await db.execute(
                select(Block)
                .where(Block.page_id.in_([p.id for p in pages]))
                .order_by(Block.position, Block.id)
            )
        )
        .scalars()
        .all()
        if pages
        else []
    )
    by_page: dict[int, list[BlockOut]] = {}
    for b in blocks:
        by_page.setdefault(b.page_id, []).append(block_out(b))
    return LessonOut(
        id=le.id,
        title=le.title,
        unit_id=le.unit_id,
        course_id=c.id,
        course_title=c.title,
        editable=can_write(user, c),
        theme=c.theme or {},
        source=le.source or {},
        homework_id=le.homework_id,
        pages=[
            PageOut(
                id=p.id,
                title=p.title,
                position=p.position,
                layout=p.layout or {},
                blocks=by_page.get(p.id, []),
            )
            for p in pages
        ],
    )


@router.get("/lessons/{lesson_id}", response_model=LessonOut)
async def get_lesson(lesson_id: int, db: DB, user: Staff):
    le, c = await lesson_for(db, user, lesson_id)
    return await _lesson_out(db, user, le, c)


@router.patch("/lessons/{lesson_id}", response_model=LessonBrief)
async def update_lesson(lesson_id: int, data: LessonPatch, db: DB, user: Staff):
    le, c = await lesson_for(db, user, lesson_id, write=True)
    f = data.model_dump(exclude_unset=True)
    if f.get("homework_id") is not None:
        hw, hc = await lesson_for(db, user, f["homework_id"])
        if hc.id != c.id or hw.id == le.id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_homework")
    if "reviewed" in f:
        le.source = {**(le.source or {}), "reviewed": bool(f.pop("reviewed"))}
    for k, v in f.items():
        setattr(le, k, v)
    await db.commit()
    return lesson_brief(le)


async def _clear_flag(db, b: Block) -> None:
    """Editing, converting or deleting a flagged block resolves its import flag."""
    page = await db.get(Page, b.page_id)
    le = await db.get(Lesson, page.lesson_id)
    src = le.source or {}
    if str(b.id) in (src.get("flags") or {}):
        le.source = {**src, "flags": {k: v for k, v in src["flags"].items() if k != str(b.id)}}


@router.delete("/lessons/{lesson_id}", status_code=204)
async def delete_lesson(lesson_id: int, db: DB, user: Staff):
    le, _ = await lesson_for(db, user, lesson_id, write=True)
    await db.delete(le)
    await db.commit()


# ── pages / blocks ───────────────────────────────────────────────────────


@router.post("/lessons/{lesson_id}/pages", response_model=PageOut, status_code=201)
async def create_page(lesson_id: int, data: PageIn, db: DB, user: Staff):
    le, _ = await lesson_for(db, user, lesson_id, write=True)
    p = Page(
        lesson_id=le.id,
        title=data.title,
        layout=data.layout or {"preset": "single"},
        position=await _next_pos(db, Page.position, Page.lesson_id == le.id),
    )
    db.add(p)
    await db.commit()
    return PageOut(id=p.id, title=p.title, position=p.position, layout=p.layout)


@router.patch("/pages/{page_id}", response_model=PageOut)
async def update_page(page_id: int, data: PagePatch, db: DB, user: Staff):
    p, _ = await page_for(db, user, page_id, write=True)
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    await db.commit()
    return PageOut(id=p.id, title=p.title, position=p.position, layout=p.layout or {})


@router.delete("/pages/{page_id}", status_code=204)
async def delete_page(page_id: int, db: DB, user: Staff):
    p, _ = await page_for(db, user, page_id, write=True)
    left = (await db.execute(select(func.count()).where(Page.lesson_id == p.lesson_id))).scalar()
    if left <= 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "last_page")
    await db.delete(p)
    await db.commit()


@router.post("/pages/{page_id}/blocks", response_model=BlockOut, status_code=201)
async def create_block(page_id: int, data: BlockIn, db: DB, user: Staff):
    p, _ = await page_for(db, user, page_id, write=True)
    try:
        content, key = validate_block(data.type, data.content, data.answer_key)
    except BlockError as e:
        raise bad_block(e) from None
    b = Block(
        page_id=p.id,
        type=data.type,
        content=content,
        answer_key=key,
        position=data.position or await _next_pos(db, Block.position, Block.page_id == p.id),
    )
    db.add(b)
    await db.commit()
    return block_out(b)


@router.patch("/blocks/{block_id}", response_model=BlockOut)
async def update_block(block_id: int, data: BlockPatch, db: DB, user: Staff):
    b, _ = await block_for(db, user, block_id, write=True)
    content = data.content if data.content is not None else b.content
    key = data.answer_key if data.answer_key is not None else b.answer_key
    try:
        b.content, b.answer_key = validate_block(b.type, content, key)
    except BlockError as e:
        raise bad_block(e) from None
    await _clear_flag(db, b)
    await db.commit()
    return block_out(b)


class ConvertIn(BaseModel):
    type: str
    content: dict = {}
    answer_key: dict = {}


@router.post("/blocks/{block_id}/convert", response_model=BlockOut)
async def convert_block(block_id: int, data: ConvertIn, db: DB, user: Staff):
    """Turn a block into another type in place (e.g. imported text → gap_fill)."""
    b, _ = await block_for(db, user, block_id, write=True)
    try:
        b.content, b.answer_key = validate_block(data.type, data.content, data.answer_key)
    except BlockError as e:
        raise bad_block(e) from None
    b.type = data.type
    await _clear_flag(db, b)
    await db.commit()
    return block_out(b)


@router.delete("/blocks/{block_id}", status_code=204)
async def delete_block(block_id: int, db: DB, user: Staff):
    b, _ = await block_for(db, user, block_id, write=True)
    await _clear_flag(db, b)
    await db.delete(b)
    await db.commit()


@router.post("/pages/{page_id}/reorder", response_model=list[BlockOut])
async def reorder_blocks(page_id: int, data: ReorderIn, db: DB, user: Staff):
    p, _ = await page_for(db, user, page_id, write=True)
    blocks = {b.id: b for b in (await db.execute(select(Block).where(Block.page_id == p.id))).scalars()}
    if set(data.block_ids) != set(blocks):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "block_ids_must_match_page")
    for i, bid in enumerate(data.block_ids, start=1):
        blocks[bid].position = i
    await db.commit()
    return [block_out(blocks[i]) for i in data.block_ids]


@router.post("/blocks/{block_id}/check")
async def check_block(block_id: int, value: dict, db: DB, user: Staff):
    """Teacher preview: grade a value against the block's key."""
    b, _ = await block_for(db, user, block_id)
    g = grade(b.type, b.content, b.answer_key, value)
    return {"points": g.points, "max_points": g.max_points, "items": g.items, "auto": g.auto}


# ── assignments ──────────────────────────────────────────────────────────


class AssignIn(BaseModel):
    mode: AssignmentMode = AssignmentMode.homework
    group_id: int | None = None
    student_id: int | None = None
    due_at: datetime | None = None
    show_results: str = Field(default="immediately", pattern="^(immediately|after_review)$")
    hide_scripts: bool = False
    # homework of picked tasks (ticks in the live lesson panel): tasks of the lesson or its homework
    block_ids: list[int] | None = Field(default=None, max_length=500)
    # more lessons taken in the same class (13.12.2026): their pages follow this lesson's
    extra_lesson_ids: list[int] | None = Field(default=None, max_length=MAX_EXTRA_LESSONS)
    # materials of the bank to go with the homework (16.12.2026)
    material_ids: list[int] | None = Field(default=None, max_length=20)


class AssignmentOut(BaseModel):
    id: int
    lesson_id: int
    mode: AssignmentMode
    group_id: int | None
    student_id: int | None
    target: str
    due_at: datetime | None
    show_results: str
    hide_scripts: bool = False
    created_at: datetime
    submitted: int = 0
    total: int = 0
    tasks: int | None = None  # homework of picked tasks: how many
    material_ids: list[int] = []  # materials of the bank attached to it


async def _check_materials(db, user: User, ids: list[int] | None, had=()) -> list[int] | None:
    """Existing materials the teacher may give (or that are attached already), each once, in the
    given order; None when there are none."""
    if not ids:
        return None
    out: list[int] = []
    for mid in ids:
        if mid not in out:
            stmt = select(Material.id).where(Material.id == mid)
            if await db.scalar(stmt if mid in had else scope_materials(stmt, user)) is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_material")
            out.append(mid)
    return out


async def _visible_group(db, user, gid) -> Group:
    g = await db.get(Group, gid)
    if g is None or (user.role != Role.master and g.teacher_id != user.id):
        raise not_found()
    return g


async def _visible_student(db, user, sid) -> User:
    row = (
        await db.execute(
            select(User, StudentProfile)
            .join(StudentProfile, StudentProfile.user_id == User.id)
            .where(User.id == sid)
        )
    ).first()
    if row is None or (user.role != Role.master and row[1].teacher_id != user.id):
        raise not_found()
    if not row[0].is_active:  # archived: no new lessons, classes or recordings
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "student_archived")
    return row[0]


async def assignment_students(db, a: Assignment) -> list[User]:
    if a.student_id:
        u = await db.get(User, a.student_id)
        return [u] if u else []
    rows = await db.execute(
        select(User)
        .join(GroupMember, GroupMember.student_id == User.id)
        .where(GroupMember.group_id == a.group_id)
        .order_by(User.full_name)
    )
    return list(rows.scalars())


async def _assignment_out(db, a: Assignment) -> AssignmentOut:
    if a.student_id:
        t = await db.get(User, a.student_id)
        target = t.full_name if t else "?"
    else:
        g = await db.get(Group, a.group_id)
        target = f"группа «{g.name}»" if g else "?"
    students = await assignment_students(db, a)
    submitted = (
        await db.execute(
            select(func.count())
            .select_from(Attempt)
            .where(Attempt.assignment_id == a.id, Attempt.submitted_at.is_not(None))
        )
    ).scalar()
    return AssignmentOut(
        id=a.id,
        lesson_id=a.lesson_id,
        mode=a.mode,
        group_id=a.group_id,
        student_id=a.student_id,
        target=target,
        due_at=a.due_at,
        show_results=a.show_results,
        hide_scripts=bool(a.hide_scripts),
        tasks=len(a.block_ids) if a.block_ids else None,
        material_ids=list(a.material_ids or []),
        created_at=a.created_at,
        submitted=submitted or 0,
        total=len(students),
    )


async def assignment_for_staff(db, user, assignment_id: int) -> Assignment:
    # no check of the course: what was given stays workable after the course is closed to the teacher
    a = await db.scalar(scope_assignments(select(Assignment).where(Assignment.id == assignment_id), user))
    if a is None:
        raise not_found()
    return a


@router.post("/lessons/{lesson_id}/assignments", response_model=AssignmentOut, status_code=201)
async def assign_lesson(lesson_id: int, data: AssignIn, db: DB, user: Staff):
    le, _ = await lesson_for(db, user, lesson_id)
    source = le.source or {}
    if source.get("teacher_reference"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "teacher_reference")
    if source.get("protected_paper"):
        if data.block_ids or data.extra_lesson_ids:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "assign_whole_paper")
        data = data.model_copy(update={
            "mode": AssignmentMode.exam, "hide_scripts": True, "show_results": "immediately"
        })
    if (data.group_id is None) == (data.student_id is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "group_or_student")
    if data.group_id is not None:
        await _visible_group(db, user, data.group_id)
    else:
        await _visible_student(db, user, data.student_id)
    extra: list[int] = []
    for lid in data.extra_lesson_ids or []:
        if lid != le.id and lid not in extra:
            additional, _ = await lesson_for(db, user, lid)
            if (additional.source or {}).get("protected_paper") or (additional.source or {}).get(
                "teacher_reference"
            ):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "assign_whole_paper")
            extra.append(lid)
    block_ids = None
    if data.block_ids:
        if data.mode != AssignmentMode.homework:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "picked_tasks_are_homework")
        lessons = [le.id, *extra]
        for lid in list(lessons):
            linked = await db.get(Lesson, lid)
            if linked is not None and linked.homework_id and linked.homework_id not in lessons:
                lessons.append(linked.homework_id)
        rows = (
            await db.execute(
                select(Block.id, Block.type)
                .join(Page, Page.id == Block.page_id)
                .where(Block.id.in_(data.block_ids), Page.lesson_id.in_(lessons))
            )
        ).all()
        found = {bid for bid, btype in rows if is_task(btype)}
        if found != set(data.block_ids):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_tasks")
        block_ids = list(dict.fromkeys(data.block_ids))
    a = Assignment(
        lesson_id=le.id,
        extra_lesson_ids=extra or None,
        material_ids=await _check_materials(db, user, data.material_ids),
        block_ids=block_ids,
        assigned_by=user.id,
        mode=data.mode,
        group_id=data.group_id,
        student_id=data.student_id,
        due_at=data.due_at,
        show_results=data.show_results,
        hide_scripts=data.hide_scripts,
    )
    db.add(a)
    await db.flush()
    audit(db, user, "assigned", "assignment", a.id, lesson=le.id, mode=data.mode.value)
    await reminders.homework_given(db, a, user)
    await db.commit()
    return await _assignment_out(db, a)


@router.get("/lessons/{lesson_id}/assignments", response_model=list[AssignmentOut])
async def list_assignments(lesson_id: int, db: DB, user: Staff):
    le, _ = await lesson_for(db, user, lesson_id)
    stmt = (
        select(Assignment)
        .where(Assignment.lesson_id == le.id, Assignment.practice.is_(False))
        .order_by(Assignment.created_at.desc())
    )
    stmt = scope_assignments(stmt, user)
    return [await _assignment_out(db, a) for a in (await db.execute(stmt)).scalars()]


class AssignPatch(BaseModel):
    due_at: datetime | None = None  # null removes the deadline
    material_ids: list[int] | None = Field(default=None, max_length=20)  # [] — none


@router.patch("/assignments/{assignment_id}", response_model=AssignmentOut)
async def update_assignment(assignment_id: int, data: AssignPatch, db: DB, user: Staff):
    """Change a homework's deadline (13.12.2026) or its attached materials (16.12.2026)."""
    a = await assignment_for_staff(db, user, assignment_id)
    if "due_at" in data.model_fields_set:
        a.due_at = data.due_at
        audit(db, user, "assignment_updated", "assignment", a.id, due_at=str(data.due_at))
    if "material_ids" in data.model_fields_set:
        a.material_ids = await _check_materials(db, user, data.material_ids, a.material_ids or ())
        audit(db, user, "assignment_materials", "assignment", a.id, materials=a.material_ids or [])
    await db.commit()
    return await _assignment_out(db, a)


@router.delete("/assignments/{assignment_id}", status_code=204)
async def delete_assignment(assignment_id: int, db: DB, user: Staff):
    a = await assignment_for_staff(db, user, assignment_id)
    audit(db, user, "assignment_deleted", "assignment", a.id, lesson=a.lesson_id)
    await db.delete(a)
    await db.commit()


class StudentResult(BaseModel):
    student_id: int
    full_name: str
    status: str  # not_started | in_progress | submitted
    score: float | None
    max_score: float | None
    submitted_at: datetime | None
    outcome: Outcome | None = None  # handed in: right / wrong / not attempted
    blocks: dict[int, dict] = {}  # block_id -> {points, max_points, items}


@router.get("/assignments/{assignment_id}/results", response_model=list[StudentResult])
async def assignment_results(assignment_id: int, db: DB, user: Staff):
    a = await assignment_for_staff(db, user, assignment_id)
    students = await assignment_students(db, a)
    attempts = {
        t.student_id: t
        for t in (await db.execute(select(Attempt).where(Attempt.assignment_id == a.id))).scalars()
    }
    answers: dict[int, list[Answer]] = {}
    if attempts:
        for ans in (
            await db.execute(select(Answer).where(Answer.attempt_id.in_([t.id for t in attempts.values()])))
        ).scalars():
            answers.setdefault(ans.attempt_id, []).append(ans)
    counts = await outcomes(db, [t.id for t in attempts.values() if t.submitted_at])
    out = []
    for s in students:
        t = attempts.get(s.id)
        st = "not_started" if t is None else ("submitted" if t.submitted_at else "in_progress")
        blocks = {}
        if t:
            for ans in answers.get(t.id, []):
                blocks[ans.block_id] = {
                    "points": ans.points,
                    "is_correct": ans.is_correct,
                    "value": ans.value,
                }
        out.append(
            StudentResult(
                student_id=s.id,
                full_name=s.full_name,
                status=st,
                score=t.score if t else None,
                max_score=t.max_score if t else None,
                submitted_at=t.submitted_at if t else None,
                outcome=counts.get(t.id) if t else None,
                blocks=blocks,
            )
        )
    return out

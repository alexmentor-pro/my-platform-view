"""Student side: my assignments, doing a lesson, autosave, submit.

All endpoints go through ActiveStudent (access period checked on the server).
Live students see solutions for their own submitted tasks or when the teacher reveals them.
"""

from datetime import UTC, date, datetime

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import or_, select, update

from app.access.router import ActiveStudent
from app.auth.deps import DB
from app.content.blocks import (
    REGISTRY,
    grade,
    is_complete,
    is_visible_to_student,
    quiz_review,
    student_view,
)
from app.content.evidence import auto_marks
from app.content.homework import (
    as_given,
    assignment_lesson_ids,
    assignment_pages,
    assignment_title,
    carry_over,
    is_task,
    page_title,
    picked,
)
from app.core.ege import EXAM_DATE
from app.live.bus import get_bus, safe_publish, state_key, teacher_channel
from app.live.notes import check_rev, follow_spotlight, marks_of, set_value
from app.models import (
    Answer,
    Assignment,
    AssignmentMode,
    Attempt,
    Block,
    Course,
    GroupMember,
    Lesson,
    Page,
    Review,
    StudentProfile,
    Unit,
    User,
)
from app.people.avatars import avatar_url
from app.people.scope import not_found
from app.vocab import hooks as vocab_hooks

router = APIRouter(prefix="/my", tags=["student"])

ANSWERABLE = {"gap_fill", "choice", "matching", "short_answer", "writing", "speaking", "cards"}


async def my_assignments_stmt(db, user: User):
    groups = select(GroupMember.group_id).where(GroupMember.student_id == user.id)
    return select(Assignment).where(or_(Assignment.student_id == user.id, Assignment.group_id.in_(groups)))


async def assignment_for_student(db, user: User, assignment_id: int) -> Assignment:
    stmt = (await my_assignments_stmt(db, user)).where(Assignment.id == assignment_id)
    a = (await db.execute(stmt)).scalar_one_or_none()
    if a is None:
        raise not_found()
    return a


async def my_attempt(db, a: Assignment, user: User, create: bool = False) -> Attempt | None:
    if create and a.mode != AssignmentMode.exam:
        # Serialize first autosave, upload and hand-in even before an attempt exists.
        if db.get_bind().dialect.name == "sqlite":
            await db.execute(
                update(Attempt)
                .where(Attempt.student_id == user.id, Attempt.assignment_id == a.id)
                .values(student_id=user.id)
            )
        else:
            await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    t = (
        await db.execute(select(Attempt).where(Attempt.assignment_id == a.id, Attempt.student_id == user.id))
    ).scalar_one_or_none()
    if t is None and create:
        t = Attempt(assignment_id=a.id, student_id=user.id)
        db.add(t)
        await db.flush()
    return t


def reveal(a: Assignment) -> bool:
    return a.show_results == "immediately" and a.mode != AssignmentMode.lesson


def checks_tasks(a: Assignment) -> bool:
    """One task may be handed in and checked apart from the rest: on a live lesson, and in a homework
    whose results are shown at once (28.12.2026). Where the teacher checks first, only the whole work."""
    return a.mode == AssignmentMode.lesson or (a.mode == AssignmentMode.homework and reveal(a))


def nobody_checks(b: Block) -> bool:
    """A written or spoken task without the AI check and without the teacher's: no result to wait for."""
    return (
        b.type in ("writing", "speaking")
        and b.content.get("ai_feedback", True) is False
        and not b.content.get("teacher_feedback", False)
    )


def optional_page(a: Assignment, page: Page) -> bool:
    # Tests always keep normal assessment rules, even if copied from a lesson.
    return a.mode != AssignmentMode.exam and (page.layout or {}).get("optional_practice") is True


async def result_visible(db, a: Assignment, t: Attempt | None, block_id: int) -> bool:
    """May the student see the check of this block (and its explanations)? After handing in the
    whole work with results shown at once, after handing in this task alone (a live lesson, a
    homework), or when the teacher shows the answers to the class."""
    if t is None:
        return False
    page = await db.scalar(select(Page).join(Block, Block.page_id == Page.id).where(Block.id == block_id))
    if page and optional_page(a, page):
        if a.mode != AssignmentMode.lesson and not reveal(a):
            return False
    elif whole_work_submitted(a, t) and reveal(a):
        return True
    elif a.mode == AssignmentMode.lesson and (await get_bus().get_state(state_key(a.id))).get("reveal"):
        return True
    handed_in = await db.scalar(
        select(Answer.id).where(
            Answer.attempt_id == t.id, Answer.block_id == block_id, Answer.submitted_at.is_not(None)
        )
    )
    return handed_in is not None


def page_notes(blocks: list[Block]) -> dict[int, list[tuple[str, str]]]:
    """Highlights of the texts on each page: (quote, note). In tasks 30–36 the importer put the
    explanation of every gap there: quote «(30) ＿＿＿＿», note «4) said. A bare that-clause follows.»"""
    out: dict[int, list[tuple[str, str]]] = {}
    for b in blocks:
        if b.type == "text":
            for h in (b.answer_key or {}).get("highlights") or []:
                if h.get("quote") and h.get("note"):
                    out.setdefault(b.page_id, []).append((h["quote"], h["note"]))
    return out


def choice_notes(b: Block, notes: list[tuple[str, str]]) -> dict[str, str]:
    """Ready explanations of a choice block's questions: the note whose quote marks gap «(id)»."""
    out: dict[str, str] = {}
    for it in (b.content or {}).get("items", []):
        # the gap number is the id after import («30»), the prompt after an edit in the editor (id q1)
        refs = {f"({it['id']})"} | (
            {f"({it['prompt'].strip()})"} if it.get("prompt", "").strip().isdigit() else set()
        )
        note = next((n for q, n in notes if any(r in q for r in refs)), None)
        if note:
            out[it["id"]] = note
    own = (b.answer_key or {}).get("explanations") or {}
    return {**out, **{k: v for k, v in own.items() if v.strip()}}  # the teacher's own text wins


EVIDENCE_MAX = 400  # characters in one quote


def _clean_evidence(b: Block, ev) -> dict[str, str]:
    """Evidence quotes {question id: quote}: only the block's own questions, trimmed, not empty."""
    if not isinstance(ev, dict) or b.type != "choice":
        return {}
    ids = {it["id"] for it in (b.content or {}).get("items", [])}
    out = {}
    for q, quote in ev.items():
        text = " ".join(str(quote or "").split())[:EVIDENCE_MAX]
        if q in ids and text:
            out[q] = text
    return out


def _clean_doubts(b: Block, dv) -> dict[str, list]:
    """«?» on a live lesson (16.12.2026): {question: the options the student hesitates between} —
    option indexes in a choice task, right-hand ids in matching; only the block's own, at most 4."""
    if not isinstance(dv, dict):
        return {}
    c = b.content or {}
    out: dict[str, list] = {}
    if b.type == "choice":
        sizes = {it["id"]: len(it.get("options", [])) for it in c.get("items", [])}
        for q, opts in dv.items():
            if q in sizes and isinstance(opts, list):
                keep = sorted({o for o in opts if isinstance(o, int) and 0 <= o < sizes[q]})[:4]
                if keep:
                    out[q] = keep
    elif b.type == "matching":
        lefts = {x["id"] for x in c.get("left", [])}
        rights = {x["id"] for x in c.get("right", [])}
        for q, opts in dv.items():
            if q in lefts and isinstance(opts, list):
                keep = list(dict.fromkeys(o for o in opts if o in rights))[:4]
                if keep:
                    out[q] = keep
    return out


async def _attached_materials(db, a: Assignment) -> list[dict]:
    from app.models import Material

    out = []
    for mid in a.material_ids or []:
        m = await db.get(Material, mid)
        if m is not None:
            out.append({"id": m.id, "title": m.topic or m.title, "kind": m.kind})
    return out


def whole_work_submitted(a: Assignment, t: Attempt | None) -> bool:
    # An old whole-lesson hand-in must not strand a student in a running lesson.
    return bool(t and t.submitted_at and (a.mode != AssignmentMode.lesson or a.ended_at))


async def editable_attempt(db, a: Assignment, user: User, *, optional=False) -> Attempt:
    if a.mode == AssignmentMode.lesson and (
        a.ended_at is not None or (await get_bus().get_state(state_key(a.id)))["locked"]
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "locked")
    t = await my_attempt(db, a, user, create=True)
    if optional:
        return t
    if whole_work_submitted(a, t):
        raise HTTPException(status.HTTP_409_CONFLICT, "already_submitted")
    if t.submitted_at:  # legacy whole-lesson hand-in, resumed by the student
        t.submitted_at = t.score = t.max_score = None
    return t


def scripts_hidden(a: Assignment, live: dict | None) -> bool:
    """Audioscripts are hidden if the assignment says so; in a live lesson the teacher's
    show / hide button (state "scripts_hidden") overrides that."""
    if live and "scripts_hidden" in live:
        return bool(live["scripts_hidden"])
    # a live lesson starts with them hidden (18.12.2026): shown after listening
    return bool(a.hide_scripts) or a.mode == AssignmentMode.lesson


def card_opened(a: Assignment, live: dict | None, b: Block, answer: dict | None) -> bool:
    """A Part 2 card (`open_by_teacher`): shown in a live lesson after the teacher opens it, and always
    to a student who has already recorded an answer to it. Outside a live lesson nobody can open it,
    so it is simply shown."""
    if a.mode != AssignmentMode.lesson or (answer or {}).get("media"):
        return True
    return b.id in ((live or {}).get("cards_open") or [])


# ── home ─────────────────────────────────────────────────────────────────


class MyAssignment(BaseModel):
    id: int
    lesson_id: int
    lesson_title: str
    course_title: str
    mode: AssignmentMode
    due_at: datetime | None
    status: str
    score: float | None
    max_score: float | None
    practice: bool = False  # «работа над ошибками», made by the platform
    done: int = 0  # started and not handed in: tasks complete…
    total: int = 0  # …of how many; equal — only «Сдать» is left to press


class FeedbackNote(BaseModel):
    review_id: int
    assignment_id: int
    block_id: int
    lesson_title: str
    kind: str
    spoken: bool
    by_teacher: bool  # «Reviewed by your teacher»; otherwise «AI feedback»
    at: datetime


class HistoryRow(BaseModel):
    key: str  # "p:<assignment>", "tg:ege:<id>", "tg:var:<id>", "tg:ielts:<id>": one row per work
    source: str  # platform | telegram
    kind: str  # classwork | homework | writing | mock_test
    task: str = ""
    title: str
    course: str
    at: datetime | None
    status: str
    score: float | None
    max_score: float | None
    band: float | None
    feedback: str | None  # ai | teacher | pending | None
    assignment_id: int | None
    block_id: int | None
    prompt: str
    text: str


class MyTeacher(BaseModel):
    id: int
    full_name: str
    avatar_url: str | None


class HomeOut(BaseModel):
    full_name: str
    assignments: list[MyAssignment]
    teacher: MyTeacher | None = None  # "Ваш учитель" on the student's home
    exam_date: date | None = None  # from the student card; ЕГЭ without one: the day of the exam
    feedback: list[FeedbackNote] = []  # reviews ready to read, as notes on the home page (12.12.2026)


@router.get("/home", response_model=HomeOut)
async def home(user: ActiveStudent, db: DB):
    from app.learn.debts import progress
    from app.learn.history import ready_feedback

    stmt = (await my_assignments_stmt(db, user)).order_by(Assignment.created_at.desc())
    items = []
    mine = list((await db.execute(stmt)).scalars())
    for a in mine:
        le = await db.get(Lesson, a.lesson_id)
        unit = await db.get(Unit, le.unit_id)
        course = await db.get(Course, unit.course_id)
        t = await my_attempt(db, a, user)
        st = "not_started" if t is None else ("submitted" if whole_work_submitted(a, t) else "in_progress")
        show = t is not None and t.submitted_at is not None and reveal(a)
        total, done = 0, {}
        if st == "in_progress" and a.mode == AssignmentMode.homework:
            total, done = await progress(db, a, [t])
        items.append(
            MyAssignment(
                id=a.id,
                lesson_id=le.id,
                lesson_title=await assignment_title(db, a),
                course_title=course.title,
                mode=a.mode,
                due_at=a.due_at,
                status=st,
                score=t.score if show else None,
                max_score=t.max_score if show else None,
                practice=a.practice,
                done=done.get(t.id, 0) if t else 0,
                total=total,
            )
        )
    prof = await db.get(StudentProfile, user.id)
    teacher = await db.get(User, prof.teacher_id) if prof else None
    exam_date = prof.exam_date if prof else None
    if exam_date is None and prof and prof.exam_code == "ege":
        exam_date = EXAM_DATE
    return HomeOut(
        full_name=user.full_name,
        assignments=items,
        teacher=MyTeacher(id=teacher.id, full_name=teacher.full_name, avatar_url=avatar_url(teacher))
        if teacher
        else None,
        exam_date=exam_date,
        feedback=await ready_feedback(db, user, mine),
    )


@router.get("/history", response_model=list[HistoryRow])
async def history(user: ActiveStudent, db: DB):
    """Classwork and homework on the platform and the work checked in the bots, newest first."""
    from app.learn.history import student_history

    mine = list((await db.execute(await my_assignments_stmt(db, user))).scalars())
    return await student_history(db, user, mine)


# ── doing a lesson ───────────────────────────────────────────────────────


class SBlock(BaseModel):
    id: int
    type: str
    content: dict


class SPage(BaseModel):
    id: int
    title: str
    layout: dict
    blocks: list[SBlock]


class BlockResult(BaseModel):
    points: float | None
    max_points: float | None
    items: dict[str, bool] = {}
    solution: dict | None = None  # answer key, only when revealed


class STeamMember(BaseModel):
    name: str
    role: str
    me: bool


class STeam(BaseModel):
    n: int
    role: str  # A, B or C: texts, tables and pictures of the other roles are not sent
    members: list[STeamMember]


async def team_now(db, live: dict | None, user: User) -> STeam | None:
    """The student's team on a live lesson (app/live/team.py). None — no team: works alone, sees all."""
    for n, team in enumerate((live or {}).get("teams") or [], 1):
        if user.id in team:
            names = dict((await db.execute(select(User.id, User.full_name).where(User.id.in_(team)))).all())
            roles = {sid: "ABC"[min(i, 2)] for i, sid in enumerate(team)}
            members = [STeamMember(name=names[s], role=roles[s], me=s == user.id) for s in team if s in names]
            return STeam(n=n, role=roles[user.id], members=members)
    return None


class SLesson(BaseModel):
    assignment_id: int
    lesson_title: str
    course_title: str
    theme: dict
    mode: AssignmentMode
    due_at: datetime | None
    submitted: bool
    show_results: bool
    score: float | None
    max_score: float | None
    pages: list[SPage]
    answers: dict[int, dict]
    submitted_blocks: list[int]
    check_tasks: bool = False  # a homework whose tasks can be checked one by one
    evidence_marks: dict[int, dict[str, bool]] = {}  # the teacher's verdicts on evidence quotes
    evidence_auto: dict[int, dict[str, bool]] = {}  # the platform's check of them, once results are shown
    # what the teacher wrote and marked in the answers on a live lesson (app/live/notes.py)
    revs: dict[int, int] = {}
    notes: dict[int, dict[str, list]] = {}
    results: dict[int, BlockResult] = {}
    live: dict | None = None  # live-lesson state (page, locked, reveal, timer_end, spotlight)
    reviews: dict[int, dict] = {}  # AI / teacher feedback on writing and speaking (stage 8)
    materials: list[dict] = []  # materials of the bank attached to the homework: {id, title, kind}
    team: STeam | None = None


async def _assignment_blocks(db, a: Assignment):
    """Pages (with the «ДЗ · …» titles of a live lesson's homework), the blocks a student
    sees, and the ids of the blocks that come from the linked homework."""
    marked = await assignment_pages(db, a)
    pages, hw_pages, n = [], set(), 0
    for p, homework in marked:
        n = n + 1 if homework else 0
        pages.append((p, page_title(p, homework, n)))
        if homework:
            hw_pages.add(p.id)
    blocks = (
        (
            await db.execute(
                select(Block)
                .where(Block.page_id.in_([p.id for p, _ in pages]))
                .order_by(Block.position, Block.id)
            )
        )
        .scalars()
        .all()
        if pages
        else []
    )
    blocks = picked(a, [b for b in blocks if is_visible_to_student(b.type, b.content)])
    if a.mode == AssignmentMode.homework:  # a homework counts all its tasks, wherever they come from
        hw_pages = set()
    return pages, blocks, {b.id for b in blocks if b.page_id in hw_pages}


@router.get("/assignments/{assignment_id}", response_model=SLesson)
async def open_assignment(assignment_id: int, user: ActiveStudent, db: DB):
    a = await assignment_for_student(db, user, assignment_id)
    le = await db.get(Lesson, a.lesson_id)
    course = await db.get(Course, (await db.get(Unit, le.unit_id)).course_id)
    pages, blocks, _ = await _assignment_blocks(db, a)
    t = await my_attempt(db, a, user)
    if a.mode == AssignmentMode.homework:
        carried = await carry_over(db, a, user.id, t)  # done on a live lesson → already here
        if carried is not t or db.new:
            t = carried
            await db.commit()
    answers: dict[int, dict] = {}
    results: dict[int, BlockResult] = {}
    submitted = whole_work_submitted(a, t)
    submitted_blocks = set()
    marks: dict[int, dict[str, bool]] = {}
    auto: dict[int, dict[str, bool]] = {}
    revs: dict[int, int] = {}
    notes: dict[int, dict] = {}
    live = await get_bus().get_state(state_key(a.id)) if a.mode == AssignmentMode.lesson else None
    if live is not None and a.ended_at is not None:  # «Закончить урок»: closed for answers
        live = {**live, "ended": True, "locked": True}
    # after the lesson everything is open: one can revise with the partners' materials too
    team = await team_now(db, live, user) if a.ended_at is None else None
    show = (submitted and reveal(a)) or bool(live and live.get("reveal"))
    hidden = scripts_hidden(a, live) and not show
    if t:
        rows = (await db.execute(select(Answer).where(Answer.attempt_id == t.id))).scalars().all()
        answers = {r.block_id: r.value for r in rows}
        revs = {r.block_id: r.rev or 0 for r in rows}
        notes = {r.block_id: marks_of(r) for r in rows if marks_of(r)}
        marks = {r.block_id: r.evidence_marks for r in rows if r.evidence_marks}
        submitted_blocks = {r.block_id for r in rows if r.submitted_at}
    optional = {p.id for p, _ in pages if optional_page(a, p)}
    checked = set()
    if a.mode == AssignmentMode.lesson or reveal(a):
        for pid in optional:
            tasks = {b.id for b in blocks if b.page_id == pid and REGISTRY[b.type].gradable}
            if tasks and tasks <= submitted_blocks:
                checked.add(pid)
    # a homework checked in parts: once every task of a page is checked, its script and the marks in
    # its texts explain the answers, as they do after the whole work is handed in
    explained = set()
    if a.mode == AssignmentMode.homework and checks_tasks(a):
        for pid in {b.page_id for b in blocks} - optional:
            tasks = {b.id for b in blocks if b.page_id == pid and REGISTRY[b.type].gradable}
            if tasks and tasks <= submitted_blocks:
                explained.add(pid)
    by_page: dict[int, list[SBlock]] = {}
    for b in blocks:
        if team and b.content.get("role", team.role) != team.role:
            continue
        content = student_view(b.type, b.content, opened=card_opened(a, live, b, answers.get(b.id)))
        if b.type == "quiz" and b.id in submitted_blocks:  # it is over: the questions and the answers
            content, key = quiz_review(b.content, b.answer_key, answers.get(b.id))
            results[b.id] = BlockResult(points=None, max_points=None, items={}, solution=key)
        conceal = b.page_id not in checked if b.page_id in optional else hidden and b.page_id not in explained
        if extra := getattr(b, "extra", None):  # only some of its questions: their numbers in the task
            content = {**content, **extra}
        if conceal and b.type == "text" and content.get("script"):
            content = {"text": "", "teacher_only": False, "script": True, "hidden": True}
        by_page.setdefault(b.page_id, []).append(SBlock(id=b.id, type=b.type, content=content))
    # explanations of the answers marked in audioscripts / texts
    for b in blocks:
        if not (show or b.page_id in explained) or b.page_id in optional or b.type != "text":
            continue
        if (b.answer_key or {}).get("highlights"):
            results[b.id] = BlockResult(points=None, max_points=None, items={}, solution=b.answer_key)
    if t:
        explains = page_notes(blocks)
        for b in blocks:
            visible_result = (
                b.page_id in checked if b.page_id in optional else show or b.id in submitted_blocks
            )
            if not visible_result or not REGISTRY[b.type].gradable:
                continue
            g = grade(b.type, b.content, b.answer_key, answers.get(b.id))
            solution = b.answer_key
            if b.type == "choice":  # why each answer is right: ready notes from the text (10.12.2026)
                ready = choice_notes(b, explains.get(b.page_id, []))
                if ready:
                    solution = {**(b.answer_key or {}), "explanations": ready}
                found = auto_marks(b.content, b.answer_key, answers.get(b.id))
                if found:
                    auto[b.id] = found
            results[b.id] = BlockResult(
                points=g.points, max_points=g.max_points, items=g.items, solution=solution
            )
    reviews: dict[int, dict] = {}
    if t:
        from app.feedback.service import visible

        for r in (await db.execute(select(Review).where(Review.attempt_id == t.id))).scalars():
            reviews[r.block_id] = visible(r)
    return SLesson(
        reviews=reviews,
        materials=await _attached_materials(db, a),
        assignment_id=a.id,
        lesson_title=await assignment_title(db, a),
        course_title=course.title,
        theme=course.theme or {},
        mode=a.mode,
        due_at=a.due_at,
        submitted=submitted,
        show_results=show,
        score=t.score if show and t else None,
        max_score=t.max_score if show and t else None,
        pages=[
            SPage(id=p.id, title=title, layout=p.layout or {}, blocks=by_page.get(p.id, []))
            for p, title in pages
        ],
        answers=answers,
        submitted_blocks=sorted(submitted_blocks),
        check_tasks=a.mode == AssignmentMode.homework and checks_tasks(a) and not submitted,
        evidence_marks=marks,
        evidence_auto=auto,
        revs=revs,
        notes=notes,
        results=results,
        live=live,
        team=team,
    )


class AnswerIn(BaseModel):
    block_id: int
    value: dict
    hand_in: bool = False
    unfinished: bool = False  # homework: check this task although some of its fields are empty
    # the change of this answer it was made from (app/live/notes.py): an older one is refused
    rev: int | None = None


@router.put("/assignments/{assignment_id}/answers", response_model=None)
async def save_answer(assignment_id: int, data: AnswerIn, user: ActiveStudent, db: DB):
    a = await assignment_for_student(db, user, assignment_id)
    b = await db.get(Block, data.block_id)
    page = await db.get(Page, b.page_id) if b else None
    if b is None or page is None or b.type not in ANSWERABLE or not is_visible_to_student(b.type, b.content):
        raise not_found()
    if page.lesson_id not in await assignment_lesson_ids(db, a) or (a.block_ids and b.id not in a.block_ids):
        raise not_found()
    b = as_given(a, b)
    optional = optional_page(a, page) and REGISTRY[b.type].gradable
    if optional and data.hand_in:
        raise HTTPException(409, "submit_optional_page")
    homework = a.mode == AssignmentMode.homework
    if data.hand_in and (not checks_tasks(a) or (homework and (b.type == "cards" or nobody_checks(b)))):
        raise HTTPException(status.HTTP_409_CONFLICT, "whole_work_only")
    if b.type == "speaking" and not data.hand_in:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "use_upload")
    if len(str(data.value)) > 20000:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "answer_too_large")
    t = await editable_attempt(db, a, user, optional=optional)
    ans = (
        await db.execute(
            select(Answer)
            .where(Answer.attempt_id == t.id, Answer.block_id == b.id, Answer.item_key == "")
            .with_for_update()  # the teacher may be writing in the same answer
        )
    ).scalar_one_or_none()
    if ans and ans.submitted_at:
        if data.hand_in:
            return Response(status_code=204)  # retry after the first hand-in already committed
        raise HTTPException(status.HTTP_409_CONFLICT, "already_submitted")
    check_rev(ans, data.rev)
    if b.type == "speaking" and not (ans and ans.value.get("media")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "use_upload")
    value = ans.value if b.type == "speaking" else data.value
    if fields := b.content.get("draft_fields"):
        parts = value.get("parts")
        if (not isinstance(parts, list) or len(parts) != len(fields)
                or not all(isinstance(p, str) for p in parts)):
            raise HTTPException(422, "invalid_draft_fields")
        value = {"parts": parts, "text": "\n\n".join(parts)}
    if b.content.get("draft_ref") and (not isinstance(value.get("text"), str)
            or (data.hand_in and not is_complete(b.type, b.content, value))):
        raise HTTPException(422, "complete_first_draft")
    if cfg := b.content.get("clinic"):
        # Resolve the original from this learner's attempt, never from a client-supplied ID or text.
        candidates = await db.execute(
            select(Block, Answer).join(Page, Page.id == Block.page_id)
            .join(Answer, Answer.block_id == Block.id)
            .where(Page.lesson_id == page.lesson_id, Answer.attempt_id == t.id,
                   Answer.item_key == "", Block.type == "writing")
        )
        sources = [row for source, row in candidates if source.content.get("draft_ref") == cfg["ref"]
                   and (not a.block_ids or source.id in a.block_ids)]
        if len(sources) != 1 or (a.mode == AssignmentMode.lesson and not sources[0].submitted_at):
            raise HTTPException(409, "submit_original_first")
        original = sources[0].value.get("text")
        if not isinstance(original, str) or not original.strip():
            raise HTTPException(409, "submit_original_first")
        value = {key: value.get(key) for key in ("ratings", "target", "text", "changes")}
        value["original"] = original
        if fields := cfg.get("fields"):
            parts = sources[0].value.get("parts")
            if (not isinstance(parts, list) or len(parts) != len(fields)
                    or not all(isinstance(p, str) and p.strip() for p in parts)):
                raise HTTPException(409, "submit_original_first")
            value["original_parts"] = parts
        if data.hand_in and not is_complete(b.type, b.content, value):
            raise HTTPException(422, "complete_writing_clinic")
    if data.hand_in and homework and not is_complete(b.type, b.content, value):
        # empty fields count as mistakes and their answers are shown, so the student says so first
        if not (data.unfinished and REGISTRY[b.type].gradable):
            raise HTTPException(status.HTTP_409_CONFLICT, "not_complete:1")
    if "evidence" in value:
        value = {**value, "evidence": _clean_evidence(b, value["evidence"])}
    if "doubts" in value:
        value = {**value, "doubts": _clean_doubts(b, value["doubts"])}
    if ans is None:
        ans = Answer(attempt_id=t.id, block_id=b.id, item_key="", value=value, rev=1)
        db.add(ans)
    else:
        if ans.evidence_marks:  # a new quote needs a new verdict
            old = (ans.value or {}).get("evidence") or {}
            new = value.get("evidence") or {}
            kept = {q: ok for q, ok in ans.evidence_marks.items() if old.get(q) == new.get(q)}
            ans.evidence_marks = kept or None
        set_value(b, ans, value)
    g = grade(b.type, b.content, b.answer_key, value)
    if data.hand_in:
        ans.submitted_at = datetime.now(UTC)
        if REGISTRY[b.type].gradable:
            ans.points, ans.is_correct = g.points, g.points == g.max_points
            if not homework:  # a homework gets its score when it is handed in as a whole
                t.score = (t.score or 0) + g.points
                t.max_score = (t.max_score or 0) + g.max_points
        if b.type in {"writing", "speaking"}:
            from app.feedback.service import enqueue_for_attempt

            await enqueue_for_attempt(db, t, [b], {b.id: ans})
    if b.type == "cards":  # «ещё учу» → the personal dictionary (stage 13)
        await vocab_hooks.from_cards(db, user.id, b, data.value, a.id)
    if data.hand_in and homework:
        await db.flush()
        await hand_in_if_all_checked(db, a, t)
    now = {"rev": ans.rev, "notes": marks_of(ans)}
    await db.commit()
    event = answer_event(user.id, b, value, handed_in=data.hand_in)
    await safe_publish(teacher_channel(a.id), {**event, **now})
    if homework and t.submitted_at:
        await safe_publish(teacher_channel(a.id), submitted_event(t))
    if a.mode == AssignmentMode.lesson:
        await follow_spotlight(db, a, b, user.id)
    return Response(status_code=204) if data.rev is None else now


def answer_event(student_id: int, b: Block, value: dict, *, handed_in: bool) -> dict:
    """What the teacher's panel gets for every saved answer; `submitted` — the student handed the task in."""
    g = grade(b.type, b.content, b.answer_key, value)
    return {
        "type": "answer",
        "student_id": student_id,
        "block_id": b.id,
        "value": value,
        "items": g.items,
        "points": g.points,
        "max_points": g.max_points,
        "auto": auto_marks(b.content, b.answer_key, value) if b.type == "choice" else {},
        "submitted": handed_in,
        "at": datetime.now(UTC).isoformat(),
    }


def submitted_event(t: Attempt) -> dict:
    return {"type": "submitted", "student_id": t.student_id, "score": t.score, "max_score": t.max_score}


async def hand_in_whole(
    db, t: Attempt, blocks: list[Block], extra: set[int], rows: dict[int, Answer]
) -> None:
    """The whole work is handed in: its score, and the AI checks of what was not checked before."""
    from app.feedback.service import enqueue_for_attempt

    score = total = 0.0
    for b in blocks:
        if not REGISTRY[b.type].gradable:
            if b.type in ("writing", "speaking") and b.id not in rows:  # «не приступал»
                db.add(Answer(attempt_id=t.id, block_id=b.id, item_key="", value={}))
            continue
        ans = rows.get(b.id)
        if b.id in extra and ans is None:
            continue  # a live lesson's homework pages count only where the student answered
        g = grade(b.type, b.content, b.answer_key, ans.value if ans else None)
        score += g.points
        total += g.max_points
        if ans is None:
            ans = Answer(attempt_id=t.id, block_id=b.id, item_key="", value={})
            db.add(ans)
        ans.points = g.points
        ans.is_correct = g.points == g.max_points
    t.score, t.max_score, t.submitted_at = score, total, datetime.now(UTC)
    # a task checked on its own has its review already: not a second time
    fresh = [b for b in blocks if not (b.id in rows and rows[b.id].submitted_at)]
    await enqueue_for_attempt(db, t, fresh, rows)


async def hand_in_if_all_checked(db, a: Assignment, t: Attempt) -> None:
    """The last task of a homework was checked: nothing is left to change, so the work is handed in.
    Otherwise it would stay a debt until the student noticed one more button."""
    pages, blocks, extra = await _assignment_blocks(db, a)
    optional = {p.id for p, _ in pages if optional_page(a, p)}
    blocks = [b for b in blocks if b.page_id not in optional]
    rows = {r.block_id: r for r in await db.scalars(select(Answer).where(Answer.attempt_id == t.id))}
    if all(
        b.id in rows and rows[b.id].submitted_at for b in blocks if is_task(b.type) and b.type != "cards"
    ):
        await hand_in_whole(db, t, blocks, extra, rows)


class SubmitOut(BaseModel):
    score: float | None
    max_score: float | None
    show_results: bool


class SubmitIn(BaseModel):
    unfinished: bool = False  # the student chose to hand in a homework with unfinished tasks


@router.post("/assignments/{assignment_id}/submit", response_model=SubmitOut)
async def submit(
    assignment_id: int,
    user: ActiveStudent,
    db: DB,
    data: SubmitIn | None = None,
    practice_page: int | None = None,  # hand in one optional page, apart from the work itself
):
    a = await assignment_for_student(db, user, assignment_id)
    pages, blocks, extra = await _assignment_blocks(db, a)
    optional = {p.id for p, _ in pages if optional_page(a, p)}
    if practice_page is not None:
        tasks = [b for b in blocks if b.page_id == practice_page and REGISTRY[b.type].gradable]
        if practice_page not in optional or not tasks:
            raise not_found()
        t = await editable_attempt(db, a, user, optional=True)
        rows = {
            r.block_id: r
            for r in await db.scalars(
                select(Answer)
                .where(Answer.attempt_id == t.id, Answer.block_id.in_([b.id for b in tasks]))
                .with_for_update()
            )
        }
        if any(b.id not in rows or not is_complete(b.type, b.content, rows[b.id].value) for b in tasks):
            raise HTTPException(409, "incomplete_practice")
        score = total = 0.0
        now = datetime.now(UTC)
        for b in tasks:
            ans = rows[b.id]
            g = grade(b.type, b.content, b.answer_key, ans.value)
            ans.points, ans.is_correct = g.points, g.points == g.max_points
            ans.submitted_at = ans.submitted_at or now
            score += g.points
            total += g.max_points
        await db.commit()
        for b in tasks:
            event = answer_event(user.id, b, rows[b.id].value, handed_in=True)
            await safe_publish(teacher_channel(a.id), event)
        show = a.mode == AssignmentMode.lesson or reveal(a)
        return SubmitOut(score=score if show else None, max_score=total if show else None, show_results=show)
    if a.mode == AssignmentMode.lesson:
        raise HTTPException(status.HTTP_409_CONFLICT, "submit_individual_task")
    t = await my_attempt(db, a, user, create=True)
    if t.submitted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "already_submitted")
    blocks = [b for b in blocks if b.page_id not in optional]
    rows = {
        r.block_id: r for r in (await db.execute(select(Answer).where(Answer.attempt_id == t.id))).scalars()
    }
    # a homework with unfinished tasks is handed in only if the student says so (20.12.2026):
    # empty fields then count as mistakes, the teacher sees them apart (learn/outcomes.py)
    todo = [
        b
        for b in blocks
        if is_task(b.type)
        and not (b.id in rows and rows[b.id].submitted_at)  # checked on its own: final as it is
        and not is_complete(b.type, b.content, rows[b.id].value if b.id in rows else None)
    ]
    unfinished = data is not None and data.unfinished
    if todo and a.mode == AssignmentMode.homework and not unfinished:  # a timed test needs no question
        raise HTTPException(status.HTTP_409_CONFLICT, f"not_complete:{len(todo)}")
    await hand_in_whole(db, t, blocks, extra, rows)
    score, total = t.score, t.max_score
    await db.commit()
    await safe_publish(teacher_channel(a.id), submitted_event(t))
    show = reveal(a)
    return SubmitOut(score=score if show else None, max_score=total if show else None, show_results=show)

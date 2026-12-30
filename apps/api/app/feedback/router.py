"""Stage 8 endpoints.

Student: upload a spoken answer, photo of handwriting → text, "why is this
wrong?", homework summary, own audio.
Teacher: "Проверка" — list, open, approve / edit, return for rework, retry.
Master: AI costs and the weekly limit.
"""

import hashlib
import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.access.router import ActiveStudent
from app.ai import AiError, duration_of
from app.audit import audit
from app.auth.deps import DB, Master, Staff
from app.content.blocks import REGISTRY, grade
from app.content.homework import as_given, assignment_lesson_ids
from app.core.clock import msk_day
from app.core.media import PRIVATE_AUDIO, PRIVATE_IMAGE, private_path, save_upload
from app.feedback import checks
from app.feedback.evidence import exercise, gap_line, packet, page_texts, task_material, task_photos
from app.feedback.service import used_this_week, visible, weekly_limit
from app.learn.outcomes import is_blank
from app.learn.router import (
    answer_event,
    assignment_for_student,
    editable_attempt,
    my_attempt,
    result_visible,
    reveal,
)
from app.live.bus import safe_publish, teacher_channel
from app.models import (
    AiCache,
    AiCost,
    Answer,
    AppSetting,
    Assignment,
    Attempt,
    Block,
    Lesson,
    Page,
    Review,
    User,
)
from app.people.scope import not_found, scope_assignments

router = APIRouter(tags=["feedback"])

def _whole_bands(kind: str, draft: dict) -> bool:
    """Whole bands per criterion and half bands overall: IELTS writing, and speaking where the teacher
    sets Pronunciation (other speaking reviews keep three criteria and a free score)."""
    return kind in ("ielts_t1a", "ielts_t2") or (
        kind == "ielts_speaking" and any(c.get("code") == "P" for c in draft.get("criteria") or [])
    )


async def _student_block(db, user, aid: int, block_id: int, btype: str | None = None):
    a = await assignment_for_student(db, user, aid)
    b = await db.get(Block, block_id)
    page = await db.get(Page, b.page_id) if b else None
    if b is None or page is None or (btype and b.type != btype):
        raise not_found()
    if page.lesson_id not in await assignment_lesson_ids(db, a):
        raise not_found()
    return a, b


# ── student ──────────────────────────────────────────────────────────────


@router.post("/my/assignments/{aid}/speaking", status_code=204)
async def upload_speaking(
    aid: int, db: DB, user: ActiveStudent, block_id: int = Form(...), file: UploadFile = File(...)
):
    a, b = await _student_block(db, user, aid, block_id, "speaking")
    t = await editable_attempt(db, a, user)
    ans = (
        await db.execute(select(Answer).where(Answer.attempt_id == t.id, Answer.block_id == b.id))
    ).scalar_one_or_none()
    if ans and ans.submitted_at:
        raise HTTPException(status.HTTP_409_CONFLICT, "already_submitted")
    name, _ = await save_upload(file, PRIVATE_AUDIO, 50)
    duration = await duration_of(private_path(name))
    limit = int(b.content.get("max_seconds", 120)) + 15
    if duration and duration > limit:
        private_path(name).unlink(missing_ok=True)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "recording_too_long")
    value = {"media": name, "duration": round(duration or 0, 1)}
    if ans is None:
        db.add(Answer(attempt_id=t.id, block_id=b.id, item_key="", value=value))
    else:
        old = (ans.value or {}).get("media")
        if old:
            private_path(old).unlink(missing_ok=True)
        ans.value = value
    await db.commit()
    # the teacher sees at once that the answer is recorded, though not handed in yet
    await safe_publish(teacher_channel(a.id), answer_event(user.id, b, value, handed_in=False))


@router.get("/my/assignments/{aid}/audio/{block_id}")
async def my_audio(aid: int, block_id: int, db: DB, user: ActiveStudent):
    a, b = await _student_block(db, user, aid, block_id, "speaking")
    t = await my_attempt(db, a, user)
    ans = (
        (
            await db.execute(select(Answer).where(Answer.attempt_id == t.id, Answer.block_id == b.id))
        ).scalar_one_or_none()
        if t
        else None
    )
    name = (ans.value or {}).get("media") if ans else None
    if not name or not private_path(name).is_file():
        raise not_found()
    return FileResponse(private_path(name), headers={"Cache-Control": "private, no-store"})


class OcrOut(BaseModel):
    text: str


@router.post("/my/assignments/{aid}/ocr", response_model=OcrOut)
async def handwriting(
    aid: int, db: DB, user: ActiveStudent, block_id: int = Form(...), file: UploadFile = File(...)
):
    """Photo of a handwritten answer → text the student checks and inserts (8.9)."""
    await _student_block(db, user, aid, block_id, "writing")
    if await used_this_week(db, user.id) >= await weekly_limit(db):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "ai_limit")
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large")
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if f".{ext}" not in PRIVATE_IMAGE - {".heic"}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "file_type_not_allowed")
    media = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[ext]
    try:
        text = await checks.ocr(db, data, media, user.id)
    except AiError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "ai_failed") from None
    await db.commit()
    return OcrOut(text=text)


class ExplainIn(BaseModel):
    block_id: int
    item: str = Field(max_length=64)


@router.post("/my/assignments/{aid}/explain", response_model=OcrOut)
async def explain_mistake(aid: int, data: ExplainIn, db: DB, user: ActiveStudent):
    """Short "why is this wrong" for an auto-checked item; cached for identical mistakes (8.6)."""
    a, b = await _student_block(db, user, aid, data.block_id)
    if not REGISTRY[b.type].gradable:  # cards marked «ещё учу» are not mistakes
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_a_mistake")
    t = await my_attempt(db, a, user)
    if not await result_visible(db, a, t, b.id):  # also after «Сдать задание» on a live lesson
        raise HTTPException(status.HTTP_409_CONFLICT, "results_hidden")
    ans = (
        await db.execute(select(Answer).where(Answer.attempt_id == t.id, Answer.block_id == b.id))
    ).scalar_one_or_none()
    value = ans.value if ans else {}
    given_block = as_given(a, b)  # the explanation itself is about the whole task
    g = grade(given_block.type, given_block.content, given_block.answer_key, value)
    if data.item not in g.items or g.items[data.item]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_a_mistake")
    _, given, correct = _item_texts(b, value, data.item)
    # the task itself is in the key: an edited text or answer key needs a new explanation
    stamp = json.dumps([b.content, b.answer_key], sort_keys=True, ensure_ascii=False)
    key = hashlib.sha256(
        f"explain2|{b.id}|{stamp}|{data.item}|{given.strip().lower()}".encode()
    ).hexdigest()
    cached = await db.get(AiCache, key)
    if cached:
        return OcrOut(text=cached.result["text"])
    try:
        text = await checks.explain(
            db, await exercise(db, b, data.item), given or "(пусто)", correct, user.id
        )
    except AiError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "ai_failed") from None
    db.add(AiCache(key=key, kind="explain", result={"text": text}))
    await db.commit()
    return OcrOut(text=text)


class EvidenceSuggestOut(BaseModel):
    questions: int  # choice questions on the page
    found: int  # got a quote from the text now
    already: int  # had quotes before (kept as they are)


@router.post("/pages/{page_id}/evidence/suggest", response_model=EvidenceSuggestOut)
async def suggest_evidence(page_id: int, db: DB, user: Staff):
    """Reading tasks (10.12.2026): AI finds, for every choice question of the page without key
    quotes, the words of the text that prove the right answer. Only quotes really found in the
    text are kept; they go into `answer_key.evidence`, where the teacher checks them in the editor."""
    from app.content.evidence import in_text
    from app.content.router import page_for, validate_block

    p, _ = await page_for(db, user, page_id, write=True)
    blocks = list(
        (await db.execute(select(Block).where(Block.page_id == p.id).order_by(Block.position))).scalars()
    )
    passage = "\n\n".join(
        b.content.get("text", "")
        for b in blocks
        if b.type == "text" and not b.content.get("teacher_only") and not b.content.get("script")
    )
    choice = [b for b in blocks if b.type == "choice"]
    total = sum(len(b.content.get("items", [])) for b in choice)
    todo = []
    for b in choice:
        have = (b.answer_key or {}).get("evidence") or {}
        for it in b.content.get("items", []):
            if not have.get(it["id"]):
                right = [it["options"][i] for i in (b.answer_key or {}).get("items", {}).get(it["id"], [])]
                todo.append(
                    {
                        "key": f"{b.id}:{it['id']}",
                        "prompt": it.get("prompt", ""),
                        "options": it["options"],
                        "correct": right,
                    }
                )
    if not passage.strip() or not todo:
        return EvidenceSuggestOut(questions=total, found=0, already=total - len(todo))
    try:
        quotes = await checks.evidence_quotes(db, passage[:12000], todo, user.id)
    except AiError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "ai_failed") from None
    found = 0
    by_block: dict[int, dict[str, list[str]]] = {}
    for k, qs in quotes.items():
        bid, qid = k.split(":", 1)
        good = [q for q in qs if in_text(q, passage)][:3]
        if good:
            by_block.setdefault(int(bid), {})[qid] = good
            found += 1
    for b in choice:
        if b.id in by_block:
            key = dict(b.answer_key or {})
            key["evidence"] = {**(key.get("evidence") or {}), **by_block[b.id]}
            b.content, b.answer_key = validate_block(b.type, b.content, key)
    await db.commit()
    return EvidenceSuggestOut(questions=total, found=found, already=total - len(todo))


class ChoiceExplanationsOut(BaseModel):
    items: dict[str, str]


@router.post("/my/assignments/{aid}/blocks/{block_id}/explanations", response_model=ChoiceExplanationsOut)
async def choice_explanations(aid: int, block_id: int, db: DB, user: ActiveStudent):
    """Why the right option is right and the others are not, for every question of a checked
    choice block (10.12.2026). Written by AI once per version of the block and shared by all
    students; questions with a ready note in the text (tasks 30–36) never get here."""
    a, b = await _student_block(db, user, aid, block_id, "choice")
    t = await my_attempt(db, a, user)
    if not await result_visible(db, a, t, b.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "results_hidden")
    key = hashlib.sha256(f"choice_explain|{b.id}|{b.version}".encode()).hexdigest()
    cached = await db.get(AiCache, key)
    if cached:
        return ChoiceExplanationsOut(items=cached.result.get("items", {}))
    key_items = (b.answer_key or {}).get("items", {})
    items = [
        {
            "id": it["id"],
            "prompt": it.get("prompt", ""),
            "options": it["options"],
            "correct": [it["options"][i] for i in key_items.get(it["id"], []) if i < len(it["options"])],
        }
        for it in b.content["items"]
    ]
    try:
        out = await checks.choice_explanations(
            db, b.content.get("instruction", ""), await page_texts(db, b), items, user.id
        )
    except AiError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "ai_failed") from None
    db.add(AiCache(key=key, kind="choice_explain", result={"items": out}))
    await db.commit()
    return ChoiceExplanationsOut(items=out)


def _item_texts(b: Block, value: dict, item: str) -> tuple[str, str, str]:
    """The place in a few words, the student's answer there and the right one."""
    c, k = b.content, b.answer_key
    if b.type == "gap_fill":
        return gap_line(b, item, 160), str(value.get("gaps", {}).get(item, "")), " / ".join(k["gaps"][item])
    if b.type == "choice":
        it = next(x for x in c["items"] if x["id"] == item)
        opts = it["options"]
        given = ", ".join(opts[i] for i in value.get("items", {}).get(item, []) if i < len(opts))
        return it.get("prompt", ""), given, ", ".join(opts[i] for i in k["items"][item])
    if b.type == "short_answer":
        it = next(x for x in c["items"] if x["id"] == item)
        return it.get("prompt", ""), str(value.get("items", {}).get(item, "")), " / ".join(k["items"][item])
    if b.type == "matching":
        left = {x["id"]: x["text"] for x in c["left"]}
        right = {x["id"]: x["text"] for x in c["right"]}
        return (
            left.get(item, ""),
            right.get(value.get("pairs", {}).get(item, ""), ""),
            right.get(k["pairs"][item], ""),
        )
    return "", "", ""


@router.post("/my/assignments/{aid}/summary", response_model=OcrOut)
async def my_summary(aid: int, db: DB, user: ActiveStudent):
    """ "What went well, what to repeat, 3 steps" for the whole work (README §8.2)."""
    a = await assignment_for_student(db, user, aid)
    t = await my_attempt(db, a, user)
    if not t or not t.submitted_at or not reveal(a):
        raise HTTPException(status.HTTP_409_CONFLICT, "results_hidden")
    reviews = list((await db.execute(select(Review).where(Review.attempt_id == t.id))).scalars())
    key = hashlib.sha256(
        f"summary2|{t.id}|{t.score}|{[(r.id, r.status, r.score) for r in reviews]}".encode()
    ).hexdigest()
    cached = await db.get(AiCache, key)
    if cached:
        return OcrOut(text=cached.result["text"])
    lesson = await db.get(Lesson, a.lesson_id)
    lines = [f"Урок: {lesson.title}. Автопроверка: {t.score:g} из {t.max_score:g}."]
    answers = (await db.execute(select(Answer).where(Answer.attempt_id == t.id))).scalars()
    for ans in answers:
        b = await db.get(Block, ans.block_id)
        if b is None or not b.answer_key:
            continue
        b = as_given(a, b)
        g = grade(b.type, b.content, b.answer_key, ans.value)
        for item, ok in g.items.items():
            if not ok:
                task, given, correct = _item_texts(b, ans.value or {}, item)
                if is_blank(b.type, ans.value, item):
                    lines.append(f"Не приступал: «{task[:160]}», верно «{correct}»")
                else:
                    lines.append(f"Ошибка: «{task[:160]}» — ответ «{given}», верно «{correct}»")
    for r in reviews:
        v = visible(r)
        if v.get("status") == "ready":
            lines.append(
                f"Письменная/устная часть: {v.get('score')} из {v.get('max_score')}. "
                f"{(v.get('summary') or v.get('text') or '')[:600]}"
            )
    try:
        text = await checks.homework_summary(db, "\n".join(lines[:60]), user.id)
    except AiError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "ai_failed") from None
    db.add(AiCache(key=key, kind="summary", result={"text": text}))
    await db.commit()
    return OcrOut(text=text)


# ── teacher: "Проверка" ──────────────────────────────────────────────────


class ReviewRow(BaseModel):
    id: int
    assignment_id: int
    lesson_id: int
    lesson_title: str
    student_id: int
    student_name: str
    kind: str
    status: str
    score: float | None
    max_score: float | None
    approved: bool
    returned: bool
    created_at: datetime


def _reviews_stmt(user):
    stmt = (
        select(Review, Assignment, Lesson.title, User.full_name)
        .join(Attempt, Attempt.id == Review.attempt_id)
        .join(Assignment, Assignment.id == Attempt.assignment_id)
        .join(Lesson, Lesson.id == Assignment.lesson_id)
        .join(User, User.id == Review.student_id)
    )
    return scope_assignments(stmt, user)


@router.get("/reviews", response_model=list[ReviewRow])
async def list_reviews(db: DB, user: Staff, pending: bool = True, student_id: int | None = None):
    stmt = _reviews_stmt(user).order_by(Review.created_at.desc()).limit(300)
    if pending:
        stmt = stmt.where(Review.approved_at.is_(None), Review.returned.is_(False))
    if student_id is not None:
        stmt = stmt.where(Review.student_id == student_id)
    return [
        ReviewRow(
            id=r.id,
            assignment_id=a.id,
            lesson_id=a.lesson_id,
            lesson_title=title,
            student_id=r.student_id,
            student_name=name,
            kind=r.kind,
            status=r.status,
            score=r.score,
            max_score=r.max_score,
            approved=bool(r.approved_at),
            returned=r.returned,
            created_at=r.created_at,
        )
        for r, a, title, name in await db.execute(stmt)
    ]


async def review_for(db, user, rid: int) -> tuple[Review, Assignment, str, str]:
    row = (await db.execute(_reviews_stmt(user).where(Review.id == rid))).first()
    if row is None:
        raise not_found()
    return row[0], row[1], row[2], row[3]


class ReviewOut(ReviewRow):
    block: dict
    answer: dict
    ai: dict
    final: dict
    error: str
    show_results: str
    context_notes: list[str] = []
    figures: list[str] = []
    tables: list[dict] = []


async def _task_figures(db, b: Block) -> tuple[list, list[dict]]:
    """The pictures the AI had, for the teacher beside the student's answer (and tables where it drafts)."""
    if b.content.get("approve_feedback"):
        try:
            _, images, tables = await packet(db, b)
        except ValueError:
            return [], []
        return images, tables
    if b.type != "speaking":
        return [], []
    if str(b.content.get("exam_task") or "").startswith("ege_"):
        return await task_photos(db, b), []
    return (await task_material(db, b))[1], []


@router.get("/reviews/{rid}", response_model=ReviewOut)
async def get_review(rid: int, db: DB, user: Staff):
    r, a, title, name = await review_for(db, user, rid)
    b = await db.get(Block, r.block_id)
    ans = (
        await db.execute(
            select(Answer).where(Answer.attempt_id == r.attempt_id, Answer.block_id == r.block_id)
        )
    ).scalar_one_or_none()
    gated = b.content.get("approve_feedback")
    images, tables = await _task_figures(db, b)
    return ReviewOut(
        id=r.id,
        assignment_id=a.id,
        lesson_id=a.lesson_id,
        lesson_title=title,
        student_id=r.student_id,
        student_name=name,
        kind=r.kind,
        status=r.status,
        score=r.score,
        max_score=r.max_score,
        approved=bool(r.approved_at),
        returned=r.returned,
        created_at=r.created_at,
        block={"id": b.id, "type": b.type, "content": b.content, "answer_key": b.answer_key},
        answer=ans.value if ans else {},
        ai=r.ai or {},
        final=r.final or {},
        error=r.error,
        show_results="after_review" if gated else a.show_results,
        context_notes=[c["text"] for c in await db.scalars(select(Block.content).where(
            Block.page_id == b.page_id, Block.type == "text").order_by(Block.position))
            if not c.get("teacher_only") and not c.get("script") and c.get("text")] if gated else [],
        figures=[f"/api/reviews/{rid}/figure/{i}" for i in range(len(images))],
        tables=tables,
    )


@router.get("/reviews/{rid}/figure/{idx}")
async def review_figure(rid: int, idx: int, db: DB, user: Staff):
    r, *_ = await review_for(db, user, rid)
    images, _ = await _task_figures(db, await db.get(Block, r.block_id))
    if not 0 <= idx < len(images) or not images[idx].is_file():
        raise not_found()
    return FileResponse(images[idx], headers={"Cache-Control": "private, no-store"})


class ApproveIn(BaseModel):
    score: float | None = None
    teacher_comment: str = ""
    final: dict | None = None  # edited copy; default = AI result


@router.post("/reviews/{rid}/approve", response_model=ReviewOut)
async def approve_review(rid: int, data: ApproveIn, db: DB, user: Staff):
    r, *_ = await review_for(db, user, rid)
    base = dict(data.final if data.final is not None else (r.ai or {}))
    if data.score is not None:
        base["score"] = data.score
        r.score = data.score
    b = await db.get(Block, r.block_id)
    if b.content.get("approve_feedback"):
        if r.status in ("processing", "queued") or r.returned:
            raise HTTPException(409, "review_unavailable")
        if r.status != "ready" and not data.teacher_comment.strip():
            raise HTTPException(422, "comment_required")
        if base.get("max_score") and not 0 <= base.get("score", 0) <= base["max_score"]:
            raise HTTPException(422, "invalid_score")
        if "band" in base:
            base["band"] = base["score"]
        if _whole_bands(r.kind, base) and base.get("score") is not None and (
            not 0 <= base["score"] <= 9 or base["score"] * 2 % 1
        ):
            raise HTTPException(422, "invalid_band")
        if _whole_bands(r.kind, base) and base.get("criteria"):
            if any(row.get("score") not in range(10) for row in base["criteria"]):
                raise HTTPException(422, "invalid_band")
        r.status = "ready"
        r.score, r.max_score = base.get("score"), base.get("max_score")
        if not r.approved_at:
            from app.vocab import hooks
            await hooks.from_review(db, r, base)
    base["teacher_comment"] = data.teacher_comment
    r.final = base
    r.approved_by, r.approved_at, r.returned = user.id, datetime.now(UTC), False
    audit(db, user, "review_approved", "review", r.id)
    await db.commit()
    return await get_review(rid, db, user)


class ReturnIn(BaseModel):
    teacher_comment: str = Field(min_length=1, max_length=4000)


@router.post("/reviews/{rid}/return", response_model=ReviewOut)
async def return_review(rid: int, data: ReturnIn, db: DB, user: Staff):
    """Send the work back: the student edits and submits again (8.7)."""
    r, *_ = await review_for(db, user, rid)
    t = await db.get(Attempt, r.attempt_id)
    t.submitted_at = None
    answer = await db.scalar(select(Answer).where(Answer.attempt_id == t.id, Answer.block_id == r.block_id))
    if answer:
        answer.submitted_at = None
    r.returned = True
    b = await db.get(Block, r.block_id)
    if b.content.get("approve_feedback"):
        if r.status in ("processing", "queued"):
            raise HTTPException(409, "review_unavailable")
        r.approved_at = r.approved_by = None
        r.final = {"teacher_comment": data.teacher_comment}
        r.status = "ready"
    else:
        r.final = {**(r.final or r.ai or {}), "teacher_comment": data.teacher_comment}
    audit(db, user, "review_returned", "review", r.id)
    await db.commit()
    return await get_review(rid, db, user)


@router.post("/reviews/{rid}/retry", response_model=ReviewOut)
async def retry_review(rid: int, db: DB, user: Staff):
    r, *_ = await review_for(db, user, rid)
    b = await db.get(Block, r.block_id)
    if r.status == "processing" or (b.content.get("approve_feedback") and (r.approved_at or r.returned)):
        raise HTTPException(status.HTTP_409_CONFLICT, "busy")
    r.status, r.error = "queued", ""  # a teacher's retry is not limited
    await db.commit()
    return await get_review(rid, db, user)


@router.get("/reviews/{rid}/audio")
async def review_audio(rid: int, db: DB, user: Staff):
    r, *_ = await review_for(db, user, rid)
    ans = (
        await db.execute(
            select(Answer).where(Answer.attempt_id == r.attempt_id, Answer.block_id == r.block_id)
        )
    ).scalar_one_or_none()
    name = (ans.value or {}).get("media") if ans else None
    if not name or not private_path(name).is_file():
        raise not_found()
    return FileResponse(private_path(name), headers={"Cache-Control": "private, no-store"})


# ── master: costs and limits (8.8) ───────────────────────────────────────


class CostsOut(BaseModel):
    days: int
    total_usd: float
    calls: int
    by_day: list[dict]
    by_kind: list[dict]
    by_student: list[dict]
    weekly_limit: int


@router.get("/ai/costs", response_model=CostsOut)
async def ai_costs(db: DB, _: Master, days: int = 30):
    since = datetime.now(UTC) - timedelta(days=days)
    rows = (await db.execute(select(AiCost).where(AiCost.at >= since))).scalars().all()
    by_day: dict[str, float] = {}
    by_kind: dict[str, list] = {}
    by_student: dict[int, list] = {}
    for c in rows:
        at = c.at if c.at.tzinfo else c.at.replace(tzinfo=UTC)
        d = msk_day(at).isoformat()  # Moscow days
        by_day[d] = by_day.get(d, 0) + c.usd
        k = by_kind.setdefault(c.kind, [0, 0.0])
        k[0] += 1
        k[1] += c.usd
        if c.student_id:
            s = by_student.setdefault(c.student_id, [0, 0.0])
            s[0] += 1
            s[1] += c.usd
    names = {}
    if by_student:
        names = dict(
            (await db.execute(select(User.id, User.full_name).where(User.id.in_(list(by_student))))).all()
        )
    return CostsOut(
        days=days,
        total_usd=round(sum(c.usd for c in rows), 4),
        calls=len(rows),
        by_day=[{"day": d, "usd": round(v, 4)} for d, v in sorted(by_day.items())],
        by_kind=sorted(
            ({"kind": k, "calls": v[0], "usd": round(v[1], 4)} for k, v in by_kind.items()),
            key=lambda x: -x["usd"],
        ),
        by_student=sorted(
            (
                {"student_id": i, "name": names.get(i, "?"), "calls": v[0], "usd": round(v[1], 4)}
                for i, v in by_student.items()
            ),
            key=lambda x: -x["usd"],
        ),
        weekly_limit=await weekly_limit(db),
    )


class AiSettingsIn(BaseModel):
    weekly_limit: int = Field(ge=0, le=1000)


@router.put("/ai/settings", response_model=AiSettingsIn)
async def ai_settings(data: AiSettingsIn, db: DB, user: Master):
    row = await db.get(AppSetting, "ai")
    if row is None:
        db.add(AppSetting(key="ai", value={"weekly_limit": data.weekly_limit}))
    else:
        row.value = {**row.value, "weekly_limit": data.weekly_limit}
    audit(db, user, "ai_limit_set", "", None, weekly_limit=data.weekly_limit)
    await db.commit()
    return data


@router.get("/ai/usage/{student_id}")
async def student_usage(student_id: int, db: DB, user: Staff):
    """How many AI checks a student used this week (for the teacher)."""
    from app.people.router import _get_student

    await _get_student(db, user, student_id)
    total = (
        await db.execute(
            select(func.coalesce(func.sum(AiCost.usd), 0)).where(AiCost.student_id == student_id)
        )
    ).scalar()
    return {
        "used_week": await used_this_week(db, student_id),
        "limit": await weekly_limit(db),
        "usd_total": round(float(total or 0), 4),
    }

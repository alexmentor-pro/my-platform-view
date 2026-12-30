"""The student's history of work and the «feedback is ready» notes on the home page (12.12.2026).

Every piece of work is listed once, keyed by where it lives:
  - "p:<assignment id>"     a lesson or homework on the platform (all its reviews count as one work);
  - "tg:ege:<id>"           a writing / speaking task checked by the ЕГЭ bot;
  - "tg:var:<id>"           a mock test in the ЕГЭ bot;
  - "tg:ielts:<id>"         an IELTS writing task checked by the IELTS bot.
The bots' rows come from bot-bridge copies (app/botsync) and are read only: a teacher's edit on the
platform is not sent back to the bots, and the bots have no teacher review of their own.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app import botsync
from app.models import (
    Answer,
    Assignment,
    AssignmentMode,
    Attempt,
    Course,
    Lesson,
    Review,
    StudentProfile,
    Unit,
    User,
)

FEEDBACK_DAYS = 14  # how long a ready review stays on the home page


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def review_state(shown: list[dict]) -> str | None:
    """One label for a work's reviews: the teacher's word wins, then AI, then «being checked»."""
    ready = [s for s in shown if s.get("status") == "ready"]
    if any(s.get("approved") for s in ready):
        return "teacher"
    if ready:
        return "ai"
    if any(s.get("status") in ("pending", "waiting_teacher") for s in shown):
        return "pending"
    return None


async def platform_history(db, user: User, assignments: list[Assignment]) -> list[dict]:
    from app.feedback.service import visible  # imported late, as in app/learn/router.py
    from app.learn.router import reveal, whole_work_submitted

    if not assignments:
        return []
    by_id = {a.id: a for a in assignments}
    attempts = (
        (
            await db.execute(
                select(Attempt).where(Attempt.student_id == user.id, Attempt.assignment_id.in_(list(by_id)))
            )
        )
        .scalars()
        .all()
    )
    if not attempts:
        return []
    ids = [t.id for t in attempts]
    reviews: dict[int, list[Review]] = {}
    for r in (await db.execute(select(Review).where(Review.attempt_id.in_(ids)))).scalars():
        reviews.setdefault(r.attempt_id, []).append(r)
    last_answer = dict(
        (
            await db.execute(
                select(Answer.attempt_id, func.max(Answer.updated_at))
                .where(Answer.attempt_id.in_(ids))
                .group_by(Answer.attempt_id)
            )
        ).all()
    )
    out = []
    for t in attempts:
        a = by_id[t.assignment_id]
        if t.id not in last_answer and not t.submitted_at:
            continue  # opened, nothing answered yet
        le = await db.get(Lesson, a.lesson_id)
        unit = await db.get(Unit, le.unit_id) if le else None
        course = await db.get(Course, unit.course_id) if unit else None
        rs = sorted(reviews.get(t.id, []), key=lambda r: r.id)
        shown = [(r, visible(r)) for r in rs]
        ready = [r for r, s in shown if s.get("status") == "ready"]
        done = whole_work_submitted(a, t)
        score = max_score = None
        if done and reveal(a) and t.max_score:
            score, max_score = t.score, t.max_score
        # a written or spoken work has no auto-checked points: its reviews give the score
        scored = [s for _, s in shown if s.get("status") == "ready" and s.get("max_score")]
        if max_score is None and scored and all(s.get("band") is None for s in scored):
            score = sum(s.get("score") or 0 for s in scored)
            max_score = sum(s["max_score"] for s in scored)
        out.append(
            {
                "key": f"p:{a.id}",
                "source": "platform",
                "kind": "classwork" if a.mode == AssignmentMode.lesson else "homework",
                "title": "Работа над ошибками" if a.practice else le.title if le else "",
                "course": course.title if course else "",
                "at": _aware(t.submitted_at or last_answer.get(t.id) or a.created_at),
                "status": "submitted" if done else "in_progress",
                "score": score,
                "max_score": max_score,
                "band": next((s["band"] for s in scored if s.get("band") is not None), None),
                "feedback": review_state([s for _, s in shown]),
                "assignment_id": a.id,
                "block_id": ready[0].block_id if ready else None,
                "prompt": "",
                "text": "",
            }
        )
    return out


def bot_history(bot: dict | None) -> list[dict]:
    """The bots' checked work (student_bot_stats), one row per task or mock test."""
    if not bot:
        return []
    out = []
    ege = bot.get("ege") or {}
    for w in ege.get("writing", []):
        out.append(
            {
                "key": f"tg:ege:{w['id']}",
                "source": "telegram",
                "kind": "writing",
                "task": w.get("task") or "",
                "title": "",
                "course": "",
                "at": w.get("at"),
                "status": "submitted",
                "score": w.get("score"),
                "max_score": w.get("max_score"),
                "band": None,
                "feedback": "ai" if w.get("feedback") else None,
                "assignment_id": None,
                "block_id": None,
                "prompt": w.get("prompt") or "",
                "text": w.get("feedback") or "",
            }
        )
    for v in ege.get("variants", []):
        out.append(
            {
                "key": f"tg:var:{v['id']}",
                "source": "telegram",
                "kind": "mock_test",
                "task": str(v.get("variant") or ""),
                "title": "",
                "course": "",
                "at": v.get("at"),
                "status": "submitted",
                "score": v.get("total"),
                "max_score": botsync.EGE_TEST_MAX,
                "band": None,
                "feedback": None,
                "assignment_id": None,
                "block_id": None,
                "prompt": "",
                "text": "",
            }
        )
    for w in (bot.get("ielts") or {}).get("writing", []):
        out.append(
            {
                "key": f"tg:ielts:{w['id']}",
                "source": "telegram",
                "kind": "writing",
                "task": w.get("task") or "",
                "title": "",
                "course": "",
                "at": w.get("at"),
                "status": "submitted",
                "score": None,
                "max_score": None,
                "band": w.get("band"),
                "feedback": "ai" if w.get("feedback") else None,
                "assignment_id": None,
                "block_id": None,
                "prompt": w.get("prompt") or "",
                "text": w.get("feedback") or "",
            }
        )
    return out


async def student_history(db, user: User, assignments: list[Assignment]) -> list[dict]:
    rows = await platform_history(db, user, assignments)
    prof = await db.get(StudentProfile, user.id)
    rows += bot_history(await botsync.student_bot_stats(db, prof.telegram_id if prof else None))
    seen, unique = set(), []
    for r in rows:  # each work once, whatever the sources hold
        if r["key"] not in seen:
            seen.add(r["key"])
            unique.append(r)

    def when(r):
        at = r["at"]
        if isinstance(at, str):
            try:
                at = datetime.fromisoformat(at)
            except ValueError:
                at = None
        return _aware(at) or datetime.min.replace(tzinfo=UTC)

    unique.sort(key=when, reverse=True)
    for r in unique:
        r["at"] = when(r) if r["at"] else None
    return unique


async def ready_feedback(db, user: User, assignments: list[Assignment]) -> list[dict]:
    """Reviews the student can read now, from the last two weeks: the home page shows them as notes."""
    from app.feedback.service import visible

    if not assignments:
        return []
    by_id = {a.id: a for a in assignments}
    since = datetime.now(UTC) - timedelta(days=FEEDBACK_DAYS)
    rows = await db.execute(
        select(Review, Attempt.assignment_id)
        .join(Attempt, Attempt.id == Review.attempt_id)
        .where(
            Review.student_id == user.id,
            Attempt.student_id == user.id,
            Attempt.assignment_id.in_(list(by_id)),
            Review.updated_at >= since,
        )
        .order_by(Review.updated_at.desc())
    )
    out = []
    for r, aid in rows.all():
        s = visible(r)
        if s.get("status") != "ready":
            continue
        le = await db.get(Lesson, by_id[aid].lesson_id)
        out.append(
            {
                "review_id": r.id,
                "assignment_id": aid,
                "block_id": r.block_id,
                "lesson_title": le.title if le else "",
                "kind": r.kind,
                "spoken": r.kind.startswith(("ege_oral", "ielts_speaking", "speaking")),
                "by_teacher": bool(s.get("approved")),
                "at": _aware(r.updated_at),
            }
        )
    return out[:5]

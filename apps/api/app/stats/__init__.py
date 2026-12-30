"""Student activity and statistics (README §10.4, stage 9).

`activity()` is the single "student activity" view. Every event carries
`source`: "platform", or "bot" for the history bot-bridge copies from the bots
(stage 11, app/botsync). Bot days also count in the activity calendar; the bots'
own results (mock tests, writing checks, practice) come as a separate `bot` block.

Skills are inferred from block types (there are no skill tags yet):
writing → writing, speaking → speaking, gap fill with word bases →
vocabulary, other gap fill → grammar, questions on a page with audio →
listening, other questions → reading.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import or_, select

from app import botsync
from app.content.blocks import REGISTRY, grade
from app.content.homework import as_given
from app.core.clock import msk_day, msk_today
from app.core.ege import mock_forecast
from app.learn.outcomes import outcomes
from app.models import (
    Answer,
    Assignment,
    Attempt,
    Block,
    Course,
    GroupMember,
    Lesson,
    Recording,
    Review,
    StudentProfile,
    Unit,
)

SKILLS = ["listening", "reading", "grammar", "vocabulary", "writing", "speaking"]


def _streak(days: dict[str, int], today: date) -> int:
    """Days in a row with activity, up to today (or up to yesterday, if nothing yet today)."""
    d = today if today.isoformat() in days else today - timedelta(days=1)
    n = 0
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def skill_of(b: Block, page_has_audio: bool) -> str:
    if b.type in ("writing", "speaking"):
        return b.type
    if b.type == "gap_fill":
        return "vocabulary" if b.content.get("bases") else "grammar"
    return "listening" if page_has_audio else "reading"


async def assignments_of(db, student_id: int) -> list[Assignment]:
    groups = select(GroupMember.group_id).where(GroupMember.student_id == student_id)
    rows = await db.execute(
        select(Assignment).where(or_(Assignment.student_id == student_id, Assignment.group_id.in_(groups)))
    )
    return list(rows.scalars())


async def student_stats(db, student_id: int) -> dict:
    now = datetime.now(UTC)
    assigns = await assignments_of(db, student_id)
    by_id = {a.id: a for a in assigns}
    attempts = (
        {
            t.assignment_id: t
            for t in (
                await db.execute(
                    select(Attempt).where(
                        Attempt.student_id == student_id, Attempt.assignment_id.in_(list(by_id))
                    )
                )
            ).scalars()
        }
        if by_id
        else {}
    )

    lessons: dict[int, tuple[Lesson, Unit, Course]] = {}
    for a in assigns:
        if a.lesson_id not in lessons:
            le = await db.get(Lesson, a.lesson_id)
            u = await db.get(Unit, le.unit_id)
            lessons[a.lesson_id] = (le, u, await db.get(Course, u.course_id))

    # ── works (history) ──
    counts = await outcomes(db, [t.id for t in attempts.values() if t.submitted_at])
    works = []
    for a in sorted(assigns, key=lambda x: x.created_at):
        t = attempts.get(a.id)
        le, u, c = lessons[a.lesson_id]
        works.append(
            {
                "assignment_id": a.id,
                "lesson_id": le.id,
                "lesson_title": "Работа над ошибками" if a.practice else le.title,
                "practice": a.practice,
                "unit_title": u.title,
                "course_title": c.title,
                "mode": a.mode.value,
                "assigned_at": _aware(a.created_at),
                "due_at": _aware(a.due_at),
                "status": "not_started" if t is None else ("submitted" if t.submitted_at else "in_progress"),
                "submitted_at": _aware(t.submitted_at) if t else None,
                "on_time": bool(
                    t and t.submitted_at and (a.due_at is None or _aware(t.submitted_at) <= _aware(a.due_at))
                ),
                "score": t.score if t and t.submitted_at else None,
                "max_score": t.max_score if t and t.submitted_at else None,
                # right / wrong / not attempted («не приступал»), handed-in work only
                "outcome": counts[t.id].model_dump() if t and t.submitted_at else None,
            }
        )

    # ── per-item results → skills and topics ──
    submitted = [t for t in attempts.values() if t.submitted_at]
    skills: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    topics: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    if submitted:
        answers = (
            (await db.execute(select(Answer).where(Answer.attempt_id.in_([t.id for t in submitted]))))
            .scalars()
            .all()
        )
        att_by_id = {t.id: t for t in submitted}
        blocks: dict[int, Block] = {}
        audio_pages: dict[int, bool] = {}
        for ans in answers:
            b = blocks.get(ans.block_id) or await db.get(Block, ans.block_id)
            if b is None or not REGISTRY[b.type].gradable:
                continue
            blocks[b.id] = b
            if b.page_id not in audio_pages:
                audio_pages[b.page_id] = bool(
                    (
                        await db.execute(
                            select(Block.id).where(Block.page_id == b.page_id, Block.type == "audio")
                        )
                    ).first()
                )
            a = by_id[att_by_id[ans.attempt_id].assignment_id]
            given = as_given(a, b)
            g = grade(given.type, given.content, given.answer_key, ans.value)
            if not g.max_points:
                continue
            sk = skills[skill_of(b, audio_pages[b.page_id])]
            sk[0] += g.points
            sk[1] += g.max_points
            tp = topics[lessons[a.lesson_id][1].title]
            tp[0] += g.points
            tp[1] += g.max_points

    # ── AI / teacher reviews: writing & speaking criteria over time ──
    reviews = (
        (
            await db.execute(
                select(Review)
                .where(Review.student_id == student_id, Review.status == "ready")
                .order_by(Review.created_at)
            )
        )
        .scalars()
        .all()
    )
    gated = {
        b.id
        for b in (await db.scalars(select(Block).where(Block.id.in_({r.block_id for r in reviews}))))
        if b.content.get("approve_feedback")
    }
    review_rows = []
    for r in reviews:
        if r.block_id in gated and (not r.final or r.returned):
            continue  # reviews that wait for the teacher stay out until approved
        f = r.final or r.ai or {}
        if r.score is None or not r.max_score:
            continue
        sk = skills[
            "speaking" if r.kind.startswith(("ege_oral", "ielts_speaking", "speaking")) else "writing"
        ]
        sk[0] += r.score
        sk[1] += r.max_score
        review_rows.append(
            {
                "at": _aware(r.created_at),
                "kind": r.kind,
                "score": r.score,
                "max_score": r.max_score,
                "approved": bool(r.approved_at),
                "criteria": [
                    {"code": c.get("code"), "score": c.get("score"), "max": c.get("max")}
                    for c in f.get("criteria", [])
                ],
            }
        )

    # ── calendar: days with activity (last 365 days) ──
    days: dict[str, int] = defaultdict(int)
    since = now - timedelta(days=366)
    if attempts:
        rows = await db.execute(
            select(Answer.updated_at).where(
                Answer.attempt_id.in_([t.id for t in attempts.values()]), Answer.updated_at >= since
            )
        )
        for (at,) in rows:
            days[msk_day(at).isoformat()] += 1
    for t in submitted:
        if _aware(t.submitted_at) >= since:
            days[msk_day(t.submitted_at).isoformat()] += 1

    # ── the bots' history (stage 11): the same calendar plus a separate block ──
    prof = await db.get(StudentProfile, student_id)
    tg = prof.telegram_id if prof else None
    for d, n in (await botsync.activity_days(db, tg)).items():
        if d >= msk_day(since).isoformat():
            days[d] += n
    bot = await botsync.student_bot_stats(db, tg)

    # ── attendance and homework ──
    lessons_live = [w for w in works if w["mode"] == "lesson"]
    # «работа над ошибками» is extra: it is not part of the homework a student owes
    homework = [w for w in works if w["mode"] != "lesson" and not w["practice"]]
    hw_due = [w for w in homework if w["due_at"] is None or w["due_at"] < now or w["status"] == "submitted"]

    pct = [100 * w["score"] / w["max_score"] for w in works if w["score"] is not None and w["max_score"]]
    writing_pct = [
        100 * r["score"] / r["max_score"] for r in review_rows if r["kind"].startswith(("ege_3", "writing"))
    ]
    bands = [r["score"] for r in review_rows if r["kind"].startswith("ielts")]

    notes = await db.execute(
        select(Recording.id, Recording.title, Recording.held_at, Recording.published_at)
        .where(
            or_(
                Recording.student_id == student_id,
                Recording.group_id.in_(
                    select(GroupMember.group_id).where(GroupMember.student_id == student_id)
                ),
            ),
            Recording.status == "ready",
        )
        .order_by(Recording.held_at.desc())
    )

    return {
        "summary": {
            "avg_percent": round(sum(pct) / len(pct), 1) if pct else None,
            "recent_percent": round(sum(pct[-5:]) / len(pct[-5:]), 1) if pct else None,
            "writing_percent": round(sum(writing_pct[-5:]) / len(writing_pct[-5:]), 1)
            if writing_pct
            else None,
            "ielts_band": round(sum(bands[-3:]) / len(bands[-3:]) * 2) / 2 if bands else None,
            "works_submitted": len(submitted),
            "homework_done": sum(1 for w in hw_due if w["status"] == "submitted"),
            "homework_total": len(hw_due),
            "homework_on_time": sum(1 for w in homework if w["on_time"]),
            "lessons_attended": sum(1 for w in lessons_live if w["status"] != "not_started"),
            "lessons_total": len(lessons_live),
            "active_days_30": sum(1 for d in days if d >= msk_day(now - timedelta(days=30)).isoformat()),
            "last_activity": max(days) if days else None,
            **{
                f"items_{k}": sum(getattr(c, k) for c in counts.values()) for k in ("right", "wrong", "blank")
            },
            "streak_days": _streak(days, msk_day(now)),
        },
        "works": list(reversed(works)),
        "skills": [
            {
                "skill": s,
                "percent": round(100 * skills[s][0] / skills[s][1], 1) if skills[s][1] else None,
                "items": skills[s][1],
            }
            for s in SKILLS
        ],
        "topics": sorted(
            (
                {"topic": k, "percent": round(100 * v[0] / v[1], 1), "items": v[1]}
                for k, v in topics.items()
                if v[1]
            ),
            key=lambda x: x["percent"],
        ),
        "reviews": review_rows,
        "calendar": dict(sorted(days.items())),
        "notes": [
            {"id": i, "title": t, "held_at": _aware(h), "published": p is not None} for i, t, h, p in notes
        ],
        "bot": bot,
        # the average mock test in test points; ЕГЭ students only
        "mocks": mock_forecast((bot or {}).get("ege")) if prof and prof.exam_code == "ege" else None,
        "sources": ["platform", "bot"] if bot else ["platform"],
    }


def activity(stats: dict) -> list[dict]:
    """Flat event list ("активность ученика"), newest first."""
    ev = [
        {
            "at": w["submitted_at"],
            "kind": w["mode"],
            "title": w["lesson_title"],
            "score": w["score"],
            "max_score": w["max_score"],
            "source": "platform",
        }
        for w in stats["works"]
        if w["submitted_at"]
    ]
    ev += [
        {
            "at": r["at"],
            "kind": r["kind"],
            "title": "AI-разбор",
            "score": r["score"],
            "max_score": r["max_score"],
            "source": "platform",
        }
        for r in stats["reviews"]
    ]
    ege = (stats.get("bot") or {}).get("ege") or {}
    task_name = {"37": "Бот: задание 37", "38": "Бот: задание 38", "oral_exam": "Бот: устная часть"}
    ev += [
        {
            "at": botsync.parse_time(w["at"]),
            "kind": f"bot_{w['task']}",
            "title": task_name.get(w["task"], f"Бот: {w['task']}"),
            "score": w["score"],
            "max_score": w["max_score"],
            "source": "bot",
        }
        for w in ege.get("writing", [])
        if w["at"]
    ]
    ev += [
        {
            "at": botsync.parse_time(v["at"]),
            "kind": "bot_variant",
            "title": f"Бот: вариант {v['variant']}",
            "score": v["total"],
            "max_score": botsync.EGE_TEST_MAX,
            "source": "bot",
        }
        for v in ege.get("variants", [])
        if v["at"]
    ]
    return sorted(ev, key=lambda e: e["at"], reverse=True)


def today() -> date:
    return msk_today()

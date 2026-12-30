from collections import defaultdict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.access.router import ActiveStudent
from app.auth.deps import DB, CurrentUser, Master, Staff
from app.models import AiCost, Answer, AppSetting, Attempt, Review, StudentProfile, User
from app.people.router import _get_group, _get_student
from app.stats import activity, student_stats

router = APIRouter(tags=["stats"])


@router.get("/stats/students/{student_id}")
async def stats_student(student_id: int, db: DB, user: Staff):
    u, p = await _get_student(db, user, student_id)
    s = await student_stats(db, student_id)
    s["student"] = {"id": u.id, "full_name": u.full_name, "exam_code": p.exam_code}
    s["activity"] = activity(s)[:50]
    return s


@router.get("/my/stats")
async def my_stats(db: DB, user: ActiveStudent):
    s = await student_stats(db, user.id)
    s["notes"] = [n for n in s["notes"] if n["published"]]
    s["student"] = {"id": user.id, "full_name": user.full_name}
    return s


@router.get("/stats/groups/{group_id}")
async def stats_group(group_id: int, db: DB, user: Staff):
    """Compare students, common weak topics, who is behind (README §10.4)."""
    g = await _get_group(db, user, group_id)
    rows, topics = [], defaultdict(list)
    for m in g.members:
        u = await db.get(User, m.student_id)
        s = await student_stats(db, m.student_id)
        rows.append(
            {
                "student_id": u.id,
                "full_name": u.full_name,
                **s["summary"],
                "skills": {x["skill"]: x["percent"] for x in s["skills"]},
                # the bots (stage 11): writing 37/38 (5 latest), the latest mock test, practice
                "bot_writing_percent": ((s["bot"] or {}).get("ege") or {}).get("writing_percent"),
                "bot_variant_percent": ((s["bot"] or {}).get("ege") or {}).get("variant_percent"),
                "bot_practice_30": ((s["bot"] or {}).get("ege") or {}).get("practice_30"),
            }
        )
        for t in s["topics"]:
            topics[t["topic"]].append(t["percent"])
    pcts = [r["recent_percent"] for r in rows if r["recent_percent"] is not None]
    avg = sum(pcts) / len(pcts) if pcts else None
    for r in rows:
        hw = r["homework_total"]
        r["behind"] = bool(
            (avg is not None and r["recent_percent"] is not None and r["recent_percent"] < avg - 15)
            or (hw and r["homework_done"] / hw < 0.6)
        )
    return {
        "group": {"id": g.id, "name": g.name},
        "students": sorted(rows, key=lambda r: (r["recent_percent"] is None, r["recent_percent"] or 0)),
        "avg_percent": round(avg, 1) if avg is not None else None,
        "weak_topics": sorted(
            (
                {"topic": k, "percent": round(sum(v) / len(v), 1), "students": len(v)}
                for k, v in topics.items()
            ),
            key=lambda x: x["percent"],
        )[:10],
    }


@router.get("/stats/overview")
async def stats_overview(db: DB, _: Master):
    """Master: the whole school at a glance (9.4)."""
    now = datetime.now(UTC)
    week, month = now - timedelta(days=7), now - timedelta(days=30)
    current = select(StudentProfile).join(User, User.id == StudentProfile.user_id).where(User.is_active)
    students = (await db.execute(select(func.count()).select_from(current.subquery()))).scalar() or 0
    by_exam = dict(
        (
            await db.execute(
                select(StudentProfile.exam_code, func.count())
                .join(User, User.id == StudentProfile.user_id)
                .where(User.is_active)
                .group_by(StudentProfile.exam_code)
            )
        ).all()
    )
    active = (
        await db.execute(
            select(func.count(func.distinct(Attempt.student_id)))
            .join(Answer, Answer.attempt_id == Attempt.id)
            .where(Answer.updated_at >= week)
        )
    ).scalar() or 0
    subs = (
        await db.execute(select(Attempt.score, Attempt.max_score).where(Attempt.submitted_at >= month))
    ).all()
    pct = [100 * s / m for s, m in subs if m]
    pending = (
        await db.execute(
            select(func.count())
            .select_from(Review)
            .where(Review.approved_at.is_(None), Review.returned.is_(False), Review.status == "ready")
        )
    ).scalar() or 0
    cost = (
        await db.execute(select(func.coalesce(func.sum(AiCost.usd), 0)).where(AiCost.at >= month))
    ).scalar()
    return {
        "students": students,
        "by_exam": {k or "—": v for k, v in by_exam.items()},
        "active_7d": active,
        "submitted_30d": len(subs),
        "avg_percent_30d": round(sum(pct) / len(pct), 1) if pct else None,
        "reviews_waiting": pending,
        "ai_usd_30d": round(float(cost or 0), 2),
    }


# ── home widgets (9.5) ───────────────────────────────────────────────────

WIDGETS = ["live", "upcoming", "debts", "practice", "recent", "reviews", "access", "overview"]


class WidgetsIn(BaseModel):
    order: list[str] = Field(max_length=20)
    hidden: list[str] = Field(default=[], max_length=20)


@router.get("/me/widgets", response_model=WidgetsIn)
async def get_widgets(db: DB, user: CurrentUser):
    row = await db.get(AppSetting, f"widgets:{user.id}")
    v = row.value if row else {}
    order = [w for w in v.get("order", []) if w in WIDGETS]
    return WidgetsIn(order=order + [w for w in WIDGETS if w not in order], hidden=v.get("hidden", []))


@router.put("/me/widgets", response_model=WidgetsIn)
async def set_widgets(data: WidgetsIn, db: DB, user: CurrentUser):
    value = {
        "order": [w for w in data.order if w in WIDGETS],
        "hidden": [w for w in data.hidden if w in WIDGETS],
    }
    row = await db.get(AppSetting, f"widgets:{user.id}")
    if row is None:
        db.add(AppSetting(key=f"widgets:{user.id}", value=value))
    else:
        row.value = value
    await db.commit()
    return await get_widgets(db, user)

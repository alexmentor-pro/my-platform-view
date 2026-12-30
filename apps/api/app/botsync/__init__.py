"""Bots' data on the platform (README §10, stage 11).

bot-bridge (infra/bot-bridge) runs on the bots' server, reads their SQLite databases
read-only every 5 minutes and pushes the tables below to POST /api/internal/botsync.
Every push carries whole tables (only the ones that changed since the last push), so a
table here is replaced as a whole: the copy matches the bots, deletions included.

What the platform does with them:
  - links accounts by Telegram ID (student_profiles.telegram_id);
  - access periods (§10.3), ЕГЭ only: students.paid_until as is. While "auto" is off the
    bot's date is only shown next to the manual one (a week of parallel running); once on,
    the sync keeps entitlements up to date: a bot-set date follows the bot, a manual date is
    replaced only by a later bot date. IELTS access stays manual (decision of 05.12.2026:
    IELTS students pay per lesson, some not through the bot);
  - payments (since 25.12.2026) — only for the money report of the master (app/pay);

  - "waiting for an invite": bot students who are not on the platform yet;
  - the student's history from the bots on the statistics pages (§10.4).
Nothing is ever written back to the bots.
"""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import audit
from app.core.clock import msk_day
from app.core.config import get_settings
from app.models import AppSetting, BotRow, Entitlement, Role, StudentProfile, User

# table → the field that keys its rows (unique within the table)
TABLES: dict[str, str] = {
    "ege.students": "id",
    "ege.assessments": "id",
    "ege.placement": "id",
    "ege.variant_attempts": "id",
    "ege.variant_answers": "id",
    "ege.practice_sessions": "id",
    "ege.practice_mistakes": "id",
    "ielts.students": "id",
    "ielts.placement": "id",
    "ielts.writing": "id",
    # payments made in the bots (25.12.2026): only for the money report (app/pay), never for access
    "ege.payments": "id",
    "ege.payment_archive": "id",  # of students deleted from the bot
    "shared.payments": "id",
}
# tables an older bridge does not send: their absence is no reason to ask for everything again
OPTIONAL_TABLES = {"ege.payments", "ege.payment_archive", "shared.payments"}
# products whose access the bots' data may set (IELTS is manual: per-lesson payments)
ACCESS_PRODUCTS = ("ege",)

STATE_KEY = "botsync"  # {"last_at", "tables": {tbl: {"rows", "at"}}, "bridge": {...}}
ACCESS_KEY = "bot_access"  # {"auto": bool}
HIDDEN_KEY = "botsync_hidden"  # {"telegram_ids": [...]}: dismissed from "waiting for an invite"

# ЕГЭ test part in the bot's mock tests: task numbers and maximum points per section
# (checked against all attempts on 05.12.2026: the sections' points add up exactly).
EGE_SECTIONS = {
    "listening": (1, 9, 12),
    "reading": (10, 18, 12),
    "grammar": (19, 29, 11),
    "vocab": (30, 36, 7),
}
EGE_TEST_MAX = sum(m for _, _, m in EGE_SECTIONS.values())


def now() -> datetime:
    return datetime.now(UTC)


def parse_day(v) -> date | None:
    """'2026-12-05', '2026-12-05 09:20:17' or '2026-12-05T…' → date; anything else → None."""
    if not isinstance(v, str) or len(v) < 10:
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        return None


def parse_time(v) -> datetime | None:
    """The bots keep UTC timestamps without a zone (SQLite CURRENT_TIMESTAMP)."""
    if not isinstance(v, str) or len(v) < 10:
        return None
    try:
        dt = datetime.fromisoformat(v.replace(" ", "T"))
    except ValueError:
        d = parse_day(v)
        return datetime(d.year, d.month, d.day, tzinfo=UTC) if d else None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def _setting(db: AsyncSession, key: str) -> dict:
    row = await db.get(AppSetting, key)
    return dict(row.value) if row else {}


async def _save_setting(db: AsyncSession, key: str, value: dict) -> None:
    row = await db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


async def is_auto(db: AsyncSession) -> bool:
    return bool((await _setting(db, ACCESS_KEY)).get("auto"))


async def set_auto(db: AsyncSession, auto: bool) -> None:
    await _save_setting(db, ACCESS_KEY, {"auto": auto})


async def hidden_ids(db: AsyncSession) -> set[int]:
    return set((await _setting(db, HIDDEN_KEY)).get("telegram_ids", []))


async def set_hidden(db: AsyncSession, telegram_id: int, hidden: bool) -> None:
    ids = await hidden_ids(db)
    (ids.add if hidden else ids.discard)(telegram_id)
    await _save_setting(db, HIDDEN_KEY, {"telegram_ids": sorted(ids)})


async def state(db: AsyncSession) -> dict:
    return await _setting(db, STATE_KEY)


def staleness(st: dict) -> tuple[int | None, bool]:
    """Minutes since the last push, and whether that is too long (never synced → not stale)."""
    last = parse_time(st.get("last_at"))
    if last is None:
        return None, False
    age = int((now() - last).total_seconds() // 60)
    return age, age >= get_settings().botsync_stale_minutes


# ── receiving a push ─────────────────────────────────────────────────────


class PayloadError(ValueError):
    pass


async def ingest(db: AsyncSession, payload: dict) -> dict:
    """Replace the tables in the payload, record the sync, update access. Commits."""
    if not isinstance(payload, dict) or not isinstance(payload.get("tables", {}), dict):
        raise PayloadError("bad_payload")
    tables = payload.get("tables") or {}
    st = await state(db)
    known = dict(st.get("tables", {}))
    at = now().isoformat()
    rows_in = 0
    for tbl, rows in tables.items():
        if tbl not in TABLES:
            continue  # a newer bridge may send more; this platform ignores what it does not know
        if not isinstance(rows, list):
            raise PayloadError(f"bad_table:{tbl}")
        key = TABLES[tbl]
        by_key: dict[int, dict] = {}
        for r in rows:
            if not isinstance(r, dict) or r.get(key) is None:
                continue
            try:
                by_key[int(r[key])] = r
            except (TypeError, ValueError):
                continue
        await db.execute(delete(BotRow).where(BotRow.tbl == tbl))
        values = []
        for k, r in by_key.items():
            tg = r.get("telegram_id")
            try:
                tg = int(tg) if tg is not None else None
            except (TypeError, ValueError):
                tg = None
            values.append({"tbl": tbl, "row_id": k, "telegram_id": tg, "data": r})
        if values:
            await db.execute(insert(BotRow), values)
        known[tbl] = {"rows": len(values), "at": at}
        rows_in += len(values)
    # tables the platform no longer takes (e.g. IELTS payments until 05.12.2026): drop the copy
    await db.execute(delete(BotRow).where(BotRow.tbl.not_in(list(TABLES))))
    known = {t: v for t, v in known.items() if t in TABLES}
    bridge = payload.get("bridge") if isinstance(payload.get("bridge"), dict) else {}
    await _save_setting(
        db,
        STATE_KEY,
        {
            "last_at": at,
            "tables": known,
            "bridge": {k: bridge[k] for k in ("version", "errors") if k in bridge},
        },
    )
    changed = await apply_access(db)
    await db.commit()
    return {
        "ok": True,
        "tables": sum(1 for t in tables if t in TABLES),
        "rows": rows_in,
        "access_changed": changed,
        # e.g. after a database restore: ask the bridge to send everything again
        "need_full": any(t not in known for t in TABLES if t not in OPTIONAL_TABLES),
    }


# ── access periods ───────────────────────────────────────────────────────


async def bot_until(db: AsyncSession, telegram_ids=None) -> dict[int, dict[str, date]]:
    """Telegram ID → {product: paid-until date from the bots}. Only ЕГЭ (`paid_until`)."""
    stmt = select(BotRow.telegram_id, BotRow.data).where(
        BotRow.tbl == "ege.students", BotRow.telegram_id.is_not(None)
    )
    if telegram_ids is not None:
        ids = [t for t in telegram_ids if t is not None]
        if not ids:
            return {}
        stmt = stmt.where(BotRow.telegram_id.in_(ids))
    out: dict[int, dict[str, date]] = {}
    for tg, d in (await db.execute(stmt)).all():
        dt = parse_day(d.get("paid_until"))
        if dt is not None:
            out.setdefault(tg, {})["ege"] = dt
    return out


async def _linked_students(db: AsyncSession, student_ids=None):
    stmt = (
        select(User, StudentProfile)
        .join(StudentProfile, StudentProfile.user_id == User.id)
        .where(
            User.role == Role.student,
            User.is_active,
            StudentProfile.telegram_id.is_not(None),
            StudentProfile.exam_code.in_(ACCESS_PRODUCTS),
        )
    )
    if student_ids is not None:
        stmt = stmt.where(User.id.in_(student_ids))
    return (await db.execute(stmt)).all()


async def apply_access(
    db: AsyncSession, *, force: bool = False, student_ids=None, actor: User | None = None
) -> int:
    """Write the bots' dates into entitlements. Runs on every sync when "auto" is on.

    force=True (the master's «взять из бота» button) sets exactly the bot's date, even an
    earlier one. Returns how many entitlements changed. Does not commit."""
    if not force and not await is_auto(db):
        return 0
    rows = await _linked_students(db, student_ids)
    dates = await bot_until(db, [p.telegram_id for _, p in rows])
    changed = 0
    for u, p in rows:
        bd = dates.get(p.telegram_id, {}).get(p.exam_code)
        if bd is None:
            continue
        src = f"bot_{p.exam_code}"
        ent = (
            await db.execute(
                select(Entitlement).where(Entitlement.user_id == u.id, Entitlement.product == p.exam_code)
            )
        ).scalar_one_or_none()
        old = ent.valid_until if ent else None
        if ent is None:
            db.add(Entitlement(user_id=u.id, product=p.exam_code, valid_until=bd, source=src))
        elif force or ent.source.startswith("bot"):
            if ent.valid_until == bd and ent.source == src:
                continue
            ent.valid_until, ent.source = bd, src
        elif bd > ent.valid_until:  # manual date: only a later bot date replaces it
            ent.valid_until, ent.source = bd, src
        else:
            continue
        changed += 1
        audit(
            db,
            actor,
            "access_bot",
            "student",
            u.id,
            product=p.exam_code,
            valid_until=str(bd),
            was=str(old) if old else None,
            forced=force,
        )
    return changed


# ── who is where ─────────────────────────────────────────────────────────


async def link_overview(db: AsyncSession) -> dict:
    """Waiting for an invite (bot students not on the platform) and platform students the
    bots do not know (no Telegram ID, or an ID no bot has)."""
    bot_students = (
        await db.execute(
            select(BotRow.tbl, BotRow.telegram_id, BotRow.data).where(
                BotRow.tbl.in_(["ege.students", "ielts.students"]), BotRow.telegram_id.is_not(None)
            )
        )
    ).all()
    on_platform = {
        tg
        for (tg,) in (
            await db.execute(
                select(StudentProfile.telegram_id).where(StudentProfile.telegram_id.is_not(None))
            )
        ).all()
    }
    hidden = await hidden_ids(db)
    dates = await bot_until(db)
    in_bots: dict[int, set[str]] = defaultdict(set)
    waiting = []
    hidden_count = 0
    for tbl, tg, d in bot_students:
        bot = tbl.split(".")[0]
        in_bots[tg].add(bot)
        if tg in on_platform:
            continue
        if tg in hidden:
            hidden_count += 1
            continue
        waiting.append(
            {
                "telegram_id": tg,
                "full_name": d.get("full_name") or "",
                "bot": bot,
                "until": dates.get(tg, {}).get(bot),
                "since": parse_day(d.get("created_at")),
            }
        )
    today = msk_day(now())
    waiting.sort(key=lambda w: (not (w["until"] and w["until"] >= today), w["full_name"].lower()))
    platform = (
        await db.execute(
            select(User.id, User.full_name, StudentProfile.telegram_id)
            .join(StudentProfile, StudentProfile.user_id == User.id)
            .where(User.role == Role.student, User.is_active)
            .order_by(User.full_name)
        )
    ).all()
    unmatched = [
        {"id": i, "full_name": n, "telegram_id": tg}
        for i, n, tg in platform
        if tg is None or tg not in in_bots
    ]
    return {
        "linked": sum(1 for _, _, tg in platform if tg is not None and tg in in_bots),
        "waiting": waiting,
        "hidden": hidden_count,
        "unmatched": unmatched,
    }


# ── statistics (§10.4) ───────────────────────────────────────────────────


async def _rows(db: AsyncSession, telegram_id: int, *tables: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {t: [] for t in tables}
    rows = await db.execute(
        select(BotRow.tbl, BotRow.data).where(BotRow.telegram_id == telegram_id, BotRow.tbl.in_(tables))
    )
    for tbl, d in rows.all():
        out[tbl].append(d)
    return out


def _pct(score, mx) -> float | None:
    try:
        return round(100 * float(score) / float(mx), 1) if mx else None
    except (TypeError, ValueError):
        return None


def _avg(xs: list[float]) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def _iso(v) -> str | None:
    t = parse_time(v)
    return t.isoformat() if t else None


async def activity_days(db: AsyncSession, telegram_id: int | None) -> dict[str, int]:
    """Days the student worked in the bots (UTC dates) → number of activities."""
    if telegram_id is None:
        return {}
    r = await _rows(
        db, telegram_id, "ege.assessments", "ege.variant_attempts", "ege.practice_sessions", "ielts.writing"
    )
    days: dict[str, int] = defaultdict(int)
    for tbl, field in (
        ("ege.assessments", "submitted_at"),
        ("ege.variant_attempts", "finished_at"),
        ("ege.practice_sessions", "created_at"),
        ("ielts.writing", "submitted_at"),
    ):
        for d in r[tbl]:
            day = parse_day(d.get(field))
            if day:
                days[day.isoformat()] += 1
    return dict(days)


async def student_bot_stats(db: AsyncSession, telegram_id: int | None) -> dict | None:
    """The student's history from the bots, ready for the statistics page; None if none."""
    if telegram_id is None:
        return None
    r = await _rows(db, telegram_id, *TABLES)
    out: dict = {}
    since30 = now() - timedelta(days=30)
    ege_student = r["ege.students"][0] if r["ege.students"] else None
    if ege_student or r["ege.assessments"] or r["ege.variant_attempts"] or r["ege.practice_sessions"]:
        writing = sorted(
            (
                {
                    "id": a.get("id"),
                    "at": _iso(a.get("submitted_at")),
                    "task": str(a.get("task_type") or ""),
                    "score": a.get("score_total"),
                    "max_score": a.get("max_score"),
                    "percent": _pct(a.get("score_total"), a.get("max_score")),
                    "variant": a.get("variant_num"),
                    "prompt": a.get("task_prompt") or "",
                    "feedback": a.get("feedback_text") or "",
                }
                for a in r["ege.assessments"]
            ),
            key=lambda x: x["at"] or "",
            reverse=True,
        )
        answers_by_attempt: dict[int, list[dict]] = defaultdict(list)
        for a in r["ege.variant_answers"]:
            answers_by_attempt[a.get("attempt_id")].append(a)
        variants = []
        for v in r["ege.variant_attempts"]:
            sections = {k: v.get(k) or 0 for k in EGE_SECTIONS}
            variants.append(
                {
                    "id": v.get("id"),
                    "at": _iso(v.get("finished_at")),
                    "variant": v.get("variant_num"),
                    "attempt_no": v.get("attempt_no"),
                    "first": bool(v.get("is_first")),
                    "sections": sections,
                    "total": v.get("test_total") or 0,
                    "percent": _pct(v.get("test_total") or 0, EGE_TEST_MAX),
                    "thresholds_missed": v.get("thresholds_missed") or "",
                }
            )
        variants.sort(key=lambda x: x["at"] or "", reverse=True)
        recent = variants[:5]
        task_pts: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for v in variants[:10]:
            for a in answers_by_attempt.get(v["id"], []):
                n = a.get("task_num")
                if isinstance(n, int):
                    task_pts[n][0] += a.get("points") or 0
                    task_pts[n][1] += a.get("max_points") or 0
        practice: dict[tuple[str, str], dict] = {}
        practice_30 = 0
        for s in r["ege.practice_sessions"]:
            k = (s.get("kind") or "", s.get("mode") or "")
            p = practice.setdefault(
                k, {"kind": k[0], "mode": k[1], "sessions": 0, "correct": 0, "total": 0, "last_at": None}
            )
            p["sessions"] += 1
            p["correct"] += s.get("correct") or 0
            p["total"] += s.get("total") or 0
            at = _iso(s.get("created_at"))
            if at and (p["last_at"] is None or at > p["last_at"]):
                p["last_at"] = at
            t = parse_time(s.get("created_at"))
            if t and t >= since30:
                practice_30 += 1
        for p in practice.values():
            p["percent"] = _pct(p["correct"], p["total"])
        placement = max(r["ege.placement"], key=lambda x: x.get("submitted_at") or "", default=None)
        w37_38 = [w["percent"] for w in writing if w["task"] in ("37", "38")]
        oral = [w["percent"] for w in writing if w["task"] not in ("37", "38")]
        out["ege"] = {
            "writing": writing,
            "writing_percent": _avg(w37_38[:5]),
            "oral_percent": _avg(oral[:5]),
            "variants": variants,
            "variant_percent": recent[0]["percent"] if recent else None,
            "sections": {
                k: {"max": mx, "percent": _avg([_pct(v["sections"][k], mx) for v in recent])}
                for k, (_, _, mx) in EGE_SECTIONS.items()
            },
            "tasks": [
                {"task": n, "percent": _pct(p, m), "points": p, "max_points": m}
                for n, (p, m) in sorted(task_pts.items())
                if m
            ],
            "practice": sorted(practice.values(), key=lambda p: (p["percent"] is None, p["percent"] or 0)),
            "practice_30": practice_30,
            "mistakes": sorted(
                (
                    {
                        "at": _iso(m.get("created_at")),
                        "kind": m.get("kind") or "",
                        "mode": m.get("mode") or "",
                        "prompt": m.get("prompt") or "",
                        "chosen": m.get("chosen") or "",
                        "correct": m.get("correct_answer") or "",
                    }
                    for m in r["ege.practice_mistakes"]
                ),
                key=lambda x: x["at"] or "",
                reverse=True,
            )[:30],
            "placement": {
                "at": _iso(placement.get("submitted_at")),
                "level": placement.get("level"),
                "score": placement.get("score"),
                "grammar": placement.get("grammar_score"),
                "vocabulary": placement.get("vocabulary_score"),
                "reading": placement.get("reading_score"),
                "word_formation": placement.get("wf_score"),
            }
            if placement
            else None,
        }
    ielts_student = r["ielts.students"][0] if r["ielts.students"] else None
    if ielts_student or r["ielts.writing"]:
        placement = max(r["ielts.placement"], key=lambda x: x.get("submitted_at") or "", default=None)
        out["ielts"] = {
            "writing": sorted(
                (
                    {
                        "id": w.get("id"),
                        "at": _iso(w.get("submitted_at")),
                        "task": w.get("task_type") or "",
                        "band": w.get("band_overall"),
                        "criteria": {k: w.get(f"band_{k}") for k in ("ta", "cc", "lr", "gra")},
                        "prompt": w.get("task_prompt") or "",
                        "feedback": w.get("feedback") or "",
                    }
                    for w in r["ielts.writing"]
                ),
                key=lambda x: x["at"] or "",
                reverse=True,
            ),
            "placement": {
                "at": _iso(placement.get("submitted_at")),
                "level": placement.get("level"),
                "band": placement.get("band_estimate"),
                "score": placement.get("score"),
            }
            if placement
            else None,
        }
    return out or None

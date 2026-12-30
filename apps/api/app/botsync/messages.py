"""Messages the bots send for the platform: invites and sign-in links (stage 11).

The platform never holds a bot token. It queues a message (who, which bot, what kind,
the link); bot-bridge on the bots' server calls POST /api/internal/botsync/outbox every
minute, gets the queue, checks every message (the student is in that bot, the link is
ours), builds the text from its own templates, sends it and reports back.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import BotMessage, BotRow, User

KINDS = ("invite", "login", "test")
# reminders to students (app/reminders.py) and the master's weekly report (app/jobs.py)
REMINDERS = ("hw_new", "hw_due", "hw_nudge", "slot_moved", "practice")
REPORT = "week_report"
NEW_KINDS_VERSION = 4  # the bridge that knows them
PRACTICE_VERSION = 5  # … and «Работа над ошибками» (30.12.2026)
BOTS = ("ege", "ielts")
# a message nobody picked up in time is useless: the link inside has expired or is stale
TTL = {
    "login": timedelta(minutes=15),
    "invite": timedelta(days=2),
    "test": timedelta(hours=1),
    **{k: timedelta(hours=3) for k in REMINDERS},
    REPORT: timedelta(days=1),
}
CLAIM_TIMEOUT = timedelta(minutes=10)  # taken but not reported: offer it again
MAX_ATTEMPTS = 3
BATCH = 30


def now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def enabled() -> bool:
    return bool(get_settings().botsync_secret)


async def bots_of(db: AsyncSession, telegram_ids) -> dict[int, set[str]]:
    """Telegram ID → the bots that know this student."""
    ids = [t for t in telegram_ids if t]
    if not ids:
        return {}
    rows = await db.execute(
        select(BotRow.telegram_id, BotRow.tbl).where(
            BotRow.tbl.in_(["ege.students", "ielts.students"]), BotRow.telegram_id.in_(ids)
        )
    )
    out: dict[int, set[str]] = {}
    for tg, tbl in rows.all():
        out.setdefault(tg, set()).add(tbl.split(".")[0])
    return out


def pick_bot(bots: set[str], exam_code: str | None) -> str | None:
    """The bot of the student's exam if they are in it, otherwise any bot they are in."""
    if not bots:
        return None
    if exam_code in bots:
        return exam_code
    return sorted(bots)[0]


async def bot_for(db: AsyncSession, telegram_id: int | None, exam_code: str | None) -> str | None:
    if not telegram_id or not enabled():
        return None
    return pick_bot((await bots_of(db, [telegram_id])).get(telegram_id, set()), exam_code)


def queue(
    db: AsyncSession,
    *,
    kind: str,
    bot: str,
    telegram_id: int,
    student: User | None = None,
    url: str | None = None,
    actor: User | None = None,
    data: dict | None = None,
    ref: str | None = None,
    not_before: datetime | None = None,
) -> BotMessage:
    m = BotMessage(
        student_id=student.id if student else None,
        telegram_id=telegram_id,
        bot=bot,
        kind=kind,
        url=url,
        status="queued",
        data=data,
        ref=ref,
        not_before=not_before,
        created_by=actor.id if actor else None,
    )
    db.add(m)
    return m


async def take(db: AsyncSession) -> list[dict]:
    """For the bridge: expire stale messages, hand out the queue (marks it "sending")."""
    t = now()
    for m in (
        await db.execute(select(BotMessage).where(BotMessage.status.in_(["queued", "sending"])))
    ).scalars():
        if t - _aware(m.not_before or m.created_at) > TTL.get(m.kind, timedelta(hours=1)):
            m.status, m.error = "failed", "не отправлено вовремя"
        elif m.status == "sending" and m.attempts >= MAX_ATTEMPTS:
            m.status, m.error = "failed", "мост не подтвердил отправку"
    from app import reminders

    await reminders.drop_stale(db)  # homework handed in or deleted, a class moved again
    stmt = (
        select(BotMessage)
        .where(
            or_(BotMessage.not_before.is_(None), BotMessage.not_before <= t),
            or_(
                BotMessage.status == "queued",
                (BotMessage.status == "sending") & (BotMessage.claimed_at < t - CLAIM_TIMEOUT),
            )
        )
        .order_by(BotMessage.id)
        .limit(BATCH)
    )
    out = []
    for m in (await db.execute(stmt)).scalars():
        m.status, m.claimed_at, m.attempts = "sending", t, m.attempts + 1
        msg = {"id": m.id, "bot": m.bot, "kind": m.kind, "telegram_id": m.telegram_id, "url": m.url}
        out.append({**msg, "data": m.data} if m.data else msg)
    return out


async def bridge_ready(db: AsyncSession, need: int = NEW_KINDS_VERSION) -> bool:
    """Does the bridge on the bots' server know the reminders and the weekly report?"""
    from app import botsync

    version = str(((await botsync.state(db)).get("bridge") or {}).get("version") or "")
    return enabled() and version.isdigit() and int(version) >= need


async def report(db: AsyncSession, results: list) -> int:
    """The bridge says what it sent. Returns how many messages were updated."""
    n = 0
    for r in results:
        if not isinstance(r, dict) or not isinstance(r.get("id"), int):
            continue
        m = await db.get(BotMessage, r["id"])
        if m is None or m.status != "sending":
            continue
        if r.get("ok"):
            m.status, m.sent_at, m.error = "sent", now(), ""
        else:
            m.status, m.error = "failed", str(r.get("error") or "ошибка")[:300]
        n += 1
    return n


async def last_by_student(db: AsyncSession, student_ids, kind: str = "invite") -> dict[int, dict]:
    """The latest message of this kind per student, for the Students page."""
    if not student_ids:
        return {}
    rows = await db.execute(
        select(BotMessage)
        .where(BotMessage.student_id.in_(list(student_ids)), BotMessage.kind == kind)
        .order_by(BotMessage.id)
    )
    out: dict[int, dict] = {}
    for m in rows.scalars():
        out[m.student_id] = {
            "status": m.status,
            "bot": m.bot,
            "at": _aware(m.sent_at or m.created_at),
            "error": m.error,
        }
    return out

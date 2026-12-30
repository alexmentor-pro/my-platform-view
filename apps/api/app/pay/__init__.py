"""Classes held → what students owe and what teachers are to be paid (25.12.2026).

A class counts when it is ended, its outcome is `held` and its day has come. No-shows and
cancelled classes cost nobody anything (the owner's decision). What a class costs comes from the
rate in force on its Moscow day (`rates`, dated), so a new rate never changes past weeks.

All money is in kopecks / cents (integers). A student is always charged in roubles; a teacher's
rate is in roubles or dollars. Every balance starts on BALANCE_FROM (or on the day of the
student's first rate, if that is later): earlier payments and classes are history the platform
saw only in part. What a student came with, prepaid or owed, is their opening balance.

The platform pays nobody: a payout is the master's note that the money was given.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.botsync import parse_time
from app.core.clock import MSK, msk_day, msk_today
from app.models import (
    AppSetting,
    BotRow,
    Group,
    GroupMember,
    LessonSlot,
    Rate,
    Role,
    StudentPayment,
    StudentProfile,
    User,
)

CURRENCIES = ("RUB", "USD")
USD_KEY = "usd_rate"  # {"rate": 80.12, "on": "2026-12-25", "manual": bool}
# the bots: IELTS (every student who is not ЕГЭ pays there), ЕГЭ, and the ЕГЭ bot's archive, where the
# payments of a student deleted from the bot go
# students' balances count classes and payments from this day (the owner's decision of 25.12.2026)
BALANCE_FROM = date(2027, 1, 1)
PAYMENT_TABLES = ("shared.payments", "ege.payments", "ege.payment_archive")


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# ── ending a class ───────────────────────────────────────────────────────


async def members(db: AsyncSession, s: LessonSlot) -> list[int]:
    """Who was in the class: the student, or the group's members who had joined by its day."""
    if s.student_id:
        return [s.student_id]
    rows = await db.execute(
        select(GroupMember.student_id, GroupMember.joined_at).where(GroupMember.group_id == s.group_id)
    )
    day = msk_day(s.starts_at)
    return sorted(sid for sid, joined in rows if msk_day(joined) <= day)


async def close_class(db: AsyncSession, s: LessonSlot, outcome: str | None = None) -> None:
    """The class is over. Without an outcome («Закончить урок») one given by hand stays."""
    if outcome or s.ended_at is None:
        s.auto_held = None  # closed by a person; the platform sets its own mark after this
    s.ended_at = s.ended_at or datetime.now(UTC)
    s.outcome = outcome or s.outcome or "held"
    if s.group_id and s.attendees is None:
        s.attendees = await members(db, s)


def reopen_class(s: LessonSlot) -> None:
    if s.payout_id is None:
        s.ended_at = s.outcome = s.attendees = s.auto_held = None


def ensure_unpaid(s: LessonSlot, user: User) -> None:
    """A class the teacher has been paid for is closed for changes (undo the payout first).
    A teacher is told only that it is closed: nothing about money is shown to them."""
    if s.payout_id is not None:
        code = "class_already_paid" if user.role == Role.master else "class_locked"
        raise HTTPException(status.HTTP_409_CONFLICT, code)


async def ensure_settled(db: AsyncSession, whose, user: User) -> None:
    """Before a group or a student is erased together with their classes: a hired teacher must
    not lose lessons they have not been paid for."""
    rows = await db.execute(
        select(LessonSlot)
        .join(User, User.id == LessonSlot.teacher_id)
        .where(whose, User.role == Role.teacher, LessonSlot.ended_at.is_not(None))
    )
    if any(held(s) and s.payout_id is None for s in rows.scalars()):
        code = "unpaid_classes" if user.role == Role.master else "ask_the_master"
        raise HTTPException(status.HTTP_409_CONFLICT, code)


def held(s: LessonSlot) -> bool:
    return s.ended_at is not None and s.outcome in (None, "held") and msk_day(s.starts_at) <= msk_today()


# ── rates ────────────────────────────────────────────────────────────────


class Rates:
    """The rate of a class: of this teacher with this student or group, in force on its day."""

    def __init__(self, rows: list[Rate]):
        self.by: dict[tuple, list[Rate]] = defaultdict(list)
        for r in sorted(rows, key=lambda r: (r.valid_from, r.id)):
            self.by[(r.teacher_id, r.group_id, r.student_id)].append(r)

    def on(self, teacher_id: int, group_id: int | None, student_id: int | None, day: date) -> Rate | None:
        found = [r for r in self.by[(teacher_id, group_id, student_id)] if r.valid_from <= day]
        return found[-1] if found else None

    def of(self, s: LessonSlot) -> Rate | None:
        return self.on(s.teacher_id, s.group_id, s.student_id, msk_day(s.starts_at))


async def load_rates(db: AsyncSession) -> Rates:
    return Rates(list((await db.execute(select(Rate))).scalars()))


# ── the dollar ───────────────────────────────────────────────────────────


async def usd_rate(db: AsyncSession) -> dict:
    row = await db.get(AppSetting, USD_KEY)
    return dict(row.value) if row else {"rate": None, "on": None, "manual": False}


async def set_usd(db: AsyncSession, rate: float | None, *, on: date, manual: bool) -> None:
    value = {"rate": rate, "on": on.isoformat(), "manual": manual}
    row = await db.get(AppSetting, USD_KEY)
    if row is None:
        db.add(AppSetting(key=USD_KEY, value=value))
    else:
        row.value = value


def parse_cbr(xml: str) -> float | None:
    """The Bank of Russia's daily rates (XML_daily.asp): roubles for one US dollar."""
    from xml.etree import ElementTree

    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        return None
    for v in ElementTree.fromstring(xml).iter("Valute"):
        if v.findtext("CharCode") == "USD":
            value = float((v.findtext("Value") or "").replace(",", "."))
            rate = value / int(v.findtext("Nominal") or 1)
            return round(rate, 4) if 1 < rate < 10_000 else None
    return None


async def refresh_usd(db: AsyncSession) -> bool:
    """Once a day; a rate typed in by hand stays until the master goes back to the automatic one."""
    now = await usd_rate(db)
    if now.get("manual") or now.get("on") == msk_today().isoformat():
        return False
    import httpx

    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as c:
        r = await c.get("https://www.cbr.ru/scripts/XML_daily.asp")
        r.raise_for_status()
        rate = parse_cbr(r.content.decode("windows-1251"))
    if rate is None:
        return False
    await set_usd(db, rate, on=msk_today(), manual=False)
    await db.commit()
    return True


def in_rub(money: dict[str, int], usd: float | None) -> int | None:
    """All of it in kopecks; None if there are dollars and no rate for them."""
    if money.get("USD") and not usd:
        return None
    return money.get("RUB", 0) + round(money.get("USD", 0) * (usd or 0))


# ── payments ─────────────────────────────────────────────────────────────


def bot_payment(r: BotRow) -> tuple[date, int] | None:
    """(Moscow day, kopecks) of a confirmed payment in a bot."""
    d = r.data
    # shared.payments keep a plain date; the ЕГЭ bot — the UTC moment the payment was confirmed
    at = parse_time(d.get("paid_at"))
    try:
        amount = round(float(d.get("amount_rub") or 0) * 100)
    except (TypeError, ValueError):
        return None
    if at is None or not amount or d.get("status") not in (None, "confirmed"):
        return None
    return msk_day(at), amount


async def auto_payments(db: AsyncSession) -> list[tuple[int, date, int]]:
    """(student, day, kopecks) for every class held with a student whose classes always count as paid."""
    ids = set((await db.execute(select(StudentProfile.user_id).where(StudentProfile.always_paid))).scalars())
    if not ids:
        return []
    groups = select(GroupMember.group_id).where(GroupMember.student_id.in_(ids))
    slots = await db.execute(
        select(LessonSlot).where(
            LessonSlot.ended_at.is_not(None),
            or_(LessonSlot.student_id.in_(ids), LessonSlot.group_id.in_(groups)),
        )
    )
    rates = await load_rates(db)
    out = []
    for s in slots.scalars().all():
        r = rates.of(s)
        if not held(s) or r is None or not r.student_rate:
            continue
        who = s.attendees if s.attendees is not None else await members(db, s)
        out += [(sid, msk_day(s.starts_at), r.student_rate) for sid in who if sid in ids]
    return out


async def payments(db: AsyncSession, student_ids: list[int]) -> dict[int, list[dict]]:
    """Every payment of these students, from the bots (by Telegram ID) and typed in by hand."""
    out: dict[int, list[dict]] = defaultdict(list)
    if not student_ids:
        return out
    prof = await db.execute(
        select(StudentProfile.telegram_id, StudentProfile.user_id).where(
            StudentProfile.user_id.in_(student_ids), StudentProfile.telegram_id.is_not(None)
        )
    )
    by_tg = {tg: sid for tg, sid in prof}
    rows = await db.execute(
        select(BotRow).where(BotRow.tbl.in_(PAYMENT_TABLES), BotRow.telegram_id.in_(list(by_tg)))
    )
    for r in rows.scalars():
        if (got := bot_payment(r)) is None:
            continue
        out[by_tg[r.telegram_id]].append(
            {"id": None, "on": got[0], "amount": got[1], "source": r.tbl.split(".")[0], "note": ""}
        )
    typed = await db.execute(select(StudentPayment).where(StudentPayment.student_id.in_(student_ids)))
    for p in typed.scalars():
        out[p.student_id].append(
            {
                "id": p.id,
                "on": p.paid_on,
                "amount": p.amount,
                "source": "opening" if p.opening else "manual",
                "note": p.note,
            }
        )
    for sid, day, amount in await auto_payments(db):
        if sid in student_ids:
            out[sid].append({"id": None, "on": day, "amount": amount, "source": "auto", "note": ""})
    for items in out.values():
        items.sort(key=lambda x: x["on"])
    return out


# ── the weekly report ────────────────────────────────────────────────────


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


async def report(db: AsyncSession, week: date) -> dict:
    """The week from Monday `week` to Sunday, and what is owed by the end of it."""
    start, end = monday(week), monday(week) + timedelta(days=6)
    usd = (await usd_rate(db)).get("rate")
    rates = await load_rates(db)
    users = {u.id: u for u in (await db.execute(select(User))).scalars()}
    groups = {g.id: g.name for g in (await db.execute(select(Group))).scalars()}
    profiles = list((await db.execute(select(StudentProfile))).scalars())
    teacher_of = {p.user_id: p.teacher_id for p in profiles}
    always = {p.user_id for p in profiles if p.always_paid}
    begin = datetime.combine(start, datetime.min.time(), tzinfo=MSK)
    # classes that ended, and the ones of this week nobody has marked yet
    slots = list(
        (
            await db.execute(
                select(LessonSlot)
                .where(
                    or_(LessonSlot.ended_at.is_not(None), LessonSlot.starts_at >= begin),
                    LessonSlot.starts_at < begin + timedelta(days=7),
                )
                .order_by(LessonSlot.starts_at)
            )
        ).scalars()
    )
    now = datetime.now(UTC)
    from app.schedule.presence import together

    seen = await together(db, [s.id for s in slots if msk_day(s.starts_at) >= start])

    teachers: dict[int, dict] = {}

    def of(tid: int) -> dict:
        u = users[tid]
        return teachers.setdefault(
            tid,
            {
                "teacher_id": tid,
                "name": u.full_name,
                "hired": u.role == Role.teacher,
                "held": 0,
                "no_show": 0,
                "cancelled": 0,
                "unmarked": 0,
                "no_rate": 0,
                "value": 0,
                "earned": defaultdict(int),
                "owed": defaultdict(int),
                "owed_lessons": 0,
            },
        )

    # a student's account starts with their first rate, their own or their group's
    since: dict[int, date] = {}
    charged: dict[int, int] = defaultdict(int)
    count: dict[int, int] = defaultdict(int)
    for u in users.values():
        if u.role == Role.teacher and u.is_active:
            of(u.id)
    journal = []
    who: dict[int, list[int]] = {}
    for s in slots:
        who[s.id] = s.attendees if s.attendees is not None else await members(db, s)
    for rows in rates.by.values():
        for r in rows:
            if r.student_id and r.student_rate:
                since[r.student_id] = min(since.get(r.student_id, r.valid_from), r.valid_from)
    for s in slots:
        r = rates.of(s)
        if held(s) and s.group_id and r and r.student_rate:
            for sid in who[s.id]:
                since[sid] = min(since.get(sid, r.valid_from), r.valid_from)
    for s in slots:
        day = msk_day(s.starts_at)
        r = rates.of(s)
        in_week = day >= start
        ok = held(s)
        if ok and r:
            for sid in who[s.id] if day >= BALANCE_FROM else ():
                charged[sid] += r.student_rate
        if ok:
            t = of(s.teacher_id)
            if in_week:
                t["held"] += 1
                for sid in who[s.id]:
                    count[sid] += 1
                if r:
                    t["value"] += r.student_rate * len(who[s.id])
                    t["earned"][r.currency] += r.teacher_rate
            if t["hired"] and s.payout_id is None:
                if r:
                    t["owed"][r.currency] += r.teacher_rate
                    t["owed_lessons"] += 1
                else:
                    t["no_rate"] += 1
        elif in_week and s.ended_at is not None and s.outcome in ("no_show", "cancelled"):
            of(s.teacher_id)[s.outcome] += 1
        elif in_week and s.ended_at is None and _aware(s.starts_at) + timedelta(minutes=s.minutes) < now:
            of(s.teacher_id)["unmarked"] += 1
        if in_week and (s.ended_at is not None or _aware(s.starts_at) < now):
            target = groups.get(s.group_id) if s.group_id else None
            journal.append(
                {
                    "slot_id": s.id,
                    "starts_at": _aware(s.starts_at),
                    "teacher_id": s.teacher_id,
                    "teacher": users[s.teacher_id].full_name,
                    "target": target or (users[s.student_id].full_name if s.student_id else "?"),
                    "students": len(who[s.id]),
                    "outcome": (s.outcome or "held") if s.ended_at is not None else None,
                    "auto": bool(s.auto_held),
                    "together": max(seen[s.id].values(), default=0) if s.id in seen else 0,
                    "student_rate": r.student_rate if r else None,
                    "teacher_rate": r.teacher_rate if r else None,
                    "currency": r.currency if r else None,
                    "paid": s.payout_id is not None,
                }
            )

    active = [
        u.id
        for u in users.values()
        if u.role == Role.student and (u.is_active or count[u.id] or charged[u.id])
    ]
    paid = await payments(db, active)
    counting = min(end, msk_today()) >= BALANCE_FROM
    students = []
    for sid in active:
        items = [p for p in paid[sid] if p["on"] <= end and p["source"] != "opening"]
        opening = sum(p["amount"] for p in paid[sid] if p["source"] == "opening")
        first = max(since[sid], BALANCE_FROM) if sid in since else None
        got = sum(p["amount"] for p in items if first and p["on"] >= first)
        on = first is not None and counting
        tid = teacher_of.get(sid)
        students.append(
            {
                "student_id": sid,
                "name": users[sid].full_name,
                "teacher": users[tid].full_name if tid in users else "",
                "lessons": count[sid],
                "paid_week": sum(p["amount"] for p in items if p["on"] >= start),
                "last_paid_on": items[-1]["on"] if items else None,
                "since": first,  # null — no rate, nothing to count
                "opening": opening,
                "always_paid": sid in always,
                "paid": got if on else None,
                "charged": charged[sid] if on else None,
                "balance": opening + got - charged[sid] if on else None,  # null — not counted yet
            }
        )
    students.sort(key=lambda x: (x["balance"] is None, x["balance"] or 0, x["name"]))

    out = []
    for t in teachers.values():
        if not t["hired"]:
            t["earned"] = {}
        earned = in_rub(t["earned"], usd)
        t["earned_rub"] = earned
        t["margin"] = t["value"] - earned if t["hired"] and earned is not None else None
        t["owed_rub"] = in_rub(t["owed"], usd)
        t["earned"] = {k: v for k, v in t["earned"].items() if v}
        t["owed"] = {k: v for k, v in t["owed"].items() if v}
        out.append(t)
    out.sort(key=lambda t: (not t["hired"], t["name"]))
    hired = [t for t in out if t["hired"]]

    def total(key: str) -> int | None:
        return None if any(t[key] is None for t in hired) else sum(t[key] for t in hired)

    return {
        "start": start,
        "end": end,
        "usd": await usd_rate(db),
        "teachers": out,
        "total": {
            "held": sum(t["held"] for t in out),
            "unmarked": sum(t["unmarked"] for t in out),
            "no_rate": sum(t["no_rate"] for t in out),
            "value": sum(t["value"] for t in out),
            "earned_rub": total("earned_rub"),
            "margin": total("margin"),
            "owed_rub": total("owed_rub"),
            "paid_week": sum(s["paid_week"] for s in students),
        },
        "students": students,
        "lessons": journal,
    }

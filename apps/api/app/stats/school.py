"""«Школа» (25.12.2026): the whole school month by month, for the master only.

One set of figures is counted for any stretch of time, so a month that is still going is compared
with the same days of the month before. Money is in kopecks, as in app/pay; what hired teachers
earned in dollars is turned into roubles at the rate the platform has now."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter
from sqlalchemy import func, select

from app import botsync, pay
from app.auth.deps import DB, Master
from app.core.clock import MSK, msk_day, msk_today
from app.models import (
    Answer,
    Assignment,
    AssignmentMode,
    Attempt,
    BotRow,
    GroupMember,
    LessonSlot,
    Role,
    StudentPayment,
    StudentProfile,
    User,
)
from app.schedule import presence
from app.stats.parents import _aware, bounds, previous_month

router = APIRouter(tags=["school"])

MONTHS_BACK = 6
QUIET_DAYS = 10


class School:
    """Everything the figures need, read once."""

    async def load(self, db, since: datetime) -> School:
        self.now = datetime.now(UTC)
        self.users = {u.id: u for u in (await db.execute(select(User))).scalars()}
        profiles = list((await db.execute(select(StudentProfile))).scalars())
        self.teacher_of = {p.user_id: p.teacher_id for p in profiles}
        self.rates = await pay.load_rates(db)
        self.usd = (await pay.usd_rate(db)).get("rate")
        members: dict[int, list[int]] = defaultdict(list)
        for gid, sid in await db.execute(select(GroupMember.group_id, GroupMember.student_id)):
            members[gid].append(sid)

        self.slots = list(
            (await db.execute(select(LessonSlot).where(LessonSlot.starts_at >= since))).scalars()
        )
        self.seen = await presence.together(db, [s.id for s in self.slots])
        self.who = {}
        for s in self.slots:
            if s.ended_at is not None:
                self.who[s.id] = s.attendees if s.attendees is not None else await pay.members(db, s)

        # when each student did something: tasks here, tasks in the bots, classes they were at
        self.active: dict[int, set[date]] = defaultdict(set)
        for col in (Attempt.started_at, Attempt.submitted_at):
            for sid, at in await db.execute(select(Attempt.student_id, col).where(col >= since)):
                self.active[sid].add(msk_day(at))
        rows = await db.execute(
            select(Attempt.student_id, func.max(Answer.updated_at))
            .join(Answer, Answer.attempt_id == Attempt.id)
            .where(Answer.updated_at >= since)
            .group_by(Attempt.id, Attempt.student_id)
        )
        for sid, at in rows:
            self.active[sid].add(msk_day(at))
        for p in profiles:
            for day in await botsync.activity_days(db, p.telegram_id):
                self.active[p.user_id].add(date.fromisoformat(day))
        for s in self.slots:
            if pay.held(s):
                for sid in self.who[s.id]:
                    self.active[sid].add(msk_day(s.starts_at))

        # homework: one line for every student it was given to
        handed = {
            (a.assignment_id, a.student_id): a
            for a in (await db.execute(select(Attempt).where(Attempt.submitted_at.is_not(None)))).scalars()
        }
        works = await db.execute(
            select(Assignment).where(
                Assignment.mode != AssignmentMode.lesson,
                Assignment.practice.is_(False),
                func.coalesce(Assignment.due_at, Assignment.created_at) >= since,
            )
        )
        self.works = []
        for a in works.scalars():
            at = _aware(a.due_at or a.created_at)
            for sid in [a.student_id] if a.student_id else members[a.group_id]:
                t = handed.get((a.id, sid))
                if t or at <= self.now:
                    self.works.append((at, sid, t))

        # payments: from the bots, whoever paid, and the ones typed in (an opening balance is no income)
        by_tg = {p.telegram_id: p.user_id for p in profiles if p.telegram_id}
        self.payments = []  # (day, kopecks, student or None, name, where)
        for r in (await db.execute(select(BotRow).where(BotRow.tbl.in_(pay.PAYMENT_TABLES)))).scalars():
            if got := pay.bot_payment(r):
                sid = by_tg.get(r.telegram_id)
                name = self.users[sid].full_name if sid in self.users else str(r.data.get("name") or "?")
                self.payments.append((*got, sid, name, r.tbl.split(".")[0]))
        typed = select(StudentPayment).where(StudentPayment.amount > 0, ~StudentPayment.opening)
        for p in (await db.execute(typed)).scalars():
            name = self.users[p.student_id].full_name
            self.payments.append((p.paid_on, p.amount, p.student_id, name, "manual"))
        for sid, day, amount in await pay.auto_payments(db):
            self.payments.append((day, amount, sid, self.users[sid].full_name, "auto"))
        return self

    def figures(self, start: date, end: date, teacher: int | None = None) -> dict:
        """From `start` up to, not including, `end` (Moscow days); of the school or of one teacher."""

        def mine(sid: int) -> bool:
            return teacher is None or self.teacher_of.get(sid) == teacher

        held = missed = unmarked = no_rate = unseen = value = 0
        earned: dict[str, int] = defaultdict(int)
        for s in self.slots:
            if not start <= msk_day(s.starts_at) < end or teacher not in (None, s.teacher_id):
                continue
            if s.ended_at is None:
                unmarked += _aware(s.starts_at) + timedelta(minutes=s.minutes) < self.now
            elif not pay.held(s):
                missed += s.outcome in ("no_show", "cancelled")
            else:
                held += 1
                r = self.rates.of(s)
                if r:
                    value += r.student_rate * len(self.who[s.id])
                hired = self.users[s.teacher_id].role == Role.teacher
                if hired and r:
                    earned[r.currency] += r.teacher_rate
                no_rate += r is None
                # a hired teacher marked it held, but the live lesson did not see them long enough
                unseen += hired and max(self.seen[s.id].values(), default=0) * 60 < presence.ENOUGH
        given = done = 0
        results = []
        for at, sid, t in self.works:
            if start <= msk_day(at) < end and mine(sid):
                given += 1
                done += t is not None
                if t and t.max_score:
                    results.append(100 * (t.score or 0) / t.max_score)
        students = [u for u in self.users.values() if u.role == Role.student and mine(u.id)]
        out = {
            "active": sum(any(start <= d < end for d in self.active[u.id]) for u in students),
            "joined": sum(start <= msk_day(u.created_at) < end for u in students),
            "held": held,
            "missed": missed,
            "unmarked": unmarked,
            "no_rate": no_rate,
            "unseen": unseen,
            "value": value,
            "earned_rub": pay.in_rub(earned, self.usd),
            "homework_given": given,
            "homework_done": done,
            "avg_percent": round(sum(results) / len(results)) if results else None,
        }
        if teacher is None:
            got = [p for p in self.payments if start <= p[0] < end]
            out["income"] = sum(p[1] for p in got)
            out["income_unlinked"] = sum(
                p[1] for p in got if p[2] is None
            )  # paid in a bot, not a student here
            out["left"] = None if out["earned_rub"] is None else out["income"] - out["earned_rub"]
        return out

    def payers(self, start: date, end: date) -> list[dict]:
        """Who paid how much, students of the platform and the bots' other payers alike."""
        out: dict = {}
        for on, amount, sid, name, source in self.payments:
            if not start <= on < end:
                continue
            x = out.setdefault(
                sid or name,
                {
                    "student_id": sid,
                    "name": name,
                    "amount": 0,
                    "payments": 0,
                    "last_on": on,
                    "sources": set(),
                },
            )
            x["amount"] += amount
            x["payments"] += 1
            x["last_on"] = max(x["last_on"], on)
            x["sources"].add(source)
        lessons: dict[int, int] = defaultdict(int)
        for s in self.slots:
            if start <= msk_day(s.starts_at) < end and pay.held(s):
                for sid in self.who[s.id]:
                    lessons[sid] += 1
        for sid in lessons.keys() - out.keys():  # had classes and paid nothing this month
            u = self.users[sid]
            out[sid] = {
                "student_id": sid,
                "name": u.full_name,
                "amount": 0,
                "payments": 0,
                "last_on": None,
                "sources": set(),
            }
        for x in out.values():
            x["sources"] = sorted(x["sources"])
            x["lessons"] = lessons.get(x["student_id"], 0)
            tid = self.teacher_of.get(x["student_id"])
            x["teacher"] = self.users[tid].full_name if tid in self.users else ""
        return sorted(out.values(), key=lambda x: (-x["amount"], x["name"]))


@router.get("/school")
async def school(db: DB, _: Master, month: str | None = None):
    today = msk_today()
    month = month or f"{today:%Y-%m}"
    bounds(month)  # 422 for anything but a month
    names = [month]
    while len(names) < MONTHS_BACK:
        names.append(previous_month(date.fromisoformat(f"{names[-1]}-01")))
    first = bounds(names[-1])[0]
    # who has gone quiet is counted back from today, whatever month is open
    s = await School().load(db, min(first, datetime.combine(today, time(), tzinfo=MSK) - timedelta(days=90)))

    def days(m: str) -> tuple[date, date]:
        a, b = bounds(m)
        return a.date(), b.date()

    start, end = days(month)
    before, before_end = days(names[1])
    running = start <= today < end
    if running:
        before_end = min(before_end, before + (today - start) + timedelta(days=1))

    staff = sorted(
        (u for u in s.users.values() if u.role in (Role.teacher, Role.master)), key=lambda u: u.full_name
    )
    teachers = []
    for u in staff:
        f = s.figures(start, end, u.id)
        count = sum(
            tid == u.id and sid in s.users and s.users[sid].is_active for sid, tid in s.teacher_of.items()
        )
        if u.is_active or f["held"] or f["homework_given"]:
            hired = u.role == Role.teacher
            teachers.append({"teacher_id": u.id, "name": u.full_name, "hired": hired, "students": count, **f})
    teachers.sort(key=lambda t: not t["hired"])

    upcoming: dict[int, datetime] = {}
    rows = await db.execute(
        select(LessonSlot.student_id, GroupMember.student_id, func.min(LessonSlot.starts_at))
        .outerjoin(GroupMember, GroupMember.group_id == LessonSlot.group_id)
        .where(LessonSlot.starts_at >= s.now, LessonSlot.ended_at.is_(None))
        .group_by(LessonSlot.student_id, GroupMember.student_id)
    )
    for alone, member, at in rows:
        sid = alone or member
        if sid and (sid not in upcoming or _aware(at) < upcoming[sid]):
            upcoming[sid] = _aware(at)
    quiet = []
    current = [u for u in s.users.values() if u.role == Role.student and u.is_active]
    for u in current:
        last = max((d for d in s.active[u.id] if d <= today), default=None)
        if (today - (last or msk_day(u.created_at))).days >= QUIET_DAYS:
            tid = s.teacher_of.get(u.id)
            quiet.append(
                {
                    "student_id": u.id,
                    "name": u.full_name,
                    "teacher": s.users[tid].full_name if tid in s.users else "",
                    "last_on": last,
                    "next_class": upcoming.get(u.id),
                }
            )
    quiet.sort(key=lambda q: (q["last_on"] is not None, q["last_on"] or today, q["name"]))
    balances = (await pay.report(db, today))["students"]
    return {
        "month": month,
        "running": running,
        "students": len(current),
        "now": s.figures(start, end),
        "before": s.figures(before, before_end),
        "months": [{"month": m, **s.figures(*days(m))} for m in names],
        "teachers": teachers,
        "payers": s.payers(start, end),
        "quiet": quiet,
        "quiet_days": QUIET_DAYS,
        "debtors": [
            {k: x[k] for k in ("student_id", "name", "teacher", "balance", "last_paid_on")}
            for x in balances
            if (x["balance"] or 0) < 0
        ],
    }

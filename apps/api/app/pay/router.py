"""Lessons and money: the master's weekly report, rates, payouts. All of it is the master's:
teachers see nothing about money (the owner's decision of 25.12.2026)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update

from app import pay
from app.audit import audit
from app.auth.deps import DB, Master
from app.core.clock import msk_day, msk_today
from app.models import Group, LessonSlot, Payout, Rate, Role, StudentPayment, StudentProfile, User
from app.people.scope import not_found

router = APIRouter(tags=["pay"])

MAX_MONEY = 100_000_000  # a million roubles in kopecks: a typo guard


@router.get("/pay/report")
async def weekly_report(db: DB, _: Master, week: date | None = None):
    return await pay.report(db, week or msk_today())


class UsdIn(BaseModel):
    rate: float | None = Field(default=None, gt=1, lt=10_000)  # null — back to the Central Bank's


@router.put("/pay/usd")
async def set_usd(data: UsdIn, db: DB, master: Master):
    if data.rate is None:
        await pay.set_usd(db, None, on=date(2000, 1, 1), manual=False)
        await db.commit()
        try:
            await pay.refresh_usd(db)
        except Exception:  # noqa: BLE001 — cbr.ru is down: the worker tries again within the hour
            await db.rollback()
    else:
        await pay.set_usd(db, data.rate, on=msk_today(), manual=True)
    audit(db, master, "usd_rate", "", None, rate=data.rate)
    await db.commit()
    return await pay.usd_rate(db)


# ── rates ────────────────────────────────────────────────────────────────


class RateIn(BaseModel):
    student_id: int | None = None
    group_id: int | None = None
    student_rate: int = Field(ge=0, le=MAX_MONEY)  # kopecks; for a group — from each student
    teacher_rate: int = Field(default=0, ge=0, le=MAX_MONEY)  # for a group — for the whole class
    currency: Literal["RUB", "USD"] = "RUB"
    valid_from: date


class RateRow(BaseModel):
    student_id: int | None
    group_id: int | None
    name: str
    teacher_id: int
    teacher: str
    hired: bool
    student_rate: int | None = None
    teacher_rate: int | None = None
    currency: str = "RUB"
    valid_from: date | None = None  # null — no rate yet


@router.get("/pay/rates", response_model=list[RateRow])
async def list_rates(db: DB, _: Master):
    """Every student and group with the rate in force (or the nearest one ahead)."""
    rates = await pay.load_rates(db)
    today = msk_today()
    staff = {u.id: u for u in (await db.execute(select(User).where(User.role != Role.student))).scalars()}
    targets = [
        (None, u.id, u.full_name, tid)
        for u, tid in await db.execute(
            select(User, StudentProfile.teacher_id)
            .join(StudentProfile, StudentProfile.user_id == User.id)
            .where(User.is_active)
        )
    ] + [(g.id, None, g.name, g.teacher_id) for g in (await db.execute(select(Group))).scalars()]
    out = []
    for gid, sid, name, tid in targets:
        rows = rates.by.get((tid, gid, sid), [])
        r = rates.on(tid, gid, sid, today) or (rows[0] if rows else None)
        out.append(
            RateRow(
                student_id=sid,
                group_id=gid,
                name=name,
                teacher_id=tid,
                teacher=staff[tid].full_name,
                hired=staff[tid].role == Role.teacher,
                **(
                    {k: getattr(r, k) for k in ("student_rate", "teacher_rate", "currency", "valid_from")}
                    if r
                    else {}
                ),
            )
        )
    out.sort(key=lambda r: (not r.hired, r.teacher, r.group_id is None, r.name))
    return out


@router.put("/pay/rates", status_code=204)
async def set_rate(data: RateIn, db: DB, master: Master):
    if (data.group_id is None) == (data.student_id is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "group_or_student")
    if data.group_id is not None:
        g = await db.get(Group, data.group_id)
        teacher_id = g.teacher_id if g else None
        mine = LessonSlot.group_id == data.group_id
    else:
        p = await db.get(StudentProfile, data.student_id)
        teacher_id = p.teacher_id if p else None
        mine = LessonSlot.student_id == data.student_id
    if teacher_id is None:
        raise not_found()
    # a paid class keeps the money it was paid by
    for (at,) in await db.execute(
        select(LessonSlot.starts_at).where(
            mine, LessonSlot.teacher_id == teacher_id, LessonSlot.payout_id.is_not(None)
        )
    ):
        if msk_day(at) >= data.valid_from:
            raise HTTPException(status.HTTP_409_CONFLICT, "rate_before_payout")
    r = await db.scalar(
        select(Rate).where(
            Rate.teacher_id == teacher_id,
            Rate.student_id.is_(None) if data.student_id is None else Rate.student_id == data.student_id,
            Rate.group_id.is_(None) if data.group_id is None else Rate.group_id == data.group_id,
            Rate.valid_from == data.valid_from,
        )
    )
    if r is None:
        r = Rate(teacher_id=teacher_id, valid_from=data.valid_from)
        r.student_id, r.group_id = data.student_id, data.group_id
        db.add(r)
    r.student_rate, r.teacher_rate, r.currency = data.student_rate, data.teacher_rate, data.currency
    audit(
        db,
        master,
        "rate_set",
        "group" if data.group_id else "student",
        data.group_id or data.student_id,
        student=data.student_rate,
        teacher=data.teacher_rate,
        currency=data.currency,
        valid_from=str(data.valid_from),
    )
    await db.commit()


# ── payouts ──────────────────────────────────────────────────────────────


class PayoutIn(BaseModel):
    teacher_id: int
    until: date
    expected: dict[str, int]  # what the page showed: {"RUB": 240000}


class PayoutOut(BaseModel):
    id: int
    teacher_id: int
    teacher: str
    amount: int
    currency: str
    lessons: int
    until: date
    usd_rate: float | None
    created_at: datetime


async def _payouts(db, teacher_id: int | None = None) -> list[PayoutOut]:
    stmt = select(Payout, User.full_name).join(User, User.id == Payout.teacher_id).order_by(Payout.id.desc())
    if teacher_id is not None:
        stmt = stmt.where(Payout.teacher_id == teacher_id)
    return [
        PayoutOut(
            teacher=name,
            **{
                k: getattr(p, k)
                for k in (
                    "id",
                    "teacher_id",
                    "amount",
                    "currency",
                    "lessons",
                    "until",
                    "usd_rate",
                    "created_at",
                )
            },
        )
        for p, name in await db.execute(stmt.limit(100))
    ]


@router.get("/pay/payouts", response_model=list[PayoutOut])
async def list_payouts(db: DB, _: Master):
    return await _payouts(db)


@router.post("/pay/payouts", response_model=list[PayoutOut], status_code=201)
async def make_payout(data: PayoutIn, db: DB, master: Master):
    """The master has paid the teacher for everything held up to the day `until`."""
    # the teacher's row is locked: two clicks cannot pay twice
    t = await db.scalar(select(User).where(User.id == data.teacher_id).with_for_update())
    if t is None or t.role != Role.teacher:
        raise not_found()
    rates = await pay.load_rates(db)
    by: dict[str, list[tuple[LessonSlot, int]]] = defaultdict(list)
    rows = await db.execute(
        select(LessonSlot).where(
            LessonSlot.teacher_id == t.id, LessonSlot.ended_at.is_not(None), LessonSlot.payout_id.is_(None)
        )
    )
    for s in rows.scalars():
        r = rates.of(s)
        if pay.held(s) and r and msk_day(s.starts_at) <= data.until:
            by[r.currency].append((s, r.teacher_rate))
    now = {cur: sum(x for _, x in items) for cur, items in by.items()}
    if not by:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing_to_pay")
    if {k: v for k, v in now.items() if v} != {k: v for k, v in data.expected.items() if v}:
        raise HTTPException(status.HTTP_409_CONFLICT, "amount_changed")
    usd = (await pay.usd_rate(db)).get("rate")
    for cur, items in by.items():
        p = Payout(
            teacher_id=t.id,
            amount=now[cur],
            currency=cur,
            lessons=len(items),
            until=data.until,
            usd_rate=usd if cur == "USD" else None,
            created_by=master.id,
        )
        db.add(p)
        await db.flush()
        for s, _amount in items:
            s.payout_id = p.id
        audit(db, master, "payout", "user", t.id, amount=now[cur], currency=cur, lessons=len(items))
    await db.commit()
    return (await _payouts(db, t.id))[: len(by)]


@router.delete("/pay/payouts/{payout_id}", status_code=204)
async def undo_payout(payout_id: int, db: DB, master: Master):
    """Ticked by mistake: its classes are owed again."""
    p = await db.get(Payout, payout_id)
    if p is None:
        raise not_found()
    await db.execute(update(LessonSlot).where(LessonSlot.payout_id == p.id).values(payout_id=None))
    audit(db, master, "payout_undone", "user", p.teacher_id, amount=p.amount, currency=p.currency)
    await db.delete(p)
    await db.commit()


# ── students' payments ───────────────────────────────────────────────────


class PaymentIn(BaseModel):
    paid_on: date
    amount: int = Field(ge=-MAX_MONEY, le=MAX_MONEY)
    note: str = Field(default="", max_length=200)


@router.get("/pay/students/{student_id}/payments")
async def student_payments(student_id: int, db: DB, _: Master):
    if await db.get(StudentProfile, student_id) is None:
        raise not_found()
    return list(reversed((await pay.payments(db, [student_id]))[student_id]))


@router.post("/pay/students/{student_id}/payments", status_code=201)
async def add_payment(student_id: int, data: PaymentIn, db: DB, master: Master):
    if await db.get(StudentProfile, student_id) is None:
        raise not_found()
    if not data.amount:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "zero_amount")
    p = StudentPayment(student_id=student_id, created_by=master.id, **data.model_dump())
    db.add(p)
    await db.flush()
    audit(db, master, "payment_added", "student", student_id, amount=data.amount)
    await db.commit()
    return {"id": p.id}


class OpeningIn(BaseModel):
    amount: int = Field(ge=-MAX_MONEY, le=MAX_MONEY)  # prepaid +, owed −; 0 — nothing brought over


@router.put("/pay/students/{student_id}/opening", status_code=204)
async def set_opening(student_id: int, data: OpeningIn, db: DB, master: Master):
    """What the student came with on the day balances start."""
    if await db.get(StudentProfile, student_id) is None:
        raise not_found()
    await db.execute(
        delete(StudentPayment).where(StudentPayment.student_id == student_id, StudentPayment.opening)
    )
    if data.amount:
        db.add(
            StudentPayment(
                student_id=student_id,
                paid_on=pay.BALANCE_FROM,
                amount=data.amount,
                opening=True,
                created_by=master.id,
            )
        )
    audit(db, master, "opening_balance", "student", student_id, amount=data.amount)
    await db.commit()


class AlwaysPaidIn(BaseModel):
    on: bool


@router.put("/pay/students/{student_id}/always-paid", status_code=204)
async def set_always_paid(student_id: int, data: AlwaysPaidIn, db: DB, master: Master):
    p = await db.get(StudentProfile, student_id)
    if p is None:
        raise not_found()
    p.always_paid = data.on
    audit(db, master, "always_paid", "student", student_id, on=data.on)
    await db.commit()


@router.delete("/pay/payments/{payment_id}", status_code=204)
async def delete_payment(payment_id: int, db: DB, master: Master):
    p = await db.get(StudentPayment, payment_id)
    if p is None:
        raise not_found()
    audit(db, master, "payment_deleted", "student", p.student_id, amount=p.amount)
    await db.delete(p)
    await db.commit()

"""Access periods (README §10.0, §10.3).

The master sets "paid until" by hand (source=manual); for ЕГЭ the bots' data can fill
the same table (stage 11, app/botsync) — the rules below do not change.

State for a student:
  open    — the student's exam is open to everyone, whatever the payment (the master's
            setting; by default IELTS — decision of 05.12.2026: IELTS students pay per
            lesson, some not through the bot)
  active  — today <= valid_until
  grace   — up to `access_grace_days` after valid_until (still allowed)
  expired — after that (content is blocked, "Доступ приостановлен")
  none    — no record at all (treated as blocked)
"""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import msk_today
from app.core.config import get_settings
from app.models import AppSetting, Entitlement, StudentProfile, User

OPEN_KEY = "access_open"  # {"products": [...]}
DEFAULT_OPEN = ("ielts",)  # until the master changes it


def today() -> date:
    return msk_today()  # Moscow days (app.core.clock)


async def open_products(db: AsyncSession) -> set[str]:
    """Exams whose students have access regardless of payment."""
    row = await db.get(AppSetting, OPEN_KEY)
    return set(row.value.get("products", [])) if row else set(DEFAULT_OPEN)


async def set_open_products(db: AsyncSession, products: set[str]) -> None:
    row = await db.get(AppSetting, OPEN_KEY)
    value = {"products": sorted(products)}
    if row is None:
        db.add(AppSetting(key=OPEN_KEY, value=value))
    else:
        row.value = value


@dataclass
class AccessState:
    state: str  # open | active | grace | expired | none
    product: str | None
    valid_until: date | None
    days_left: int | None

    @property
    def allowed(self) -> bool:
        return self.state in ("open", "active", "grace")


def evaluate(
    valid_until: date | None, product: str | None, on: date | None = None, is_open: bool = False
) -> AccessState:
    if is_open:
        return AccessState("open", product, valid_until, None)
    on = on or today()
    if valid_until is None:
        return AccessState("none", product, None, None)
    left = (valid_until - on).days
    if left >= 0:
        st = "active"
    elif -left <= get_settings().access_grace_days:
        st = "grace"
    else:
        st = "expired"
    return AccessState(st, product, valid_until, left)


async def student_access(db: AsyncSession, student: User) -> AccessState:
    """Product = the student's exam; without an exam any record counts."""
    prof = await db.get(StudentProfile, student.id)
    product = prof.exam_code if prof else None
    stmt = select(Entitlement).where(Entitlement.user_id == student.id)
    if product:
        stmt = stmt.where(Entitlement.product == product)
    rows = (await db.execute(stmt)).scalars().all()
    best = max((e.valid_until for e in rows), default=None)
    return evaluate(best, product, is_open=bool(product) and product in await open_products(db))


def warn_until() -> date:
    return today() + timedelta(days=get_settings().access_warn_days)

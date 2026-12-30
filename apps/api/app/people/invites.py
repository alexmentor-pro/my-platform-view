"""Staff side of invites and access (stage 2.2, 2.4)."""

from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.access import evaluate, open_products, set_open_products, warn_until
from app.audit import audit
from app.auth.deps import DB, Master, Staff
from app.botsync import bot_until, messages
from app.core.config import get_settings
from app.core.security import new_token, token_hash
from app.models import Entitlement, Exam, LoginToken, Role, StudentProfile, User
from app.people.scope import not_found, scope_students

router = APIRouter(tags=["invites", "access"])


class InviteOut(BaseModel):
    student_id: int
    full_name: str
    url: str
    expires_at: datetime


async def _issue_invite(db, staff: User, student: User) -> InviteOut:
    s = get_settings()
    now = datetime.now(UTC)
    # A new invite cancels older unused ones for this student.
    await db.execute(
        update(LoginToken)
        .where(LoginToken.user_id == student.id, LoginToken.kind == "invite", LoginToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = new_token()
    expires = now + timedelta(days=s.invite_days)
    db.add(
        LoginToken(
            token_hash=token_hash(raw),
            user_id=student.id,
            kind="invite",
            created_by=staff.id,
            expires_at=expires,
        )
    )
    return InviteOut(
        student_id=student.id,
        full_name=student.full_name,
        url=f"{s.public_url}/invite/{raw}",
        expires_at=expires,
    )


def _students_stmt():
    return select(User, StudentProfile).join(StudentProfile, StudentProfile.user_id == User.id)


@router.post("/students/{student_id}/invite", response_model=InviteOut)
async def invite_student(student_id: int, db: DB, user: Staff):
    row = (await db.execute(scope_students(_students_stmt().where(User.id == student_id), user))).first()
    if row is None:
        raise not_found()
    out = await _issue_invite(db, user, row[0])
    audit(db, user, "student_invited", "student", row[0].id)
    await db.commit()
    return out


@router.post("/students/invite-all", response_model=list[InviteOut])
async def invite_all(db: DB, user: Staff):
    """Links for every visible student who has never signed in."""
    rows = await db.execute(
        scope_students(_students_stmt().where(User.last_login_at.is_(None), User.is_active), user).order_by(
            User.full_name
        )
    )
    out = [await _issue_invite(db, user, u) for u, _ in rows]
    await db.commit()
    return out


# ── invites through the ЕГЭ / IELTS bot (stage 11) ───────────────────────


class BotInviteOut(BaseModel):
    student_id: int
    full_name: str
    bot: str


class BotSkipped(BaseModel):
    student_id: int
    full_name: str
    reason: str


class BotInviteAllOut(BaseModel):
    queued: list[BotInviteOut]
    skipped: list[BotSkipped]


@router.post("/students/{student_id}/invite-bot", response_model=BotInviteOut)
async def invite_student_bot(student_id: int, db: DB, user: Staff):
    """A new invite link, sent to the student by the bot they study in (within a minute)."""
    row = (await db.execute(scope_students(_students_stmt().where(User.id == student_id), user))).first()
    if row is None:
        raise not_found()
    u, p = row
    bot = await messages.bot_for(db, p.telegram_id, p.exam_code)
    if bot is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_in_bot")
    inv = await _issue_invite(db, user, u)
    messages.queue(db, kind="invite", bot=bot, telegram_id=p.telegram_id, student=u, url=inv.url, actor=user)
    audit(db, user, "student_invited_bot", "student", u.id, bot=bot)
    await db.commit()
    return BotInviteOut(student_id=u.id, full_name=u.full_name, bot=bot)


@router.post("/students/invite-all-bot", response_model=BotInviteAllOut)
async def invite_all_bot(db: DB, user: Staff):
    """Invites through the bots for every visible student who has never signed in. Skips those
    the bots cannot reach and those whose invite went out in the last 24 hours."""
    if not messages.enabled():
        raise not_found()
    rows = (
        await db.execute(
            scope_students(
                _students_stmt().where(User.last_login_at.is_(None), User.is_active), user
            ).order_by(User.full_name)
        )
    ).all()
    bots = await messages.bots_of(db, [p.telegram_id for _, p in rows])
    recent = await messages.last_by_student(db, [u.id for u, _ in rows])
    day_ago = datetime.now(UTC) - timedelta(days=1)
    out = BotInviteAllOut(queued=[], skipped=[])
    for u, p in rows:
        bot = messages.pick_bot(bots.get(p.telegram_id, set()), p.exam_code) if p.telegram_id else None
        last = recent.get(u.id)
        if not p.telegram_id:
            out.skipped.append(BotSkipped(student_id=u.id, full_name=u.full_name, reason="нет Telegram ID"))
        elif bot is None:
            out.skipped.append(BotSkipped(student_id=u.id, full_name=u.full_name, reason="нет в ботах"))
        elif last and last["status"] in ("queued", "sending", "sent") and last["at"] > day_ago:
            out.skipped.append(BotSkipped(student_id=u.id, full_name=u.full_name, reason="уже отправлено"))
        else:
            inv = await _issue_invite(db, user, u)
            messages.queue(
                db, kind="invite", bot=bot, telegram_id=p.telegram_id, student=u, url=inv.url, actor=user
            )
            out.queued.append(BotInviteOut(student_id=u.id, full_name=u.full_name, bot=bot))
    if out.queued:
        audit(db, user, "students_invited_bot", "", None, count=len(out.queued))
    await db.commit()
    return out


# ── access ───────────────────────────────────────────────────────────────


class AccessIn(BaseModel):
    product: str = Field(min_length=1, max_length=32)
    valid_until: date


class AccessRow(BaseModel):
    student_id: int
    full_name: str
    teacher_id: int
    product: str | None
    # when the paid period ends is money: a teacher gets nulls here (25.12.2026)
    valid_until: date | None
    state: str | None
    days_left: int | None
    last_login_at: datetime | None
    source: str | None = None  # manual | bot_ege | bot_ielts
    bot_until: date | None = None  # the bots' date for the student's exam (stage 11)
    bot: str | None = None  # the bot that can send this student an invite / sign-in link
    bot_invite: dict | None = None  # the latest invite sent through a bot: status, at, error


@router.put("/students/{student_id}/access", response_model=AccessRow)
async def set_access(student_id: int, data: AccessIn, db: DB, user: Master):
    row = (await db.execute(_students_stmt().where(User.id == student_id))).first()
    if row is None:
        raise not_found()
    st, prof = row
    ent = (
        await db.execute(
            select(Entitlement).where(Entitlement.user_id == student_id, Entitlement.product == data.product)
        )
    ).scalar_one_or_none()
    if ent is None:
        ent = Entitlement(
            user_id=student_id, product=data.product, valid_until=data.valid_until, source="manual"
        )
        db.add(ent)
    else:
        ent.valid_until = data.valid_until
        ent.source = "manual"
    audit(db, user, "access_set", "student", st.id, product=data.product, valid_until=str(data.valid_until))
    await db.commit()
    is_open = prof.exam_code == data.product and data.product in await open_products(db)
    a = evaluate(data.valid_until, data.product, is_open=is_open)
    return AccessRow(
        student_id=st.id,
        full_name=st.full_name,
        teacher_id=prof.teacher_id,
        product=data.product,
        valid_until=a.valid_until,
        state=a.state,
        days_left=a.days_left,
        last_login_at=st.last_login_at,
        source="manual",
    )


@router.get("/access", response_model=list[AccessRow])
async def access_overview(db: DB, user: Staff, expiring: bool = False):
    """Access per visible student. `expiring=true` → only those ending within
    ACCESS_WARN_DAYS, in grace, or already expired / never set."""
    if user.role not in (Role.master, Role.teacher):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    rows = (
        await db.execute(
            scope_students(_students_stmt().where(User.is_active), user).order_by(User.full_name)
        )
    ).all()
    ids = [u.id for u, _ in rows]
    ents = (
        (await db.execute(select(Entitlement).where(Entitlement.user_id.in_(ids)))).scalars().all()
        if ids
        else []
    )
    best: dict[tuple[int, str], date] = {}
    source: dict[tuple[int, str], str] = {}
    for e in ents:
        k = (e.user_id, e.product)
        if k not in best or e.valid_until > best[k]:
            best[k], source[k] = e.valid_until, e.source
    bots = await bot_until(db, [p.telegram_id for _, p in rows])
    opens = await open_products(db)
    reach = await messages.bots_of(db, [p.telegram_id for _, p in rows]) if messages.enabled() else {}
    invites = await messages.last_by_student(db, ids)
    out = []
    limit = warn_until()
    money = user.role == Role.master
    for u, p in rows:
        if p.exam_code:
            vu = best.get((u.id, p.exam_code))
            src = source.get((u.id, p.exam_code))
        else:
            vu = max((d for (uid, _), d in best.items() if uid == u.id), default=None)
            src = next((source[k] for k, d in best.items() if k[0] == u.id and d == vu), None)
        a = evaluate(vu, p.exam_code, is_open=p.exam_code in opens)
        if expiring and not money:
            continue
        if expiring and (a.state == "open" or (a.state == "active" and vu is not None and vu > limit)):
            continue
        out.append(
            AccessRow(
                student_id=u.id,
                full_name=u.full_name,
                teacher_id=p.teacher_id,
                product=p.exam_code,
                valid_until=vu if money else None,
                state=a.state if money else None,
                days_left=a.days_left if money else None,
                last_login_at=u.last_login_at,
                source=src if money else None,
                bot_until=bots.get(p.telegram_id, {}).get(p.exam_code) if money and p.telegram_id else None,
                bot=messages.pick_bot(reach.get(p.telegram_id, set()), p.exam_code)
                if p.telegram_id
                else None,
                bot_invite=invites.get(u.id),
            )
        )
    return out


class AccessSettings(BaseModel):
    open: list[str]  # exams whose students have access regardless of payment


@router.get("/access/settings", response_model=AccessSettings)
async def access_settings(db: DB, _: Master):
    return AccessSettings(open=sorted(await open_products(db)))


@router.put("/access/settings", response_model=AccessSettings)
async def set_access_settings(data: AccessSettings, db: DB, user: Master):
    """E.g. «IELTS: доступ открыт всем» (default since 05.12.2026)."""
    known = {c for (c,) in (await db.execute(select(Exam.code))).all()}
    products = {c for c in data.open if c in known}
    await set_open_products(db, products)
    audit(db, user, "access_open", "", None, products=sorted(products))
    await db.commit()
    return AccessSettings(open=sorted(products))

"""Sign-in from the bots: «🎓 Открыть платформу» (stage 11.7, docs/bot-platform-button.md).

The ЕГЭ / IELTS bot signs a one-time link with PLATFORM_LOGIN_SECRET:
    https://app.alexmentor.ru/tg/<payload>.<signature>
    payload   = base64url(JSON {v, bot, tg, name, iat, nonce}), no padding
    signature = hex HMAC-SHA256(secret, payload string)
The page /tg/… posts the token here (a link preview's GET does not use it up).

The Telegram ID is the key between the bots and the platform: a student whose card has
this Telegram ID is signed in; nobody has it → a new student account is created for the
master, exam = the bot's exam. Without a paid period that is a free account: only the free
materials (app/materials), no lessons and no AI. Bot data (payments, history) links to it
by the same Telegram ID (app/botsync).

A student already signed in (by e-mail) whose card has no Telegram yet, opening a link of a
Telegram ID nobody has: the Telegram is linked to them instead of making a new account.

The Telegram Login Widget of the ЕГЭ or IELTS bot (POST /widget/{bot}, docs/telegram-login.md)
signs in the same way by Telegram ID, and from «Профиль» links or changes the student's
Telegram (POST /widget/{bot}/link). The platform holds only SHA-256 of each bot's token.
"""

import base64
import hashlib
import hmac
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.audit import audit
from app.auth.deps import DB, CurrentUser, current_user
from app.auth.router import MeOut, me_out
from app.auth.sessions import start_session
from app.core.config import get_settings
from app.models import BotRow, LoginToken, Role, StudentProfile, StudentTeacherHistory, User

router = APIRouter(prefix="/auth/telegram", tags=["auth"])

BOTS = ("ege", "ielts")
TOKEN_RE = re.compile(r"^([A-Za-z0-9_-]{16,2000})\.([0-9a-f]{64})$")
NONCE_RE = re.compile(r"^[0-9a-f]{8,64}$")
CLOCK_SKEW = timedelta(minutes=2)  # the bots' server clock may run a little ahead


class LinkIn(BaseModel):
    token: str


def _bad(code: str) -> HTTPException:
    return HTTPException(status.HTTP_400_BAD_REQUEST, code)


def verify_link(token: str, now: datetime | None = None) -> dict:
    """Check the signature, fields and age; returns the payload. Raises 400 link_*."""
    s = get_settings()
    if not s.platform_login_secret:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "telegram_link_off")
    m = TOKEN_RE.match(token or "")
    if not m:
        raise _bad("link_invalid")
    payload, sig = m.groups()
    expected = hmac.new(s.platform_login_secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise _bad("link_invalid")
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        bot, tg, iat, nonce = data["bot"], int(data["tg"]), int(data["iat"]), str(data["nonce"])
    except (ValueError, KeyError, TypeError):
        raise _bad("link_invalid") from None
    if data.get("v") != 1 or bot not in BOTS or tg <= 0 or not NONCE_RE.match(nonce):
        raise _bad("link_invalid")
    now = now or datetime.now(UTC)
    issued = datetime.fromtimestamp(iat, UTC)
    if issued - now > CLOCK_SKEW:
        raise _bad("link_invalid")
    if now - issued > timedelta(minutes=s.telegram_link_minutes):
        raise _bad("link_expired")
    return {"bot": bot, "tg": tg, "iat": issued, "nonce": nonce, "name": str(data.get("name") or "")[:200]}


async def _bot_name(db, bot: str, tg: int) -> str:
    """The student's name as registered in the bot (bot-bridge copy), if any."""
    rows = await db.execute(
        select(BotRow.data).where(BotRow.tbl == f"{bot}.students", BotRow.telegram_id == tg).limit(1)
    )
    data = rows.scalar_one_or_none() or {}
    return str(data.get("full_name") or "").strip()


async def _new_student(db, bot: str, tg: int, name: str) -> User:
    master = (
        await db.execute(
            select(User).where(User.role == Role.master, User.is_active.is_(True)).order_by(User.id).limit(1)
        )
    ).scalar_one_or_none()
    if master is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "no_master")
    full_name = (await _bot_name(db, bot, tg)) or name.strip() or "Ученик из Telegram"
    u = User(full_name=full_name[:200], role=Role.student)
    db.add(u)
    await db.flush()
    db.add(StudentProfile(user_id=u.id, teacher_id=master.id, exam_code=bot, telegram_id=tg))
    db.add(StudentTeacherHistory(student_id=u.id, teacher_id=master.id))
    await db.flush()
    audit(db, u, "student_signed_up", "student", u.id, via=f"bot_{bot}")
    return u


async def _signed_in(db, sid: str | None) -> User | None:
    """Who is signed in on this browser, if anyone (no error when nobody)."""
    if not sid:
        return None
    try:
        return await current_user(db, sid)
    except HTTPException:
        return None


async def _link_to(db, user: User, tg: int, via: str) -> None:
    """Put this Telegram ID on the student's card (it must be free)."""
    prof = await db.get(StudentProfile, user.id)
    if prof is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    old = prof.telegram_id
    prof.telegram_id = tg
    audit(db, user, "telegram_linked", "student", user.id, old=old, new=tg, via=via)
    await db.flush()


SidCookie = Annotated[str | None, Cookie(alias=get_settings().session_cookie)]


@router.post("/link", response_model=MeOut)
async def telegram_link(data: LinkIn, request: Request, response: Response, db: DB, sid: SidCookie = None):
    link = verify_link(data.token)
    tg = link["tg"]
    for _ in range(2):  # a second try if a parallel first sign-in created the account meanwhile
        prof = (
            await db.execute(select(StudentProfile).where(StudentProfile.telegram_id == tg))
        ).scalar_one_or_none()
        here = await _signed_in(db, sid) if prof is None else None
        try:
            if prof is not None:
                user = await db.get(User, prof.user_id)
                if user is None or not user.is_active or user.role != Role.student:
                    raise HTTPException(status.HTTP_403_FORBIDDEN, "account_disabled")
                audit(db, user, "login_telegram", "user", user.id, bot=link["bot"])
            elif (
                here is not None
                and here.role == Role.student
                and (p := await db.get(StudentProfile, here.id)) is not None
                and p.telegram_id is None
            ):
                user = here  # signed in by e-mail, no Telegram yet → link this one
                await _link_to(db, user, tg, f"bot_{link['bot']}")
            else:
                user = await _new_student(db, link["bot"], tg, link["name"])
            # The nonce makes the link one-time: a second insert of the same hash fails.
            db.add(
                LoginToken(
                    token_hash=hashlib.sha256(f"tg-link:{link['nonce']}:{tg}".encode()).hexdigest(),
                    user_id=user.id,
                    kind="tg_link",
                    expires_at=link["iat"] + timedelta(minutes=get_settings().telegram_link_minutes),
                    used_at=datetime.now(UTC),
                )
            )
            await db.flush()
            break
        except IntegrityError:
            await db.rollback()
            used = await db.execute(
                select(LoginToken.token_hash).where(
                    LoginToken.token_hash
                    == hashlib.sha256(f"tg-link:{link['nonce']}:{tg}".encode()).hexdigest()
                )
            )
            if used.first() is not None:
                raise _bad("link_used") from None
    else:
        raise _bad("link_used")
    await start_session(db, user, request, response)
    return await me_out(db, user)


# ── Telegram Login Widget ────────────────────────────────────────────────


class WidgetIn(BaseModel):
    """What the widget hands to data-onauth: id, first_name, last_name, username, photo_url,
    auth_date, hash. All fields but hash take part in the signature."""

    model_config = {"extra": "allow"}
    id: int
    auth_date: int
    hash: str


KEY_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def widget_bots() -> dict[str, tuple[str, bytes]]:
    """Bots with a «Войти через Telegram» button: bot → (username, signing key)."""
    s = get_settings()
    out = {}
    for bot in BOTS:
        name = getattr(s, f"telegram_login_{bot}_bot").strip().lstrip("@")
        key = getattr(s, f"telegram_login_{bot}_key").strip()
        if name and KEY_RE.match(key):
            out[bot] = (name, bytes.fromhex(key))
    return out


def verify_widget(bot: str, data: WidgetIn, now: datetime | None = None) -> int:
    """Telegram's check (core.telegram.org/widgets/login): HMAC-SHA256 of the sorted
    "key=value" lines; the key is SHA256(bot token), kept in the settings as hex.
    Returns the Telegram ID."""
    s = get_settings()
    bots = widget_bots()
    if bot not in bots:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "telegram_widget_off")
    fields = data.model_dump()
    sent_hash = str(fields.pop("hash"))
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields) if fields[k] is not None)
    key = bots[bot][1]
    expected = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sent_hash.lower()):
        raise _bad("telegram_invalid")
    now = now or datetime.now(UTC)
    issued = datetime.fromtimestamp(data.auth_date, UTC)
    if issued - now > CLOCK_SKEW or now - issued > timedelta(hours=s.telegram_widget_max_age_hours):
        raise _bad("telegram_expired")
    if data.id <= 0:
        raise _bad("telegram_invalid")
    return data.id


async def _bots_with(db, tg: int) -> list[str]:
    rows = await db.execute(
        select(BotRow.tbl).where(BotRow.tbl.in_([f"{b}.students" for b in BOTS]), BotRow.telegram_id == tg)
    )
    return sorted({t.split(".")[0] for t in rows.scalars()})


@router.post("/widget/{bot}", response_model=MeOut)
async def telegram_widget(bot: str, data: WidgetIn, request: Request, response: Response, db: DB):
    """«Войти через Telegram» on the sign-in page. A Telegram ID on a student's card signs in;
    one that studies in a bot but has no account yet gets a free account, as from the bot's
    button; anyone else is told to sign in by e-mail or ask the teacher."""
    tg = verify_widget(bot, data)
    prof = (
        await db.execute(select(StudentProfile).where(StudentProfile.telegram_id == tg))
    ).scalar_one_or_none()
    if prof is not None:
        user = await db.get(User, prof.user_id)
        if user is None or not user.is_active or user.role != Role.student:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "account_disabled")
        audit(db, user, "login_telegram", "user", user.id, via=f"widget_{bot}")
    else:
        bots = await _bots_with(db, tg)
        if not bots:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "telegram_unknown")
        if bot in bots:
            bots = [bot]
        first = str((data.model_extra or {}).get("first_name") or "")
        last = str((data.model_extra or {}).get("last_name") or "")
        name = f"{first} {last}".strip()
        try:
            user = await _new_student(db, bots[0], tg, name)
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "try_again") from None
    await start_session(db, user, request, response)
    return await me_out(db, user)


@router.post("/widget/{bot}/link", response_model=MeOut)
async def telegram_widget_link(bot: str, data: WidgetIn, user: CurrentUser, db: DB):
    """«Профиль» → link or change the student's Telegram."""
    if user.role != Role.student:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    tg = verify_widget(bot, data)
    other = (
        await db.execute(select(StudentProfile).where(StudentProfile.telegram_id == tg))
    ).scalar_one_or_none()
    if other is not None and other.user_id != user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "telegram_taken")
    if other is None:
        try:
            await _link_to(db, user, tg, f"widget_{bot}")
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "telegram_taken") from None
    return await me_out(db, user)

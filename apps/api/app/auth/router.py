import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.access import student_access
from app.audit import audit
from app.auth.deps import DB, CurrentUser, Staff
from app.auth.sessions import start_session
from app.botsync import messages as bot_messages
from app.core import totp
from app.core.config import get_settings
from app.core.mail import mail_enabled, send_mail
from app.core.security import hash_password, new_token, token_hash, verify_password
from app.models import AuthSession, LoginToken, Role, StudentProfile, User
from app.people.avatars import avatar_url
from app.people.scope import may_author

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    code: str | None = None  # two-factor code, when enabled


class AccessOut(BaseModel):
    state: str
    product: str | None
    valid_until: date | None
    days_left: int | None


class MeOut(BaseModel):
    id: int
    email: str | None
    full_name: str
    role: Role
    totp_enabled: bool = False
    avatar_url: str | None = None  # staff photo (README design 06.12.2026)
    access: AccessOut | None = None  # students only
    can_author: bool = False  # staff: may make and copy courses of their own
    has_password: bool = False  # can sign in with e-mail + password
    telegram_id: int | None = None  # students: the linked Telegram (the key to the bots' data)
    call_name: str | None = None  # students: how to address them («Как обращаться» in the card)


async def me_out(db, u: User) -> MeOut:
    out = MeOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        role=u.role,
        totp_enabled=u.totp_enabled,
        avatar_url=avatar_url(u),
        has_password=bool(u.password_hash),
        can_author=may_author(u),
    )
    if u.role == Role.student:
        a = await student_access(db, u)
        out.access = AccessOut(
            state=a.state, product=a.product, valid_until=a.valid_until, days_left=a.days_left
        )
        prof = await db.get(StudentProfile, u.id)
        out.telegram_id = prof.telegram_id if prof else None
        out.call_name = prof.call_name if prof else None
    return out


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def _find_user_by_email(db, email: str) -> User | None:
    return (
        await db.execute(select(User).where(func.lower(User.email) == email.lower()))
    ).scalar_one_or_none()


async def _take_token(db, raw: str, kind: str) -> LoginToken:
    """Validate a one-time token and mark it used (atomically)."""
    now = datetime.now(UTC)
    tok = await db.get(LoginToken, token_hash(raw))
    if tok is None or tok.kind != kind:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    if tok.used_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_used")
    if _aware(tok.expires_at) < now:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_expired")
    # Guard against double use in parallel requests.
    res = await db.execute(
        update(LoginToken)
        .where(LoginToken.token_hash == tok.token_hash, LoginToken.used_at.is_(None))
        .values(used_at=now)
    )
    if res.rowcount != 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_used")
    return tok


# ── e-mail + password (staff and students) ───────────────────────────────


# Failed sign-ins: 10 per e-mail and 30 per IP address in 15 minutes, then wait.
# One API process → memory is enough.
_FAILS: dict[str, list[float]] = defaultdict(list)
_FAIL_LIMIT, _IP_FAIL_LIMIT, _FAIL_WINDOW = 10, 30, 15 * 60


def _too_many(key: str, limit: int = _FAIL_LIMIT) -> bool:
    now = time.monotonic()
    _FAILS[key] = [t for t in _FAILS[key] if now - t < _FAIL_WINDOW]
    return len(_FAILS[key]) >= limit


def _fail(key: str, detail: str, *also: str) -> HTTPException:
    for k in (key, *also):
        _FAILS[k].append(time.monotonic())
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail)


def _ip_key(request: Request) -> str:
    return f"ip:{request.client.host if request.client else '?'}"


@router.post("/login", response_model=MeOut)
async def login(data: LoginIn, request: Request, response: Response, db: DB):
    key, ip = data.email.lower(), _ip_key(request)
    if _too_many(key) or _too_many(ip, _IP_FAIL_LIMIT):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    user = await _find_user_by_email(db, data.email)
    # Staff always have a password; a student once they set one (invite, «Профиль», reset link).
    if user is None or not user.is_active or not verify_password(data.password, user.password_hash):
        raise _fail(key, "invalid_credentials", ip)
    if user.totp_enabled:
        if not data.code:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "otp_required")
        if not totp.verify(user.totp_secret, data.code):
            raise _fail(key, "otp_invalid", ip)
    _FAILS.pop(key, None)
    audit(db, user, "login")
    await start_session(db, user, request, response)
    return await me_out(db, user)


# ── password (everyone) and two-factor (staff) ───────────────────────────

STUDENT_MIN_PASSWORD, STAFF_MIN_PASSWORD = 8, 10


def _min_password(user: User) -> int:
    return STUDENT_MIN_PASSWORD if user.role == Role.student else STAFF_MIN_PASSWORD


def _check_new_password(user: User, password: str) -> None:
    if len(password) < _min_password(user) or len(password) > 200:
        raise HTTPException(422, "password_too_short")


async def _sign_out_elsewhere(db, user: User, sid: str | None) -> None:
    await db.execute(
        delete(AuthSession).where(
            AuthSession.user_id == user.id, AuthSession.token_hash != token_hash(sid or "")
        )
    )


class PasswordIn(BaseModel):
    old_password: str | None = None  # not needed for a student's very first password
    new_password: str


@router.post("/password", response_model=MeOut)
async def change_password(
    data: PasswordIn,
    user: CurrentUser,
    db: DB,
    sid: str | None = Cookie(default=None, alias=get_settings().session_cookie),
):
    """Set or change the password. A student without one sets it right away (they are signed in
    by a link or Telegram); with one, the current password is needed."""
    key = f"pw:{user.id}"
    if user.password_hash:
        if _too_many(key):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
        if not verify_password(data.old_password or "", user.password_hash):
            _FAILS[key].append(time.monotonic())
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "wrong_password")
    _check_new_password(user, data.new_password)
    first = not user.password_hash
    user.password_hash = hash_password(data.new_password)
    if not first:
        await _sign_out_elsewhere(db, user, sid)  # a changed password closes the other devices
    audit(db, user, "password_set" if first else "password_changed", "user", user.id)
    await db.commit()
    return await me_out(db, user)


class EmailIn(BaseModel):
    email: EmailStr
    password: str | None = None  # needed once the student has a password


@router.post("/email", response_model=MeOut)
async def set_email(data: EmailIn, user: CurrentUser, db: DB):
    """A student adds or changes their e-mail (the login). Staff e-mails are set by the master."""
    if user.role != Role.student:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    key = f"pw:{user.id}"
    if user.password_hash:
        if _too_many(key):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
        if not verify_password(data.password or "", user.password_hash):
            _FAILS[key].append(time.monotonic())
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "wrong_password")
    email = data.email.lower()
    other = await _find_user_by_email(db, email)
    if other is not None and other.id != user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "email_taken")
    old = user.email
    user.email = email
    audit(db, user, "email_changed", "user", user.id, old=old, new=email)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "email_taken") from None
    return await me_out(db, user)


class TotpSetupOut(BaseModel):
    secret: str
    uri: str


class CodeIn(BaseModel):
    code: str


class DisableIn(BaseModel):
    password: str
    code: str


@router.post("/2fa/setup", response_model=TotpSetupOut)
async def totp_setup(user: Staff, db: DB):
    if user.totp_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "2fa_already_enabled")
    user.totp_secret = totp.new_secret()
    await db.commit()
    return TotpSetupOut(secret=user.totp_secret, uri=totp.uri(user.totp_secret, user.email or str(user.id)))


@router.post("/2fa/enable", response_model=MeOut)
async def totp_enable(data: CodeIn, user: Staff, db: DB):
    if not totp.verify(user.totp_secret, data.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "otp_invalid")
    user.totp_enabled = True
    audit(db, user, "2fa_enabled", "user", user.id)
    await db.commit()
    return await me_out(db, user)


@router.post("/2fa/disable", response_model=MeOut)
async def totp_disable(data: DisableIn, user: Staff, db: DB):
    if not verify_password(data.password, user.password_hash) or not totp.verify(user.totp_secret, data.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "otp_invalid")
    user.totp_enabled = False
    user.totp_secret = None
    audit(db, user, "2fa_disabled", "user", user.id)
    await db.commit()
    return await me_out(db, user)


@router.post("/logout", status_code=204)
async def logout(
    response: Response, db: DB, sid: str | None = Cookie(default=None, alias=get_settings().session_cookie)
):
    if sid:
        await db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(sid)))
        await db.commit()
    response.delete_cookie(get_settings().session_cookie, path="/")


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, db: DB):
    return await me_out(db, user)


# ── students: invite link ────────────────────────────────────────────────


class InviteInfo(BaseModel):
    full_name: str
    email: str | None
    kind: str = "student"  # student | teacher


class InviteAccept(BaseModel):
    token: str
    email: EmailStr
    password: str | None = None  # the student's password for signing in later (8+ characters)


@router.get("/invite/{token}", response_model=InviteInfo)
async def invite_info(token: str, db: DB):
    """Lets the page greet the student by name before they enter an e-mail."""
    tok = await db.get(LoginToken, token_hash(token))
    if tok is None or tok.kind not in ("invite", "teacher_invite"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    if tok.used_at is not None:  # opened again after joining: the page says to sign in
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_used")
    if _aware(tok.expires_at) < datetime.now(UTC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_expired")
    u = await db.get(User, tok.user_id)
    return InviteInfo(
        full_name=u.full_name, email=u.email, kind="teacher" if tok.kind == "teacher_invite" else "student"
    )


class TeacherInviteAccept(BaseModel):
    token: str
    password: str = Field(min_length=10)


@router.post("/teacher-invite/accept", response_model=MeOut)
async def teacher_invite_accept(data: TeacherInviteAccept, request: Request, response: Response, db: DB):
    """A new teacher sets their own password from the master's invite link."""
    tok = await _take_token(db, data.token, "teacher_invite")
    user = await db.get(User, tok.user_id)
    if user is None or not user.is_active or user.role != Role.teacher:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    user.password_hash = hash_password(data.password)
    audit(db, user, "invite_accepted", "user", user.id)
    await start_session(db, user, request, response)
    return await me_out(db, user)


@router.post("/invite/accept", response_model=MeOut)
async def invite_accept(data: InviteAccept, request: Request, response: Response, db: DB):
    tok = await _take_token(db, data.token, "invite")
    user = await db.get(User, tok.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    other = await _find_user_by_email(db, data.email)
    if other is not None and other.id != user.id:
        await db.rollback()  # keep the invite usable
        raise HTTPException(status.HTTP_409_CONFLICT, "email_taken")
    if data.password:
        try:
            _check_new_password(user, data.password)
        except HTTPException:
            await db.rollback()  # keep the invite usable
            raise
        user.password_hash = hash_password(data.password)
    user.email = data.email.lower()
    try:
        await start_session(db, user, request, response)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "email_taken") from None
    return await me_out(db, user)


# ── links by e-mail: sign-in (students), new password (students and teachers) ─


class EmailLinkIn(BaseModel):
    email: EmailStr
    reset: bool = False  # «Забыли пароль?»: the link opens a new-password form


class EmailLinkOut(BaseModel):
    sent: bool = True
    dev_link: str | None = None  # only outside prod, for testing without a mail server


class TokenIn(BaseModel):
    token: str


class TelegramWidgetOut(BaseModel):
    bot: str  # ege | ielts
    username: str


class AuthOptionsOut(BaseModel):
    # Can a student ask for a sign-in link on the login page? Through e-mail (a mail service
    # set up, or a dev machine) and/or the ЕГЭ / IELTS bot (stage 11). With neither, the login page
    # asks the student for a new invite link from the teacher instead of promising a letter.
    email_login: bool
    mail: bool = False
    bot: bool = False
    # «🎓 Открыть платформу» in the bots: the platform accepts their signed links (app/auth/telegram.py)
    telegram_link: bool = False
    # «Войти через Telegram» buttons (Login Widget, docs/telegram-login.md): which bots, by username
    telegram_widgets: list[TelegramWidgetOut] = []


@router.get("/options", response_model=AuthOptionsOut)
async def auth_options():
    s = get_settings()
    mail = mail_enabled() or not s.is_prod
    bot = bot_messages.enabled()
    from app.auth.telegram import widget_bots  # the telegram module imports this one

    return AuthOptionsOut(
        email_login=mail or bot,
        mail=mail,
        bot=bot,
        telegram_link=bool(s.platform_login_secret),
        telegram_widgets=[TelegramWidgetOut(bot=b, username=u) for b, (u, _) in widget_bots().items()],
    )


@router.post("/email-link", response_model=EmailLinkOut)
async def email_link(data: EmailLinkIn, db: DB, background: BackgroundTasks):
    """A sign-in link (or, with reset, a new-password link) to the e-mail and to the student's bot.
    A teacher gets only the new-password one, only by e-mail; the master's password is never reset
    this way. Always answers the same way and without waiting for the mail service, so it cannot
    be used to probe e-mails."""
    s = get_settings()
    out = EmailLinkOut()
    user = await _find_user_by_email(db, data.email)
    if user is None or not user.is_active or user.role == Role.master:
        return out
    if user.role == Role.teacher and not (data.reset and (mail_enabled() or not s.is_prod)):
        return out
    now = datetime.now(UTC)
    last = (
        await db.execute(
            select(func.max(LoginToken.created_at)).where(
                LoginToken.user_id == user.id, LoginToken.kind.in_(["email", "reset"])
            )
        )
    ).scalar()
    if last is not None and (now - _aware(last)).total_seconds() < s.email_link_cooldown_seconds:
        return out
    raw = new_token()
    db.add(
        LoginToken(
            token_hash=token_hash(raw),
            user_id=user.id,
            kind="reset" if data.reset else "email",
            expires_at=now + timedelta(minutes=s.email_link_minutes),
        )
    )
    # The same /login/link/ address for both: bot-bridge accepts only it (infra/bot-bridge);
    # the page asks the API what the link is for.
    link = f"{s.public_url}/login/link/{raw}"
    # the student's bot sends the link too (within a minute): no mail service needed
    prof = await db.get(StudentProfile, user.id)
    bot = await bot_messages.bot_for(db, prof.telegram_id if prof else None, prof.exam_code if prof else None)
    if bot:
        bot_messages.queue(db, kind="login", bot=bot, telegram_id=prof.telegram_id, student=user, url=link)
    await db.commit()
    if data.reset:
        subject, what = "Новый пароль в AlexMentor", "Чтобы задать новый пароль"
    else:
        subject, what = "Вход в AlexMentor", "Чтобы войти"
    background.add_task(
        send_mail,
        user.email,
        subject,
        f"Здравствуйте, {user.full_name}!\n\n{what}, откройте ссылку (действует "
        f"{s.email_link_minutes} минут, сработает один раз):\n{link}\n\n"
        "Если вы этого не запрашивали, просто проигнорируйте это письмо.",
    )
    if not s.is_prod and not mail_enabled():
        out.dev_link = link
    return out


class LinkInfo(BaseModel):
    kind: str  # email | reset
    full_name: str
    email: str | None
    min_password: int = STUDENT_MIN_PASSWORD
    needs_code: bool = False  # a reset link of a teacher with two-factor on


@router.get("/email-link/{token}", response_model=LinkInfo)
async def email_link_info(token: str, db: DB):
    """What the link is for, without using it up (a link preview may open the page)."""
    tok = await db.get(LoginToken, token_hash(token))
    if tok is None or tok.kind not in ("email", "reset"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    if tok.used_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_used")
    if _aware(tok.expires_at) < datetime.now(UTC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_expired")
    u = await db.get(User, tok.user_id)
    return LinkInfo(
        kind=tok.kind,
        full_name=u.full_name,
        email=u.email,
        min_password=_min_password(u),
        needs_code=tok.kind == "reset" and u.totp_enabled,
    )


class LinkConsumeIn(BaseModel):
    token: str
    password: str | None = None  # a reset link: the new password
    code: str | None = None  # a reset link: the two-factor code, when enabled


@router.post("/email-link/consume", response_model=MeOut)
async def email_link_consume(data: LinkConsumeIn, request: Request, response: Response, db: DB):
    raw = await db.get(LoginToken, token_hash(data.token))
    kind = raw.kind if raw is not None and raw.kind in ("email", "reset") else "email"
    if kind == "reset" and not data.password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "password_required")
    tok = await _take_token(db, data.token, kind)
    user = await db.get(User, tok.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "link_invalid")
    if kind == "reset" and user.totp_enabled:  # the mailbox alone does not get past two-factor
        key, error = f"reset:{user.id}", None
        if _too_many(key):
            error = HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
        elif not data.code:
            error = HTTPException(status.HTTP_401_UNAUTHORIZED, "otp_required")
        elif not totp.verify(user.totp_secret, data.code):
            error = _fail(key, "otp_invalid")
        if error:
            await db.rollback()  # keep the link usable for a second try
            raise error
    if kind == "reset":  # a plain sign-in link never sets a password
        try:
            _check_new_password(user, data.password)
        except HTTPException:
            await db.rollback()  # keep the link usable for a second try
            raise
        user.password_hash = hash_password(data.password)
        await db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        audit(db, user, "password_reset", "user", user.id)
    await start_session(db, user, request, response)
    return await me_out(db, user)

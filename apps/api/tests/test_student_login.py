"""Students: e-mail + password, «забыли пароль», linking e-mail and Telegram (Login Widget)."""

import hashlib
import hmac
import itertools
import time

import pytest

from app.auth import router as auth_router
from app.core import db as dbmod
from app.core.config import get_settings
from app.models import BotRow
from tests.test_stage2 import accept, client, new_student, token_of
from tests.test_telegram import SECRET, make_link

BOT_TOKEN = "123456:test-ege-bot-token"
IELTS_TOKEN = "654321:test-ielts-bot-token"
_tg = itertools.count(8_000_000_001)
_row = itertools.count(900_001)
_n = itertools.count(1)


def widget(tg: int, *, auth_date=None, token=BOT_TOKEN, **extra) -> dict:
    """What Telegram's widget hands to the page, signed as Telegram does."""
    data = {"id": tg, "first_name": "Иван", "username": "ivan", "auth_date": auth_date or int(time.time())}
    data.update(extra)
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    key = hashlib.sha256(token.encode()).digest()
    return {**data, "hash": hmac.new(key, check.encode(), hashlib.sha256).hexdigest()}


@pytest.fixture
def widget_on(monkeypatch):
    """Both bots' buttons on; the platform gets only SHA-256 of each token."""
    s = get_settings()
    monkeypatch.setattr(s, "telegram_login_ege_bot", "@ege_test_bot")
    monkeypatch.setattr(s, "telegram_login_ege_key", hashlib.sha256(BOT_TOKEN.encode()).hexdigest())
    monkeypatch.setattr(s, "telegram_login_ielts_bot", "ielts_test_bot")
    monkeypatch.setattr(s, "telegram_login_ielts_key", hashlib.sha256(IELTS_TOKEN.encode()).hexdigest())


@pytest.fixture(autouse=True)
def fresh_limits():
    auth_router._FAILS.clear()
    yield
    auth_router._FAILS.clear()


async def log_in(mail: str, password: str) -> int:
    async with client() as x:
        return (await x.post("/api/auth/login", json={"email": mail, "password": password})).status_code


def email() -> str:
    return f"pupil{next(_n)}.{time.monotonic_ns()}@example.com"


async def invited(staff, *, password=None, **student) -> tuple:
    s = await new_student(staff)
    if student:
        r = await staff.patch(f"/api/students/{s['id']}", json=student)
        assert r.status_code == 200, r.text
    tok = token_of((await staff.post(f"/api/students/{s['id']}/invite")).json()["url"])
    mail = email()
    c = client()
    r = await c.post("/api/auth/invite/accept", json={"token": tok, "email": mail, "password": password})
    assert r.status_code == 200, r.text
    return s, mail, c


async def bot_student(tg: int, bot="ege", name="Пётр Ботов"):
    async for db in dbmod.get_db():
        db.add(BotRow(tbl=f"{bot}.students", row_id=next(_row), telegram_id=tg, data={"full_name": name}))
        await db.commit()


# ── password ─────────────────────────────────────────────────────────────


async def test_invite_with_password_then_password_login(teacher_a):
    s, mail, c = await invited(teacher_a, password="student-pass")
    assert (await c.get("/api/auth/me")).json()["has_password"] is True
    async with client() as other:
        r = await other.post("/api/auth/login", json={"email": mail.upper(), "password": "student-pass"})
        assert r.status_code == 200 and r.json()["id"] == s["id"] and r.json()["role"] == "student"
        assert "sid=" in r.headers["set-cookie"] and "Max-Age=7776000" in r.headers["set-cookie"]  # 90 days
    await c.aclose()


async def test_short_password_is_refused_and_invite_stays_usable(teacher_a):
    s = await new_student(teacher_a)
    tok = token_of((await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"])
    async with client() as c:
        bad = {"token": tok, "email": email(), "password": "short"}
        r = await c.post("/api/auth/invite/accept", json=bad)
        assert r.status_code == 422
    c = await accept(tok, email())
    await c.aclose()


async def test_student_without_password_cannot_log_in_by_password(teacher_a):
    _, mail, c = await invited(teacher_a)
    async with client() as other:
        r = await other.post("/api/auth/login", json={"email": mail, "password": ""})
        assert r.status_code == 401
    me = (await c.get("/api/auth/me")).json()
    assert me["has_password"] is False
    # The first password needs no old one; then the old one is needed.
    r = await c.post("/api/auth/password", json={"new_password": "first-password"})
    assert r.status_code == 200 and r.json()["has_password"] is True
    r = await c.post("/api/auth/password", json={"new_password": "second-password"})
    assert r.status_code == 400 and r.json()["detail"] == "wrong_password"
    r = await c.post(
        "/api/auth/password", json={"old_password": "first-password", "new_password": "second-password"}
    )
    assert r.status_code == 200
    async with client() as other:
        r = await other.post("/api/auth/login", json={"email": mail, "password": "second-password"})
        assert r.status_code == 200
    await c.aclose()


async def test_changing_password_signs_out_other_devices(teacher_a):
    _, mail, c = await invited(teacher_a, password="student-pass")
    other = client()
    await other.post("/api/auth/login", json={"email": mail, "password": "student-pass"})
    assert (await other.get("/api/auth/me")).status_code == 200
    change = {"old_password": "student-pass", "new_password": "newer-pass"}
    r = await c.post("/api/auth/password", json=change)
    assert r.status_code == 200
    assert (await other.get("/api/auth/me")).status_code == 401
    assert (await c.get("/api/auth/me")).status_code == 200
    for x in (c, other):
        await x.aclose()


async def test_staff_still_need_ten_characters(teacher_a):
    from tests.conftest import PASSWORD

    bad = {"old_password": PASSWORD, "new_password": "nine-char"}
    r = await teacher_a.post("/api/auth/password", json=bad)
    assert r.status_code == 422


async def test_too_many_wrong_passwords_are_throttled(teacher_a):
    _, mail, c = await invited(teacher_a, password="student-pass")
    async with client() as bad:
        for _ in range(10):
            r = await bad.post("/api/auth/login", json={"email": mail, "password": "guess-guess"})
            assert r.status_code == 401
        r = await bad.post("/api/auth/login", json={"email": mail, "password": "student-pass"})
        assert r.status_code == 429
    await c.aclose()


async def test_too_many_wrong_passwords_from_one_address_are_throttled(teacher_a):
    async with client() as bad:
        for i in range(30):
            await bad.post("/api/auth/login", json={"email": f"nobody{i}@example.com", "password": "x"})
        r = await bad.post("/api/auth/login", json={"email": "other@example.com", "password": "x"})
        assert r.status_code == 429


# ── forgot password ──────────────────────────────────────────────────────


async def test_reset_link_sets_a_new_password(teacher_a):
    _, mail, c = await invited(teacher_a, password="student-pass")
    async with client() as anon:
        r = await anon.post("/api/auth/email-link", json={"email": mail, "reset": True})
        raw = token_of(r.json()["dev_link"])
        assert "/login/link/" in r.json()["dev_link"]  # bot-bridge only sends this address
        info = (await anon.get(f"/api/auth/email-link/{raw}")).json()
        assert info["kind"] == "reset"
        # Without a password the link is not used up; a short one neither.
        r = await anon.post("/api/auth/email-link/consume", json={"token": raw})
        assert r.json()["detail"] == "password_required"
        r = await anon.post("/api/auth/email-link/consume", json={"token": raw, "password": "short"})
        assert r.status_code == 422
        good = {"token": raw, "password": "brand-new-pass"}
        r = await anon.post("/api/auth/email-link/consume", json=good)
        assert r.status_code == 200 and r.json()["has_password"] is True
        assert (await anon.get("/api/auth/me")).status_code == 200
        again = await anon.post("/api/auth/email-link/consume", json=good)
        assert again.json()["detail"] == "link_used"
    # Every old session is closed; the new password works, the old one does not.
    assert (await c.get("/api/auth/me")).status_code == 401
    assert await log_in(mail, "student-pass") == 401
    assert await log_in(mail, "brand-new-pass") == 200
    await c.aclose()


async def test_sign_in_link_still_signs_in(teacher_a):
    _, mail, c = await invited(teacher_a)
    async with client() as anon:
        link = (await anon.post("/api/auth/email-link", json={"email": mail})).json()["dev_link"]
        assert (await anon.get(f"/api/auth/email-link/{token_of(link)}")).json()["kind"] == "email"
        r = await anon.post("/api/auth/email-link/consume", json={"token": token_of(link)})
        assert r.status_code == 200
    await c.aclose()


async def test_master_password_is_never_reset_by_mail(anon):
    r = await anon.post("/api/auth/email-link", json={"email": "master@example.com", "reset": True})
    assert r.status_code == 200 and r.json()["dev_link"] is None


# ── e-mail ───────────────────────────────────────────────────────────────


async def test_student_from_telegram_adds_email_and_password(monkeypatch):
    monkeypatch.setattr(get_settings(), "platform_login_secret", SECRET)
    c = client()
    r = await c.post("/api/auth/telegram/link", json={"token": make_link(next(_tg))})
    assert r.status_code == 200 and r.json()["email"] is None and r.json()["telegram_id"]
    mail = email()
    r = await c.post("/api/auth/email", json={"email": mail})
    assert r.status_code == 200 and r.json()["email"] == mail
    await c.post("/api/auth/password", json={"new_password": "telegram-kid"})
    # With a password, changing the e-mail needs it.
    r = await c.post("/api/auth/email", json={"email": email()})
    assert r.json()["detail"] == "wrong_password"
    r = await c.post("/api/auth/email", json={"email": "teacher.b@example.com", "password": "telegram-kid"})
    assert r.status_code == 409 and r.json()["detail"] == "email_taken"
    assert await log_in(mail, "telegram-kid") == 200
    await c.aclose()


async def test_staff_cannot_change_email_here(teacher_a):
    assert (await teacher_a.post("/api/auth/email", json={"email": email()})).status_code == 403


# ── Telegram ─────────────────────────────────────────────────────────────


async def test_widget_off_without_settings(anon):
    assert (await anon.get("/api/auth/options")).json()["telegram_widgets"] == []
    r = await anon.post("/api/auth/telegram/widget/ege", json=widget(next(_tg)))
    assert r.status_code == 404


async def test_widget_signs_in_the_student_with_this_telegram(widget_on, teacher_a, anon):
    assert (await anon.get("/api/auth/options")).json()["telegram_widgets"] == [
        {"bot": "ege", "username": "ege_test_bot"},
        {"bot": "ielts", "username": "ielts_test_bot"},
    ]
    tg = next(_tg)
    s, _, c = await invited(teacher_a, telegram_id=tg)
    async with client() as x:
        r = await x.post("/api/auth/telegram/widget/ege", json=widget(tg, last_name="Иванов"))
        assert r.status_code == 200 and r.json()["id"] == s["id"]
        assert (await x.get("/api/auth/me")).json()["telegram_id"] == tg
    await c.aclose()


async def test_widget_rejects_forged_or_old_data(widget_on, teacher_a):
    tg = next(_tg)
    _, _, c = await invited(teacher_a, telegram_id=tg)
    forged = widget(tg + 1)
    forged["id"] = tg
    cases = [
        (widget(tg, token="000:other-bot"), "telegram_invalid"),
        (forged, "telegram_invalid"),
        (widget(tg, auth_date=int(time.time()) - 2 * 86400), "telegram_expired"),
    ]
    async with client() as x:
        for data, code in cases:
            r = await x.post("/api/auth/telegram/widget/ege", json=data)
            assert r.status_code == 400 and r.json()["detail"] == code
    await c.aclose()


async def test_widget_unknown_telegram(widget_on):
    async with client() as x:
        r = await x.post("/api/auth/telegram/widget/ege", json=widget(next(_tg)))
        assert r.status_code == 404 and r.json()["detail"] == "telegram_unknown"
        # Studies in the IELTS bot but has no account yet → a free account, as from the bot's button.
        tg = next(_tg)
        await bot_student(tg, "ielts", "Bot Name")
        r = await x.post("/api/auth/telegram/widget/ege", json=widget(tg))
        assert r.status_code == 200 and r.json()["full_name"] == "Bot Name" and r.json()["telegram_id"] == tg


async def test_link_telegram_in_profile(widget_on, teacher_a):
    _, _, c = await invited(teacher_a, password="student-pass")
    assert (await c.get("/api/auth/me")).json()["telegram_id"] is None
    tg = next(_tg)
    r = await c.post("/api/auth/telegram/widget/ege/link", json=widget(tg))
    assert r.status_code == 200 and r.json()["telegram_id"] == tg
    # Now the widget on the sign-in page opens this account.
    async with client() as x:
        r = await x.post("/api/auth/telegram/widget/ege", json=widget(tg))
        assert r.status_code == 200 and r.json()["id"] == (await c.get("/api/auth/me")).json()["id"]
    # Somebody else's Telegram cannot be taken.
    taken = next(_tg)
    _, _, other = await invited(teacher_a, telegram_id=taken)
    r = await c.post("/api/auth/telegram/widget/ege/link", json=widget(taken))
    assert r.status_code == 409 and r.json()["detail"] == "telegram_taken"
    for x in (c, other):
        await x.aclose()


async def test_staff_cannot_link_telegram(widget_on, teacher_a):
    r = await teacher_a.post("/api/auth/telegram/widget/ege/link", json=widget(next(_tg)))
    assert r.status_code == 403


async def test_bot_link_while_signed_in_by_email_links_telegram(monkeypatch, teacher_a):
    monkeypatch.setattr(get_settings(), "platform_login_secret", SECRET)
    s, _, c = await invited(teacher_a, password="student-pass")
    tg = next(_tg)
    r = await c.post("/api/auth/telegram/link", json={"token": make_link(tg)})
    assert r.status_code == 200 and r.json()["id"] == s["id"] and r.json()["telegram_id"] == tg
    # The teacher sees it on the card.
    assert (await teacher_a.get(f"/api/students/{s['id']}")).json()["telegram_id"] == tg
    await c.aclose()


async def test_teacher_a_does_not_see_teacher_b_students_logins(teacher_a, teacher_b):
    """Teacher A does not see teacher B's student, whatever way the student signs in."""
    s, _, c = await invited(teacher_b, password="student-pass", telegram_id=next(_tg))
    assert (await teacher_a.get(f"/api/students/{s['id']}")).status_code == 404
    ids = [x["id"] for x in (await teacher_a.get("/api/students")).json()]
    assert s["id"] not in ids
    await c.aclose()


async def test_each_bot_checks_with_its_own_key(widget_on, teacher_a):
    """The IELTS button signs with the IELTS bot's token: same person, same account."""
    tg = next(_tg)
    s, _, c = await invited(teacher_a, telegram_id=tg)
    async with client() as x:
        r = await x.post("/api/auth/telegram/widget/ielts", json=widget(tg, token=IELTS_TOKEN))
        assert r.status_code == 200 and r.json()["id"] == s["id"]
        # the EGE bot's signature does not pass for the IELTS button, and an unknown bot has no button
        r = await x.post("/api/auth/telegram/widget/ielts", json=widget(tg))
        assert r.json()["detail"] == "telegram_invalid"
        r = await x.post("/api/auth/telegram/widget/avito", json=widget(tg))
        assert r.status_code == 404
    await c.aclose()


async def test_bad_key_setting_switches_the_button_off(monkeypatch, anon):
    s = get_settings()
    monkeypatch.setattr(s, "telegram_login_ege_bot", "ege_test_bot")
    monkeypatch.setattr(s, "telegram_login_ege_key", BOT_TOKEN)  # the token by mistake, not its hash
    assert (await anon.get("/api/auth/options")).json()["telegram_widgets"] == []

"""Sign-in from the bots' «🎓 Открыть платформу» (app/auth/telegram.py, docs/bot-platform-button.md)."""

import base64
import hashlib
import hmac
import itertools
import json
import time
from datetime import timedelta

import pytest

from app.access import today
from app.core.config import get_settings
from tests.test_stage2 import client

SECRET = "test-platform-login-secret"
_tg = itertools.count(7_000_000_001)
_nonce = itertools.count(1)


def make_link(tg: int, *, bot="ege", name="Анна Петрова", iat=None, secret=SECRET, nonce=None) -> str:
    """The bots' side, exactly as in docs/bot-platform-button.md."""
    data = {
        "v": 1,
        "bot": bot,
        "tg": tg,
        "name": name,
        "iat": int(time.time()) if iat is None else iat,
        "nonce": nonce or f"{next(_nonce):016x}",
    }
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    payload = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


@pytest.fixture
def secret_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "platform_login_secret", SECRET)


async def _open(token: str):
    c = client()
    r = await c.post("/api/auth/telegram/link", json={"token": token})
    return c, r


def test_doc_test_vector():
    """The example in docs/bot-platform-button.md is what the platform accepts."""
    tok = make_link(123456789, iat=1765000000, nonce="0123456789abcdef", secret="test-secret-do-not-use")
    assert tok.endswith(".6650b3f4b78d2555a811725ab142062bc6e0a184a8dd4cb2a58c200e83403632")


async def test_switched_off_without_secret(anon):
    assert (await anon.get("/api/auth/options")).json()["telegram_link"] is False
    r = await anon.post("/api/auth/telegram/link", json={"token": make_link(next(_tg))})
    assert r.status_code == 404


async def test_new_person_gets_a_free_account(secret_on, master, anon):
    assert (await anon.get("/api/auth/options")).json()["telegram_link"] is True
    tg = next(_tg)
    c, r = await _open(make_link(tg, name="Новый Ученик"))
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["role"] == "student" and me["full_name"] == "Новый Ученик"
    assert me["access"]["state"] == "none"  # free: nothing paid yet
    assert (await c.get("/api/auth/me")).json()["id"] == me["id"]  # the session cookie works
    # Lessons and AI stay closed for a free account.
    assert (await c.get("/api/my/home")).json()["detail"] == "access_expired"
    assert (await c.get("/api/my/vocab")).status_code == 403
    # The master sees the new student with the Telegram ID and the bot's exam.
    s = (await master.get(f"/api/students/{me['id']}")).json()
    assert s["telegram_id"] == tg and s["exam_code"] == "ege"
    await c.aclose()


async def test_known_student_signs_into_the_same_account(secret_on, master):
    tg = next(_tg)
    s = (
        await master.post("/api/students", json={"full_name": "Мария", "exam_code": "ege", "telegram_id": tg})
    ).json()
    c, r = await _open(make_link(tg, name="Другое имя"))
    assert r.status_code == 200 and r.json()["id"] == s["id"] and r.json()["full_name"] == "Мария"
    # The same Telegram ID from the IELTS bot is the same person.
    c2, r2 = await _open(make_link(tg, bot="ielts"))
    assert r2.json()["id"] == s["id"]
    for x in (c, c2):
        await x.aclose()


async def test_link_is_one_time_and_short_lived(secret_on):
    tok = make_link(next(_tg))
    c, r = await _open(tok)
    assert r.status_code == 200
    c2, again = await _open(tok)
    assert again.status_code == 400 and again.json()["detail"] == "link_used"
    old = make_link(next(_tg), iat=int(time.time()) - 11 * 60)
    c3, r3 = await _open(old)
    assert r3.json()["detail"] == "link_expired"
    future = make_link(next(_tg), iat=int(time.time()) + 10 * 60)
    c4, r4 = await _open(future)
    assert r4.json()["detail"] == "link_invalid"
    for x in (c, c2, c3, c4):
        await x.aclose()


async def test_forged_or_damaged_links_are_rejected(secret_on, master):
    tg = next(_tg)
    await master.post("/api/students", json={"full_name": "Жертва", "exam_code": "ege", "telegram_id": tg})
    wrong_key = make_link(tg, secret="guessed-secret")
    payload, sig = make_link(tg).split(".")
    other = (
        base64.urlsafe_b64encode(json.dumps({"v": 1, "bot": "ege", "tg": tg + 1}).encode())
        .decode()
        .rstrip("=")
    )
    for tok in (wrong_key, f"{other}.{sig}", f"{payload}.{'0' * 64}", "garbage", ""):
        c, r = await _open(tok)
        assert r.status_code == 400 and r.json()["detail"] == "link_invalid", tok
        await c.aclose()
    bad_bot = make_link(tg, bot="avito")
    c, r = await _open(bad_bot)
    assert r.json()["detail"] == "link_invalid"
    await c.aclose()


async def test_archived_student_cannot_sign_in(secret_on, master):
    tg = next(_tg)
    s = (
        await master.post("/api/students", json={"full_name": "Ушёл", "exam_code": "ege", "telegram_id": tg})
    ).json()
    await master.post(f"/api/students/{s['id']}/archive")
    c, r = await _open(make_link(tg))
    assert r.status_code == 403 and r.json()["detail"] == "account_disabled"
    await c.aclose()


async def test_paid_period_opens_lessons(secret_on, master):
    c, r = await _open(make_link(next(_tg)))
    sid = r.json()["id"]
    d = (today() + timedelta(days=30)).isoformat()
    await master.put(f"/api/students/{sid}/access", json={"product": "ege", "valid_until": d})
    assert (await c.get("/api/auth/me")).json()["access"]["state"] == "active"
    assert (await c.get("/api/my/home")).status_code == 200
    await c.aclose()

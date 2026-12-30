"""Letters: Yandex Cloud Postbox over HTTPS, SMTP, «Забыли пароль?». No real letters: HTTP is replaced."""

import json
import logging
import re
import time
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from app.auth import router as auth_router
from app.core import db as dbmod
from app.core import mail, totp
from app.core.config import get_settings
from app.core.security import hash_password
from app.models import LoginToken, Role, User
from tests.conftest import PASSWORD, login
from tests.test_stage2 import client, token_of
from tests.test_student_login import invited, log_in

KEY_ID, SECRET = "TESTKEYID", "test-secret-key"


@pytest.fixture(autouse=True)
def fresh_limits():
    auth_router._FAILS.clear()
    yield
    auth_router._FAILS.clear()


class FakePostbox:
    """Stands in for the mail service: keeps the requests, answers what the test says."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.answer = httpx.Response(200, json={"MessageId": "1"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    @property
    def letters(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


@pytest.fixture
def postbox(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "postbox_key_id", KEY_ID)
    monkeypatch.setattr(s, "postbox_secret_key", SECRET)
    monkeypatch.setattr(s, "mail_from", "AlexMentor <no-reply@alexmentor.ru>")
    fake = FakePostbox()
    monkeypatch.setattr(mail, "_http", lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake)))
    return fake


def link_in(letter: dict) -> str:
    text = letter["Content"]["Simple"]["Body"]["Text"]["Data"]
    return re.search(r"https?://\S+/login/link/\S+", text)[0]


# ── sending ──────────────────────────────────────────────────────────────


async def test_postbox_request(postbox):
    assert await mail.send_mail("pupil@example.com", "Тема", "Текст") is True
    r = postbox.requests[0]
    assert (r.method, str(r.url)) == (
        "POST",
        "https://postbox.cloud.yandex.net/v2/email/outbound-emails",
    )
    assert postbox.letters[0] == {
        "FromEmailAddress": "AlexMentor <no-reply@alexmentor.ru>",
        "Destination": {"ToAddresses": ["pupil@example.com"]},
        "Content": {
            "Simple": {
                "Subject": {"Data": "Тема", "Charset": "UTF-8"},
                "Body": {"Text": {"Data": "Текст", "Charset": "UTF-8"}},
            }
        },
    }
    assert r.headers["authorization"].startswith(f"AWS4-HMAC-SHA256 Credential={KEY_ID}/")
    assert SECRET not in str(r.headers) + r.content.decode()


def test_postbox_signature(postbox):
    """The algorithm was compared with `curl --aws-sigv4 aws:amz:ru-central1:ses` (25.12.2026)."""
    at = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    got = mail._postbox_headers("postbox.cloud.yandex.net", b'{"a":1}', at)
    assert got["X-Amz-Date"] == "20261225T100000Z"
    assert got["Authorization"] == (
        "AWS4-HMAC-SHA256 Credential=TESTKEYID/20261225/ru-central1/ses/aws4_request, "
        "SignedHeaders=content-type;host;x-amz-date, "
        "Signature=39af7f48875f5c049c6ebc0bedb0c4faa2f48e7fe5944595f4a4f0ffed4e8fb5"
    )


@pytest.mark.parametrize(
    "answer, reason",
    [
        (
            httpx.Response(400, json={"Code": "MessageRejected", "message": "bad: СЕКРЕТНЫЙ текст"}),
            "MessageRejected",
        ),
        (httpx.Response(502, text="<html>СЕКРЕТНЫЙ</html>"), "HTTP 502"),
        (httpx.Response(400, json=["СЕКРЕТНЫЙ"]), "HTTP 400"),
        (httpx.ConnectTimeout("СЕКРЕТНЫЙ"), "ConnectTimeout"),
    ],
)
async def test_refused_letter_is_logged_without_its_text(postbox, caplog, answer, reason):
    postbox.answer = answer
    with caplog.at_level(logging.DEBUG):
        assert await mail.send_mail("pupil@example.com", "Вход", "СЕКРЕТНЫЙ текст") is False
    assert reason in caplog.text
    assert "СЕКРЕТНЫЙ" not in caplog.text and SECRET not in caplog.text


async def test_smtp_still_works_and_postbox_goes_first(postbox, monkeypatch):
    sent = []
    monkeypatch.setattr(mail, "_send_smtp", sent.append)
    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example.com")
    assert await mail.send_mail("a@example.com", "Т", "т") is True
    assert len(postbox.requests) == 1 and sent == []
    monkeypatch.setattr(get_settings(), "postbox_key_id", "")
    assert await mail.send_mail("a@example.com", "Т", "т") is True
    assert len(postbox.requests) == 1 and sent[0]["To"] == "a@example.com"


async def test_no_settings_only_logs(caplog):
    with caplog.at_level(logging.INFO):
        assert await mail.send_mail("a@example.com", "Т", "письмо в журнал") is False
    assert "письмо в журнал" in caplog.text  # outside prod


async def test_prod_without_settings_does_not_log_the_letter(caplog, monkeypatch):
    monkeypatch.setattr(get_settings(), "env", "prod")
    with caplog.at_level(logging.DEBUG):
        assert await mail.send_mail("a@example.com", "Т", "СЕКРЕТНЫЙ") is False
    assert "NOT sent" in caplog.text and "СЕКРЕТНЫЙ" not in caplog.text


# ── «Забыли пароль?»: a student ──────────────────────────────────────────


async def test_student_resets_the_password_by_letter(postbox, teacher_a):
    _, addr, c = await invited(teacher_a, password="student-pass")
    async with client() as anon:
        r = await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
        assert r.json() == {"sent": True, "dev_link": None}  # the link is only in the letter
        await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
        assert len(postbox.requests) == 1  # once a minute
        letter = postbox.letters[0]
        assert letter["Destination"] == {"ToAddresses": [addr]}
        assert letter["Content"]["Simple"]["Subject"]["Data"] == "Новый пароль в AlexMentor"
        tok = token_of(link_in(letter))
        r = await anon.post("/api/auth/email-link/consume", json={"token": tok, "password": "brand-new-pass"})
        assert r.status_code == 200
    assert await log_in(addr, "brand-new-pass") == 200
    await c.aclose()


async def test_failed_letter_does_not_show(postbox, teacher_a):
    _, addr, c = await invited(teacher_a, password="student-pass")
    postbox.answer = httpx.ConnectError("no route")
    async with client() as anon:
        r = await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
    assert r.status_code == 200 and r.json() == {"sent": True, "dev_link": None}
    await c.aclose()


# ── «Забыли пароль?»: a teacher ──────────────────────────────────────────


async def new_teacher(*, secret: str | None = None, active=True) -> str:
    addr = f"hired{time.monotonic_ns()}@example.com"
    async for db in dbmod.get_db():
        db.add(
            User(
                email=addr,
                full_name="Анна Новая",
                role=Role.teacher,
                password_hash=hash_password(PASSWORD),
                is_active=active,
                totp_secret=secret,
                totp_enabled=bool(secret),
            )
        )
        await db.commit()
    return addr


async def test_teacher_resets_the_password_by_letter(postbox):
    addr = await new_teacher()
    old = await login(client(), addr)
    async with client() as anon:
        # A passwordless sign-in link is for students only.
        await anon.post("/api/auth/email-link", json={"email": addr})
        assert postbox.requests == []
        await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
        text = postbox.letters[0]["Content"]["Simple"]["Body"]["Text"]["Data"]
        assert not re.search(r"оплат|ставк|доступ|₽|руб", text, re.I)  # nothing about money (25.12.2026)
        tok = token_of(link_in(postbox.letters[0]))
        info = (await anon.get(f"/api/auth/email-link/{tok}")).json()
        assert info["min_password"] == 10 and info["needs_code"] is False
        r = await anon.post("/api/auth/email-link/consume", json={"token": tok, "password": "nine-char"})
        assert r.status_code == 422
        r = await anon.post("/api/auth/email-link/consume", json={"token": tok, "password": "teacher-new-1"})
        assert r.status_code == 200 and r.json()["role"] == "teacher"
    assert (await old.get("/api/auth/me")).status_code == 401  # other devices are signed out
    assert await log_in(addr, PASSWORD) == 401
    assert await log_in(addr, "teacher-new-1") == 200
    await old.aclose()


async def test_teacher_with_two_factor_needs_the_code(postbox):
    secret = totp.new_secret()
    addr = await new_teacher(secret=secret)
    async with client() as anon:
        await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
        tok = token_of(link_in(postbox.letters[0]))
        assert (await anon.get(f"/api/auth/email-link/{tok}")).json()["needs_code"] is True
        body = {"token": tok, "password": "teacher-new-1"}
        r = await anon.post("/api/auth/email-link/consume", json=body)
        assert (r.status_code, r.json()["detail"]) == (401, "otp_required")
        wrong = "000000" if not totp.verify(secret, "000000") else "111111"
        r = await anon.post("/api/auth/email-link/consume", json={**body, "code": wrong})
        assert (r.status_code, r.json()["detail"]) == (401, "otp_invalid")
        assert (await anon.get("/api/auth/me")).status_code == 401
        assert await log_in(addr, "teacher-new-1") == 401  # the password has not changed
        r = await anon.post("/api/auth/email-link/consume", json={**body, "code": totp.now_code(secret)})
        assert r.status_code == 200


async def test_two_factor_code_cannot_be_guessed_through_a_reset_link(postbox):
    secret = totp.new_secret()
    addr = await new_teacher(secret=secret)
    wrong = "000000" if not totp.verify(secret, "000000") else "111111"
    async with client() as anon:
        await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
        body = {"token": token_of(link_in(postbox.letters[0])), "password": "teacher-new-1", "code": wrong}
        codes = [(await anon.post("/api/auth/email-link/consume", json=body)).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


async def test_no_letter_to_the_master_a_switched_off_teacher_or_a_stranger(postbox, anon):
    off = await new_teacher(active=False)
    for addr in ("master@example.com", off, "nobody@example.com"):
        r = await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
        assert r.status_code == 200 and r.json() == {"sent": True, "dev_link": None}
    assert postbox.requests == []


async def test_teacher_reset_waits_for_a_mail_service_in_prod(monkeypatch):
    """The bots do not know teachers: without mail no link is made that nobody would get."""
    addr = await new_teacher()
    monkeypatch.setattr(get_settings(), "env", "prod")
    async with client() as anon:
        r = await anon.post("/api/auth/email-link", json={"email": addr, "reset": True})
    assert r.json() == {"sent": True, "dev_link": None}
    async for db in dbmod.get_db():
        uid = await db.scalar(select(User.id).where(User.email == addr))
        assert await db.scalar(select(LoginToken.token_hash).where(LoginToken.user_id == uid)) is None

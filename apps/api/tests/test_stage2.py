"""Stage 2: invites, sign-in by e-mail link, manual access periods."""

import itertools
from datetime import UTC, datetime, timedelta

from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.access import today
from app.core import db as dbmod
from app.core.config import get_settings
from app.main import app
from app.models import LoginToken

_n = itertools.count(1)


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def new_student(staff, exam="ege") -> dict:
    r = await staff.post("/api/students", json={"full_name": f"Ученик {next(_n)}", "exam_code": exam})
    assert r.status_code == 201, r.text
    return r.json()


def token_of(url: str) -> str:
    return url.rsplit("/", 1)[-1]


async def accept(token: str, email: str) -> AsyncClient:
    c = client()
    r = await c.post("/api/auth/invite/accept", json={"token": token, "email": email})
    assert r.status_code == 200, r.text
    return c


async def expire_tokens(user_id: int):
    async for db in dbmod.get_db():
        await db.execute(
            update(LoginToken)
            .where(LoginToken.user_id == user_id)
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        await db.commit()


# ── invites ──────────────────────────────────────────────────────────────


async def test_invite_flow_logs_student_in(teacher_a):
    s = await new_student(teacher_a)
    inv = (await teacher_a.post(f"/api/students/{s['id']}/invite")).json()
    assert inv["url"].startswith(get_settings().public_url + "/invite/")

    async with client() as anon:
        info = await anon.get(f"/api/auth/invite/{token_of(inv['url'])}")
        assert info.status_code == 200 and info.json()["full_name"] == s["full_name"]

    c = await accept(token_of(inv["url"]), f"st{s['id']}@example.com")
    me = (await c.get("/api/auth/me")).json()
    await c.aclose()
    assert me["role"] == "student" and me["email"] == f"st{s['id']}@example.com"
    assert me["access"]["state"] == "none"


async def test_invite_is_single_use(teacher_a):
    s = await new_student(teacher_a)
    tok = token_of((await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"])
    await (await accept(tok, f"once{s['id']}@example.com")).aclose()
    async with client() as c:
        r = await c.post(
            "/api/auth/invite/accept", json={"token": tok, "email": f"again{s['id']}@example.com"}
        )
        assert r.status_code == 400 and r.json()["detail"] == "link_used"


async def test_new_invite_cancels_old_and_expired_invite_fails(teacher_a):
    s = await new_student(teacher_a)
    old = token_of((await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"])
    new = token_of((await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"])
    async with client() as c:
        r = await c.post("/api/auth/invite/accept", json={"token": old, "email": "x1@example.com"})
        assert r.json()["detail"] == "link_used"
    await expire_tokens(s["id"])
    async with client() as c:
        r = await c.post("/api/auth/invite/accept", json={"token": new, "email": "x2@example.com"})
        assert r.json()["detail"] == "link_expired"


async def test_taken_email_keeps_invite_usable(teacher_a):
    s = await new_student(teacher_a)
    tok = token_of((await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"])
    async with client() as c:
        r = await c.post("/api/auth/invite/accept", json={"token": tok, "email": "teacher.b@example.com"})
        assert r.status_code == 409
    await (await accept(tok, f"free{s['id']}@example.com")).aclose()


async def test_teacher_cannot_invite_foreign_student(teacher_a, teacher_b):
    s = await new_student(teacher_b)
    assert (await teacher_a.post(f"/api/students/{s['id']}/invite")).status_code == 404


async def test_invite_all_only_not_signed_in_and_scoped(teacher_a, teacher_b):
    mine = await new_student(teacher_a)
    foreign = await new_student(teacher_b)
    joined = await new_student(teacher_a)
    tok = token_of((await teacher_a.post(f"/api/students/{joined['id']}/invite")).json()["url"])
    await (await accept(tok, f"j{joined['id']}@example.com")).aclose()

    ids = {x["student_id"] for x in (await teacher_a.post("/api/students/invite-all")).json()}
    assert mine["id"] in ids
    assert joined["id"] not in ids
    assert foreign["id"] not in ids


# ── e-mail link ──────────────────────────────────────────────────────────


async def _joined_student(staff) -> tuple[dict, str]:
    s = await new_student(staff)
    email = f"mail{s['id']}@example.com"
    tok = token_of((await staff.post(f"/api/students/{s['id']}/invite")).json()["url"])
    await (await accept(tok, email)).aclose()
    return s, email


async def test_email_link_login_and_single_use(teacher_a):
    s, email = await _joined_student(teacher_a)
    async with client() as c:
        r = (await c.post("/api/auth/email-link", json={"email": email.upper()})).json()
        assert r["sent"] is True and r["dev_link"]
        tok = token_of(r["dev_link"])
        me = await c.post("/api/auth/email-link/consume", json={"token": tok})
        assert me.status_code == 200 and me.json()["id"] == s["id"]
        again = await c.post("/api/auth/email-link/consume", json={"token": tok})
        assert again.json()["detail"] == "link_used"


async def test_email_link_does_not_reveal_unknown_or_staff(anon):
    for email in ("nobody@example.com", "teacher.a@example.com"):
        r = await anon.post("/api/auth/email-link", json={"email": email})
        assert r.status_code == 200 and r.json() == {"sent": True, "dev_link": None}


async def test_email_link_cooldown_and_expiry(teacher_a):
    s, email = await _joined_student(teacher_a)
    async with client() as c:
        first = (await c.post("/api/auth/email-link", json={"email": email})).json()
        second = (await c.post("/api/auth/email-link", json={"email": email})).json()
        assert first["dev_link"] and second["dev_link"] is None  # cooldown
        await expire_tokens(s["id"])
        r = await c.post("/api/auth/email-link/consume", json={"token": token_of(first["dev_link"])})
        assert r.json()["detail"] == "link_expired"


async def test_no_dev_link_in_prod(teacher_a, monkeypatch):
    s, email = await _joined_student(teacher_a)
    monkeypatch.setattr(get_settings(), "env", "prod")
    async with client() as c:
        r = (await c.post("/api/auth/email-link", json={"email": email})).json()
    assert r == {"sent": True, "dev_link": None}


async def test_auth_options_email_login(anon, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "botsync_secret", "")

    async def options():
        out = (await anon.get("/api/auth/options")).json()
        assert out.pop("telegram_link") is False  # bot sign-in links: tests/test_telegram.py
        assert out.pop("telegram_widgets") == []  # Login Widget: tests/test_student_login.py
        return out

    assert await options() == {"email_login": True, "mail": True, "bot": False}  # dev: link on the page
    monkeypatch.setattr(s, "env", "prod")
    monkeypatch.setattr(s, "smtp_host", "")
    assert await options() == {"email_login": False, "mail": False, "bot": False}  # ask the teacher
    monkeypatch.setattr(s, "botsync_secret", "x")  # stage 11: the bots send sign-in links
    assert await options() == {"email_login": True, "mail": False, "bot": True}
    monkeypatch.setattr(s, "smtp_host", "smtp.example.com")
    assert await options() == {"email_login": True, "mail": True, "bot": True}
    monkeypatch.setattr(s, "smtp_host", "")
    monkeypatch.setattr(s, "postbox_key_id", "id")
    assert (await options())["mail"] is False  # half of the pair is not enough
    monkeypatch.setattr(s, "postbox_secret_key", "secret")
    assert await options() == {"email_login": True, "mail": True, "bot": True}


async def test_new_invite_signs_in_a_student_who_already_joined(teacher_a):
    """Without mail the teacher sends a fresh invite; the same e-mail gets the same account back."""
    s, email = await _joined_student(teacher_a)
    tok = token_of((await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"])
    async with client() as c:
        info = (await c.get(f"/api/auth/invite/{tok}")).json()
        assert info["email"] == email  # the invite page fills it in
        r = await c.post("/api/auth/invite/accept", json={"token": tok, "email": email})
        assert r.status_code == 200 and r.json()["id"] == s["id"]


async def test_student_cannot_use_password_login_or_staff_api(teacher_a):
    s, email = await _joined_student(teacher_a)
    async with client() as c:
        r = await c.post("/api/auth/login", json={"email": email, "password": "whatever-long"})
        assert r.status_code == 401
        link = (await c.post("/api/auth/email-link", json={"email": email})).json()["dev_link"]
        await c.post("/api/auth/email-link/consume", json={"token": token_of(link)})
        assert (await c.get("/api/students")).status_code == 403
        assert (await c.get("/api/access")).status_code == 403


# ── access ───────────────────────────────────────────────────────────────


async def test_only_master_sets_access(master, teacher_a):
    s = await new_student(teacher_a)
    body = {"product": "ege", "valid_until": (today() + timedelta(days=30)).isoformat()}
    assert (await teacher_a.put(f"/api/students/{s['id']}/access", json=body)).status_code == 403
    r = await master.put(f"/api/students/{s['id']}/access", json=body)
    assert r.status_code == 200 and r.json()["state"] == "active"


async def test_access_states_and_blocking(master, teacher_a):
    s, email = await _joined_student(teacher_a)
    async with client() as c:
        link = (await c.post("/api/auth/email-link", json={"email": email})).json()["dev_link"]
        await c.post("/api/auth/email-link/consume", json={"token": token_of(link)})

        # no record → blocked
        assert (await c.get("/api/my/home")).json()["detail"] == "access_expired"

        cases = [(10, "active", 200), (-2, "grace", 200), (-4, "expired", 403)]
        for delta, state, code in cases:
            d = (today() + timedelta(days=delta)).isoformat()
            await master.put(f"/api/students/{s['id']}/access", json={"product": "ege", "valid_until": d})
            me = (await c.get("/api/auth/me")).json()
            assert me["access"]["state"] == state, (delta, me)
            assert (await c.get("/api/my/home")).status_code == code


async def test_access_for_other_exam_does_not_count(master, teacher_a):
    s, email = await _joined_student(teacher_a)  # exam = ege
    d = (today() + timedelta(days=10)).isoformat()
    await master.put(f"/api/students/{s['id']}/access", json={"product": "ielts", "valid_until": d})
    rows = {r["student_id"]: r for r in (await master.get("/api/access")).json()}
    assert rows[s["id"]]["state"] == "none"


async def test_expiring_list_is_filtered_and_the_masters(master, teacher_a, teacher_b):
    soon = await new_student(teacher_a)
    later = await new_student(teacher_a)
    foreign = await new_student(teacher_b)
    for st, days in ((soon, 3), (later, 40), (foreign, 1)):
        d = (today() + timedelta(days=days)).isoformat()
        await master.put(f"/api/students/{st['id']}/access", json={"product": "ege", "valid_until": d})

    ids = {r["student_id"] for r in (await master.get("/api/access?expiring=true")).json()}
    assert {soon["id"], foreign["id"]} <= ids and later["id"] not in ids
    # a teacher is not told whose paid period ends
    assert (await teacher_a.get("/api/access?expiring=true")).json() == []
    all_a = {r["student_id"] for r in (await teacher_a.get("/api/access")).json()}
    assert later["id"] in all_a and foreign["id"] not in all_a


async def test_ielts_open_by_default(master, teacher_a):
    """05.12.2026: IELTS students have access whatever the payment, until the master unticks it."""
    s = await new_student(teacher_a, exam="ielts")
    tok = token_of((await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"])
    c = await accept(tok, f"ielts{s['id']}@example.com")
    try:
        assert (await master.get("/api/access/settings")).json() == {"open": ["ielts"]}
        me = (await c.get("/api/auth/me")).json()
        assert me["access"]["state"] == "open"
        assert (await c.get("/api/my/home")).status_code == 200
        row = next(r for r in (await master.get("/api/access")).json() if r["student_id"] == s["id"])
        assert row["state"] == "open" and row["valid_until"] is None
        assert s["id"] not in {
            r["student_id"] for r in (await master.get("/api/access?expiring=true")).json()
        }

        assert (await teacher_a.put("/api/access/settings", json={"open": []})).status_code == 403
        try:
            r = await master.put("/api/access/settings", json={"open": ["nope"]})  # unknown exams dropped
            assert r.json() == {"open": []}
            assert (await c.get("/api/auth/me")).json()["access"]["state"] == "none"
            assert (await c.get("/api/my/home")).status_code == 403
        finally:
            assert (await master.put("/api/access/settings", json={"open": ["ielts"]})).json() == {
                "open": ["ielts"]
            }
        assert (await c.get("/api/my/home")).status_code == 200
    finally:
        await c.aclose()

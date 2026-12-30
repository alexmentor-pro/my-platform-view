"""Stage 11: bot-bridge pushes the bots' data; the platform links students by Telegram ID,
keeps access dates in step (auto or by the master's button) and shows the bots' history."""

import gzip
import hashlib
import hmac
import json
import time
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete

from app.botsync import STATE_KEY
from app.core.config import get_settings
from app.core.db import get_db
from app.models import AppSetting

SECRET = "test-botsync-secret"
URL = "/api/internal/botsync"


@pytest.fixture
async def secret(master):
    s = get_settings()
    old = s.botsync_secret
    s.botsync_secret = SECRET
    await master.put("/api/botsync/settings", json={"auto": False})
    yield
    await master.put("/api/botsync/settings", json={"auto": False})
    s.botsync_secret = old


def signed(payload: dict, key: str = SECRET, ts: int | None = None, gz: bool = True):
    body = json.dumps(payload).encode()
    if gz:
        body = gzip.compress(body)
    t = str(ts if ts is not None else int(time.time()))
    sig = hmac.new(key.encode(), t.encode() + b"." + body, hashlib.sha256).hexdigest()
    return body, {"X-Botsync-Time": t, "X-Botsync-Signature": sig, "Content-Type": "application/json"}


async def push(client, tables: dict, **kw):
    body, headers = signed({"v": 1, "tables": tables}, **kw)
    return await client.post(URL, content=body, headers=headers)


def day(n: int) -> str:
    return (datetime.now(UTC).date() + timedelta(days=n)).isoformat()


async def new_student(master, name: str, tg: int | None, exam: str = "ege") -> dict:
    r = await master.post("/api/students", json={"full_name": name, "exam_code": exam, "telegram_id": tg})
    assert r.status_code == 201, r.text
    return r.json()


def access_of(rows, sid):
    return next(a for a in rows if a["student_id"] == sid)


async def test_push_is_signed(anon, master):
    s = get_settings()
    old = s.botsync_secret
    try:
        s.botsync_secret = ""
        assert (await push(anon, {})).status_code == 404  # switched off without a secret
        s.botsync_secret = SECRET
        assert (await push(anon, {}, key="wrong")).status_code == 401
        assert (await push(anon, {}, ts=int(time.time()) - 3600)).status_code == 401  # replay of an old push
        body, headers = signed({"tables": {}})
        assert (await anon.post(URL, content=body + b"x", headers=headers)).status_code == 401
        r = await push(anon, {}, gz=False)
        assert r.status_code == 200 and r.json()["ok"] is True
        body, headers = signed({"tables": {"ege.students": "nope"}})
        assert (await anon.post(URL, content=body, headers=headers)).status_code == 422
        h = (await anon.get("/api/internal/botsync/health")).json()
        assert h["enabled"] is True and h["age_minutes"] == 0 and h["stale"] is False
        assert (await anon.get("/api/botsync/status")).status_code == 401
    finally:
        s.botsync_secret = old


async def test_access_from_bots(anon, master, secret):
    ege = await new_student(master, "Bot Ege", 9_100_001, "ege")
    trial = await new_student(master, "Bot Ege Trial", 9_100_003, "ege")
    ielts = await new_student(master, "Bot Ielts", 9_100_002, "ielts")

    def ege_rows(first: int, second: int) -> list[dict]:
        return [
            {"id": 1, "telegram_id": 9_100_001, "full_name": "Ege", "paid_until": day(first)},
            {"id": 3, "telegram_id": 9_100_003, "full_name": "Ege Trial", "paid_until": day(second)},
        ]

    r = await push(
        anon,
        {
            "ege.students": ege_rows(10, 5),
            "ielts.students": [{"id": 1, "telegram_id": 9_100_002, "full_name": "Ielts"}],
            # a bridge of version 1 still sends IELTS payments: ignored, IELTS access is manual
            "ielts.payments": [{"telegram_id": 9_100_002, "last_date": day(-5), "payments": 7}],
        },
    )
    assert r.status_code == 200 and r.json()["access_changed"] == 0  # auto is off: dates only shown

    rows = (await master.get("/api/access")).json()
    a, b = access_of(rows, ege["id"]), access_of(rows, ielts["id"])
    assert a["valid_until"] is None and a["bot_until"] == day(10)
    assert b["bot_until"] is None  # no date from the IELTS bot: per-lesson payments
    assert "ielts.payments" not in (await master.get("/api/botsync/status")).json()["tables"]

    # «взять из бота» for one student
    r = await master.post("/api/botsync/apply", json={"student_id": ege["id"]})
    assert r.json()["access_changed"] == 1
    a = access_of((await master.get("/api/access")).json(), ege["id"])
    assert a["valid_until"] == day(10) and a["source"] == "bot_ege" and a["state"] == "active"

    # a later manual date (a trial extension) survives an earlier bot date in auto mode;
    # IELTS dates are never touched
    await master.put(f"/api/students/{trial['id']}/access", json={"product": "ege", "valid_until": day(40)})
    await master.put(f"/api/students/{ielts['id']}/access", json={"product": "ielts", "valid_until": day(7)})
    r = await master.put("/api/botsync/settings", json={"auto": True})
    assert r.json()["access_changed"] == 0
    c = access_of((await master.get("/api/access")).json(), trial["id"])
    assert c["valid_until"] == day(40) and c["source"] == "manual"
    # …and a later payment in the bot replaces it
    await push(anon, {"ege.students": ege_rows(10, 50)})
    rows = (await master.get("/api/access")).json()
    c, b = access_of(rows, trial["id"]), access_of(rows, ielts["id"])
    assert c["valid_until"] == day(50) and c["source"] == "bot_ege"
    assert b["valid_until"] == day(7) and b["source"] == "manual"

    # a bot-set date follows the bot, even backwards (the teacher corrected the bot)
    await push(anon, {"ege.students": ege_rows(3, 50)})
    a = access_of((await master.get("/api/access")).json(), ege["id"])
    assert a["valid_until"] == day(3)


async def test_teacher_cannot_manage_sync(teacher_a, secret):
    assert (await teacher_a.get("/api/botsync/status")).status_code == 403
    assert (await teacher_a.put("/api/botsync/settings", json={"auto": True})).status_code == 403
    assert (await teacher_a.post("/api/botsync/apply", json={})).status_code == 403


async def test_waiting_unmatched_and_full_replace(anon, master, secret):
    async for db in get_db():  # as before the first sync, whatever other tests have sent
        await db.execute(delete(AppSetting).where(AppSetting.key == STATE_KEY))
        await db.commit()
    linked = await new_student(master, "Linked One", 9_200_001)
    lonely = await new_student(master, "No Telegram", None)
    r = await push(
        anon,
        {
            "ege.students": [
                {"id": 1, "telegram_id": 9_200_001, "full_name": "Linked One", "paid_until": day(5)},
                {"id": 2, "telegram_id": 9_200_002, "full_name": "Waiting Paid", "paid_until": day(20)},
                {"id": 3, "telegram_id": 9_200_003, "full_name": "Waiting Old", "paid_until": day(-60)},
            ],
            "ielts.students": [{"id": 1, "telegram_id": 9_200_004, "full_name": "Ielts New"}],
        },
    )
    assert r.json()["need_full"] is True  # not every table has arrived yet
    s = (await master.get("/api/botsync/status")).json()
    assert s["enabled"] and s["linked"] >= 1
    names = [w["full_name"] for w in s["waiting"]]
    assert names.index("Waiting Paid") < names.index("Waiting Old")  # paid first
    assert "Ielts New" in names and "Linked One" not in names
    assert lonely["id"] in {u["id"] for u in s["unmatched"]}
    assert linked["id"] not in {u["id"] for u in s["unmatched"]}

    assert (await master.post("/api/botsync/hide", json={"telegram_id": 9_200_003})).status_code == 204
    s = (await master.get("/api/botsync/status")).json()
    assert "Waiting Old" not in [w["full_name"] for w in s["waiting"]] and s["hidden"] >= 1

    # link the student without an ID to a waiting one: one click in the card = PATCH telegram_id
    assert (
        await master.patch(f"/api/students/{lonely['id']}", json={"telegram_id": 9_200_004})
    ).status_code == 200
    s = (await master.get("/api/botsync/status")).json()
    assert "Ielts New" not in [w["full_name"] for w in s["waiting"]]

    # a table arrives whole: rows missing from a push are gone
    await push(
        anon,
        {
            "ege.students": [
                {"id": 2, "telegram_id": 9_200_002, "full_name": "Waiting Paid", "paid_until": day(20)}
            ]
        },
    )
    s = (await master.get("/api/botsync/status")).json()
    assert linked["id"] in {u["id"] for u in s["unmatched"]}

    # every table → nothing more to ask for
    r = await push(
        anon,
        {
            t: []
            for t in (
                "ege.students",
                "ege.assessments",
                "ege.placement",
                "ege.variant_attempts",
                "ege.variant_answers",
                "ege.practice_sessions",
                "ege.practice_mistakes",
                "ielts.students",
                "ielts.placement",
                "ielts.writing",
            )
        },
    )
    assert r.json()["need_full"] is False


async def test_bot_history_in_stats(anon, master, secret):
    st = await new_student(master, "Stats Bot", 9_300_001)
    g = (await master.post("/api/groups", json={"name": "G-bots"})).json()
    await master.post(f"/api/groups/{g['id']}/members", json={"student_id": st["id"]})
    yesterday = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    tg = 9_300_001
    await push(
        anon,
        {
            "ege.students": [{"id": 7, "telegram_id": tg, "full_name": "Stats Bot", "paid_until": day(30)}],
            "ege.assessments": [
                {
                    "id": 1,
                    "telegram_id": tg,
                    "task_type": "38",
                    "score_total": 7,
                    "max_score": 14,
                    "feedback_text": "Объём в норме",
                    "task_prompt": "",
                    "submitted_at": yesterday,
                    "variant_num": 9,
                },
                {
                    "id": 2,
                    "telegram_id": tg,
                    "task_type": "oral_exam",
                    "score_total": 19,
                    "max_score": 19,
                    "feedback_text": "",
                    "task_prompt": "",
                    "submitted_at": yesterday,
                    "variant_num": None,
                },
            ],
            "ege.variant_attempts": [
                {
                    "id": 5,
                    "telegram_id": tg,
                    "variant_num": 9,
                    "attempt_no": 1,
                    "is_first": 1,
                    "mode": "practice",
                    "listening": 6,
                    "reading": 12,
                    "grammar": 11,
                    "vocab": 0,
                    "test_total": 29,
                    "thresholds_missed": "",
                    "started_at": yesterday,
                    "finished_at": yesterday,
                },
            ],
            "ege.variant_answers": [
                {"id": 1, "telegram_id": tg, "attempt_id": 5, "task_num": 1, "points": 0, "max_points": 2},
                {"id": 2, "telegram_id": tg, "attempt_id": 5, "task_num": 12, "points": 1, "max_points": 1},
            ],
            "ege.practice_sessions": [
                {
                    "id": 3,
                    "telegram_id": tg,
                    "kind": "vocab",
                    "mode": "wordform",
                    "correct": 3,
                    "total": 10,
                    "created_at": yesterday,
                },
            ],
            "ege.practice_mistakes": [
                {
                    "id": 4,
                    "telegram_id": tg,
                    "session_id": 3,
                    "kind": "vocab",
                    "mode": "wordform",
                    "prompt": "Her argument was ______.\n\nBase word: <b>CONVINCE</b>",
                    "chosen": "convince",
                    "correct_answer": "convincing",
                    "created_at": yesterday,
                },
            ],
        },
    )
    s = (await master.get(f"/api/stats/students/{st['id']}")).json()
    e = s["bot"]["ege"]
    assert s["sources"] == ["platform", "bot"]
    assert "paid_until" not in e  # the paid period is the master's
    assert e["writing_percent"] == 50.0 and e["oral_percent"] == 100.0
    assert e["variants"][0]["total"] == 29 and e["variant_percent"] == round(100 * 29 / 42, 1)
    assert e["sections"]["listening"]["percent"] == 50.0 and e["sections"]["vocab"]["percent"] == 0.0
    assert [t["task"] for t in e["tasks"]] == [1, 12] and e["tasks"][0]["percent"] == 0.0
    assert e["practice"][0]["percent"] == 30.0 and e["practice_30"] == 1
    assert e["mistakes"][0]["correct"] == "convincing"
    assert s["calendar"].get(yesterday[:10], 0) >= 4  # bot days count in the activity calendar
    assert s["summary"]["active_days_30"] >= 1
    assert any(x["source"] == "bot" for x in s["activity"])

    grp = (await master.get(f"/api/stats/groups/{g['id']}")).json()
    row = next(r for r in grp["students"] if r["student_id"] == st["id"])
    assert row["bot_writing_percent"] == 50.0 and row["bot_practice_30"] == 1

    # a student without bot data has no bot block
    other = await new_student(master, "No Bot Data", None)
    assert (await master.get(f"/api/stats/students/{other['id']}")).json()["bot"] is None


def test_parse_day():
    from app.botsync import parse_day, parse_time

    assert parse_day("2026-12-05") == date(2026, 12, 5)
    assert parse_day("2026-12-05 09:20:17") == date(2026, 12, 5)
    assert parse_day("") is None and parse_day(None) is None and parse_day("05.12.2026") is None
    assert parse_time("2026-12-05 09:20:17").tzinfo is not None


# ── messages the bots send for the platform ──────────────────────────────


async def outbox(client, results=None) -> list[dict]:
    body, headers = signed({"results": results or []})
    r = await client.post(URL + "/outbox", content=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["messages"]


async def test_invites_and_sign_in_links_through_the_bot(anon, master, teacher_a, secret):
    from sqlalchemy import update

    from app.core import db as dbmod
    from app.models import BotMessage
    from tests.test_stage2 import accept, token_of

    tg = 9_400_001
    st = await new_student(master, "Через бота", tg)
    stray = await new_student(master, "Не в боте", 9_400_009)
    no_tg = await new_student(master, "Без Telegram", None)
    await push(
        anon, {"ege.students": [{"id": 40, "telegram_id": tg, "full_name": "x", "paid_until": day(9)}]}
    )
    await outbox(anon)  # drain anything older

    rows = (await master.get("/api/access")).json()
    assert access_of(rows, st["id"])["bot"] == "ege" and access_of(rows, stray["id"])["bot"] is None

    # one student: the bot gets an invite to send
    r = await master.post(f"/api/students/{st['id']}/invite-bot")
    assert r.status_code == 200 and r.json()["bot"] == "ege"
    r = await master.post(f"/api/students/{stray['id']}/invite-bot")
    assert r.status_code == 422 and r.json()["detail"] == "not_in_bot"
    assert (await teacher_a.post(f"/api/students/{st['id']}/invite-bot")).status_code == 404  # not hers
    msgs = [m for m in await outbox(anon) if m["telegram_id"] == tg]
    assert len(msgs) == 1 and msgs[0]["kind"] == "invite" and msgs[0]["bot"] == "ege"
    assert msgs[0]["url"].startswith(get_settings().public_url + "/invite/")
    assert not [m for m in await outbox(anon) if m["telegram_id"] == tg]  # taken: not offered twice
    await outbox(anon, [{"id": msgs[0]["id"], "ok": True}])
    inv = access_of((await master.get("/api/access")).json(), st["id"])["bot_invite"]
    assert inv["status"] == "sent" and inv["bot"] == "ege"

    # everybody: skips the one invited today and those the bots cannot reach
    r = (await master.post("/api/students/invite-all-bot")).json()
    reasons = {x["student_id"]: x["reason"] for x in r["skipped"]}
    assert reasons[st["id"]] == "уже отправлено"
    assert reasons[stray["id"]] == "нет в ботах" and reasons[no_tg["id"]] == "нет Telegram ID"
    assert st["id"] not in {x["student_id"] for x in r["queued"]}

    # the student opens the link from the bot; later asks for a sign-in link → it goes to the bot
    c = await accept(token_of(msgs[0]["url"]), f"bot{st['id']}@example.com")
    await c.aclose()
    opts = (await anon.get("/api/auth/options")).json()
    assert opts["bot"] is True and opts["email_login"] is True
    assert (
        await anon.post("/api/auth/email-link", json={"email": f"bot{st['id']}@example.com"})
    ).status_code == 200
    login = [m for m in await outbox(anon) if m["telegram_id"] == tg]
    assert len(login) == 1 and login[0]["kind"] == "login"
    assert login[0]["url"].startswith(get_settings().public_url + "/login/link/")
    r = await anon.post("/api/auth/email-link/consume", json={"token": token_of(login[0]["url"])})
    assert r.status_code == 200 and r.json()["id"] == st["id"]
    await outbox(
        anon, [{"id": login[0]["id"], "ok": False, "error": "Forbidden: bot was blocked by the user"}]
    )
    last = (await master.get("/api/botsync/messages")).json()
    assert any(
        m["id"] == login[0]["id"] and m["status"] == "failed" and "blocked" in m["error"] for m in last
    )

    # a sign-in link nobody picked up in 15 minutes is dropped
    async for db in dbmod.get_db():
        m = BotMessage(student_id=st["id"], telegram_id=tg, bot="ege", kind="login", url="x", status="queued")
        db.add(m)
        await db.flush()
        old = datetime.now(UTC) - timedelta(minutes=20)
        await db.execute(update(BotMessage).where(BotMessage.id == m.id).values(created_at=old))
        await db.commit()
        stale_id = m.id
        break
    assert stale_id not in {m["id"] for m in await outbox(anon)}
    last = (await master.get("/api/botsync/messages")).json()
    assert next(m for m in last if m["id"] == stale_id)["status"] == "failed"

    # «Проверить»: to the teacher's chat of the bot (0 = the bridge fills it in)
    assert (await teacher_a.post("/api/botsync/test", json={"bot": "ege"})).status_code == 403
    assert (await master.post("/api/botsync/test", json={"bot": "nope"})).status_code == 422
    assert (await master.post("/api/botsync/test", json={"bot": "ielts"})).status_code == 200
    t = [m for m in await outbox(anon) if m["kind"] == "test"]
    assert t and t[-1]["telegram_id"] == 0 and t[-1]["bot"] == "ielts"


async def test_outbox_needs_the_signature(anon, secret):
    body, headers = signed({"results": []}, key="wrong")
    assert (await anon.post(URL + "/outbox", content=body, headers=headers)).status_code == 401

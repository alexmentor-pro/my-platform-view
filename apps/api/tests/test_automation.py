"""Reminders, debts, «работа над ошибками» and the parents' monthly report (25.12.2026)."""

from datetime import UTC, datetime, time, timedelta

import pytest
from sqlalchemy import delete, select, update

from app import automation, reminders
from app.botsync import messages
from app.content.homework import assignment_title
from app.core import db as dbmod
from app.core.clock import MSK, msk_today
from app.learn.practice import make_practice
from app.models import Answer, AppSetting, Assignment, Attempt, BotMessage, BotRow
from app.stats import parents
from tests.test_botsync import SECRET, day, push, secret, signed  # noqa: F401 — `secret` is a fixture
from tests.test_stage3 import CHOICE, GAP, make_lesson, student_with_access

OUTBOX = "/api/internal/botsync/outbox"


async def run(fn):
    async for db in dbmod.get_db():
        out = await fn(db)
        await db.commit()
        return out


async def bridge_version(v: str):
    async def go(db):
        row = await db.get(AppSetting, "botsync")
        value = {**(row.value if row else {}), "bridge": {"version": v}}
        if row is None:
            db.add(AppSetting(key="botsync", value=value))
        else:
            row.value = value

    await run(go)


@pytest.fixture(autouse=True)
async def bridge_state_put_back():
    """The bridge's state is one row for the whole run: other files count on what they left in it."""

    async def value(db):
        row = await db.get(AppSetting, "botsync")
        return dict(row.value) if row else None

    before = await run(value)
    yield

    async def back(db):
        row = await db.get(AppSetting, "botsync")
        if row is not None and before is None:
            await db.delete(row)
        elif row is not None:
            row.value = before

    await run(back)


@pytest.fixture
async def reminding(master, secret):  # noqa: F811
    await bridge_version("4")
    r = await master.put("/api/automation", json={"reminders": True})
    assert r.status_code == 200 and r.json()["reminders"] is True
    yield
    await master.put("/api/automation", json={"reminders": False})
    await run(lambda db: db.execute(delete(BotMessage)))


async def queued(**where) -> list[BotMessage]:
    async def go(db):
        stmt = select(BotMessage).order_by(BotMessage.id)
        for k, v in where.items():
            stmt = stmt.where(getattr(BotMessage, k) == v)
        return list((await db.execute(stmt)).scalars())

    return await run(go)


async def ripen():
    """The ten minutes and the night are over."""
    past = datetime.now(UTC) - timedelta(seconds=1)
    await run(lambda db: db.execute(update(BotMessage).values(not_before=past)))


async def take(client) -> list[dict]:
    body, headers = signed({"results": []})
    r = await client.post(OUTBOX, content=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["messages"]


_tg = iter(range(880_000_001, 880_001_000))


async def bot_student(master, staff):
    s, c = await student_with_access(master, staff)
    tg = next(_tg)
    await master.patch(f"/api/students/{s['id']}", json={"telegram_id": tg})

    async def go(db):
        db.add(BotRow(tbl="ege.students", row_id=tg, telegram_id=tg, data={"id": tg, "telegram_id": tg}))

    await run(go)
    return s, c, tg


async def homework(staff, s, blocks=(GAP,), **kw):
    _, lesson, page = await make_lesson(staff)
    made = [(await staff.post(f"/api/pages/{page}/blocks", json=b)).json() for b in blocks]
    r = await staff.post(f"/api/lessons/{lesson}/assignments", json={"student_id": s["id"], **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"], made


async def test_off_until_the_master_turns_them_on(master, teacher_a, secret):  # noqa: F811
    await bridge_version("3")
    got = (await master.get("/api/automation")).json()
    assert got["reminders"] is False and got["bridge_ready"] is False and "hw_new" in got["texts"]
    assert (await master.put("/api/automation", json={"reminders": True})).json()["detail"] == "bridge_old"
    s, c, _ = await bot_student(master, teacher_a)
    a, _ = await homework(teacher_a, s)
    assert await queued(student_id=s["id"]) == []
    r = await teacher_a.post(f"/api/homework/{a}/nudge", json={"student_id": s["id"]})
    assert r.json()["detail"] == "reminders_off"
    await c.aclose()


async def test_new_homework_and_a_moved_class(master, teacher_a, anon, reminding):
    s, c, tg = await bot_student(master, teacher_a)
    due = datetime.now(UTC) + timedelta(days=5)
    a, _ = await homework(teacher_a, s, due_at=due.isoformat())
    gone, _ = await homework(teacher_a, s)
    starts = datetime.now(UTC) + timedelta(days=3)
    slot = (
        await teacher_a.post("/api/schedule", json={"student_id": s["id"], "starts_at": starts.isoformat()})
    ).json()[0]["id"]
    last = starts + timedelta(days=2)
    for to in (starts + timedelta(days=1), last):
        await teacher_a.patch(f"/api/schedule/{slot}", json={"starts_at": to.isoformat()})
    mine = await queued(student_id=s["id"])
    assert [m.kind for m in mine] == ["hw_new", "hw_new", "slot_moved"]  # one move: the last one
    now = datetime.now(UTC)
    for m in mine:  # not at once, and never at night
        t = m.not_before.replace(tzinfo=UTC)
        assert t > now + timedelta(minutes=5) and 10 <= t.astimezone(MSK).hour < 21
    assert await take(anon) == []

    await teacher_a.delete(f"/api/assignments/{gone}")  # given by mistake: nobody hears of it
    await ripen()
    out = {m["kind"]: m for m in await take(anon)}
    assert set(out) == {"hw_new", "slot_moved"}
    assert out["hw_new"]["telegram_id"] == tg and out["hw_new"]["url"].endswith(f"/a/{a}")
    assert out["hw_new"]["data"] == {"when": reminders.when(due)}
    assert out["slot_moved"]["data"] == {"when": reminders.when(last, weekday=True)}
    await c.aclose()


async def test_due_tomorrow_only_if_not_handed_in(master, teacher_a, anon, reminding, monkeypatch):
    noon = datetime.combine(msk_today(), time(12), tzinfo=MSK)

    class Noon(datetime):
        @classmethod
        def now(cls, tz=None):
            return noon.astimezone(tz)

    due = datetime.combine(msk_today() + timedelta(days=1), time(23, 59), tzinfo=MSK)
    s, c, _ = await bot_student(master, teacher_a)
    s2, c2, _ = await bot_student(master, teacher_a)
    a, blocks = await homework(teacher_a, s, due_at=due.isoformat())
    a2, blocks2 = await homework(teacher_a, s2, due_at=due.isoformat())
    old = datetime.now(UTC) - timedelta(days=3)
    await run(lambda db: db.execute(update(Assignment).values(created_at=old)))
    value = {"block_id": blocks2[0]["id"], "value": {"gaps": {"1": "went"}}}
    await c2.put(f"/api/my/assignments/{a2}/answers", json=value)
    await c2.post(f"/api/my/assignments/{a2}/submit")
    monkeypatch.setattr(reminders, "datetime", Noon)
    for _ in range(2):  # the worker looks every few minutes: one message all the same
        await run(reminders.queue_due)
    monkeypatch.undo()
    assert [m.student_id for m in await queued(kind="hw_due")] == [s["id"]]

    # handed in before the message went out
    value["block_id"] = blocks[0]["id"]
    await c.put(f"/api/my/assignments/{a}/answers", json=value)
    await c.post(f"/api/my/assignments/{a}/submit")
    await ripen()
    assert [m for m in await take(anon) if m["kind"] == "hw_due"] == []
    await c.aclose()
    await c2.aclose()


async def test_debts_and_the_filled_but_not_handed_in(master, teacher_a, teacher_b, anon, reminding):
    s, c, _ = await bot_student(master, teacher_a)
    past = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    ahead = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    untouched, _ = await homework(teacher_a, s, due_at=past)
    filled, blocks = await homework(teacher_a, s, blocks=(GAP, CHOICE), due_at=ahead)

    async def answer(b, value):
        r = await c.put(f"/api/my/assignments/{filled}/answers", json={"block_id": b["id"], "value": value})
        assert r.status_code == 204, r.text

    async def debts(staff):
        rows = (await staff.get("/api/homework/debts")).json()
        return {d["assignment_id"]: d for d in rows if d["student_id"] == s["id"]}

    await answer(blocks[0], {"gaps": {"1": "go"}})
    assert set(await debts(teacher_a)) == {untouched}  # half done and not due yet: no debt
    home = {a["id"]: a for a in (await c.get("/api/my/home")).json()["assignments"]}
    assert (home[filled]["done"], home[filled]["total"]) == (1, 2)
    await answer(blocks[1], {"items": {"q1": [1]}})
    home = {a["id"]: a for a in (await c.get("/api/my/home")).json()["assignments"]}
    assert (home[filled]["done"], home[filled]["total"]) == (2, 2)
    got = await debts(teacher_a)
    assert got[filled]["state"] == "filled" and got[filled]["days_late"] == 0
    assert got[untouched]["state"] == "not_started" and got[untouched]["days_late"] == 2
    assert await debts(teacher_b) == {} and set(await debts(master)) == {untouched, filled}

    url = f"/api/homework/{untouched}/nudge"
    body = {"student_id": s["id"]}
    assert (await teacher_b.post(url, json=body)).status_code == 404
    assert (await teacher_a.post(url, json=body)).status_code == 200
    assert (await teacher_a.post(url, json=body)).json()["detail"] == "reminded_recently"
    assert (await debts(teacher_a))[untouched]["nudged_at"]
    await ripen()
    assert "hw_nudge" in [m["kind"] for m in await take(anon)]

    await c.post(f"/api/my/assignments/{filled}/submit")
    assert set(await debts(teacher_a)) == {untouched}
    await c.aclose()


async def test_mistakes_come_back_in_a_few_days(master, teacher_a):
    s, c = await student_with_access(master, teacher_a)
    a, (gap, choice) = await homework(teacher_a, s, blocks=(GAP, CHOICE))
    url = f"/api/my/assignments/{a}"
    await c.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "goed"}}})
    await c.put(f"{url}/answers", json={"block_id": choice["id"], "value": {"items": {"q1": [1]}}})
    await c.post(f"{url}/submit")

    async def works(db):
        stmt = select(Assignment).where(Assignment.practice, Assignment.student_id == s["id"])
        return list((await db.execute(stmt.order_by(Assignment.id))).scalars())

    now = datetime.now(UTC)
    await run(lambda db: make_practice(db, now))
    assert await run(works) == []  # too early
    for n in (4, 5):
        await run(lambda db, n=n: make_practice(db, now + timedelta(days=n)))
    (w,) = await run(works)  # one at a time
    assert w.block_ids == [gap["id"]]  # only what was wrong
    assert await run(lambda db: assignment_title(db, w)) == "Работа над ошибками"

    got = (await c.get(f"/api/my/assignments/{w.id}")).json()
    assert got["lesson_title"] == "Работа над ошибками" and got["answers"] == {}  # starts empty
    assert [b["id"] for p in got["pages"] for b in p["blocks"]] == [gap["id"]]
    home = {x["id"]: x for x in (await c.get("/api/my/home")).json()["assignments"]}
    assert home[w.id]["practice"] is True and home[a]["practice"] is False
    # it is not homework the teacher gave: not in the lists, not a debt, not in the statistics
    assert w.id not in [h["assignment_id"] for h in (await teacher_a.get("/api/homework")).json()]
    assert (await c.get("/api/my/stats")).json()["summary"]["homework_total"] == 1

    url = f"/api/my/assignments/{w.id}"
    await c.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}})
    assert (await c.post(f"{url}/submit")).json()["score"] == 1
    await run(lambda db: make_practice(db, now + timedelta(days=20)))
    assert len(await run(works)) == 1  # answered right: done with it
    await c.aclose()


async def test_a_task_comes_back_twice_at_most(master, teacher_a):
    s, c = await student_with_access(master, teacher_a)
    a, (gap,) = await homework(teacher_a, s)
    now = datetime.now(UTC)
    for turn in range(3):
        url = f"/api/my/assignments/{a}"
        await c.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "goed"}}})
        assert (await c.post(f"{url}/submit")).status_code == 200
        # that was a while ago
        ago = now - timedelta(days=20 - turn)
        await run(
            lambda db, a=a, ago=ago: db.execute(
                update(Attempt).where(Attempt.assignment_id == a).values(submitted_at=ago)
            )
        )
        await run(lambda db: db.execute(update(Answer).values(submitted_at=None)))
        await run(make_practice)

        async def last(db):
            stmt = select(Assignment.id).where(Assignment.practice, Assignment.student_id == s["id"])
            return list((await db.execute(stmt.order_by(Assignment.id))).scalars())

        ids = await run(last)
        assert len(ids) == min(turn + 1, 2)
        a = ids[-1]
    await c.aclose()


async def test_month_report_for_parents(master, teacher_a, teacher_b):
    s, c = await student_with_access(master, teacher_a)
    month = f"{msk_today():%Y-%m}"
    a, (gap,) = await homework(teacher_a, s)
    await c.put(
        f"/api/my/assignments/{a}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}}
    )
    await c.post(f"/api/my/assignments/{a}/submit")
    start = datetime.combine(msk_today(), time(0), tzinfo=MSK).isoformat()
    slot = (await teacher_a.post("/api/schedule", json={"student_id": s["id"], "starts_at": start})).json()
    await teacher_a.put(f"/api/schedule/{slot[0]['id']}/outcome", json={"outcome": "no_show"})

    rows = (await teacher_a.post("/api/parent-reports", json={"month": month})).json()
    r = next(x for x in rows if x["student_id"] == s["id"])
    assert r["data"]["homework_done"] == r["data"]["homework_given"] == 1
    assert "сдано 1 из 1" in r["data"]["text"] and "пропущено: 1" in r["data"]["text"]
    assert all(
        x["student_id"] != s["id"] for x in (await teacher_b.get(f"/api/parent-reports?month={month}")).json()
    )
    url = f"/api/parent-reports/{r['id']}"
    assert (await teacher_b.patch(url, json={"sent": True})).status_code == 404
    r = (await teacher_a.patch(url, json={"text": "Мой текст", "sent": True})).json()
    assert r["sent_at"] and r["data"]["text"] == "Мой текст"
    rows = (await teacher_a.post("/api/parent-reports", json={"month": month})).json()
    assert next(x for x in rows if x["student_id"] == s["id"])["data"]["text"] == "Мой текст"  # kept
    assert (await teacher_a.post("/api/parent-reports", json={"month": "2099-01"})).status_code == 422
    assert (await c.get("/api/parent-reports")).status_code == 403
    assert parents.previous_month(datetime(2027, 1, 1).date()) == "2026-12"
    await c.aclose()


async def test_week_report_goes_out_once_on_monday(master, secret):  # noqa: F811
    s = (await master.post("/api/students", json={"full_name": "Недельный", "exam_code": "ege"})).json()
    monday = msk_today() - timedelta(days=msk_today().weekday())
    start = datetime.combine(monday - timedelta(days=3), time(12), tzinfo=MSK)
    slot = (
        await master.post("/api/schedule", json={"student_id": s["id"], "starts_at": start.isoformat()})
    ).json()[0]
    await master.put(f"/api/schedule/{slot['id']}/outcome", json={"outcome": "held"})
    nine = datetime.combine(monday, time(9, 5), tzinfo=MSK)
    await bridge_version("3")
    assert await run(lambda db: automation.send_week_report(db, nine)) is False  # nobody to carry it
    await bridge_version("4")
    assert await run(lambda db: automation.send_week_report(db, nine - timedelta(hours=1))) is False
    assert await run(lambda db: automation.send_week_report(db, nine + timedelta(days=1))) is False
    assert await run(lambda db: automation.send_week_report(db, nine)) is True
    assert await run(lambda db: automation.send_week_report(db, nine)) is False
    (m,) = await queued(kind=messages.REPORT)
    assert m.telegram_id == 0 and m.data["lines"][0]["lessons"] >= 1
    assert m.url.endswith(f"/pay?week={monday - timedelta(days=7)}")
    await run(lambda db: db.execute(delete(BotMessage)))


async def test_an_older_bridge_is_not_asked_for_everything(anon, secret):  # noqa: F811
    from app.botsync import OPTIONAL_TABLES, TABLES

    r = await push(anon, {t: [] for t in TABLES if t not in OPTIONAL_TABLES})
    assert r.json()["need_full"] is False

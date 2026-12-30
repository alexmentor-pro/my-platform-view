"""Classes seen to take place, and the «Школа» page (25.12.2026)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core import db as dbmod
from app.core.clock import msk_day, msk_today
from app.models import BotRow, LessonSlot, User
from app.schedule.presence import mark_held, seen
from tests.test_hired_teachers import hire, student_of
from tests.test_pay import _n, outcome, rate
from tests.test_stage3 import make_lesson, student_with_access

NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
async def hired():
    uid, c = await hire(f"school.{next(_n)}")
    c.uid = uid
    yield c
    await c.aclose()


async def run(fn):
    async for db in dbmod.get_db():
        out = await fn(db)
        await db.commit()
        return out


async def in_lesson(aid: int, uid: int, start: datetime, minutes: int, every: int = 60):
    """The person's live lesson reports once a minute."""

    async def go(db):
        u = await db.get(User, uid)
        for k in range(0, minutes * 60 + 1, every):
            await seen(db, aid, u, start + timedelta(seconds=k))
            await db.flush()

    await run(go)


async def both(aid: int, a: int, b: int, start: datetime, minutes: int):
    async def go(db):
        ua, ub = await db.get(User, a), await db.get(User, b)
        for k in range(minutes + 1):
            for u in (ua, ub):
                await seen(db, aid, u, start + timedelta(minutes=k))
                await db.flush()

    await run(go)


async def slot(staff, start: datetime, minutes=60, **who) -> int:
    r = await staff.post("/api/schedule", json={**who, "starts_at": start.isoformat(), "minutes": minutes})
    assert r.status_code == 201, r.text
    return r.json()[0]["id"]


async def live(master, staff, slot_id: int) -> int:
    """A lesson of a course is tied to the class and the teacher starts it."""
    _, lesson, _ = await make_lesson(master)
    assert (await master.patch(f"/api/schedule/{slot_id}", json={"lesson_id": lesson})).status_code == 200
    r = await staff.post(f"/api/schedule/{slot_id}/start")
    assert r.status_code == 200, r.text
    return r.json()["assignment_id"]


async def of(slot_id) -> LessonSlot:
    return await run(lambda db: db.scalar(select(LessonSlot).where(LessonSlot.id == slot_id)))


async def test_together_in_the_live_lesson_means_held(master, hired):
    s = await student_of(master, hired.uid, "Вместе")
    await rate(master, 250_000, 100_000, student_id=s["id"])
    start = NOW - timedelta(hours=2)
    sid = await slot(hired, start, student_id=s["id"])
    aid = await live(master, hired, sid)
    await both(aid, hired.uid, s["id"], start, 40)
    await run(lambda db: mark_held(db, start + timedelta(minutes=80)))
    assert (await of(sid)).ended_at is None  # the class may still be running over
    await run(lambda db: mark_held(db, NOW))
    got = await of(sid)
    assert got.outcome == "held" and got.auto_held is True

    x = next(
        x
        for x in (await master.get(f"/api/pay/report?week={msk_day(start)}")).json()["lessons"]
        if x["slot_id"] == sid
    )
    assert x["auto"] is True and 38 <= x["together"] <= 40 and x["teacher_rate"] == 100_000

    # off «Идут живые уроки»; «Закончить урок» pressed afterwards does not turn the mark into a manual one
    open_live = (await hired.get("/api/dashboard")).json()["open_live"]
    assert aid not in [x["assignment_id"] for x in open_live]
    assert (await hired.post(f"/api/live/{aid}/end", json={"on": True})).status_code == 200
    assert (await of(sid)).auto_held is True

    # brought back by the teacher: the platform does not argue
    r = await hired.post(f"/api/schedule/{sid}/end", json={"on": False})
    assert r.json()["ended"] is False
    await run(lambda db: mark_held(db, NOW))
    assert (await of(sid)).ended_at is None
    assert (await outcome(hired, sid, "no_show")).json()["auto"] is False


async def test_not_together_is_left_to_the_teacher(master, hired):
    s = await student_of(master, hired.uid, "Порознь")
    start = NOW - timedelta(hours=3)
    alone = await slot(hired, start, student_id=s["id"])
    aid = await live(master, hired, alone)
    await in_lesson(aid, hired.uid, start, 60)  # the student never came
    short = await slot(hired, start - timedelta(hours=20), student_id=s["id"])
    aid = await live(master, hired, short)
    await both(aid, hired.uid, s["id"], start - timedelta(hours=20), 19)  # 20 minutes are needed
    apart = await slot(hired, start - timedelta(hours=30), student_id=s["id"])
    aid = await live(master, hired, apart)
    await in_lesson(aid, hired.uid, start - timedelta(hours=30), 25)
    await in_lesson(aid, s["id"], start - timedelta(hours=30) + timedelta(minutes=30), 25)
    other = await slot(hired, start - timedelta(hours=40), student_id=s["id"])
    await live(master, hired, other)
    await both(aid, hired.uid, s["id"], start - timedelta(hours=40), 40)  # not this class's lesson
    boss = await slot(hired, start - timedelta(hours=50), student_id=s["id"])
    aid = await live(master, hired, boss)
    me = (await master.get("/api/auth/me")).json()["id"]
    await both(aid, me, s["id"], start - timedelta(hours=50), 40)  # the master looked in, not the teacher
    await run(lambda db: mark_held(db, NOW))
    for x in (alone, short, apart, other, boss):
        assert (await of(x)).ended_at is None, x


async def test_a_group_counts_those_who_came_and_a_moved_class_starts_clean(master, hired):
    g = (await hired.post("/api/groups", json={"name": "Группа"})).json()
    came, away = [await student_of(master, hired.uid, n) for n in ("Пришла", "Не пришёл")]
    for s in (came, away):
        await hired.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    start = NOW - timedelta(hours=2)
    sid = await slot(hired, start, group_id=g["id"])
    moved = await slot(hired, start - timedelta(hours=10), group_id=g["id"])
    aid = await live(master, hired, moved)
    await both(aid, hired.uid, came["id"], start - timedelta(hours=10), 30)
    new = {"starts_at": (NOW - timedelta(hours=20)).isoformat()}
    assert (await hired.patch(f"/api/schedule/{moved}", json=new)).json()["together"] == 0
    aid = await live(master, hired, sid)
    await both(aid, hired.uid, came["id"], start, 30)
    await run(lambda db: mark_held(db, NOW))
    assert (await of(sid)).attendees == [came["id"]] and (await of(moved)).ended_at is None


async def test_a_lesson_still_going_is_not_marked_and_a_student_does_not_see_minutes(master, teacher_a):
    s, c = await student_with_access(master, teacher_a)
    me = (await teacher_a.get("/api/auth/me")).json()["id"]
    start = NOW - timedelta(minutes=95)
    sid = await slot(teacher_a, start, student_id=s["id"])
    aid = await live(master, teacher_a, sid)
    await both(aid, me, s["id"], NOW - timedelta(minutes=40), 40)  # began an hour late
    mine = (await c.get("/api/my/schedule")).json()
    assert mine and all(x["together"] == 0 and x["auto"] is False for x in mine)
    await run(lambda db: mark_held(db, NOW))
    assert (await of(sid)).ended_at is None
    await run(lambda db: mark_held(db, NOW + timedelta(minutes=11)))
    assert (await of(sid)).auto_held is True


async def test_school_figures(master, hired):
    today = msk_today()
    before = (await master.get("/api/school")).json()
    tg = 700_300_100 + next(_n)
    body = {"full_name": "Школьник", "exam_code": "ielts", "teacher_id": hired.uid, "telegram_id": tg}
    s = (await master.post("/api/students", json=body)).json()
    await rate(master, 250_000, 100_000, student_id=s["id"])
    await outcome(hired, await slot(hired, NOW - timedelta(minutes=1), student_id=s["id"]))
    _, lesson, _ = await make_lesson(master)
    await master.post(f"/api/lessons/{lesson}/assignments", json={"student_id": s["id"], "mode": "homework"})

    async def pay_in_bots(db):
        paid = {"paid_at": str(today), "status": "confirmed"}
        db.add_all(
            [
                BotRow(
                    tbl="shared.payments",
                    row_id=tg,
                    telegram_id=tg,
                    data={**paid, "amount_rub": 5000, "name": "Школьник"},
                ),
                BotRow(
                    tbl="ege.payments",
                    row_id=tg,
                    telegram_id=tg + 5000,
                    data={**paid, "amount_rub": 700, "name": "Чужая"},
                ),
                BotRow(
                    tbl="ege.payment_archive",
                    row_id=tg,
                    telegram_id=None,
                    data={**paid, "amount_rub": 300, "name": "Ушла"},
                ),
            ]
        )

    await run(pay_in_bots)
    r = (await master.get("/api/school")).json()
    d = {
        k: r["now"][k] - before["now"][k]
        for k in ("active", "joined", "held", "value", "income", "income_unlinked", "homework_given")
    }
    assert d == {
        "active": 1,
        "joined": 1,
        "held": 1,
        "value": 250_000,
        "income": 600_000,
        "income_unlinked": 100_000,
        "homework_given": 1,
    }
    t = next(t for t in r["teachers"] if t["teacher_id"] == hired.uid)
    assert (
        t["held"] == 1
        and t["earned_rub"] == 100_000
        and t["students"] == 1
        and t["unseen"] == 1
        and "income" not in t
    )
    who = {p["name"]: p for p in r["payers"]}
    assert who["Школьник"]["student_id"] == s["id"] and who["Школьник"]["amount"] == 500_000
    assert who["Чужая"]["student_id"] is None and who["Ушла"]["amount"] == 30_000
    assert r["months"][0]["income"] == r["now"]["income"] and len(r["months"]) == 6
    assert s["id"] not in {q["student_id"] for q in r["quiet"]}
    assert (await master.get("/api/school?month=2026-13")).status_code == 422
    assert (await hired.get("/api/school")).status_code == 403

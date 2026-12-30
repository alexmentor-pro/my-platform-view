"""The student's home (25.12.2026): the week as a checklist, mock tests in test points, the exam's day."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete, select

from app.core import ege
from app.core.clock import MSK, msk_today
from app.core.db import get_db
from app.models import BotRow, GroupMember, LessonSlot, StudentProfile, VocabSession
from tests.test_stage3 import GAP, make_lesson, student_with_access

MONDAY = msk_today() - timedelta(days=msk_today().weekday())


def at(day: int, hour: int = 12) -> datetime:
    """Moscow time in the current week; 0 — Monday."""
    d = MONDAY + timedelta(days=day)
    return datetime(d.year, d.month, d.day, hour, tzinfo=MSK).astimezone(UTC)


async def edit(fn):
    async for db in get_db():
        out = await fn(db)
        await db.commit()
        return out


async def test_scale():
    assert len(ege.SCALE) == 83 and ege.PRIMARY_MAX == 82 == sum(ege.PARTS.values())
    assert list(ege.SCALE) == sorted(set(ege.SCALE))
    pairs = {0: 0, 5: 7, 18: 22, 34: 40, 41: 48, 52: 60, 64: 73, 74: 84, 82: 100}
    assert {p: ege.to_test_points(p) for p in pairs} == pairs
    assert ege.to_test_points(63.5) == 73 and ege.to_test_points(90) == 100


def work(task, score, mx, variant=1, when="2026-12-01T10:00:00+00:00"):
    return {"task": task, "score": score, "max_score": mx, "variant": variant, "at": when}


async def test_mock_forecast():
    assert ege.mock_forecast(None) is None
    # checked letters are not mock tests by themselves
    assert ege.mock_forecast({"variants": [], "writing": [work("37", 6, 6)]}) is None
    tests = [
        {"first": True, "total": 32},
        {"first": True, "total": 34},
        {"first": False, "total": 42},  # the second try: the answers are known
    ]
    f = ege.mock_forecast({"variants": tests, "writing": []})
    # 33 of 42 → the same level for the rest of the exam: 64.4 of 82
    assert (f["mocks"], f["primary"], f["test_points"]) == (2, 64, 73)
    assert f["estimated"] == ["37", "38", "oral_exam"]
    f = ege.mock_forecast(
        {
            "variants": tests,
            "writing": [
                work("37", 4, 6),
                work("37", 6, 6, when="2026-12-05T10:00:00+00:00"),  # the same letter again
                work("38", 7, 14, variant=2),
                work("38", 14, 14, variant=None),  # homework, not a variant
                work("oral_exam", 19, 19, variant=3),
            ],
        }
    )
    assert [p["points"] for p in f["parts"]] == [33, 4, 7, 20]
    assert (f["primary"], f["test_points"], f["estimated"]) == (64, 73, [])


@pytest.fixture
async def two(master, teacher_a):
    a, ca = await student_with_access(master, teacher_a)
    b, cb = await student_with_access(master, teacher_a)
    yield a, ca, b, cb
    await ca.aclose()
    await cb.aclose()


async def test_classes_of_the_week(teacher_a, two):
    a, ca, b, cb = two
    g = (await teacher_a.post("/api/groups", json={"name": "Week"})).json()
    for s in (a, b):
        await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    ended = datetime.now(UTC)

    async def add(db):
        teacher = (await db.get(StudentProfile, a["id"])).teacher_id
        for m in (await db.execute(select(GroupMember).where(GroupMember.group_id == g["id"]))).scalars():
            m.joined_at = at(0, 0)

        def slot(title, when, **kw):
            who = {} if "student_id" in kw else {"group_id": g["id"]}
            db.add(LessonSlot(teacher_id=teacher, starts_at=when, minutes=60, title=title, **who, **kw))

        slot("came", at(0, 10), ended_at=ended, outcome="held", attendees=[a["id"]])
        slot("nobody noted", at(0, 11), ended_at=ended, outcome="held")
        slot("cancelled", at(0, 12), ended_at=ended, outcome="cancelled")
        slot("no show", at(0, 13), ended_at=ended, outcome="no_show")
        slot("mine", at(1, 9), ended_at=ended, student_id=a["id"])
        slot("last week", at(-1), ended_at=ended, attendees=[a["id"]])
        slot("next week", at(7))

    await edit(add)
    wa, wb = (await ca.get("/api/my/week")).json(), (await cb.get("/api/my/week")).json()
    assert (wa["start"], wa["end"]) == (MONDAY.isoformat(), (MONDAY + timedelta(days=6)).isoformat())
    assert {c["title"]: c["state"] for c in wa["classes"]} == {
        "came": "attended",
        "nobody noted": "held",
        "cancelled": "cancelled",
        "no show": "missed",
        "mine": "attended",
    }
    # a cancelled class and one without a list of who came are not counted
    assert (wa["done"], wa["total"]) == (2, 3)
    # the other student: not at the class, and nothing of the first one's own
    assert {c["title"]: c["state"] for c in wb["classes"]} == {
        "came": "missed",
        "nobody noted": "held",
        "cancelled": "cancelled",
        "no show": "missed",
    }

    # a class before the student joined the group is not theirs
    async def joined_later(db):
        (await db.get(GroupMember, (g["id"], b["id"]))).joined_at = at(1, 0)

    await edit(joined_later)
    assert (await cb.get("/api/my/week")).json()["classes"] == []


async def test_unmarked_and_coming_classes():
    from app.learn.week import class_state

    now = datetime.now(UTC)
    s = LessonSlot(starts_at=now - timedelta(hours=2), minutes=60)
    assert class_state(s, 1, now) == "unmarked"
    s.starts_at = now - timedelta(minutes=30)
    assert class_state(s, 1, now) == "upcoming"


async def test_homework_of_the_week(teacher_a, two):
    a, ca, _, cb = two
    _, lesson_id, page_id = await make_lesson(teacher_a)
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()["id"]

    async def give(due: datetime) -> int:
        r = await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"student_id": a["id"], "mode": "homework", "due_at": due.isoformat()},
        )
        assert r.status_code in (200, 201), r.text
        return r.json()["id"]

    late, now_, later = await give(at(-3)), await give(at(6, 23)), await give(at(9))
    w = (await ca.get("/api/my/week")).json()
    assert [(h["assignment_id"], h["done"]) for h in w["homework"]] == [(late, False), (now_, False)]
    assert w["homework"][0]["late"] and (w["done"], w["total"]) == (0, 1)
    for x in (late, now_, later):
        answer = {"block_id": gap, "value": {"gaps": {"1": "went"}}}
        await ca.put(f"/api/my/assignments/{x}/answers", json=answer)
        assert (await ca.post(f"/api/my/assignments/{x}/submit")).status_code == 200
    w = (await ca.get("/api/my/week")).json()
    assert {h["assignment_id"] for h in w["homework"]} == {late, now_, later}
    assert (w["done"], w["total"]) == (1, 1)
    assert (await cb.get("/api/my/week")).json()["homework"] == []


async def test_practice_and_mocks_are_the_students_own(master, teacher_b, two):
    a, ca, b, cb = two
    rows = [
        ("ege.students", 1, {"created_at": "2026-09-01 10:00:00"}),
        ("ege.practice_sessions", 1, {"kind": "grammar", "created_at": f"{at(0, 1):%Y-%m-%d %H:%M:%S}"}),
        ("ege.practice_sessions", 2, {"kind": "vocab", "created_at": f"{at(-1, 23):%Y-%m-%d %H:%M:%S}"}),
        ("ege.variant_attempts", 1, {"variant_num": 1, "is_first": 1, "test_total": 33}),
    ]

    async def fill(db):
        for i, s in enumerate((a, b)):
            p = await db.get(StudentProfile, s["id"])
            p.exam_code, p.telegram_id = "ege", 9_550_000 + i
        for tbl, n, data in rows:
            db.add(BotRow(tbl=tbl, row_id=95_500 + n, telegram_id=9_550_000, data=data))
        db.add(BotRow(tbl="ege.students", row_id=95_600, telegram_id=9_550_001, data={}))
        db.add(VocabSession(student_id=a["id"], kind="quick", status="done", finished_at=at(0, 1)))
        db.add(VocabSession(student_id=a["id"], kind="quick", status="done", finished_at=at(-1, 23)))

    async def clear(db):
        await db.execute(delete(BotRow).where(BotRow.telegram_id.in_((9_550_000, 9_550_001))))

    await edit(fill)
    try:
        w = (await ca.get("/api/my/week")).json()
        # Monday 01:00 in Moscow is still Sunday in UTC: the week is Moscow's
        assert (w["bot"]["grammar"], w["bot"]["vocab"]) == (1, 0)
        assert w["vocab"] == {"rounds": 1, "waiting": 0} and (w["done"], w["total"]) == (2, 3)
        assert (await ca.get("/api/my/stats")).json()["mocks"]["test_points"] == 73
        assert (await ca.get("/api/my/home")).json()["exam_date"] == ege.EXAM_DATE.isoformat()

        other = (await cb.get("/api/my/week")).json()
        assert (other["bot"]["grammar"], other["bot"]["vocab"], other["vocab"]["rounds"]) == (0, 0, 0)
        assert (await cb.get("/api/my/stats")).json()["mocks"] is None
        # staff have no week of their own; another teacher does not see the student's results
        assert (await teacher_b.get("/api/my/week")).status_code == 403
        assert (await teacher_b.get(f"/api/stats/students/{a['id']}")).status_code == 404

        # IELTS: no ЕГЭ day, points or bot practice, even with a history in the ЕГЭ bot
        async def to_ielts(db):
            (await db.get(StudentProfile, a["id"])).exam_code = "ielts"

        await edit(to_ielts)
        r = await master.put(
            f"/api/students/{a['id']}/access",
            json={"product": "ielts", "valid_until": (date.today() + timedelta(days=30)).isoformat()},
        )
        assert r.status_code == 200, r.text
        assert (await ca.get("/api/my/week")).json()["bot"] is None
        assert (await ca.get("/api/my/stats")).json()["mocks"] is None
        assert (await ca.get("/api/my/home")).json()["exam_date"] is None
    finally:
        await edit(clear)

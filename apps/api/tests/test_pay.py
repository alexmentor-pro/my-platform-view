"""Classes held → students' balances and what the teachers are owed (25.12.2026)."""

import itertools
from datetime import UTC, datetime, timedelta

import pytest

from app import pay
from app.core import db as dbmod
from app.core.clock import MSK, msk_today
from app.models import BotRow
from tests.test_hired_teachers import hire, student_of

_n = itertools.count(1)
TODAY = msk_today()
MONDAY = pay.monday(TODAY)


@pytest.fixture(autouse=True)
def counting(monkeypatch):
    monkeypatch.setattr(pay, "BALANCE_FROM", TODAY - timedelta(days=60))


@pytest.fixture
async def hired():
    # a new teacher for every test: the report counts everything a teacher has
    uid, c = await hire(f"paid.{next(_n)}")
    c.uid = uid
    yield c
    await c.aclose()


def at(day, hour=12) -> str:
    return datetime(day.year, day.month, day.day, hour, tzinfo=MSK).astimezone(UTC).isoformat()


async def a_class(staff, day=TODAY, hour=0, **who) -> int:
    r = await staff.post("/api/schedule", json={**who, "starts_at": at(day, hour)})
    assert r.status_code == 201, r.text
    return r.json()[0]["id"]


async def outcome(staff, slot, what="held", **kw):
    return await staff.put(f"/api/schedule/{slot}/outcome", json={"outcome": what, **kw})


async def rate(master, student_rate, teacher_rate, cur="RUB", since=None, **who):
    body = {
        **who,
        "student_rate": student_rate,
        "teacher_rate": teacher_rate,
        "currency": cur,
        "valid_from": str(since or TODAY - timedelta(days=60)),
    }
    return await master.put("/api/pay/rates", json=body)


async def week(master, day=TODAY, teacher=None) -> dict:
    r = (await master.get(f"/api/pay/report?week={day}")).json()
    if teacher is not None:
        r["t"] = next(t for t in r["teachers"] if t["teacher_id"] == teacher)
    return r


def of(report, student) -> dict:
    return next(s for s in report["students"] if s["student_id"] == student["id"])


async def test_only_held_classes_count(master, hired, teacher_b):
    s = await student_of(master, hired.uid, "Вера")
    assert (await rate(master, 200_000, 120_000, student_id=s["id"])).status_code == 204
    slots = [await a_class(hired, student_id=s["id"], hour=0) for _ in range(4)]
    assert (await outcome(hired, slots[0])).json()["outcome"] == "held"
    assert (await outcome(hired, slots[1], "no_show")).json()["ended"] is True
    assert (await outcome(hired, slots[2], "cancelled")).status_code == 200
    assert (await outcome(teacher_b, slots[3])).status_code == 404  # another teacher's class
    r = await week(master, teacher=hired.uid)
    t = r["t"]
    assert (t["held"], t["no_show"], t["cancelled"]) == (1, 1, 1)
    assert t["value"] == 200_000 and t["earned"] == {"RUB": 120_000} and t["margin"] == 80_000
    assert t["owed"] == {"RUB": 120_000} and t["owed_lessons"] == 1
    assert of(r, s)["lessons"] == 1 and of(r, s)["balance"] == -200_000

    # «закончить» is «held»; brought back, it no longer counts
    assert (await hired.post(f"/api/schedule/{slots[3]}/end", json={"on": True})).json()["outcome"] == "held"
    assert (await week(master, teacher=hired.uid))["t"]["held"] == 2
    await hired.post(f"/api/schedule/{slots[3]}/end", json={"on": False})
    assert (await week(master, teacher=hired.uid))["t"]["held"] == 1
    tomorrow = await a_class(hired, day=TODAY + timedelta(days=1), student_id=s["id"])
    assert (await outcome(hired, tomorrow)).status_code == 422  # not held yet
    # clean up for the other tests of this teacher
    await master.post(
        "/api/pay/payouts",
        json={"teacher_id": hired.uid, "until": str(TODAY), "expected": {"RUB": 120_000}},
    )


async def test_group_class_charges_those_who_were_there(master, hired):
    pair = [await student_of(master, hired.uid, f"Г{i}") for i in range(2)]
    g = (await master.post("/api/groups", json={"name": "Пара", "teacher_id": hired.uid})).json()
    for s in pair:
        await master.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    await rate(master, 100_000, 150_000, group_id=g["id"])
    slot = await a_class(hired, group_id=g["id"])
    stranger = await student_of(master, hired.uid, "Чужой")
    assert (await outcome(hired, slot, attendees=[stranger["id"]])).status_code == 422
    r = await outcome(hired, slot, attendees=[pair[0]["id"]])
    assert r.json()["attendees"] == [pair[0]["id"]]
    r = await week(master, teacher=hired.uid)
    assert of(r, pair[0])["balance"] == -100_000 and of(r, pair[1])["charged"] in (None, 0)
    # the teacher gets the rate of the class, however many came
    row = next(x for x in r["lessons"] if x["slot_id"] == slot)
    assert row["teacher_rate"] == 150_000 and row["students"] == 1
    # neither the group nor its history can go before the teacher is paid
    assert (await master.delete(f"/api/groups/{g['id']}")).json()["detail"] == "unpaid_classes"
    body = {"teacher_id": hired.uid, "until": str(TODAY), "expected": {"RUB": 150_000}}
    assert (await master.post("/api/pay/payouts", json=body)).status_code == 201


async def test_rates_are_dated_and_payouts_lock_classes(master, hired):
    s = await student_of(master, hired.uid, "Саша")
    old = await a_class(hired, day=TODAY - timedelta(days=20), student_id=s["id"])
    new = await a_class(hired, student_id=s["id"])
    for x in (old, new):
        await outcome(hired, x)
    r = await week(master, teacher=hired.uid)
    assert r["t"]["owed"] == {} and r["t"]["no_rate"] == 2  # shown, not guessed

    await rate(master, 250_000, 2_000, "USD", since=TODAY - timedelta(days=30), student_id=s["id"])
    await rate(master, 300_000, 150_000, "RUB", since=TODAY - timedelta(days=5), student_id=s["id"])
    r = await week(master, teacher=hired.uid)
    assert r["t"]["owed"] == {"USD": 2_000, "RUB": 150_000} and r["t"]["no_rate"] == 0
    assert of(r, s)["charged"] == 550_000

    await master.put("/api/pay/usd", json={"rate": 80})
    r = await week(master, teacher=hired.uid)
    assert r["t"]["owed_rub"] == 150_000 + 160_000

    # the page was out of date: nothing is marked
    body = {"teacher_id": hired.uid, "until": str(TODAY), "expected": {"RUB": 150_000}}
    assert (await master.post("/api/pay/payouts", json=body)).json()["detail"] == "amount_changed"
    body["expected"] = {"USD": 2_000, "RUB": 150_000}
    paid = await master.post("/api/pay/payouts", json=body)
    assert paid.status_code == 201 and len(paid.json()) == 2
    assert (await master.post("/api/pay/payouts", json=body)).json()["detail"] == "nothing_to_pay"
    r = await week(master, teacher=hired.uid)
    assert r["t"]["owed"] == {} and r["t"]["earned"] == {"RUB": 150_000}  # earned stays, owed is gone

    # paid classes do not change under the teacher's or the master's hands
    for r in (
        await outcome(hired, new, "cancelled"),
        await hired.post(f"/api/schedule/{new}/end", json={"on": False}),
        await hired.post(f"/api/schedule/{new}/start"),
        await hired.delete(f"/api/schedule/{new}"),
        await hired.patch(f"/api/schedule/{new}", json={"starts_at": at(TODAY)}),
    ):
        assert r.status_code == 409 and r.json()["detail"] == "class_locked", r.text
    assert (await outcome(master, new, "cancelled")).json()["detail"] == "class_already_paid"
    late = await rate(master, 1, 1, since=TODAY - timedelta(days=5), student_id=s["id"])
    assert late.json()["detail"] == "rate_before_payout"
    assert (await rate(master, 1, 1, since=TODAY + timedelta(days=1), student_id=s["id"])).status_code == 204

    # ticked by mistake
    usd = next(p for p in paid.json() if p["currency"] == "USD")
    assert (await master.delete(f"/api/pay/payouts/{usd['id']}")).status_code == 204
    assert (await week(master, teacher=hired.uid))["t"]["owed"] == {"USD": 2_000}
    body["expected"] = {"USD": 2_000}
    assert (await master.post("/api/pay/payouts", json=body)).status_code == 201


async def test_balance_counts_bot_and_typed_payments_from_the_first_rate(master, hired):
    tg = 700_100_200
    body = {"full_name": "Платящий", "exam_code": "ielts", "teacher_id": hired.uid, "telegram_id": tg}
    s = (await master.post("/api/students", json=body)).json()
    since = TODAY - timedelta(days=10)
    rows = [
        ("shared.payments", 1, {"amount_rub": 5000, "paid_at": str(since), "status": "confirmed"}),
        ("shared.payments", 2, {"amount_rub": 9999, "paid_at": str(since - timedelta(days=1))}),  # before
        ("shared.payments", 3, {"amount_rub": 7777, "paid_at": str(TODAY), "status": "pending"}),
        ("ege.payments", 1, {"amount_rub": 1000, "paid_at": f"{TODAY} 00:00:00"}),
    ]
    async for db in dbmod.get_db():
        db.add_all(BotRow(tbl=t, row_id=700_000 + i, telegram_id=tg, data=d) for t, i, d in rows)
        await db.commit()
    assert of(await week(master), s)["balance"] is None  # no rate: nothing to count from
    await rate(master, 250_000, 0, since=since, student_id=s["id"])
    url = f"/api/pay/students/{s['id']}/payments"
    r = await master.post(url, json={"paid_on": str(since), "amount": -50_000, "note": "возврат"})
    assert r.status_code == 201
    x = of(await week(master), s)
    assert x["paid"] == 500_000 + 100_000 - 50_000 and x["balance"] == x["paid"]
    listed = (await master.get(url)).json()
    assert len(listed) == 4 and {p["source"] for p in listed} == {"shared", "ege", "manual"}
    assert (await master.delete(f"/api/pay/payments/{r.json()['id']}")).status_code == 204
    assert of(await week(master), s)["balance"] == 600_000


async def test_every_balance_starts_on_one_day_with_an_opening_balance(master, hired, monkeypatch):
    s = await student_of(master, hired.uid, "С лета")
    await rate(master, 350_000, 0, since=TODAY - timedelta(days=50), student_id=s["id"])
    for ago in (9, 0):
        await outcome(hired, await a_class(hired, day=TODAY - timedelta(days=ago), student_id=s["id"]))
    url = f"/api/pay/students/{s['id']}/"
    for ago, amount in ((9, 5_000_000), (0, 100_000)):
        body = {"paid_on": str(TODAY - timedelta(days=ago)), "amount": amount}
        assert (await master.post(url + "payments", json=body)).status_code == 201
    for amount in (1, 700_000):  # set again: replaced, not added
        assert (await master.put(url + "opening", json={"amount": amount})).status_code == 204

    async def income():
        school = (await master.get(f"/api/school?month={TODAY:%Y-%m}")).json()
        return sum(x["amount"] for x in school["payers"] if x["student_id"] == s["id"])

    monkeypatch.setattr(pay, "BALANCE_FROM", TODAY + timedelta(days=1))  # not begun: nobody owes
    x = of(await week(master), s)
    assert x["balance"] is None and x["since"] == str(TODAY + timedelta(days=1)) and x["opening"] == 700_000
    # begun: the class and the payment of nine days ago stay out
    monkeypatch.setattr(pay, "BALANCE_FROM", TODAY - timedelta(days=5))
    x = of(await week(master), s)
    assert (x["opening"], x["paid"], x["charged"]) == (700_000, 100_000, 350_000)
    assert x["balance"] == 450_000 and x["last_paid_on"] == str(TODAY)
    assert await income() in (100_000, 5_100_000)  # by the month; the opening balance is no income
    assert (await hired.put(url + "opening", json={"amount": 1})).status_code == 403
    assert (await master.put(url + "opening", json={"amount": 0})).status_code == 204
    assert of(await week(master), s)["balance"] == -250_000


async def test_classes_of_some_students_always_count_as_paid(master, hired):
    s = await student_of(master, hired.uid, "Всегда оплачено")
    await rate(master, 300_000, 0, student_id=s["id"])
    await outcome(hired, await a_class(hired, student_id=s["id"]))
    await outcome(hired, await a_class(hired, student_id=s["id"]), "no_show")
    assert of(await week(master), s)["balance"] == -300_000
    url = f"/api/pay/students/{s['id']}/"
    assert (await hired.put(url + "always-paid", json={"on": True})).status_code == 403
    assert (await master.put(url + "always-paid", json={"on": True})).status_code == 204
    x = of(await week(master), s)
    assert (x["always_paid"], x["balance"], x["paid"]) == (True, 0, 300_000)
    assert [p["source"] for p in (await master.get(url + "payments")).json()] == ["auto"]
    school = (await master.get(f"/api/school?month={TODAY:%Y-%m}")).json()
    line = next(p for p in school["payers"] if p["student_id"] == s["id"])
    assert line["amount"] == 300_000 and line["sources"] == ["auto"]
    assert s["id"] not in {d["student_id"] for d in school["debtors"]}
    await master.put(url + "always-paid", json={"on": False})
    assert of(await week(master), s)["balance"] == -300_000


async def test_a_hired_teacher_sees_nothing_about_money(master, hired):
    """The owner's decision of 25.12.2026: lessons, materials and schedule only."""
    s = await student_of(master, hired.uid, "Мой ученик")
    await rate(master, 777_700, 88_800, student_id=s["id"])
    until = str(TODAY + timedelta(days=2))
    r = await master.put(f"/api/students/{s['id']}/access", json={"product": "ege", "valid_until": until})
    assert r.status_code == 200, r.text
    slot = await a_class(hired, student_id=s["id"])
    await outcome(hired, slot)
    for method, url in (
        ("GET", "/api/pay/report"),
        ("GET", "/api/pay/rates"),
        ("GET", "/api/pay/payouts"),
        ("GET", f"/api/pay/students/{s['id']}/payments"),
        ("PUT", "/api/pay/usd"),
        ("GET", "/api/automation"),
        ("GET", "/api/access/settings"),
        ("GET", "/api/school"),
    ):
        assert (await hired.request(method, url, json={})).status_code == 403, url
    assert (await hired.get("/api/my/pay")).status_code == 404

    # the term of access is the paid period: the row is there (sign-in, invite), the term is not
    row = next(x for x in (await hired.get("/api/access")).json() if x["student_id"] == s["id"])
    assert [row[k] for k in ("valid_until", "state", "days_left", "source", "bot_until")] == [None] * 5
    assert (await hired.get("/api/access?expiring=true")).json() == []
    seen = next(x for x in (await master.get("/api/access")).json() if x["student_id"] == s["id"])
    assert seen["valid_until"] == until and seen["state"] == "active"

    for url in ("/api/schedule", "/api/dashboard", "/api/students", f"/api/stats/students/{s['id']}"):
        r = await hired.get(url)
        assert r.status_code == 200, (url, r.text)
        for word in ("777700", "88800", "rate", "payout", "paid", "always_paid", until):
            assert f'"{word}"' not in r.text and f":{word}," not in r.text, (url, word)


def test_the_central_banks_rate():
    xml = (
        '<?xml version="1.0" encoding="windows-1251"?><ValCurs Date="25.12.2026">'
        "<Valute><CharCode>EUR</CharCode><Nominal>1</Nominal><Value>90,1</Value></Valute>"
        "<Valute><CharCode>USD</CharCode><Nominal>1</Nominal><Value>80,1234</Value></Valute></ValCurs>"
    )
    assert pay.parse_cbr(xml) == 80.1234
    assert pay.parse_cbr("<ValCurs/>") is None
    assert pay.in_rub({"USD": 100}, None) is None and pay.in_rub({"RUB": 5}, None) == 5


async def test_common_class_without_a_rate_costs_nobody_anything(master, hired):
    """The Friday class for everyone (26.12.2026) is a group with no rate: it takes nothing from
    students who pay for their own classes, and a hired teacher neither sees it nor is paid for it."""
    me = (await master.get("/api/auth/me")).json()["id"]
    mine = await student_of(master, me, "Общий Урок")
    auto = await student_of(master, me, "Всегда Оплачен")
    for s in (mine, auto):
        assert (await rate(master, 200_000, 120_000, student_id=s["id"])).status_code == 204
    r = await master.put(f"/api/pay/students/{auto['id']}/always-paid", json={"on": True})
    assert r.status_code == 204, r.text
    before = await week(master, teacher=hired.uid)

    g = (await master.post("/api/groups", json={"name": f"Общая {next(_n)}", "exam_code": "ege"})).json()
    for s in (mine, auto):
        r = await master.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
        assert r.status_code < 300, r.text
    slot = await a_class(master, group_id=g["id"])
    assert slot not in [x["id"] for x in (await hired.get("/api/schedule")).json()]
    assert (await outcome(hired, slot)).status_code == 404
    done = (await outcome(master, slot, attendees=[mine["id"], auto["id"]])).json()
    assert done["attendees"] == sorted([mine["id"], auto["id"]])

    after = await week(master, teacher=hired.uid)
    for s in (mine, auto):
        a, b = of(before, s), of(after, s)
        assert (a["charged"], a["paid"], a["balance"]) == (b["charged"], b["paid"], b["balance"])
        assert b["charged"] == 0
    assert after["t"] == before["t"]

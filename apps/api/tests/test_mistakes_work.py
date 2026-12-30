"""«Работа над ошибками» (30.12.2026): only the questions answered wrong come back, fresh mistakes get
into an untouched work, the bot tells the student, the teacher's home page shows who has done it."""

from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select

from app.content.blocks import only_items
from app.core.clock import MSK
from app.learn.practice import MAX_ITEMS, make_practice
from app.models import Answer, Assignment, BotRow
from tests.test_automation import (  # noqa: F401 — fixtures
    bridge_state_put_back,
    bridge_version,
    homework,
    queued,
    reminding,
    run,
)
from tests.test_botsync import secret  # noqa: F401
from tests.test_stage3 import CHOICE, GAP, student_with_access

GAPS = {
    "type": "gap_fill",
    "content": {
        "text": "He [[1]] home, [[2]] tea and [[3]] to bed.",
        "bases": {"1": "GO", "2": "DRINK", "3": "GO"},
    },
    "answer_key": {"gaps": {"1": ["went", "walked"], "2": ["drank"], "3": ["went"]}},
}
QUESTIONS = {
    "type": "choice",
    "content": {"items": [{"id": f"q{n}", "prompt": f"{n}+1?", "options": list("1234")} for n in (1, 2, 3)]},
    "answer_key": {
        "items": {"q1": [1], "q2": [2], "q3": [3]},
        "explanations": {"q1": "one and one", "q3": "three and one"},
    },
}
PARTS = {
    "type": "matching",
    "content": {
        "left": [{"id": x, "text": f"Gap {x}"} for x in "ABC"],
        "right": [{"id": f"r{n}", "text": f"part {n}"} for n in range(1, 5)],
    },
    "answer_key": {"pairs": {"A": "r1", "B": "r2", "C": "r3"}},
}


async def works(s) -> list[Assignment]:
    stmt = select(Assignment).where(Assignment.practice, Assignment.student_id == s["id"])
    return await run(lambda db: _all(db, stmt.order_by(Assignment.id)))


async def _all(db, stmt):
    return list((await db.execute(stmt)).scalars())


async def _add(db, row):
    db.add(row)


async def answer(c, a, block, value):
    r = await c.put(f"/api/my/assignments/{a}/answers", json={"block_id": block["id"], "value": value})
    assert r.status_code == 204, r.text


async def hand_in(c, a) -> dict:
    r = await c.post(f"/api/my/assignments/{a}/submit", json={"unfinished": True})
    assert r.status_code == 200, r.text
    return r.json()


def day(n: int, hour: int) -> datetime:
    """`n` days from now, at this hour in Moscow."""
    return datetime.combine((datetime.now(MSK) + timedelta(days=n)).date(), time(hour, 5), tzinfo=MSK)


async def test_only_the_wrong_questions_come_back(master, teacher_a):
    s, c = await student_with_access(master, teacher_a)
    a, (gaps, questions, parts) = await homework(teacher_a, s, blocks=(GAPS, QUESTIONS, PARTS))
    # gap 2 wrong, gap 3 empty (not a mistake); question 3 wrong; part B wrong
    await answer(c, a, gaps, {"gaps": {"1": "walked", "2": "drunk"}})
    await answer(c, a, questions, {"items": {"q1": [1], "q2": [2], "q3": [0]}})
    await answer(c, a, parts, {"pairs": {"A": "r1", "B": "r4", "C": "r3"}})
    await hand_in(c, a)
    await run(lambda db: make_practice(db, day(5, 12)))
    (w,) = await works(s)
    assert w.block_items == {str(gaps["id"]): ["2"], str(questions["id"]): ["q3"], str(parts["id"]): ["B"]}

    got = await c.get(f"/api/my/assignments/{w.id}")
    seen = {b["id"]: b["content"] for p in got.json()["pages"] for b in p["blocks"]}
    assert seen[gaps["id"]]["text"] == "He went home, [[2]] tea and went to bed."
    assert seen[gaps["id"]]["bases"] == {"2": "DRINK"}
    assert [x["id"] for x in seen[questions["id"]]["items"]] == ["q3"]
    assert seen[questions["id"]]["numbers"] == {"q3": 3}  # as in the lesson
    assert [x["id"] for x in seen[parts["id"]]["left"]] == ["B"]
    assert seen[parts["id"]]["placed"] == {"A": "r1", "C": "r3"} and len(seen[parts["id"]]["right"]) == 4
    assert "drank" not in got.text and "three and one" not in got.text and got.json()["results"] == {}

    # the lesson itself is untouched
    whole = await run(lambda db: _all(db, select(Answer.value).where(Answer.block_id == gaps["id"])))
    assert whole == [{"gaps": {"1": "walked", "2": "drunk"}}]
    page = (await teacher_a.get(f"/api/lessons/{w.lesson_id}")).json()["pages"][0]["blocks"]
    assert page[0]["content"]["text"] == GAPS["content"]["text"] and len(page[1]["content"]["items"]) == 3

    # one task is checked at once, the rest with the whole work: only these questions count
    r = await c.put(
        f"/api/my/assignments/{w.id}/answers",
        json={"block_id": gaps["id"], "value": {"gaps": {"2": "drank"}}, "hand_in": True},
    )
    assert r.status_code == 204, r.text  # nothing is left empty: the other gaps are not asked
    await answer(c, w.id, questions, {"items": {"q3": [3]}})
    await answer(c, w.id, parts, {"pairs": {"B": "r4"}})
    out = await hand_in(c, w.id)
    assert (out["score"], out["max_score"]) == (2, 3)
    got = (await c.get(f"/api/my/assignments/{w.id}")).json()
    assert got["results"][str(questions["id"])]["items"] == {"q3": True}
    assert got["results"][str(parts["id"])]["solution"]["pairs"] == {"B": "r2"}

    # the teacher sees the same, and the counts leave out what was not asked
    snap = (await teacher_a.get(f"/api/live/{w.id}/snapshot")).json()
    assert {b["id"]: b["items"] for b in snap["blocks"]} == {
        gaps["id"]: ["2"], questions["id"]: ["q3"], parts["id"]: ["B"]
    }
    stats = (await teacher_a.get(f"/api/stats/students/{s['id']}")).json()
    mine = next(x for x in stats["works"] if x["assignment_id"] == w.id)
    assert mine["outcome"] == {"right": 2, "wrong": 1, "blank": 0}

    # the last mistake comes back once more, alone
    await run(lambda db: make_practice(db, day(10, 12)))
    assert (await works(s))[-1].block_items == {str(parts["id"]): ["B"]}
    await c.aclose()


async def test_an_explanation_is_given_only_for_the_questions_asked(master, teacher_a, monkeypatch):
    from app.feedback import checks

    async def explain(db, task, given, correct, user_id):
        return f"{given} -> {correct}"

    monkeypatch.setattr(checks, "explain", explain)
    s, c = await student_with_access(master, teacher_a)
    a, (gaps,) = await homework(teacher_a, s, blocks=(GAPS,))
    await answer(c, a, gaps, {"gaps": {"1": "went", "2": "drunk"}})
    await hand_in(c, a)
    await run(lambda db: make_practice(db, day(5, 12)))
    (w,) = await works(s)
    await answer(c, w.id, gaps, {"gaps": {"2": "drinked"}})
    await hand_in(c, w.id)
    url = f"/api/my/assignments/{w.id}/explain"
    r = await c.post(url, json={"block_id": gaps["id"], "item": "2"})
    assert r.json()["text"] == "drinked -> drank"
    assert (await c.post(url, json={"block_id": gaps["id"], "item": "3"})).status_code == 422
    await c.aclose()


async def test_results_the_teacher_keeps_back_stay_hidden(master, teacher_a):
    s, c = await student_with_access(master, teacher_a)
    a, (gaps,) = await homework(teacher_a, s, blocks=(GAPS,), show_results="after_review")
    await answer(c, a, gaps, {"gaps": {"1": "went", "2": "drunk", "3": "went"}})
    await hand_in(c, a)
    await run(lambda db: make_practice(db, day(5, 12)))
    (w,) = await works(s)
    assert w.block_ids == [gaps["id"]] and w.block_items is None  # the whole task: no hint what was right
    await c.aclose()


async def test_fresh_mistakes_get_into_an_untouched_work(master, teacher_a):
    s, c = await student_with_access(master, teacher_a)
    first, (gap,) = await homework(teacher_a, s)
    await answer(c, first, gap, {"gaps": {"1": "goed"}})
    await hand_in(c, first)
    await run(lambda db: make_practice(db, day(5, 12)))
    second, (choice,) = await homework(teacher_a, s, blocks=(CHOICE,))
    await answer(c, second, choice, {"items": {"q1": [0]}})
    await hand_in(c, second)

    await run(lambda db: make_practice(db, day(6, 12)))
    (w,) = await works(s)
    assert w.block_ids == [gap["id"]]  # in the daytime the student may have it open
    await run(lambda db: make_practice(db, day(6, 4)))
    (w,) = await works(s)  # the same work
    assert w.block_ids == [choice["id"], gap["id"]]  # the latest first
    made = w.created_at
    await run(lambda db: make_practice(db, day(7, 4)))
    assert (await works(s))[0].created_at == made  # nothing new: not «given» again

    await answer(c, w.id, gap, {"gaps": {"1": "wen"}})  # begun: left alone
    third, (more,) = await homework(teacher_a, s, blocks=(GAPS,))
    await answer(c, third, more, {"gaps": {"1": "goed", "2": "drank", "3": "went"}})
    await hand_in(c, third)
    await run(lambda db: make_practice(db, day(8, 4)))
    (w,) = await works(s)
    assert more["id"] not in w.block_ids
    await c.aclose()


async def test_one_work_takes_a_few_minutes(master, teacher_a):
    def many(n):
        text = " ".join(f"[[{i}]]" for i in range(1, n + 1))
        return {
            "type": "gap_fill",
            "content": {"text": text},
            "answer_key": {"gaps": {str(i): ["a"] for i in range(1, n + 1)}},
        }

    s, c = await student_with_access(master, teacher_a)
    sizes = (MAX_ITEMS + 3, MAX_ITEMS - 4, 3, 5, 1)
    a, blocks = await homework(teacher_a, s, blocks=[many(n) for n in sizes])
    for b, n in zip(blocks, sizes, strict=True):
        await answer(c, a, b, {"gaps": {str(i): "b" for i in range(1, n + 1)}})
    await hand_in(c, a)
    await run(lambda db: make_practice(db, day(5, 12)))
    (w,) = await works(s)
    assert sum(len(x) for x in w.block_items.values()) <= MAX_ITEMS
    assert w.block_ids == [blocks[i]["id"] for i in (4, 3, 2)]
    await c.aclose()


async def test_the_bot_tells_the_student_once(master, teacher_a, reminding):  # noqa: F811
    s, c = await student_with_access(master, teacher_a)
    tg = 881_000_001
    await master.patch(f"/api/students/{s['id']}", json={"telegram_id": tg})
    known = {"id": tg, "telegram_id": tg}
    await run(lambda db: _add(db, BotRow(tbl="ege.students", row_id=tg, telegram_id=tg, data=known)))
    a, (gap,) = await homework(teacher_a, s)
    await answer(c, a, gap, {"gaps": {"1": "goed"}})
    await hand_in(c, a)
    await run(lambda db: make_practice(db, day(5, 12)))
    assert await queued(kind="practice") == []  # the bridge of version 4 would refuse it

    await bridge_version("5")
    b, (choice,) = await homework(teacher_a, s, blocks=(CHOICE,))
    await answer(c, b, choice, {"items": {"q1": [0]}})
    await hand_in(c, b)
    await run(lambda db: make_practice(db, day(6, 4)))
    (w,) = await works(s)
    (m,) = await queued(kind="practice")
    assert m.telegram_id == tg and m.url.endswith(f"/a/{w.id}") and m.data is None
    at = (m.not_before if m.not_before.tzinfo else m.not_before.replace(tzinfo=UTC)).astimezone(MSK)
    assert 10 <= at.hour < 21 or (at.hour, at.minute) == (21, 0)

    d, (more,) = await homework(teacher_a, s, blocks=(GAPS,))
    await answer(c, d, more, {"gaps": {"1": "goed", "2": "drank", "3": "went"}})
    await hand_in(c, d)
    await run(lambda db: make_practice(db, day(7, 4)))
    assert more["id"] in (await works(s))[0].block_ids
    assert len(await queued(kind="practice")) == 1  # one message a work
    await c.aclose()


async def test_the_home_page_shows_who_has_done_it(master, teacher_a, teacher_b, anon):
    async def with_work():
        s, c = await student_with_access(master, teacher_a)
        a, (gap,) = await homework(teacher_a, s)
        await answer(c, a, gap, {"gaps": {"1": "goed"}})
        await hand_in(c, a)
        await run(lambda db: make_practice(db, day(5, 12)))
        return s, c, gap, (await works(s))[0].id

    s, c, gap, w = await with_work()
    s2, c2, _, w2 = await with_work()
    url = "/api/homework/practice"
    rows = {r["student_id"]: r for r in (await teacher_a.get(url)).json()}
    assert rows[s["id"]]["state"] == "not_started" and rows[s["id"]]["total"] == 1
    await answer(c, w, gap, {"gaps": {"1": "went"}})
    await hand_in(c, w)
    got = (await teacher_a.get(url)).json()
    rows = {r["student_id"]: r for r in got}
    done = rows[s["id"]]
    assert done["state"] == "done" and (done["score"], done["max_score"], done["finished"]) == (1, 1, 1)
    assert rows[s2["id"]]["state"] == "not_started" and rows[s2["id"]]["assignment_id"] == w2
    states = [r["state"] for r in got]
    assert states == sorted(states, key=lambda x: x == "done")  # those who have not done it first

    assert {s["id"], s2["id"]} <= {r["student_id"] for r in (await master.get(url)).json()}
    theirs = {r["student_id"] for r in (await teacher_b.get(url)).json()}
    assert not theirs & {s["id"], s2["id"]}
    assert (await c.get(url)).status_code == 403 and (await anon.get(url)).status_code == 401
    await c.aclose()
    await c2.aclose()


def test_questions_with_their_own_numbers_get_no_others():
    content = {"items": [{"id": str(n), "prompt": f"{n} Why?"} for n in (14, 15, 16)]}
    key = {"items": {str(n): ["x"] for n in (14, 15, 16)}}
    cut, short, extra = only_items("short_answer", content, key, ["15"])
    assert [x["id"] for x in cut["items"]] == ["15"] and short == {"items": {"15": ["x"]}}
    assert extra == {"numbers": {}}
    content["items"][2]["prompt"] = "A man came"
    assert only_items("short_answer", content, key, ["15"])[2] == {"numbers": {"15": 2}}
    # edited since: none of the questions is there any more — the whole task
    assert only_items("short_answer", content, key, ["99"]) is None
    assert only_items("gap_fill", GAP["content"], GAP["answer_key"], ["9"]) is None

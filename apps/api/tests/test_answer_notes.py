"""README 5.60: the teacher writes in a student's answer on a live lesson and marks words in it."""

import asyncio
import contextlib
import itertools

from sqlalchemy import select

from app.core.db import get_db
from app.live.bus import class_channel, get_bus, teacher_channel
from app.live.notes import shift, splices, written
from app.models import Answer, Block
from tests.test_stage3 import make_lesson, student_with_access

_n = itertools.count(1)
ESSAY = {
    "type": "writing",
    "content": {"instruction": "Write.", "prompt": "Your day", "ai_feedback": False},
    "answer_key": {},
}
SHORT = {
    "type": "short_answer",
    "content": {
        "instruction": "Answer.",
        "items": [{"id": "q1", "prompt": "Where?"}, {"id": "q2", "prompt": "When?"}],
    },
    "answer_key": {"items": {"q1": ["at home"], "q2": ["now"]}},
}


async def setup(master, teacher, *blocks, mode="lesson"):
    _, lesson_id, page_id = await make_lesson(teacher, "Notes")
    made = [(await teacher.post(f"/api/pages/{page_id}/blocks", json=b)).json() for b in blocks]
    (s1, c1), (s2, c2) = [await student_with_access(master, teacher) for _ in range(2)]
    g = (await teacher.post("/api/groups", json={"name": f"Notes {next(_n)}"})).json()
    for s in (s1, s2):
        await teacher.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    body = {"group_id": g["id"], "mode": mode}
    a = (await teacher.post(f"/api/lessons/{lesson_id}/assignments", json=body)).json()
    return a["id"], [b["id"] for b in made], (s1["id"], c1), (s2["id"], c2)


@contextlib.asynccontextmanager
async def listening(*channels):
    got: list[dict] = []

    async def listen(channel):
        async for m in get_bus().subscribe(channel):
            got.append(m)

    tasks = [asyncio.create_task(listen(c)) for c in channels]
    await asyncio.sleep(0)
    try:
        yield got
    finally:
        await asyncio.sleep(0.01)
        for x in tasks:
            x.cancel()


def test_places_move_with_the_text():
    old = "He go to school"
    assert splices(old, "He goes to school every day") == [(5, 0, 2), (15, 0, 10)]
    marks = [[3, 5, "mark"]]
    assert shift(marks, splices(old, "He often go to school")) == [[9, 11, "mark"]]
    assert shift(marks, splices(old, "He went to school")) == [[3, 7, "mark"]]
    assert shift(marks, splices(old, "He to school")) == []
    assert shift([[3, 15, "mark"]], splices(old, "He go to a school")) == [[3, 17, "mark"]]
    # browsers count an emoji as two
    assert shift([[3, 5, "mark"]], splices("😀 go", "😀 I go")) == [[5, 7, "mark"]]
    # green: what the teacher wrote; the screen paints whole words
    put = lambda a, b: written(a, b, splices(a, b))  # noqa: E731
    assert put(old, "He goes to school") == [[5, 7, "edit"]]
    assert put("in the school", "in school") == [[3, 3, "edit"]]  # a word taken out: the place
    assert put("he works here", "he work here") == [[3, 7, "edit"]]  # letters: the rest of the word
    # the place stays until somebody writes there
    assert shift([[3, 3, "edit"]], splices("in school", "I am in school")) == [[8, 8, "edit"]]
    assert shift([[3, 3, "edit"]], splices("in school", "in my school")) == []


async def test_teacher_corrects_and_marks_the_student_sees_it(master, teacher_a):
    aid, [bid], (sid, c1), (_, c2) = await setup(master, teacher_a, ESSAY)
    mine, url = f"/api/my/assignments/{aid}", f"/api/live/{aid}/text"
    first = {"block_id": bid, "value": {"text": "He go to school"}, "rev": 0}
    r = await c1.put(f"{mine}/answers", json=first)
    assert r.status_code == 200 and r.json() == {"rev": 1, "notes": {}}
    body = {"student_id": sid, "block_id": bid}

    async with listening(class_channel(aid), teacher_channel(aid)) as got:
        r = (await teacher_a.put(url, json={**body, "rev": 1, "texts": {"text": "He goes to school"}})).json()
        assert r == {"rev": 2, "value": {"text": "He goes to school"}, "notes": {"text": [[5, 7, "edit"]]}}
        mark = {"field": "text", "start": 11, "end": 17}
        r = (await teacher_a.put(url, json={**body, "rev": 2, "mark": mark})).json()
        assert r["notes"]["text"] == [[5, 7, "edit"], [11, 17, "mark"]]
    sent = [m for m in got if m["type"] == "answer_text"]
    assert [(m["rev"], m.get("to")) for m in sent] == [(2, sid), (2, None), (3, sid), (3, None)]
    assert all(m["to"] == sid for m in sent if "items" not in m)  # classmates get nothing

    # the student wrote on without having seen it: refused, nothing is lost
    stale = {"block_id": bid, "value": {"text": "He go to school every day"}, "rev": 1}
    r = await c1.put(f"{mine}/answers", json=stale)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "answer_changed", "rev": 3, "value": {"text": "He goes to school"},
        "notes": {"text": [[5, 7, "edit"], [11, 17, "mark"]]},
    }
    both = {"text": "So he goes to school every day"}
    r = await c1.put(f"{mine}/answers", json={**stale, "value": both, "rev": 3})
    assert r.json() == {"rev": 4, "notes": {"text": [[8, 10, "edit"], [14, 20, "mark"]]}}
    # the teacher's panel was open too long
    late = await teacher_a.put(url, json={**body, "rev": 3, "texts": {"text": "x"}})
    assert late.status_code == 409 and late.json()["detail"]["rev"] == 4

    page = (await c1.get(mine)).json()
    assert page["revs"] == {str(bid): 4} and page["notes"][str(bid)]["text"][1] == [14, 20, "mark"]
    snap = (await teacher_a.get(f"/api/live/{aid}/snapshot")).json()
    ans = next(s for s in snap["students"] if s["id"] == sid)["answers"][str(bid)]
    assert ans["rev"] == 4 and len(ans["notes"]["text"]) == 2

    off = {"field": "text", "start": 15, "end": 16, "on": False}
    r = (await teacher_a.put(url, json={**body, "rev": 4, "mark": off})).json()
    assert r["notes"] == {"text": [[8, 10, "edit"]]}
    r = (await teacher_a.put(url, json={**body, "rev": 5, "clear": "text"})).json()
    assert r["notes"] == {} and r["value"]["text"] == "So he goes to school every day"
    for mark in ({"field": "text", "start": 5, "end": 500}, {"field": "other", "start": 0, "end": 2}):
        assert (await teacher_a.put(url, json={**body, "rev": 6, "mark": mark})).status_code == 422
    # a page opened before the update saves as it did
    old = {"block_id": bid, "value": {"text": "Old page"}}
    assert (await c1.put(f"{mine}/answers", json=old)).status_code == 204
    for c in (c1, c2):
        await c.aclose()


async def test_only_what_the_teacher_typed_is_green(master, teacher_a):
    """The panel saves while one types: words that new text touched for a moment must not stay green."""
    aid, [bid], (sid, c1), (_, c2) = await setup(master, teacher_a, ESSAY)
    first = {"block_id": bid, "value": {"text": "I goed home"}}
    await c1.put(f"/api/my/assignments/{aid}/answers", json=first)

    async def types(*texts):
        for text in texts:
            nonlocal rev
            body = {"student_id": sid, "block_id": bid, "rev": rev, "texts": {"text": text}}
            r = (await teacher_a.put(f"/api/live/{aid}/text", json=body)).json()
            rev = r["rev"]
        return r["notes"].get("text")

    rev = 1
    assert await types("I goe home", "I g home", "I  home") == [[2, 2, "edit"]]
    assert await types("I w home", "I wen home", "I went home") == [[2, 6, "edit"]]
    green = await types("TI went home", "TodayI went home", "Today I went home")
    assert green == [[0, 6, "edit"], [8, 12, "edit"]]
    for c in (c1, c2):
        await c.aclose()


async def test_whose_answer_and_which_lesson(master, teacher_a, teacher_b):
    aid, [bid], (sid, c1), (other, c2) = await setup(master, teacher_a, ESSAY)
    await c1.put(f"/api/my/assignments/{aid}/answers", json={"block_id": bid, "value": {"text": "Mine"}})
    url = f"/api/live/{aid}/text"
    body = {"student_id": sid, "block_id": bid, "rev": 1, "texts": {"text": "Yours"}}
    assert (await teacher_b.put(url, json=body)).status_code == 404  # another teacher's student
    assert (await c1.put(url, json=body)).status_code == 403
    assert (await teacher_a.put(url, json={**body, "student_id": other})).status_code == 404  # no answer yet
    assert (await teacher_a.put(url, json={**body, "student_id": 999999})).status_code == 404
    assert (await teacher_a.put(url, json={**body, "texts": {"nope": "x"}})).status_code == 404
    assert (await c1.get(f"/api/my/assignments/{aid}")).json()["answers"][str(bid)] == {"text": "Mine"}

    # homework is the student's own work: the panel only shows it
    hid, [hb], (hs, h1), (_, h2) = await setup(master, teacher_a, ESSAY, mode="homework")
    await h1.put(f"/api/my/assignments/{hid}/answers", json={"block_id": hb, "value": {"text": "Mine"}})
    r = await teacher_a.put(f"/api/live/{hid}/text", json={**body, "student_id": hs, "block_id": hb})
    assert r.status_code == 422
    for c in (c1, c2, h1, h2):
        await c.aclose()


async def test_short_answers_boxes_and_what_is_handed_in(master, teacher_a):
    boxes = {"ai_feedback": True, "draft_fields": ["Opening", "Main part"]}
    parts = {**ESSAY, "content": {**ESSAY["content"], **boxes}}
    aid, [short, essay], (sid, c1), (_, c2) = await setup(master, teacher_a, SHORT, parts)
    mine, url = f"/api/my/assignments/{aid}/answers", f"/api/live/{aid}/text"
    await c1.put(mine, json={"block_id": short, "value": {"items": {"q1": "in home"}}})
    async with listening(teacher_channel(aid)) as got:
        body = {"student_id": sid, "block_id": short, "rev": 1, "texts": {"q1": "at home"}}
        r = (await teacher_a.put(url, json=body)).json()
    assert r["value"] == {"items": {"q1": "at home"}} and r["notes"] == {"q1": [[0, 2, "edit"]]}
    assert got[0]["items"] == {"q1": True, "q2": False}  # the panel shows it as right at once
    await c1.put(mine, json={"block_id": short, "value": r["value"], "rev": 2, "hand_in": True})
    body = {"student_id": sid, "block_id": short, "rev": 3}
    late = await teacher_a.put(url, json={**body, "texts": {"q2": "now"}})  # it has its points already
    assert late.status_code == 409 and late.json()["detail"] == "already_submitted"
    r = await teacher_a.put(url, json={**body, "mark": {"field": "q1", "start": 0, "end": 2}})
    assert r.status_code == 200 and [0, 2, "mark"] in r.json()["notes"]["q1"]

    given = {"parts": ["Dear Ann", "I goes"], "text": ""}
    await c1.put(mine, json={"block_id": essay, "value": given, "rev": 0, "hand_in": True})
    body = {"student_id": sid, "block_id": essay, "rev": 1, "texts": {"1": "I go"}}
    r = await teacher_a.put(url, json=body)
    assert r.json()["value"] == {"parts": ["Dear Ann", "I go"], "text": "Dear Ann\n\nI go"}
    async for db in get_db():
        ans = await db.scalar(select(Answer).where(Answer.block_id == essay))
        assert ans.notes["handed"]["parts"] == ["Dear Ann", "I goes"]  # the AI check reads this one
        assert (await db.get(Block, essay)).type == "writing"
        break
    for c in (c1, c2):
        await c.aclose()


async def test_the_answer_shown_to_the_class_follows(master, teacher_a):
    aid, [bid], (sid, c1), (_, c2) = await setup(master, teacher_a, ESSAY)
    mine = f"/api/my/assignments/{aid}/answers"
    await c1.put(mine, json={"block_id": bid, "value": {"text": "He go"}})
    spot = {"block_id": bid, "value": {"text": "He go"}, "label": "", "students": [sid]}
    control = f"/api/live/{aid}/control"
    st = (await teacher_a.post(control, json={"action": "spotlight", "spotlight": spot})).json()
    assert st["spotlight"]["value"] == {"text": "He go"}
    assert "students" not in st["spotlight"]  # anonymous for the class
    body = {"student_id": sid, "block_id": bid, "rev": 1, "texts": {"text": "He goes"}}
    await teacher_a.put(f"/api/live/{aid}/text", json=body)
    seen = (await c2.get(f"/api/my/assignments/{aid}")).json()["live"]["spotlight"]
    assert seen["value"] == {"text": "He goes"} and seen["notes"] == {"text": [[5, 7, "edit"]]}
    await c1.put(mine, json={"block_id": bid, "value": {"text": "He goes home"}, "rev": 2})
    seen = (await c2.get(f"/api/my/assignments/{aid}")).json()["live"]["spotlight"]
    assert seen["value"] == {"text": "He goes home"}
    # shown no more: nobody follows it
    await teacher_a.post(control, json={"action": "spotlight", "spotlight": None})
    await c1.put(mine, json={"block_id": bid, "value": {"text": "He goes home now"}, "rev": 3})
    assert (await c2.get(f"/api/my/assignments/{aid}")).json()["live"]["spotlight"] is None
    for c in (c1, c2):
        await c.aclose()


async def test_team_essay(master, teacher_a):
    team = {
        "type": "team_writing",
        "content": {
            "instruction": "Write together.",
            "parts": [{"id": "p1", "title": "Opening"}, {"id": "p2", "title": "Main"}],
        },
        "answer_key": {},
    }
    aid, [bid], (s1, c1), (s2, c2) = await setup(master, teacher_a, team)
    await teacher_a.put(f"/api/live/{aid}/teams", json={"teams": [[s1, s2]]})
    url = f"/api/my/live/{aid}/team/{bid}"
    p = (await c1.put(f"{url}/p1", json={"text": "We thinks"})).json()["parts"]["p1"]
    assert p == {"text": "We thinks", "by": s1, "rev": 1, "notes": []}
    async with listening(class_channel(aid)) as got:
        body = {"student_id": s1, "block_id": bid, "rev": 1, "texts": {"p1": "We think"}}
        r = (await teacher_a.put(f"/api/live/{aid}/text", json=body)).json()
        assert r["value"]["parts"] == {"p1": "We think"}
    told = [(m["to"], m["text"], m["rev"]) for m in got if m["type"] == "team"]
    assert told == [(s1, "We think", 2), (s2, "We think", 2)]  # the author too
    r = await c1.put(f"{url}/p1", json={"text": "We thinks that", "rev": 1})
    assert r.status_code == 409 and r.json()["detail"]["value"]["parts"]["p1"] == "We think"
    p = (await c1.put(f"{url}/p1", json={"text": "We think that", "rev": 2})).json()["parts"]["p1"]
    assert p["notes"] == [[3, 8, "edit"]]
    # a teammate takes the paragraph over with the marks
    p = (await c2.put(f"{url}/p1", json={"take": True})).json()["parts"]["p1"]
    assert p["by"] == s2 and p["text"] == "We think that" and p["notes"] == [[3, 8, "edit"]]
    for c in (c1, c2):
        await c.aclose()

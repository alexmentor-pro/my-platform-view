"""The timed quiz of a live lesson (app/live/quiz.py): phases, points, places, who sees what."""

import itertools
from datetime import UTC, datetime, timedelta

import pytest

from app.content.blocks import BlockError, validate_block
from app.live.bus import get_bus, state_key
from app.live.quiz import places, points_for
from tests.test_stage3 import GAP, make_lesson, student_with_access

_n = itertools.count(1)

QUIZ = {
    "type": "quiz",
    "content": {
        "instruction": "",
        "questions": [
            {"id": "q1", "prompt": "Two is…", "options": ["2", "3"], "seconds": 20, "round": "Round 1"},
            {"id": "q2", "prompt": "SECRET-NEXT", "options": [], "seconds": 30},
        ],
    },
    "answer_key": {"options": {"q1": [0]}, "texts": {"q2": ["unhappy"]}, "explanations": {"q1": "KEY-WHY"}},
}


async def setup(master, teacher, students=2):
    _, lesson_id, page_id = await make_lesson(teacher, "Quiz")
    r = await teacher.post(f"/api/pages/{page_id}/blocks", json=QUIZ)
    assert r.status_code < 300, r.text
    g = (await teacher.post("/api/groups", json={"name": f"Quiz {next(_n)}"})).json()
    people = []
    for _ in range(students):
        s, c = await student_with_access(master, teacher)
        await teacher.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
        people.append((s, c))
    body = {"group_id": g["id"], "mode": "lesson"}
    a = (await teacher.post(f"/api/lessons/{lesson_id}/assignments", json=body)).json()
    return a["id"], r.json()["id"], page_id, people


async def clock(aid, ago: float, left: float = 10):
    """The question on now started `ago` seconds ago and has `left` seconds to go."""
    st = await get_bus().get_state(state_key(aid))
    now = datetime.now(UTC)
    st["quiz"]["starts_at"] = (now - timedelta(seconds=ago)).isoformat()
    st["quiz"]["ends_at"] = (now + timedelta(seconds=left)).isoformat()
    await get_bus().set_state(state_key(aid), st)


async def act(teacher, aid, action, **kw):
    r = await teacher.post(f"/api/live/{aid}/quiz", json={"action": action, **kw})
    assert r.status_code == 200, r.text
    return r.json()


async def test_whole_quiz(master, teacher_a):
    aid, bid, _, [(s1, c1), (s2, c2)] = await setup(master, teacher_a)
    mine, put = f"/api/my/live/{aid}/quiz", f"/api/my/live/{aid}/quiz/answer"
    lesson = f"/api/my/assignments/{aid}"
    # before the quiz the lesson page tells only how long it is
    r = await c1.get(lesson)
    assert r.json()["pages"][0]["blocks"][0]["content"]["count"] == 2
    assert "Two is" not in r.text and "SECRET-NEXT" not in r.text and "KEY-WHY" not in r.text
    assert (await c1.get(mine)).json()["phase"] == ""

    assert (await act(teacher_a, aid, "start", block_id=bid))["phase"] == "lobby"
    r = await c1.put(put, json={"question": "q1", "value": [0]})
    assert (r.status_code, r.json()["detail"]) == (409, "quiz_closed")

    q = await act(teacher_a, aid, "next", index=-1)
    assert (q["phase"], q["question"]["id"], q["correct"]) == ("question", "q1", None)
    # not before the clock starts
    assert (await c1.put(put, json={"question": "q1", "value": [0]})).status_code == 409
    await clock(aid, ago=10, left=10)
    assert (await c1.put(put, json={"question": "q1", "value": [7]})).status_code == 422
    assert (await c1.put(put, json={"question": "q2", "value": "unhappy"})).status_code == 409
    assert (await c1.put(put, json={"question": "q1", "value": [0]})).status_code == 204
    r = await c1.put(put, json={"question": "q1", "value": [1]})
    assert r.json()["detail"] == "already_answered"
    assert (await c2.put(put, json={"question": "q1", "value": [1]})).status_code == 204
    # nobody learns the result before the question is closed
    r = await c1.get(mine)
    assert r.json()["given"] == [0] and r.json()["correct"] is None and r.json()["points"] == 0
    assert "SECRET-NEXT" not in r.text and "KEY-WHY" not in r.text
    q = (await teacher_a.get(f"/api/live/{aid}/quiz")).json()
    assert sorted(q["answered"]) == sorted([s1["id"], s2["id"]])
    assert q["correct"] is None and q["counts"] == {} and all(x["points"] == 0 for x in q["rows"])

    q = await act(teacher_a, aid, "close", index=0)
    assert q["correct"]["options"] == [0] and q["counts"] == {"0": 1, "1": 1}
    r = (await c1.get(mine)).json()
    assert r["correct"]["explanation"] == "KEY-WHY" and (r["place"], r["players"], r["right"]) == (1, 2, 1)
    assert 740 <= r["gained"] <= 760 and r["points"] == r["gained"]  # half of the time — 3/4 of the points
    assert (await c2.get(mine)).json()["place"] == 2
    # a late timer of the same question changes nothing
    assert (await act(teacher_a, aid, "close", index=0))["phase"] == "answer"
    assert (await act(teacher_a, aid, "board", index=0))["phase"] == "board"

    await act(teacher_a, aid, "next", index=0)
    assert (await act(teacher_a, aid, "next", index=0))["index"] == 1  # a double press
    end = (await act(teacher_a, aid, "extend", index=1, seconds=10))["ends_at"]
    assert (datetime.fromisoformat(end) - datetime.now(UTC)).total_seconds() > 38
    await clock(aid, ago=1, left=-3)  # time is over, the teacher's screen has not closed it yet
    assert (await c2.put(put, json={"question": "q2", "value": "unhappy"})).status_code == 409
    await clock(aid, ago=0.1, left=30)
    assert (await c2.put(put, json={"question": "q2", "value": " Unhappy. "})).status_code == 204
    q = await act(teacher_a, aid, "close", index=1)
    assert [x["student_id"] for x in q["rows"]] == [s2["id"], s1["id"]] and q["rows"][0]["was"] == 2
    q = await act(teacher_a, aid, "next", index=1)
    assert q["phase"] == "final"
    r = await c1.get(mine)
    assert r.json()["phase"] == "final" and r.json()["place"] == 2
    assert (await teacher_a.post(f"/api/live/{aid}/quiz", json={"action": "next"})).status_code == 409

    # after the quiz the student finds the questions and the right answers in the lesson
    d = (await c1.get(lesson)).json()
    assert len(d["pages"][0]["blocks"][0]["content"]["questions"]) == 2
    assert d["results"][str(bid)]["solution"]["options"] == {"q1": [0]}
    assert d["answers"][str(bid)]["items"] == {"q1": [0]}
    assert d["max_score"] is None
    # the live table of tasks is not touched by the quiz
    snap = (await teacher_a.get(f"/api/live/{aid}/snapshot")).json()
    assert snap["blocks"] == [] and [b["id"] for b in snap["extra_blocks"]] == [bid]

    # played again: a clean table
    q = await act(teacher_a, aid, "start", block_id=bid)
    assert q["phase"] == "lobby" and all(x["points"] == 0 for x in q["rows"])
    assert (await act(teacher_a, aid, "stop"))["phase"] == ""
    for _, c in ((s1, c1), (s2, c2)):
        await c.aclose()


async def test_ending_the_lesson_ends_the_quiz(master, teacher_a):
    aid, bid, _, [(_, c)] = await setup(master, teacher_a, 1)
    await act(teacher_a, aid, "start", block_id=bid)
    await act(teacher_a, aid, "next")
    await clock(aid, ago=1)
    # «answers paused» is about the ordinary tasks
    await teacher_a.post(f"/api/live/{aid}/control", json={"action": "lock", "on": True})
    put = f"/api/my/live/{aid}/quiz/answer"
    assert (await c.put(put, json={"question": "q1", "value": [0]})).status_code == 204
    assert (await teacher_a.post(f"/api/live/{aid}/end", json={"on": True})).status_code == 200
    assert (await c.get(f"/api/my/live/{aid}/quiz")).json()["phase"] == "final"
    # stopped at the first question: the second one and its answer stay closed
    r = await c.get(f"/api/my/assignments/{aid}")
    assert [q["id"] for q in r.json()["pages"][0]["blocks"][0]["content"]["questions"]] == ["q1"]
    assert "SECRET-NEXT" not in r.text and "unhappy" not in r.text and "KEY-WHY" in r.text
    assert (await c.put(put, json={"question": "q1", "value": [0]})).status_code == 409
    r = await teacher_a.post(f"/api/live/{aid}/quiz", json={"action": "start", "block_id": bid})
    assert r.json()["detail"] == "lesson_ended"
    await c.aclose()


async def test_quiz_rights(master, teacher_a, teacher_b, anon):
    aid, bid, page_id, [(_, c)] = await setup(master, teacher_a, 1)
    _, stranger = await student_with_access(master, teacher_b)
    start = {"action": "start", "block_id": bid}
    url, mine = f"/api/live/{aid}/quiz", f"/api/my/live/{aid}/quiz"
    assert (await teacher_b.get(url)).status_code == 404
    assert (await teacher_b.post(url, json=start)).status_code == 404
    assert (await c.get(url)).status_code == 403 and (await c.post(url, json=start)).status_code == 403
    assert (await anon.get(url)).status_code == 401 and (await anon.get(mine)).status_code == 401
    assert (await stranger.get(mine)).status_code == 404
    r = await stranger.put(f"{mine}/answer", json={"question": "q1", "value": [0]})
    assert r.status_code == 404
    # only a quiz of this lesson
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()["id"]
    assert (await teacher_a.post(url, json={**start, "block_id": gap})).status_code == 404
    # and never through the ordinary autosave
    body = {"block_id": bid, "value": {"items": {"q1": [0]}, "ms": {"q1": 0}}}
    assert (await c.put(f"/api/my/assignments/{aid}/answers", json=body)).status_code == 404
    for x in (c, stranger):
        await x.aclose()


def test_points_and_places():
    c, k = validate_block("quiz", QUIZ["content"], QUIZ["answer_key"])
    v = {"items": {"q1": [0]}, "ms": {"q1": 20000}, "limit": {"q1": 20000}}
    assert points_for(c, k, v, "q1") == 500 and points_for(c, k, {**v, "ms": {"q1": 0}}, "q1") == 1000
    assert points_for({**c, "speed": False}, k, v, "q1") == 1000
    assert points_for(c, k, {"items": {"q1": [0, 1]}}, "q1") == 0 and points_for(c, k, None, "q1") == 0
    assert places({1: 5, 2: 9, 3: 5, 4: 0}) == {2: 1, 1: 2, 3: 2, 4: 4}


@pytest.mark.parametrize(
    "question,key",
    [
        ({"options": ["a"]}, {"options": {"q": [0]}}),
        ({"options": ["a", "b"]}, {}),
        ({"options": ["a", "b"]}, {"options": {"q": [2]}}),
        ({"options": []}, {"texts": {"q": [" "]}}),
        ({"options": ["a", "b"], "seconds": 1}, {"options": {"q": [0]}}),
        ({"options": ["a", "b"]}, {"options": {"q": [0], "x": [0]}}),
    ],
)
def test_bad_quiz(question, key):
    with pytest.raises(BlockError):
        validate_block("quiz", {"questions": [{"id": "q", "prompt": "?", **question}]}, key)

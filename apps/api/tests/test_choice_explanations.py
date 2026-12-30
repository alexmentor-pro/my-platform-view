"""Explanations of choice questions after the check (10.12.2026): the ready note of tasks 30–36,
the teacher's own «? …» line, AI for the rest — and only once the student may see the result."""

import itertools

from tests.test_stage3 import student_with_access

_n = itertools.count(1)

PASSAGE = {
    "type": "text",
    "content": {"text": "The organiser (30) ＿＿＿＿ that all interviews had to be finished by noon."},
    "answer_key": {
        "highlights": [{"quote": "(30) ＿＿＿＿", "note": "4) said. A bare that-clause follows."}]
    },
}
GAP30 = {
    "type": "choice",
    "content": {"items": [{"id": "30", "prompt": "30", "options": ["talked", "spoke", "told", "said"]}]},
    "answer_key": {"items": {"30": [3]}},
}
OWN = {
    "type": "choice",
    "content": {
        "items": [
            {"id": "q1", "prompt": "She ___ English well.", "options": ["speaks", "says"]},
            {"id": "q2", "prompt": "He ___ me the truth.", "options": ["told", "said"]},
        ]
    },
    "answer_key": {"items": {"q1": [0], "q2": [0]}, "explanations": {"q1": "speak + a language."}},
}


async def _live(teacher, master):
    c = (await teacher.post("/api/courses", json={"title": f"E{next(_n)}", "exam_code": "ege"})).json()
    u = (await teacher.post(f"/api/courses/{c['id']}/units", json={"title": "U"})).json()
    les = (await teacher.post(f"/api/units/{u['id']}/lessons", json={"title": "L"})).json()
    pid = (await teacher.get(f"/api/lessons/{les['id']}")).json()["pages"][0]["id"]
    blocks = []
    for b in (PASSAGE, GAP30, OWN):
        r = await teacher.post(f"/api/pages/{pid}/blocks", json=b)
        assert r.status_code in (200, 201), r.text
        blocks.append(r.json())
    s, client = await student_with_access(master, teacher)
    a = (
        await teacher.post(
            f"/api/lessons/{les['id']}/assignments", json={"student_id": s["id"], "mode": "lesson"}
        )
    ).json()
    return a["id"], blocks, client


async def test_ready_note_own_text_and_ai(master, teacher_a):
    aid, (_, gap, own), client = await _live(teacher_a, master)
    url = f"/api/my/assignments/{aid}"
    ai = f"{url}/blocks/{own['id']}/explanations"

    # nothing before the check
    assert (await client.post(ai)).status_code == 409
    assert (await client.get(url)).json()["results"] == {}

    # hand in task 30: its note from the text comes with the result
    r = await client.put(
        f"{url}/answers", json={"block_id": gap["id"], "value": {"items": {"30": [2]}}, "hand_in": True}
    )
    assert r.status_code == 204
    res = (await client.get(url)).json()["results"]
    assert res[str(gap["id"])]["solution"]["explanations"] == {"30": "4) said. A bare that-clause follows."}
    assert str(own["id"]) not in res
    assert (await client.post(ai)).status_code == 409  # the other task is not handed in yet

    # hand in the other one: the teacher's own text for q1, AI for q2 (demo in tests), cached
    value = {"items": {"q1": [1], "q2": [0]}}
    r = await client.put(f"{url}/answers", json={"block_id": own["id"], "value": value, "hand_in": True})
    assert r.status_code == 204
    res = (await client.get(url)).json()["results"]
    assert res[str(own["id"])]["solution"]["explanations"] == {"q1": "speak + a language."}
    first = (await client.post(ai)).json()["items"]
    assert set(first) == {"q1", "q2"} and first["q2"]
    assert (await client.post(ai)).json()["items"] == first

    # «Почему неверно?» now works right after handing in a task, not only after the whole work
    r = await client.post(f"{url}/explain", json={"block_id": own["id"], "item": "q1"})
    assert r.status_code == 200 and r.json()["text"]
    await client.aclose()


async def test_other_teacher_cannot_reach_explanations(master, teacher_a, teacher_b):
    aid, (_, gap, _), client = await _live(teacher_a, master)
    # a student of another teacher does not see this assignment at all
    _, other = await student_with_access(master, teacher_b)
    assert (await other.post(f"/api/my/assignments/{aid}/blocks/{gap['id']}/explanations")).status_code == 404
    await client.aclose()
    await other.aclose()

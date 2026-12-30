"""10.12.2026: a homework is handed in whole only when every task is done (answers autosave
meanwhile), the teacher sees an unfinished homework in the panel, and a homework can be made
of tasks picked in the live lesson panel — from the lesson and from its linked homework."""

from app.content.blocks import is_complete
from app.learn.outcomes import Outcome, add_block
from app.models import Block
from tests.test_live_homework import course_with_homework
from tests.test_stage3 import CHOICE, GAP, student_with_access


def test_is_complete_rules():
    gap = {"text": "I [[1]] home, you [[2]] out."}
    assert not is_complete("gap_fill", gap, {"gaps": {"1": "went"}})
    assert not is_complete("gap_fill", gap, {"gaps": {"1": "went", "2": "  "}})
    assert is_complete("gap_fill", gap, {"gaps": {"1": "went", "2": "go"}})
    choice = {"items": [{"id": "q1", "options": ["a", "b"]}, {"id": "q2", "options": ["a", "b"]}]}
    assert not is_complete("choice", choice, {"items": {"q1": [0], "q2": []}})
    assert is_complete("choice", choice, {"items": {"q1": [0], "q2": [1]}})
    assert not is_complete("matching", {"left": [{"id": "1"}, {"id": "2"}]}, {"pairs": {"1": "A"}})
    assert not is_complete("writing", {}, {"text": " "})
    assert is_complete("writing", {}, {"text": "Dear Tom"})
    assert not is_complete("speaking", {}, None)
    assert is_complete("cards", {"cards": [{"id": "c1", "front": "x"}]}, None)  # practice


async def test_homework_handed_in_only_when_complete(master, teacher_a):
    _, les, _, _, gap, ch = await course_with_homework(teacher_a)
    s, c = await student_with_access(master, teacher_a)
    a = (
        await teacher_a.post(
            f"/api/lessons/{les['id']}/assignments", json={"mode": "homework", "student_id": s["id"]}
        )
    ).json()
    url = f"/api/my/assignments/{a['id']}"
    await c.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}})
    # a plain homework of a lesson is that lesson only: one task, done → handed in
    r = await c.post(f"{url}/submit")
    assert r.status_code == 200, r.text

    hw = (
        await teacher_a.post(
            f"/api/lessons/{les['id']}/assignments",
            json={"mode": "homework", "student_id": s["id"], "block_ids": [gap["id"], ch["id"]]},
        )
    ).json()
    url = f"/api/my/assignments/{hw['id']}"
    await c.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}})
    r = await c.post(f"{url}/submit")
    assert r.status_code == 409 and r.json()["detail"] == "not_complete:1"
    # the teacher sees the unfinished homework in the panel (view only)
    snap = (await teacher_a.get(f"/api/live/{hw['id']}/snapshot")).json()
    assert snap["mode"] == "homework" and sorted(snap["picked"]) == sorted([gap["id"], ch["id"]])
    me = next(x for x in snap["students"] if x["id"] == s["id"])
    assert me["submitted"] is False and str(gap["id"]) in me["answers"]
    assert (
        await teacher_a.post(f"/api/live/{hw['id']}/control", json={"action": "lock", "on": True})
    ).status_code == 422

    await c.put(f"{url}/answers", json={"block_id": ch["id"], "value": {"items": {"q1": [1]}}})
    r = await c.post(f"{url}/submit")
    assert r.status_code == 200 and r.json()["score"] == r.json()["max_score"] == 2


async def test_picked_tasks_homework(master, teacher_a, teacher_b):
    _, les, hw_lesson, text, gap, ch = await course_with_homework(teacher_a)
    lp = (await teacher_a.get(f"/api/lessons/{les['id']}")).json()["pages"][0]["id"]
    other = (await teacher_a.post(f"/api/pages/{lp}/blocks", json=CHOICE)).json()  # not picked
    second = (await teacher_a.post(f"/api/lessons/{les['id']}/pages", json={"title": "P2"})).json()
    on_p2 = (await teacher_a.post(f"/api/pages/{second['id']}/blocks", json=GAP)).json()  # not picked
    s, c = await student_with_access(master, teacher_a)

    body = {"mode": "homework", "student_id": s["id"], "block_ids": [gap["id"], ch["id"]]}
    a = (await teacher_a.post(f"/api/lessons/{les['id']}/assignments", json=body)).json()
    assert a["tasks"] == 2
    view = (await c.get(f"/api/my/assignments/{a['id']}")).json()
    shown = [b["id"] for p in view["pages"] for b in p["blocks"]]
    # the lesson's page with its text and the picked gap, then the homework's page; no page 2
    assert shown == [text["id"], gap["id"], ch["id"]] and other["id"] not in shown
    assert on_p2["id"] not in shown and len(view["pages"]) == 2
    r = await c.put(
        f"/api/my/assignments/{a['id']}/answers",
        json={"block_id": other["id"], "value": {"items": {"q1": [0]}}},
    )
    assert r.status_code == 404  # not a task of this homework

    # only tasks of this lesson or its homework, only for a homework, only the owner's lesson
    bad = {**body, "block_ids": [text["id"]]}
    assert (await teacher_a.post(f"/api/lessons/{les['id']}/assignments", json=bad)).status_code == 422
    alien, *_ = await course_with_homework(teacher_b)
    alien_lesson = (await teacher_b.get(f"/api/courses/{alien['id']}")).json()["units"][0]["lessons"][0]
    alien_block = (await teacher_b.get(f"/api/lessons/{alien_lesson['id']}")).json()["pages"][0]["blocks"][1]
    bad = {**body, "block_ids": [alien_block["id"]]}
    assert (await teacher_a.post(f"/api/lessons/{les['id']}/assignments", json=bad)).status_code == 422
    live = {**body, "mode": "lesson"}
    assert (await teacher_a.post(f"/api/lessons/{les['id']}/assignments", json=live)).status_code == 422
    assert (await teacher_b.post(f"/api/lessons/{les['id']}/assignments", json=body)).status_code == 404
    # teacher B does not see teacher A's homework in the panel
    assert (await teacher_b.get(f"/api/live/{a['id']}/snapshot")).status_code == 404
    _ = hw_lesson


def test_wrong_and_not_attempted_are_counted_apart():
    gap = Block(
        type="gap_fill",
        content={"text": "[[1]] [[2]] [[3]]", "mode": "input"},
        answer_key={"gaps": {"1": ["a"], "2": ["b"], "3": ["c"]}},
    )
    o = Outcome()
    add_block(o, gap, {"gaps": {"1": "a", "2": "x", "3": "  "}})
    assert (o.right, o.wrong, o.blank) == (1, 1, 1)
    add_block(o, gap, None)
    add_block(o, Block(type="writing", content={}, answer_key={}), {"text": " "})
    add_block(o, Block(type="writing", content={}, answer_key={}), {"text": "Dear Tom"})
    assert (o.right, o.wrong, o.blank) == (1, 1, 5)


async def test_unfinished_homework_can_be_handed_in_by_choice(master, teacher_a, teacher_b):
    _, les, _, _, gap, ch = await course_with_homework(teacher_a)
    s, c = await student_with_access(master, teacher_a)
    body = {"mode": "homework", "student_id": s["id"], "block_ids": [gap["id"], ch["id"]]}
    hw = (await teacher_a.post(f"/api/lessons/{les['id']}/assignments", json=body)).json()
    url = f"/api/my/assignments/{hw['id']}"
    await c.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "wrong"}}})
    assert (await c.post(f"{url}/submit", json={})).json()["detail"] == "not_complete:1"
    r = await c.post(f"{url}/submit", json={"unfinished": True})
    assert r.status_code == 200 and (r.json()["score"], r.json()["max_score"]) == (0, 2)

    want = {"right": 0, "wrong": 1, "blank": 1}
    res = (await teacher_a.get(f"/api/assignments/{hw['id']}/results")).json()
    assert res[0]["outcome"] == want
    bell = (await teacher_a.get("/api/handins")).json()["items"]
    assert next(x for x in bell if x["assignment_id"] == hw["id"])["outcome"] == want
    recent = (await teacher_a.get("/api/dashboard")).json()["recent"]
    assert next(x for x in recent if x["assignment_id"] == hw["id"])["outcome"] == want
    stats = (await teacher_a.get(f"/api/stats/students/{s['id']}")).json()
    assert stats["works"][0]["outcome"] == want
    assert (stats["summary"]["items_wrong"], stats["summary"]["items_blank"]) == (1, 1)
    assert (await teacher_b.get(f"/api/assignments/{hw['id']}/results")).status_code == 404
    await c.aclose()

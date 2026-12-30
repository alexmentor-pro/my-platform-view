"""Audioscripts the teacher can hide, and highlighted explanations of the answers in texts."""

from tests.test_live import live_setup
from tests.test_stage3 import CHOICE, make_lesson, student_with_access

SCRIPT = {
    "type": "text",
    "content": {"text": "**A:** I was here last term.\n**B:** And did you enjoy it?", "script": True},
    "answer_key": {"highlights": [
        {"quote": "I was here last term", "note": "Task 1, 2 — TRUE: she studied here before."},
        {"quote": "", "note": "Task 1, 7 — NOT GIVEN: nothing is said about her teacher."},
    ]},
}


async def test_highlight_must_quote_the_text(teacher_a):
    _, _, page_id = await make_lesson(teacher_a, "Highlights")
    bad = {**SCRIPT, "answer_key": {"highlights": [{"quote": "not in the text", "note": "x"}]}}
    r = await teacher_a.post(f"/api/pages/{page_id}/blocks", json=bad)
    assert r.status_code == 422 and "highlight not found" in r.json()["detail"]
    r = await teacher_a.post(f"/api/pages/{page_id}/blocks", json=SCRIPT)
    assert r.status_code == 201
    assert r.json()["answer_key"]["highlights"][0]["quote"] == "I was here last term"
    # an old text block without a key still validates
    r = await teacher_a.post(f"/api/pages/{page_id}/blocks", json={"type": "text", "content": {"text": "Hi"}})
    assert r.status_code == 201 and r.json()["answer_key"] == {"highlights": []}


async def _homework(master, teacher, hide: bool):
    _, lesson_id, page_id = await make_lesson(teacher, "Script homework")
    txt = (await teacher.post(f"/api/pages/{page_id}/blocks", json=SCRIPT)).json()
    ch = (await teacher.post(f"/api/pages/{page_id}/blocks", json=CHOICE)).json()
    s, c = await student_with_access(master, teacher)
    a = (await teacher.post(f"/api/lessons/{lesson_id}/assignments",
                            json={"student_id": s["id"], "mode": "homework", "hide_scripts": hide})).json()
    return a, txt, ch, c


def _block(view: dict, bid: int) -> dict:
    return next(b for p in view["pages"] for b in p["blocks"] if b["id"] == bid)


async def test_hidden_script_opens_with_the_results(master, teacher_a):
    a, txt, ch, c = await _homework(master, teacher_a, hide=True)
    assert a["hide_scripts"] is True
    url = f"/api/my/assignments/{a['id']}"
    view = (await c.get(url)).json()
    hidden = _block(view, txt["id"])["content"]
    assert hidden["hidden"] is True and hidden["text"] == ""  # the script never reaches the browser
    assert "last term" not in str(view) and view["results"] == {}
    await c.put(f"{url}/answers", json={"block_id": ch["id"], "value": {"items": {"q1": [1]}}})
    assert (await c.post(f"{url}/submit")).status_code == 200
    view = (await c.get(url)).json()
    assert "last term" in _block(view, txt["id"])["content"]["text"]
    notes = view["results"][str(txt["id"])]["solution"]["highlights"]
    assert [n["quote"] for n in notes] == ["I was here last term", ""]
    await c.aclose()


async def test_visible_script_keeps_explanations_until_results(master, teacher_a):
    a, txt, _, c = await _homework(master, teacher_a, hide=False)
    view = (await c.get(f"/api/my/assignments/{a['id']}")).json()
    assert "last term" in _block(view, txt["id"])["content"]["text"]
    assert "Task 1, 2" not in str(view)  # explanations are part of the key
    await c.aclose()


async def test_live_teacher_shows_and_hides_scripts(master, teacher_a):
    a, gap, _, (_, c1), (_, c2) = await live_setup(master, teacher_a)
    lesson_id = a["lesson_id"]
    page_id = (await teacher_a.get(f"/api/lessons/{lesson_id}")).json()["pages"][0]["id"]
    txt = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=SCRIPT)).json()
    url = f"/api/my/assignments/{a['id']}"
    snap = (await teacher_a.get(f"/api/live/{a['id']}/snapshot")).json()
    # a live lesson starts with audioscripts hidden (18.12.2026): shown after listening
    assert snap["has_scripts"] is True and snap["hide_scripts"] is True
    assert _block((await c1.get(url)).json(), txt["id"])["content"].get("hidden") is True
    show = {"action": "scripts", "on": False}
    st = (await teacher_a.post(f"/api/live/{a['id']}/control", json=show)).json()
    assert st["scripts_hidden"] is False
    assert "last term" in _block((await c1.get(url)).json(), txt["id"])["content"]["text"]

    # the teacher marks a place in the shown script (selected in the shown text: no ** markers);
    # the same quote again removes it; a quote that is not in the text is refused
    mark = {"action": "mark", "mark": {"block_id": txt["id"], "quote": "here last term"}}
    st = (await teacher_a.post(f"/api/live/{a['id']}/control", json=mark)).json()
    assert st["marks"] == {str(txt["id"]): ["here last term"]}
    bad = {"action": "mark", "mark": {"block_id": txt["id"], "quote": "not in the script"}}
    assert (await teacher_a.post(f"/api/live/{a['id']}/control", json=bad)).status_code == 422
    st = (await teacher_a.post(f"/api/live/{a['id']}/control", json=mark)).json()
    assert st["marks"] == {}
    shown = {"action": "mark", "mark": {"block_id": txt["id"], "quote": "A: I was"}}  # across **A:**
    assert (await teacher_a.post(f"/api/live/{a['id']}/control", json=shown)).status_code == 200
    await teacher_a.post(f"/api/live/{a['id']}/control", json={"action": "mark", "mark": None})

    st = (await teacher_a.post(f"/api/live/{a['id']}/control", json={"action": "scripts", "on": True})).json()
    assert st["scripts_hidden"] is True
    assert _block((await c1.get(url)).json(), txt["id"])["content"].get("hidden") is True

    # revealing the answers opens the script together with the explanations
    await teacher_a.post(f"/api/live/{a['id']}/control", json={"action": "reveal", "on": True})
    view = (await c1.get(url)).json()
    assert "last term" in _block(view, txt["id"])["content"]["text"]
    assert view["results"][str(txt["id"])]["solution"]["highlights"][0]["quote"] == "I was here last term"
    for c in (c1, c2):
        await c.aclose()


async def test_scripts_control_is_scoped(master, teacher_a, teacher_b):
    a, *_rest, (_, c1), (_, c2) = await live_setup(master, teacher_a)
    r = await teacher_b.post(f"/api/live/{a['id']}/control", json={"action": "scripts", "on": True})
    assert r.status_code == 404
    r = await teacher_b.post(f"/api/live/{a['id']}/control", json={"action": "mark", "mark": None})
    assert r.status_code == 404
    for c in (c1, c2):
        await c.aclose()

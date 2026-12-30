"""Stage 5: live lesson — snapshot, control, events, locking, reveal."""

import asyncio
import contextlib
import itertools

from app.live.bus import class_channel, get_bus, teacher_channel
from app.live.router import for_student, student_joined, student_left, student_message
from tests.test_stage3 import CHOICE, GAP, make_lesson, student_with_access

_n = itertools.count(1)


async def live_setup(master, teacher):
    _, lesson_id, page_id = await make_lesson(teacher, "Live")
    gap = (await teacher.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    ch = (await teacher.post(f"/api/pages/{page_id}/blocks", json=CHOICE)).json()
    s1, c1 = await student_with_access(master, teacher)
    s2, c2 = await student_with_access(master, teacher)
    g = (await teacher.post("/api/groups", json={"name": f"Live {next(_n)}"})).json()
    for s in (s1, s2):
        await teacher.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    a = (
        await teacher.post(
            f"/api/lessons/{lesson_id}/assignments", json={"group_id": g["id"], "mode": "lesson"}
        )
    ).json()
    return a, gap, ch, (s1, c1), (s2, c2)


async def test_snapshot_shows_students_items_and_answers(master, teacher_a):
    a, gap, ch, (s1, c1), (s2, c2) = await live_setup(master, teacher_a)
    await c1.put(
        f"/api/my/assignments/{a['id']}/answers",
        json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}},
    )
    snap = (await teacher_a.get(f"/api/live/{a['id']}/snapshot")).json()
    assert [b["id"] for b in snap["blocks"]] == [gap["id"], ch["id"]]
    assert snap["blocks"][0]["items"] == ["1"] and snap["blocks"][1]["items"] == ["q1"]
    by = {s["id"]: s for s in snap["students"]}
    assert by[s1["id"]]["answers"][str(gap["id"])]["items"] == {"1": True}
    assert by[s2["id"]]["answers"] == {}
    assert snap["state"]["locked"] is False
    for c in (c1, c2):
        await c.aclose()


async def test_answer_is_published_to_teacher_channel(master, teacher_a):
    a, gap, _, (s1, c1), (_, c2) = await live_setup(master, teacher_a)
    got: list[dict] = []

    async def listen():
        async for msg in get_bus().subscribe(teacher_channel(a["id"])):
            got.append(msg)
            return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    await c1.put(
        f"/api/my/assignments/{a['id']}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "go"}}}
    )
    await asyncio.wait_for(task, 2)
    assert got[0]["type"] == "answer" and got[0]["student_id"] == s1["id"]
    assert got[0]["items"] == {"1": False} and got[0]["value"] == {"gaps": {"1": "go"}}
    for c in (c1, c2):
        await c.aclose()


async def test_lock_blocks_saving_and_reveal_shows_solutions(master, teacher_a):
    a, gap, _, (_, c1), (_, c2) = await live_setup(master, teacher_a)
    url = f"/api/my/assignments/{a['id']}"
    st = (await teacher_a.post(f"/api/live/{a['id']}/control", json={"action": "lock", "on": True})).json()
    assert st["locked"] is True
    r = await c1.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "x"}}})
    assert r.status_code == 409 and r.json()["detail"] == "locked"
    assert (await c1.get(url)).json()["live"]["locked"] is True

    await teacher_a.post(f"/api/live/{a['id']}/control", json={"action": "lock", "on": False})
    await c1.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}})
    view = (await c1.get(url)).json()
    assert view["results"] == {} and "went" not in str(view["pages"])  # live lesson: hidden until reveal

    await teacher_a.post(f"/api/live/{a['id']}/control", json={"action": "reveal", "on": True})
    view = (await c1.get(url)).json()
    assert view["results"][str(gap["id"])]["solution"] == {"gaps": {"1": ["went"]}}
    for c in (c1, c2):
        await c.aclose()


async def test_page_timer_spotlight_state(master, teacher_a):
    a, gap, _, (_, c1), (_, c2) = await live_setup(master, teacher_a)
    ctl = f"/api/live/{a['id']}/control"
    assert (await teacher_a.post(ctl, json={"action": "page", "page": 1})).json()["page"] == 1
    st = (await teacher_a.post(ctl, json={"action": "timer", "minutes": 5})).json()
    assert st["timer_end"]
    st = (
        await teacher_a.post(
            ctl,
            json={
                "action": "spotlight",
                "spotlight": {"block_id": gap["id"], "value": {"gaps": {"1": "went"}}},
            },
        )
    ).json()
    assert st["spotlight"]["block_id"] == gap["id"] and st["spotlight"]["label"] == ""
    assert (await c1.get(f"/api/my/assignments/{a['id']}")).json()["live"]["spotlight"]["value"] == {
        "gaps": {"1": "went"}
    }
    bad = await teacher_a.post(ctl, json={"action": "spotlight", "spotlight": {"block_id": 999999}})
    assert bad.status_code == 422
    assert (await teacher_a.post(ctl, json={"action": "timer", "minutes": 0})).json()["timer_end"] is None
    for c in (c1, c2):
        await c.aclose()


async def test_bring_the_class_to_a_task(master, teacher_a, teacher_b):
    """«Все сюда» at a task: the students' page opens and scrolls to it (30.12.2026)."""
    a, gap, _, (_, c1), (_, c2) = await live_setup(master, teacher_a)
    page_id = (await teacher_a.get(f"/api/lessons/{a['lesson_id']}")).json()["pages"][0]["id"]
    text = {"type": "text", "content": {"text": "1 (In pairs) Talk.\n\n2 Listen."}}
    talk = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=text)).json()
    text["content"]["teacher_only"] = True
    note = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=text)).json()
    ctl = f"/api/live/{a['id']}/control"

    async def bring(**where):
        return await teacher_a.post(ctl, json={"action": "page", "page": 0, **where})

    async def seen():
        return (await c1.get(f"/api/my/assignments/{a['id']}")).json()["live"]

    st = (await bring(block_id=talk["id"], line=1)).json()
    assert st["task"] == {"block_id": talk["id"], "line": 1} and st["page"] == 0
    live = await seen()  # also after a reload the student lands on the task
    assert live["task"] == st["task"] and live["page_seq"] == st["page_seq"]
    # the same task once more brings everyone back; only texts have lines
    again = (await bring(block_id=gap["id"], line=3)).json()
    assert again["task"] == {"block_id": gap["id"], "line": None}
    assert again["page_seq"] == st["page_seq"] + 1
    # a task of another page, a note only the teacher sees, a wrong id: refused, the class stays
    for where in ({"block_id": gap["id"], "page": 5}, {"block_id": note["id"]}, {"block_id": 999999}):
        r = await bring(**where)
        assert r.status_code == 422 and r.json()["detail"] == "bad_block"
    assert (await seen())["task"] == again["task"]
    # another teacher cannot move this class; the page button goes to the top of the page
    body = {"action": "page", "page": 0, "block_id": gap["id"]}
    assert (await teacher_b.post(ctl, json=body)).status_code == 404
    assert (await bring()).json()["task"] is None
    for c in (c1, c2):
        await c.aclose()


async def test_live_endpoints_are_scoped(master, teacher_a, teacher_b):
    a, _, _, (_, c1), (_, c2) = await live_setup(master, teacher_a)
    assert (await teacher_b.get(f"/api/live/{a['id']}/snapshot")).status_code == 404
    assert (
        await teacher_b.post(f"/api/live/{a['id']}/control", json={"action": "lock", "on": True})
    ).status_code == 404
    assert (await c1.get(f"/api/live/{a['id']}/snapshot")).status_code == 403
    assert (await master.get(f"/api/live/{a['id']}/snapshot")).status_code == 200
    # homework is not a live lesson: the panel only shows it (10.12.2026), no controls
    _, lesson_id, _ = await make_lesson(teacher_a)
    s, sc = await student_with_access(master, teacher_a)
    hw = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    assert (await teacher_a.get(f"/api/live/{hw['id']}/snapshot")).json()["mode"] == "homework"
    ctl = await teacher_a.post(f"/api/live/{hw['id']}/control", json={"action": "lock", "on": True})
    assert ctl.status_code == 422
    for c in (c1, c2, sc):
        with contextlib.suppress(Exception):
            await c.aclose()


async def _students(teacher, aid) -> dict[int, dict]:
    snap = (await teacher.get(f"/api/live/{aid}/snapshot")).json()
    return {s["id"]: s for s in snap["students"]}


async def test_page_reports_reach_teacher_and_snapshot(master, teacher_a):
    a, _, _, (s1, c1), (s2, c2) = await live_setup(master, teacher_a)
    aid, sid = a["id"], s1["id"]
    got: list[dict] = []

    async def listen():
        async for msg in get_bus().subscribe(teacher_channel(aid)):
            got.append(msg)
            if msg["type"] == "page":
                return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    await student_joined(aid, sid, "tab1")
    for junk in (
        "{bad",
        '{"type":"page","page":-1}',
        '{"type":"page","page":true}',
        '{"type":"x"}',
        "x" * 300,
    ):
        await student_message(aid, sid, "tab1", junk)
    await student_message(aid, sid, "tab1", '{"type": "page", "page": 2}')
    await asyncio.wait_for(task, 2)
    assert [m["type"] for m in got] == ["join", "page"]
    assert got[1] == {"type": "page", "student_id": sid, "page": 2}

    by = await _students(teacher_a, aid)
    assert by[sid]["online"] is True and by[sid]["page"] == 2
    assert by[s2["id"]]["online"] is False and by[s2["id"]]["page"] is None

    # reload: the new socket connects before the old one closes — still online, same page
    await student_joined(aid, sid, "tab2")
    await student_left(aid, sid, "tab1")
    by = await _students(teacher_a, aid)
    assert by[sid]["online"] is True and by[sid]["page"] == 2
    await student_message(aid, sid, "tab2", "ping")
    await student_left(aid, sid, "tab2")
    assert (await _students(teacher_a, aid))[sid]["online"] is False
    # a socket that stayed open announces itself again on its next ping
    await student_message(aid, sid, "tab3", "ping")
    assert (await _students(teacher_a, aid))[sid]["online"] is True
    await student_left(aid, sid, "tab3")
    for c in (c1, c2):
        await c.aclose()


async def test_hint_reaches_only_that_student(master, teacher_a, teacher_b):
    a, gap, _, (s1, c1), (s2, c2) = await live_setup(master, teacher_a)
    aid = a["id"]
    url = f"/api/live/{aid}/hint"
    got: list[dict] = []

    async def listen():
        async for msg in get_bus().subscribe(class_channel(aid)):
            got.append(msg)
            return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    await student_joined(aid, s1["id"], "tab")
    r = await teacher_a.post(
        url, json={"student_id": s1["id"], "text": "  Check the tense  ", "block_id": gap["id"]}
    )
    assert r.status_code == 200 and r.json() == {"online": True}
    await asyncio.wait_for(task, 2)
    m = got[0]
    assert (m["type"], m["to"], m["text"], m["block_id"], m["page"]) == (
        "hint",
        s1["id"],
        "Check the tense",
        gap["id"],
        0,
    )
    assert for_student(m, s1["id"]) and not for_student(m, s2["id"])
    assert for_student({"type": "state"}, s2["id"])
    # an offline student: accepted, but the teacher is told it will not be seen
    assert (await teacher_a.post(url, json={"student_id": s2["id"], "text": "hi"})).json() == {
        "online": False
    }

    assert (await teacher_b.post(url, json={"student_id": s1["id"], "text": "hi"})).status_code == 404
    outsider, oc = await student_with_access(master, teacher_a)
    assert (await teacher_a.post(url, json={"student_id": outsider["id"], "text": "hi"})).status_code == 404
    assert (await teacher_a.post(url, json={"student_id": s1["id"], "text": "   "})).status_code == 422
    bad = await teacher_a.post(url, json={"student_id": s1["id"], "text": "hi", "block_id": 999999})
    assert bad.status_code == 422
    assert (await c1.post(url, json={"student_id": s1["id"], "text": "hi"})).status_code == 403
    await student_left(aid, s1["id"], "tab")
    for c in (c1, c2, oc):
        with contextlib.suppress(Exception):
            await c.aclose()

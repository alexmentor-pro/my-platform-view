"""06.12.2026: a lesson's own homework on the live lesson, the task above the answers,
moving one student / everyone, and a schedule made of picked weekdays up to a date."""

import asyncio
import contextlib
import itertools
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.content.homework import pairs_by_title
from app.core.db import get_db
from app.live.bus import class_channel, get_bus, teacher_channel
from app.live.router import for_student, student_joined, student_left
from app.models import Attempt
from tests.test_stage3 import CHOICE, GAP, student_with_access

_n = itertools.count(1)
TEXT = {"type": "text", "content": {"text": "Read the text about Paris."}}


def test_pairs_by_title_links_lesson_n_to_homework_n_of_one_unit():
    rows = [
        (1, 10, "Lesson 1"),
        (2, 10, "Lesson 2"),
        (3, 10, "Homework 1"),
        (4, 10, "homework 2 "),
        (5, 11, "Homework 3"),  # another unit
        (6, 11, "Lesson 3"),
        (7, 11, "Lesson 01. Say, tell, speak or talk?"),  # not «Lesson N» alone
    ]
    assert pairs_by_title(rows) == {1: 3, 2: 4, 6: 5}


async def course_with_homework(staff):
    """A course: Unit 1 with «Lesson 1» (text + gap) and «Homework 1» (choice), linked."""
    c = (await staff.post("/api/courses", json={"title": f"ЕГЭ {next(_n)}", "exam_code": "ege"})).json()
    u = (await staff.post(f"/api/courses/{c['id']}/units", json={"title": "Unit 1"})).json()
    les = (await staff.post(f"/api/units/{u['id']}/lessons", json={"title": "Lesson 1"})).json()
    hw = (await staff.post(f"/api/units/{u['id']}/lessons", json={"title": "Homework 1"})).json()
    lp = (await staff.get(f"/api/lessons/{les['id']}")).json()["pages"][0]["id"]
    hp = (await staff.get(f"/api/lessons/{hw['id']}")).json()["pages"][0]["id"]
    text = (await staff.post(f"/api/pages/{lp}/blocks", json=TEXT)).json()
    gap = (await staff.post(f"/api/pages/{lp}/blocks", json=GAP)).json()
    ch = (await staff.post(f"/api/pages/{hp}/blocks", json=CHOICE)).json()
    r = await staff.patch(f"/api/lessons/{les['id']}", json={"homework_id": hw["id"]})
    assert r.status_code == 200 and r.json()["homework_id"] == hw["id"]
    return c, les, hw, text, gap, ch


async def group_of(master, staff, n=2):
    pairs = [await student_with_access(master, staff) for _ in range(n)]
    g = (await staff.post("/api/groups", json={"name": f"G{next(_n)}"})).json()
    for s, _ in pairs:
        await staff.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    return g, pairs


async def test_homework_link_rules_and_course_copy(master, teacher_a):
    c, les, hw, *_ = await course_with_homework(master)
    other, *_ = await course_with_homework(master)
    other_lesson = (await master.get(f"/api/courses/{other['id']}")).json()["units"][0]["lessons"][0]
    bad = await master.patch(f"/api/lessons/{les['id']}", json={"homework_id": other_lesson["id"]})
    assert bad.status_code == 422  # only a lesson of the same course
    assert (
        await master.patch(f"/api/lessons/{les['id']}", json={"homework_id": les["id"]})
    ).status_code == 422
    units = (await master.get(f"/api/courses/{c['id']}")).json()["units"]
    assert units[0]["lessons"][0]["homework_id"] == hw["id"]

    await master.patch(f"/api/courses/{c['id']}", json={"in_library": True})
    copy = (await teacher_a.post(f"/api/courses/{c['id']}/copy", json={})).json()
    lessons = (await teacher_a.get(f"/api/courses/{copy['id']}")).json()["units"][0]["lessons"]
    by_title = {x["title"]: x for x in lessons}
    assert by_title["Lesson 1"]["homework_id"] == by_title["Homework 1"]["id"] != hw["id"]

    r = await master.patch(f"/api/lessons/{les['id']}", json={"homework_id": None})
    assert r.json()["homework_id"] is None


async def test_live_lesson_shows_homework_pages_and_the_task(master, teacher_a):
    _, les, hw, text, gap, ch = await course_with_homework(teacher_a)
    g, [(s1, c1), (s2, c2)] = await group_of(master, teacher_a)
    a = (
        await teacher_a.post(
            f"/api/lessons/{les['id']}/assignments", json={"group_id": g["id"], "mode": "lesson"}
        )
    ).json()

    snap = (await teacher_a.get(f"/api/live/{a['id']}/snapshot")).json()
    assert snap["pages"][1].startswith("ДЗ · ") and snap["homework_from"] == 1
    assert [b["id"] for b in snap["blocks"]] == [gap["id"], ch["id"]]
    assert [(b["id"], b["page_index"]) for b in snap["extra_blocks"]] == [(text["id"], 0)]
    assert len(snap["layouts"]) == 2

    url = f"/api/my/assignments/{a['id']}"
    view = (await c1.get(url)).json()
    assert [p["title"][:5] for p in view["pages"]][1] == "ДЗ · "
    assert ch["id"] in [b["id"] for p in view["pages"] for b in p["blocks"]]
    # a homework task answered on the live lesson reaches the teacher
    r = await c1.put(f"{url}/answers", json={"block_id": ch["id"], "value": {"items": {"q1": [1]}}})
    assert r.status_code == 204
    snap = (await teacher_a.get(f"/api/live/{a['id']}/snapshot")).json()
    by = {s["id"]: s for s in snap["students"]}
    assert by[s1["id"]]["answers"][str(ch["id"])]["items"] == {"q1": True}

    # Handing in one task reveals only that student's task, even after reopening.
    final = {"block_id": gap["id"], "value": {"gaps": {"1": "went"}}, "hand_in": True}
    replies = await asyncio.gather(*(c2.put(f"{url}/answers", json=final) for _ in range(2)))
    assert [r.status_code for r in replies] == [204, 204]
    view = (await c2.get(url)).json()
    assert not view["submitted"] and view["submitted_blocks"] == [gap["id"]]
    assert set(view["results"]) == {str(gap["id"])}
    assert view["results"][str(gap["id"])]["solution"]["gaps"]["1"] == ["went"]
    assert (await c1.get(url)).json()["results"] == {}
    assert (await c2.post(f"{url}/submit")).status_code == 409
    draft = {"block_id": gap["id"], "value": {"gaps": {"1": "go"}}}
    assert (await c2.put(f"{url}/answers", json=draft)).status_code == 409
    assert (await c1.put(f"{url}/answers", json=draft)).status_code == 204
    assert (await c2.put(f"{url}/answers", json={"block_id": ch["id"], "value": {}})).status_code == 204
    res = {x["student_id"]: x for x in (await teacher_a.get(f"/api/assignments/{a['id']}/results")).json()}
    assert (res[s2["id"]]["score"], res[s2["id"]]["max_score"]) == (1, 1)

    # a homework assignment of the same lesson shows only its own pages
    h = (
        await teacher_a.post(
            f"/api/lessons/{les['id']}/assignments", json={"group_id": g["id"], "mode": "homework"}
        )
    ).json()
    assert len((await c1.get(f"/api/my/assignments/{h['id']}")).json()["pages"]) == 1
    for c in (c1, c2):
        await c.aclose()


async def test_resume_legacy_live_hand_in(master, teacher_a):
    _, lesson, _, _, gap, choice = await course_with_homework(teacher_a)
    student, client = await student_with_access(master, teacher_a)
    assignment = await teacher_a.post(
        f"/api/lessons/{lesson['id']}/assignments", json={"student_id": student["id"], "mode": "lesson"}
    )
    aid = assignment.json()["id"]
    url = f"/api/my/assignments/{aid}"
    saved = {"gaps": {"1": "went"}}
    await client.put(f"{url}/answers", json={"block_id": gap["id"], "value": saved})
    async for db in get_db():
        attempt = await db.scalar(select(Attempt).where(Attempt.assignment_id == aid))
        attempt.submitted_at = datetime.now(UTC)
        attempt.score = attempt.max_score = 1
        await db.commit()
    view = (await client.get(url)).json()
    assert not view["submitted"] and view["answers"][str(gap["id"])] == saved
    final = {"block_id": choice["id"], "value": {"items": {"q1": [1]}}, "hand_in": True}
    assert (await client.put(f"{url}/answers", json=final)).status_code == 204
    view = (await client.get(url)).json()
    assert view["submitted_blocks"] == [choice["id"]] and view["answers"][str(gap["id"])] == saved
    await client.aclose()


async def test_homework_gets_what_was_done_on_the_live_lesson(master, teacher_a):
    _, les, hw, _, _, ch = await course_with_homework(teacher_a)
    g, [(s1, c1), (s2, c2)] = await group_of(master, teacher_a)
    live = (
        await teacher_a.post(
            f"/api/lessons/{les['id']}/assignments", json={"group_id": g["id"], "mode": "lesson"}
        )
    ).json()
    await c1.put(
        f"/api/my/assignments/{live['id']}/answers",
        json={"block_id": ch["id"], "value": {"items": {"q1": [0]}}},
    )
    home = (
        await teacher_a.post(
            f"/api/lessons/{hw['id']}/assignments", json={"group_id": g["id"], "mode": "homework"}
        )
    ).json()
    url = f"/api/my/assignments/{home['id']}"
    assert (await c1.get(url)).json()["answers"] == {str(ch["id"]): {"items": {"q1": [0]}}}
    assert (await c2.get(url)).json()["answers"] == {}  # did nothing on the lesson

    # the student's own change in the homework is kept, not overwritten again
    await c1.put(f"{url}/answers", json={"block_id": ch["id"], "value": {"items": {"q1": [1]}}})
    assert (await c1.get(url)).json()["answers"] == {str(ch["id"]): {"items": {"q1": [1]}}}
    r = (await c1.post(f"{url}/submit")).json()
    assert r["score"] == 1
    home_list = (await c1.get("/api/my/home")).json()["assignments"]
    assert {x["id"]: x["status"] for x in home_list}[home["id"]] == "submitted"
    for c in (c1, c2):
        await c.aclose()


async def test_move_one_student_and_everyone(master, teacher_a, teacher_b):
    _, les, _, _, gap, ch = await course_with_homework(teacher_a)
    g, [(s1, c1), (s2, c2)] = await group_of(master, teacher_a)
    a = (
        await teacher_a.post(
            f"/api/lessons/{les['id']}/assignments", json={"group_id": g["id"], "mode": "lesson"}
        )
    ).json()
    aid = a["id"]
    ctl = f"/api/live/{aid}/control"
    one = (await teacher_a.post(ctl, json={"action": "page", "page": 0})).json()
    again = (await teacher_a.post(ctl, json={"action": "page", "page": 0})).json()
    assert again["page_seq"] == one["page_seq"] + 1  # pressing the same page brings everyone back

    got: list[dict] = []

    async def listen():
        async for msg in get_bus().subscribe(class_channel(aid)):
            got.append(msg)
            return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    await student_joined(aid, s1["id"], "tab")
    url = f"/api/live/{aid}/goto"
    r = await teacher_a.post(url, json={"student_id": s1["id"], "page": 1, "block_id": ch["id"]})
    assert r.status_code == 200 and r.json() == {"online": True}
    await asyncio.wait_for(task, 2)
    m = got[0]
    assert (m["type"], m["to"], m["page"], m["block_id"]) == ("goto", s1["id"], 1, ch["id"])
    assert for_student(m, s1["id"]) and not for_student(m, s2["id"])

    assert (await teacher_a.post(url, json={"student_id": s1["id"], "page": 5})).status_code == 422
    bad = await teacher_a.post(url, json={"student_id": s1["id"], "page": 1, "block_id": gap["id"]})
    assert bad.status_code == 422  # that task is on another page
    assert (await teacher_b.post(url, json={"student_id": s1["id"], "page": 0})).status_code == 404
    assert (await c1.post(url, json={"student_id": s1["id"], "page": 0})).status_code == 403
    await student_left(aid, s1["id"], "tab")
    for c in (c1, c2):
        with contextlib.suppress(Exception):
            await c.aclose()


async def test_schedule_from_picked_days_and_lesson_per_class(master, teacher_a, teacher_b):
    _, les, hw, *_ = await course_with_homework(teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": f"Monday {next(_n)}"})).json()
    first = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    starts = [first + timedelta(weeks=i) for i in range(10)] + [first + timedelta(days=2)]
    r = await teacher_a.post(
        "/api/schedule",
        json={"group_id": g["id"], "starts": [t.isoformat() for t in starts], "minutes": 90},
    )
    assert r.status_code == 201
    slots = r.json()
    assert len(slots) == 11 and len({s["series"] for s in slots}) == 1 and slots[0]["minutes"] == 90
    assert slots[0]["lesson_id"] is None

    # a lesson is tied to one class, not to the series
    s0 = slots[0]
    r = await teacher_a.patch(f"/api/schedule/{s0['id']}", json={"lesson_id": les["id"]})
    assert r.json()["lesson_title"] == "Lesson 1"
    assert (await teacher_a.post(f"/api/schedule/{s0['id']}/start")).json()["assignment_id"]
    r = await teacher_a.patch(f"/api/schedule/{s0['id']}", json={"lesson_id": hw["id"]})
    assert r.json()["assignment_id"] is None  # another lesson: «Начать урок» starts it anew
    listed = (
        await teacher_a.get("/api/schedule", params={"end": (first + timedelta(weeks=11)).isoformat()})
    ).json()
    mine = [x for x in listed if x["group_id"] == g["id"]]
    assert sum(1 for x in mine if x["lesson_id"]) == 1

    assert (await teacher_a.post("/api/schedule", json={"group_id": g["id"]})).status_code == 422
    too_many = [(first + timedelta(days=i)).isoformat() for i in range(201)]
    r = await teacher_a.post("/api/schedule", json={"group_id": g["id"], "starts": too_many})
    assert r.status_code == 422
    r = await teacher_b.post("/api/schedule", json={"group_id": g["id"], "starts": [first.isoformat()]})
    assert r.status_code == 404


async def test_end_lesson_closes_answers_and_leaves_the_dashboard(master, teacher_a, teacher_b):
    _, les, _, _, gap, _ = await course_with_homework(teacher_a)
    g, [(s1, c1)] = await group_of(master, teacher_a, n=1)
    start = (datetime.now(UTC) + timedelta(minutes=5)).replace(microsecond=0)
    slot = (
        await teacher_a.post(
            "/api/schedule", json={"group_id": g["id"], "starts": [start.isoformat()], "lesson_id": les["id"]}
        )
    ).json()[0]
    aid = (await teacher_a.post(f"/api/schedule/{slot['id']}/start")).json()["assignment_id"]

    def live_ids(d):
        return [x["assignment_id"] for x in d["open_live"]]

    assert aid in live_ids((await teacher_a.get("/api/dashboard")).json())
    url = f"/api/my/assignments/{aid}"
    save = {"block_id": gap["id"], "value": {"gaps": {"1": "went"}}}

    assert (await teacher_b.post(f"/api/live/{aid}/end", json={})).status_code == 404
    st = (await teacher_a.post(f"/api/live/{aid}/end", json={})).json()
    assert st["ended"] is True and st["locked"] is True
    assert aid not in live_ids((await teacher_a.get("/api/dashboard")).json())
    assert (await c1.put(f"{url}/answers", json=save)).status_code == 409
    assert (await c1.get(url)).json()["live"]["ended"] is True
    assert (await teacher_a.get(f"/api/live/{aid}/snapshot")).json()["ended"] is True

    # the bus forgot its state (Redis restart): the lesson stays finished
    await get_bus().set_state(f"live:{aid}:state", {})
    assert (await c1.put(f"{url}/answers", json=save)).status_code == 409

    # «Начать урок» again: the same lesson goes on
    assert (await teacher_a.post(f"/api/schedule/{slot['id']}/start")).json()["assignment_id"] == aid
    assert (await c1.put(f"{url}/answers", json=save)).status_code == 204
    assert aid in live_ids((await teacher_a.get("/api/dashboard")).json())
    st = (await teacher_a.post(f"/api/live/{aid}/end", json={"on": False})).json()
    assert st["ended"] is False
    await c1.aclose()


async def test_time_never_ends_a_class_only_the_teacher_does(master, teacher_a, teacher_b):
    """08.12.2026: a class past its time stays on the schedule and both home pages until ended by hand."""
    _, les, _, _, _, _ = await course_with_homework(teacher_a)
    g, [(s1, c1)] = await group_of(master, teacher_a, n=1)
    long_ago = (datetime.now(UTC) - timedelta(days=3)).replace(microsecond=0)
    plain, with_lesson = (
        await teacher_a.post("/api/schedule", json={"group_id": g["id"], "starts": [long_ago.isoformat()]})
    ).json()[0], (
        await teacher_a.post(
            "/api/schedule",
            json={
                "group_id": g["id"],
                "starts": [(long_ago + timedelta(hours=1)).isoformat()],
                "lesson_id": les["id"],
            },
        )
    ).json()[0]
    ids = {plain["id"], with_lesson["id"]}

    def has(rows, *want):
        got = {x["id"] for x in rows}
        return all(w in got for w in want)

    # the schedule from today, the teacher's home, the student's home: both past classes are there
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    assert has((await teacher_a.get("/api/schedule", params={"start": today})).json(), *ids)
    assert has((await teacher_a.get("/api/dashboard")).json()["upcoming"], *ids)
    assert has((await c1.get("/api/my/schedule")).json(), *ids)

    # a class without a live lesson: «закончить» in the schedule; another teacher cannot
    assert (await teacher_b.post(f"/api/schedule/{plain['id']}/end", json={})).status_code == 404
    assert (await teacher_a.post(f"/api/schedule/{plain['id']}/end", json={})).json()["ended"] is True
    assert not has((await teacher_a.get("/api/schedule", params={"start": today})).json(), plain["id"])
    assert not has((await teacher_a.get("/api/dashboard")).json()["upcoming"], plain["id"])
    assert not has((await c1.get("/api/my/schedule")).json(), plain["id"])
    # ...and back
    back = await teacher_a.post(f"/api/schedule/{plain['id']}/end", json={"on": False})
    assert back.json()["ended"] is False
    assert has((await c1.get("/api/my/schedule")).json(), plain["id"])

    # a live lesson started days later is still on the home page; «Закончить урок» ends the class too
    aid = (await teacher_a.post(f"/api/schedule/{with_lesson['id']}/start")).json()["assignment_id"]
    assert aid in [x["assignment_id"] for x in (await teacher_a.get("/api/dashboard")).json()["open_live"]]
    await teacher_a.post(f"/api/live/{aid}/end", json={})
    rows = (await teacher_a.get("/api/schedule", params={"start": long_ago.isoformat()})).json()
    assert next(x for x in rows if x["id"] == with_lesson["id"])["ended"] is True
    assert not has((await teacher_a.get("/api/dashboard")).json()["upcoming"], with_lesson["id"])
    # «Начать урок» again: the class is on again
    await teacher_a.post(f"/api/schedule/{with_lesson['id']}/start")
    assert has((await teacher_a.get("/api/dashboard")).json()["upcoming"], with_lesson["id"])
    await c1.aclose()


async def test_teacher_sees_which_tasks_are_handed_in(master, teacher_a):
    """README 5.33: per task and student, live and after a reload."""
    _, les, _, _, gap, ch = await course_with_homework(teacher_a)
    s, c = await student_with_access(master, teacher_a)
    make = f"/api/lessons/{les['id']}/assignments"
    a = (await teacher_a.post(make, json={"student_id": s["id"], "mode": "lesson"})).json()
    got: list[dict] = []

    async def listen():
        async for msg in get_bus().subscribe(teacher_channel(a["id"])):
            got.append(msg)
            if len(got) == 2:
                return

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    url = f"/api/my/assignments/{a['id']}/answers"
    body = {"block_id": gap["id"], "value": {"gaps": {"1": "went"}}}
    await c.put(url, json=body)
    await c.put(url, json={**body, "hand_in": True})
    await c.put(url, json={"block_id": ch["id"], "value": {"items": {"q1": [1]}}})
    await asyncio.wait_for(task, 2)
    assert [m["submitted"] for m in got] == [False, True]

    async def flags(aid):
        snap = (await teacher_a.get(f"/api/live/{aid}/snapshot")).json()
        return {int(k): v["submitted"] for k, v in snap["students"][0]["answers"].items()}

    assert await flags(a["id"]) == {gap["id"]: True, ch["id"]: False}  # answered ≠ handed in

    # a homework is handed in whole: every task of it at once
    hw = (await teacher_a.post(make, json={"student_id": s["id"], "mode": "homework"})).json()
    home = f"/api/my/assignments/{hw['id']}"
    await c.put(f"{home}/answers", json=body)
    assert (await flags(hw["id"]))[gap["id"]] is False
    assert (await c.post(f"{home}/submit")).status_code == 200
    assert all((await flags(hw["id"])).values())
    await c.aclose()

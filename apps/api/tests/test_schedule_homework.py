"""Schedule (13.12.2026): homework due by each class, and past weeks without the open old classes."""

from datetime import UTC, datetime, timedelta

from tests.test_stage3 import GAP, make_lesson, student_with_access


async def test_homework_sits_at_the_class_it_is_due_for(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    other, oc = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": "HW by class"})).json()
    for st in (s, other):
        await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": st["id"]})
    _, lesson_id, page_id = await make_lesson(teacher_a)
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()

    base = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0)
    slots = (
        await teacher_a.post(
            "/api/schedule", json={"group_id": g["id"], "starts_at": base.isoformat(), "repeat_weeks": 1}
        )
    ).json()
    first, second = slots
    # due two days before the second class → belongs to the second; due long ago → to none of these
    hw = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"group_id": g["id"], "mode": "homework", "due_at": (base + timedelta(days=5)).isoformat()},
        )
    ).json()
    old = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"group_id": g["id"], "mode": "homework", "due_at": (base - timedelta(days=30)).isoformat()},
        )
    ).json()
    await sc.put(
        f"/api/my/assignments/{hw['id']}/answers",
        json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}},
    )
    await sc.post(f"/api/my/assignments/{hw['id']}/submit")

    params = {
        "start": (base - timedelta(days=1)).isoformat(),
        "end": (base + timedelta(days=10)).isoformat(),
        "exact": "true",
    }
    got = {x["id"]: x for x in (await teacher_a.get("/api/schedule", params=params)).json()}
    assert [h["assignment_id"] for h in got[second["id"]]["homework"]] == [hw["id"]]
    h = got[second["id"]]["homework"][0]
    assert h["submitted"] == 1 and h["total"] == 2
    # the first class has no earlier class of this group: everything given before it counts there
    assert [h["assignment_id"] for h in got[first["id"]]["homework"]] == [old["id"]]

    # the dashboard shows the same; another teacher sees nothing of it
    up = {x["id"]: x for x in (await teacher_a.get("/api/dashboard")).json()["upcoming"]}
    assert [h["assignment_id"] for h in up[first["id"]]["homework"]] == [old["id"]]  # 7 days ahead
    assert all(x["id"] not in got for x in (await teacher_b.get("/api/schedule", params=params)).json())
    await sc.aclose()
    await oc.aclose()


async def test_exact_period_leaves_out_open_old_classes(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    past = (datetime.now(UTC) - timedelta(days=20)).replace(microsecond=0)
    old = (
        await teacher_a.post("/api/schedule", json={"student_id": s["id"], "starts_at": past.isoformat()})
    ).json()[0]
    week = {
        "start": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        "end": (datetime.now(UTC) + timedelta(days=6)).isoformat(),
    }
    # the current week: an old class nobody ended comes along
    assert any(x["id"] == old["id"] for x in (await teacher_a.get("/api/schedule", params=week)).json())
    # looking at exactly this week (or back at another one): only that period
    assert all(
        x["id"] != old["id"]
        for x in (await teacher_a.get("/api/schedule", params={**week, "exact": "true"})).json()
    )
    back = {
        "start": (past - timedelta(days=1)).isoformat(),
        "end": (past + timedelta(days=1)).isoformat(),
        "exact": "true",
    }
    assert [
        x["id"]
        for x in (await teacher_a.get("/api/schedule", params=back)).json()
        if x["student_id"] == s["id"]
    ] == [old["id"]]
    await sc.aclose()


async def test_change_deadline_and_delete_a_homework(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    _, lesson_id, _ = await make_lesson(teacher_a)
    due = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
    a = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"student_id": s["id"], "mode": "homework", "due_at": due.isoformat()},
        )
    ).json()
    later = due + timedelta(days=3)
    assert (
        await teacher_b.patch(f"/api/assignments/{a['id']}", json={"due_at": later.isoformat()})
    ).status_code == 404
    r = await teacher_a.patch(f"/api/assignments/{a['id']}", json={"due_at": later.isoformat()})
    assert r.status_code == 200 and r.json()["due_at"].startswith(later.isoformat()[:16])
    assert (await teacher_a.patch(f"/api/assignments/{a['id']}", json={"due_at": None})).json()[
        "due_at"
    ] is None
    assert (await sc.patch(f"/api/assignments/{a['id']}", json={"due_at": None})).status_code in (401, 403)
    assert (await teacher_b.delete(f"/api/assignments/{a['id']}")).status_code == 404
    assert (await teacher_a.delete(f"/api/assignments/{a['id']}")).status_code == 204
    assert (await sc.get(f"/api/my/assignments/{a['id']}")).status_code == 404
    await sc.aclose()


async def test_due_on_the_class_day_and_the_homework_list(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": "Due same day"})).json()
    await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    _, lesson_id, _ = await make_lesson(teacher_a)
    # classes at 19:30 Moscow (16:30 UTC) a week apart, the first one 2 days ahead
    day = (datetime.now(UTC) + timedelta(days=2)).replace(hour=16, minute=30, second=0, microsecond=0)
    first, second = (
        await teacher_a.post(
            "/api/schedule", json={"group_id": g["id"], "starts_at": day.isoformat(), "repeat_weeks": 1}
        )
    ).json()
    # «due» picked as the date of the second class → 23:59 Moscow that day, after the class has ended
    due = (day + timedelta(days=7)).replace(hour=20, minute=59)
    made = []
    for _ in range(2):  # given twice by mistake
        made.append(
            (
                await teacher_a.post(
                    f"/api/lessons/{lesson_id}/assignments",
                    json={"group_id": g["id"], "mode": "homework", "due_at": due.isoformat()},
                )
            ).json()
        )
    params = {
        "start": (day - timedelta(days=1)).isoformat(),
        "end": (day + timedelta(days=9)).isoformat(),
        "exact": "true",
    }
    got = {x["id"]: x for x in (await teacher_a.get("/api/schedule", params=params)).json()}
    assert [h["assignment_id"] for h in got[second["id"]]["homework"]] == [m["id"] for m in made]
    assert got[first["id"]]["homework"] == []

    rows = [r for r in (await teacher_a.get("/api/homework")).json() if r["group_id"] == g["id"]]
    assert [r["assignment_id"] for r in rows] == [m["id"] for m in made]
    assert rows[0]["repeat_of"] is None and rows[1]["repeat_of"] == made[0]["id"]
    assert rows[0]["target"] == "Due same day" and rows[0]["total"] == 1
    assert all(r["group_id"] != g["id"] for r in (await teacher_b.get("/api/homework")).json())
    assert any(r["group_id"] == g["id"] for r in (await master.get("/api/homework")).json())
    assert (await sc.get("/api/homework")).status_code in (401, 403)
    await sc.aclose()


async def test_move_one_class_of_a_series(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    base = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
    first, second = (
        await teacher_a.post(
            "/api/schedule", json={"student_id": s["id"], "starts_at": base.isoformat(), "repeat_weeks": 1}
        )
    ).json()
    new = base + timedelta(days=1, hours=2)
    url = f"/api/schedule/{first['id']}"
    body = {"starts_at": new.isoformat()}

    # neither another teacher nor the student can move it
    assert (await teacher_b.patch(url, json=body)).status_code == 404
    assert (await sc.patch(url, json=body)).status_code == 403
    assert (await teacher_a.patch(url, json={"starts_at": None})).status_code == 422

    r = await teacher_a.patch(url, json=body)
    assert r.status_code == 200, r.text
    assert datetime.fromisoformat(r.json()["starts_at"]) == new and r.json()["series"] == first["series"]

    # the student sees the new time; the next week's class has not moved
    mine = (await sc.get("/api/my/schedule")).json()
    seen = {x["id"]: datetime.fromisoformat(x["starts_at"]) for x in mine}
    assert seen == {first["id"]: new, second["id"]: base + timedelta(weeks=1)}
    log = [x for x in (await master.get("/api/audit")).json() if x["action"] == "slot_moved"]
    assert [x["object_id"] for x in log] == [first["id"]]
    await sc.aclose()

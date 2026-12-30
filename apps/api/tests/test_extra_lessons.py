"""Several lessons in one class (13.12.2026): a scheduled class carries more lessons after its main
one; the live lesson shows all their pages in order, and homework can be picked from any of them."""

from datetime import UTC, datetime, timedelta

from tests.test_stage3 import CHOICE, GAP, make_lesson, student_with_access


async def test_two_lessons_in_one_class(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    _, first, page1 = await make_lesson(teacher_a, "Core Skills Practice")
    _, second, page2 = await make_lesson(teacher_a, "Speaking Debate Cards")
    _, third, page3 = await make_lesson(teacher_a, "Task 4")
    _, foreign, _ = await make_lesson(teacher_b, "Not yours")
    gap = (await teacher_a.post(f"/api/pages/{page1}/blocks", json=GAP)).json()
    choice = (await teacher_a.post(f"/api/pages/{page2}/blocks", json=CHOICE)).json()
    await teacher_a.post(f"/api/pages/{page3}/blocks", json=GAP)

    at = (datetime.now(UTC) + timedelta(hours=1)).replace(microsecond=0).isoformat()
    slot = (
        await teacher_a.post(
            "/api/schedule",
            json={"student_id": s["id"], "starts_at": at, "lesson_id": first, "extra_lesson_ids": [second]},
        )
    ).json()[0]
    assert [x["title"] for x in slot["extra_lessons"]] == ["Speaking Debate Cards"]
    # another teacher's lesson cannot be added
    r = await teacher_a.patch(f"/api/schedule/{slot['id']}", json={"extra_lesson_ids": [second, foreign]})
    assert r.status_code == 404

    aid = (await teacher_a.post(f"/api/schedule/{slot['id']}/start")).json()["assignment_id"]
    view = (await sc.get(f"/api/my/assignments/{aid}")).json()
    assert [p["id"] for p in view["pages"]] == [page1, page2]
    assert view["lesson_title"] == "Core Skills Practice + Speaking Debate Cards"
    snap = (await teacher_a.get(f"/api/live/{aid}/snapshot")).json()
    assert snap["extra_lesson_ids"] == [second] and len(snap["pages"]) == 2

    # an answer in the second lesson's task is saved and checked like any other
    r = await sc.put(
        f"/api/my/assignments/{aid}/answers", json={"block_id": choice["id"], "value": {"items": {"q1": [1]}}}
    )
    assert r.status_code == 204

    # a third section added during the class: the live lesson gets its pages at once
    r = await teacher_a.patch(f"/api/schedule/{slot['id']}", json={"extra_lesson_ids": [second, third]})
    assert [x["id"] for x in r.json()["extra_lessons"]] == [second, third]
    assert [p["id"] for p in (await sc.get(f"/api/my/assignments/{aid}")).json()["pages"]] == [
        page1,
        page2,
        page3,
    ]

    # homework picked from tasks of both lessons
    r = await teacher_a.post(
        f"/api/lessons/{first}/assignments",
        json={
            "student_id": s["id"],
            "mode": "homework",
            "block_ids": [gap["id"], choice["id"]],
            "extra_lesson_ids": [second],
        },
    )
    assert r.status_code == 201, r.text
    hw = (await sc.get(f"/api/my/assignments/{r.json()['id']}")).json()
    assert {b["id"] for p in hw["pages"] for b in p["blocks"]} >= {gap["id"], choice["id"]}
    # without the extra lesson the second lesson's task is not part of the first one
    r = await teacher_a.post(
        f"/api/lessons/{first}/assignments",
        json={"student_id": s["id"], "mode": "homework", "block_ids": [choice["id"]]},
    )
    assert r.status_code == 422

    # another lesson as the main one: extras go with it
    r = await teacher_a.patch(f"/api/schedule/{slot['id']}", json={"lesson_id": None})
    assert r.json()["extra_lessons"] == [] and r.json()["assignment_id"] is None
    await sc.aclose()


async def test_whole_unit_in_one_class(master, teacher_a, teacher_b):
    """README 5.42: all lessons of a unit at once, in order."""
    s, sc = await student_with_access(master, teacher_a)
    _, other, _ = await make_lesson(teacher_a, "Warm-up")
    c = (await teacher_a.post("/api/courses", json={"title": "Course", "exam_code": "ege"})).json()
    unit = (await teacher_a.post(f"/api/courses/{c['id']}/units", json={"title": "Unit 6. Values"})).json()

    async def add(title):
        r = await teacher_a.post(f"/api/units/{unit['id']}/lessons", json={"title": title})
        return r.json()["id"]

    one, two, three, hw = [await add(x) for x in ("Lesson 1", "Lesson 2", "Lesson 3", "Homework 1")]
    r = await teacher_a.patch(f"/api/lessons/{one}", json={"homework_id": hw})
    assert r.status_code == 200, r.text

    at = (datetime.now(UTC) + timedelta(hours=1)).replace(microsecond=0).isoformat()
    slot = (await teacher_a.post("/api/schedule", json={"student_id": s["id"], "starts_at": at})).json()[0]
    url = f"/api/schedule/{slot['id']}"
    ids = lambda x: [x["lesson_id"], *(e["id"] for e in x["extra_lessons"])]  # noqa: E731

    # another teacher: neither the class nor the unit
    assert (await teacher_b.post(f"{url}/unit", json={"unit_id": unit["id"]})).status_code == 404
    fc = (await teacher_b.post("/api/courses", json={"title": "Foreign", "exam_code": "ege"})).json()
    fu = (await teacher_b.post(f"/api/courses/{fc['id']}/units", json={"title": "U"})).json()
    assert (await teacher_a.post(f"{url}/unit", json={"unit_id": fu["id"]})).status_code == 404

    # an empty class takes the unit; the linked homework follows its lesson by itself
    r = await teacher_a.post(f"{url}/unit", json={"unit_id": unit["id"]})
    assert r.status_code == 200 and ids(r.json()) == [one, two, three]
    # added after what the class has, without repeats; then there is nothing left to add
    await teacher_a.patch(url, json={"lesson_id": other, "extra_lesson_ids": [two]})
    r = await teacher_a.post(f"{url}/unit", json={"unit_id": unit["id"], "add": True})
    assert ids(r.json()) == [other, two, one, three]
    r = await teacher_a.post(f"{url}/unit", json={"unit_id": unit["id"], "add": True})
    assert r.status_code == 422 and r.json()["detail"] == "unit_nothing_to_add"
    # instead of the lessons it had
    r = await teacher_a.post(f"{url}/unit", json={"unit_id": unit["id"]})
    assert ids(r.json()) == [one, two, three]

    aid = (await teacher_a.post(f"{url}/start")).json()["assignment_id"]
    view = (await sc.get(f"/api/my/assignments/{aid}")).json()
    assert view["lesson_title"] == "Unit 6. Values"
    assert len(view["pages"]) == 4 and view["pages"][3]["title"].startswith("ДЗ · ")
    await sc.aclose()

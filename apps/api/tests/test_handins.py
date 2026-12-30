"""«Сдано» (11.12.2026): a teacher sees homework hand-ins of their own students, new until opened."""

from tests.test_stage3 import GAP, make_lesson, student_with_access


async def test_teacher_sees_own_handins_only(master, teacher_a, teacher_b):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    s, client = await student_with_access(master, teacher_a)
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    url = f"/api/my/assignments/{a['id']}"
    await client.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}})

    # other tests share the database: start from «all seen»
    assert (await teacher_a.post("/api/handins/seen")).status_code == 204
    assert (await teacher_a.get("/api/handins")).json()["unseen"] == 0
    assert (await client.post(f"{url}/submit")).status_code == 200

    got = (await teacher_a.get("/api/handins")).json()
    assert got["unseen"] == 1
    item = got["items"][0]
    assert item["student_id"] == s["id"] and item["assignment_id"] == a["id"] and item["new"]
    assert item["score"] == 1 and item["max_score"] == 1

    # another teacher does not see it; the master does
    assert all(x["student_id"] != s["id"] for x in (await teacher_b.get("/api/handins")).json()["items"])
    assert any(x["student_id"] == s["id"] for x in (await master.get("/api/handins")).json()["items"])

    # opening the bell makes it seen; it stays in the list
    assert (await teacher_a.post("/api/handins/seen")).status_code == 204
    got = (await teacher_a.get("/api/handins")).json()
    mine = [x for x in got["items"] if x["student_id"] == s["id"]]
    assert got["unseen"] == 0 and len(mine) == 1 and not mine[0]["new"]

    # students cannot reach it
    assert (await client.get("/api/handins")).status_code in (401, 403)
    await client.aclose()

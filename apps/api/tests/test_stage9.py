"""Stage 9: student / group / master statistics and home widgets."""

from tests.test_stage3 import CHOICE, GAP, make_lesson, student_with_access


async def test_student_and_group_stats(master, teacher_a, teacher_b):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    ch = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=CHOICE)).json()
    s1, c1 = await student_with_access(master, teacher_a)
    s2, c2 = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": "Stats"})).json()
    for s in (s1, s2):
        await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"group_id": g["id"]})).json()
    url = f"/api/my/assignments/{a['id']}"
    await c1.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}})
    await c1.put(f"{url}/answers", json={"block_id": ch["id"], "value": {"items": {"q1": [0]}}})
    await c1.post(f"{url}/submit")

    st = (await teacher_a.get(f"/api/stats/students/{s1['id']}")).json()
    assert st["summary"]["works_submitted"] == 1 and st["summary"]["avg_percent"] == 50
    skills = {x["skill"]: x["percent"] for x in st["skills"]}
    assert skills["grammar"] == 100 and skills["reading"] == 0
    assert st["topics"][0]["topic"] == "Unit 1" and st["calendar"]
    assert st["activity"][0]["source"] == "platform"
    assert (await teacher_b.get(f"/api/stats/students/{s1['id']}")).status_code == 404
    assert (await c2.get(f"/api/stats/students/{s1['id']}")).status_code == 403

    mine = (await c1.get("/api/my/stats")).json()
    assert mine["summary"]["avg_percent"] == 50

    grp = (await teacher_a.get(f"/api/stats/groups/{g['id']}")).json()
    assert {r["student_id"] for r in grp["students"]} == {s1["id"], s2["id"]}
    assert grp["weak_topics"][0]["topic"] == "Unit 1"
    assert (await teacher_b.get(f"/api/stats/groups/{g['id']}")).status_code == 404

    ov = (await master.get("/api/stats/overview")).json()
    assert ov["students"] >= 2 and ov["submitted_30d"] >= 1
    assert (await teacher_a.get("/api/stats/overview")).status_code == 403
    for c in (c1, c2):
        await c.aclose()


async def test_widgets_are_per_user(teacher_a, teacher_b):
    r = await teacher_a.put(
        "/api/me/widgets", json={"order": ["recent", "upcoming", "bogus"], "hidden": ["access"]}
    )
    assert r.json()["order"][:2] == ["recent", "upcoming"] and "bogus" not in r.json()["order"]
    assert (await teacher_b.get("/api/me/widgets")).json()["hidden"] == []

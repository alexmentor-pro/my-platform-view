"""«Как обращаться» (10.12.2026): the teacher sets how the platform addresses a student."""

from tests.test_stage3 import student_with_access


async def test_call_name_set_shown_and_cleared(master, teacher_a, teacher_b):
    s, client = await student_with_access(master, teacher_a)
    assert (await client.get("/api/auth/me")).json()["call_name"] is None

    r = await teacher_a.patch(f"/api/students/{s['id']}", json={"call_name": "  Елена "})
    assert r.status_code == 200 and r.json()["call_name"] == "Елена"
    assert (await client.get("/api/auth/me")).json()["call_name"] == "Елена"

    # another teacher's student is not found
    assert (await teacher_b.patch(f"/api/students/{s['id']}", json={"call_name": "X"})).status_code == 404

    r = await teacher_a.patch(f"/api/students/{s['id']}", json={"call_name": ""})
    assert r.json()["call_name"] is None
    assert (await client.get("/api/auth/me")).json()["call_name"] is None
    await client.aclose()

"""Access rules from README §4: teacher A never sees teacher B's people."""

import itertools

_n = itertools.count(1)


async def _student(client, name=None, **extra):
    r = await client.post("/api/students", json={"full_name": name or f"Student {next(_n)}", **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def test_teacher_creates_own_student(teacher_a):
    me = (await teacher_a.get("/api/auth/me")).json()
    s = await _student(teacher_a, exam_code="ege")
    assert s["teacher_id"] == me["id"]


async def test_teacher_cannot_assign_student_to_another_teacher(teacher_a, teacher_b):
    b_id = (await teacher_b.get("/api/auth/me")).json()["id"]
    a_id = (await teacher_a.get("/api/auth/me")).json()["id"]
    s = await _student(teacher_a, teacher_id=b_id)  # field ignored for teachers
    assert s["teacher_id"] == a_id


async def test_teacher_a_does_not_see_teacher_b_students(teacher_a, teacher_b):
    sb = await _student(teacher_b, "Only B")
    ids_a = {s["id"] for s in (await teacher_a.get("/api/students")).json()}
    assert sb["id"] not in ids_a
    assert (await teacher_a.get(f"/api/students/{sb['id']}")).status_code == 404
    assert (await teacher_a.patch(f"/api/students/{sb['id']}", json={"notes": "x"})).status_code == 404


async def test_master_sees_everyone(master, teacher_a, teacher_b):
    sa = await _student(teacher_a)
    sb = await _student(teacher_b)
    ids = {s["id"] for s in (await master.get("/api/students")).json()}
    assert {sa["id"], sb["id"]} <= ids


async def test_only_master_manages_teachers(master, teacher_a):
    assert (await teacher_a.get("/api/teachers")).status_code == 403
    r = await teacher_a.post(
        "/api/teachers", json={"email": "x@example.com", "full_name": "X", "password": "long-enough-1"}
    )
    assert r.status_code == 403
    r = await master.post(
        "/api/teachers",
        json={"email": "new.teacher@example.com", "full_name": "New", "password": "long-enough-1"},
    )
    assert r.status_code == 201
    dup = await master.post(
        "/api/teachers",
        json={"email": "New.Teacher@example.com", "full_name": "N", "password": "long-enough-1"},
    )
    assert dup.status_code == 409


async def test_reassignment_master_only_and_moves_visibility(master, teacher_a, teacher_b):
    b_id = (await teacher_b.get("/api/auth/me")).json()["id"]
    s = await _student(teacher_a, "Moving student")
    r = await teacher_a.patch(f"/api/students/{s['id']}", json={"teacher_id": b_id})
    assert r.status_code == 403
    r = await master.patch(f"/api/students/{s['id']}", json={"teacher_id": b_id})
    assert r.status_code == 200 and r.json()["teacher_id"] == b_id
    assert (await teacher_a.get(f"/api/students/{s['id']}")).status_code == 404
    assert (await teacher_b.get(f"/api/students/{s['id']}")).status_code == 200


async def test_groups_are_scoped_and_hold_only_own_students(teacher_a, teacher_b, master):
    sa = await _student(teacher_a)
    sb = await _student(teacher_b)
    g = (await teacher_a.post("/api/groups", json={"name": "ЕГЭ B2", "exam_code": "ege"})).json()

    ok = await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": sa["id"]})
    assert ok.status_code == 200 and ok.json()["member_ids"] == [sa["id"]]

    # A cannot add B's student: it is not visible to A at all.
    assert (
        await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": sb["id"]})
    ).status_code == 404
    # Even master cannot mix teachers inside one group.
    assert (
        await master.post(f"/api/groups/{g['id']}/members", json={"student_id": sb["id"]})
    ).status_code == 422
    # B does not see A's group.
    assert (await teacher_b.get(f"/api/groups/{g['id']}")).status_code == 404
    assert g["id"] not in {x["id"] for x in (await teacher_b.get("/api/groups")).json()}
    assert g["id"] in {x["id"] for x in (await master.get("/api/groups")).json()}


async def test_duplicate_telegram_id_rejected(teacher_a, teacher_b):
    await _student(teacher_a, telegram_id=111222333)
    r = await teacher_b.post("/api/students", json={"full_name": "Dup", "telegram_id": 111222333})
    assert r.status_code == 409

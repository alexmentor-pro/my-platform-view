"""Hired teachers (25.12.2026): only what the master opened, no courses of their own."""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core import db as dbmod
from app.core.security import hash_password
from app.main import app
from app.models import Role, User
from tests.conftest import PASSWORD, login
from tests.test_stage3 import GAP, make_lesson


async def hire(name: str) -> tuple[int, AsyncClient]:
    email = f"{name}@example.com"
    async for db in dbmod.get_db():
        u = await db.scalar(select(User).where(User.email == email))
        if u is None:
            u = User(email=email, full_name=name, role=Role.teacher, password_hash=hash_password(PASSWORD))
            db.add(u)
            await db.commit()
        uid = u.id
    c = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    return uid, await login(c, email)


@pytest.fixture
async def hired():
    uid, c = await hire("hired.one")
    c.uid = uid
    yield c
    await c.aclose()


async def student_of(master, teacher_id: int, name="Ученик") -> dict:
    body = {"full_name": name, "exam_code": "ege", "teacher_id": teacher_id}
    s = (await master.post("/api/students", json=body)).json()
    assert s["teacher_id"] == teacher_id
    return s


async def test_sees_and_teaches_only_opened_courses(master, teacher_b, hired):
    course, lesson, page = await make_lesson(master)
    closed, closed_lesson, _ = await make_lesson(master)
    await master.post(f"/api/pages/{page}/blocks", json=GAP)
    await master.patch(f"/api/courses/{closed}", json={"in_library": True})
    url = f"/api/teachers/{hired.uid}/grants"
    r = await master.put(url, json={"course_ids": [course], "material_ids": []})
    assert r.json() == {"course_ids": [course], "material_ids": []}

    # the opened course only: not even the library
    assert [c["id"] for c in (await hired.get("/api/courses")).json()] == [course]
    assert (await hired.get(f"/api/lessons/{closed_lesson}")).status_code == 404
    got = (await hired.get(f"/api/courses/{course}")).json()
    assert got["editable"] is False
    assert (await hired.post(f"/api/pages/{page}/blocks", json=GAP)).status_code == 403
    assert (await hired.post("/api/courses", json={"title": "Мой"})).status_code == 403
    assert (await hired.post(f"/api/courses/{course}/copy", json={})).status_code == 403
    assert (await hired.get("/api/auth/me")).json()["can_author"] is False
    assert (await teacher_b.get("/api/auth/me")).json()["can_author"] is True

    # gives homework to their own student from it, and keeps it when the course is closed
    s = await student_of(master, hired.uid)
    r = await hired.post(f"/api/lessons/{lesson}/assignments", json={"student_id": s["id"]})
    assert r.status_code == 201
    a = r.json()["id"]
    r = await hired.post(f"/api/lessons/{closed_lesson}/assignments", json={"student_id": s["id"]})
    assert r.status_code == 404
    await master.put(url, json={"course_ids": [], "material_ids": []})
    assert (await hired.get(f"/api/lessons/{lesson}")).status_code == 404
    assert (await hired.get(f"/api/assignments/{a}/results")).status_code == 200
    assert (await teacher_b.get(f"/api/assignments/{a}/results")).status_code == 404

    # the grants themselves are the master's
    assert (await hired.get(url)).status_code == 403
    assert (await master.put(url, json={"course_ids": [10**6], "material_ids": []})).status_code == 422
    me = await master.get("/api/auth/me")
    assert (await master.get(f"/api/teachers/{me.json()['id']}/grants")).status_code == 404


async def test_materials_are_opened_one_by_one(master, hired):
    ids = []
    for title in ("Открытый", "Закрытый"):
        r = await master.post("/api/materials", json={"title": title, "url": "https://example.com/x"})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    course, lesson, _ = await make_lesson(master)
    await master.put(
        f"/api/teachers/{hired.uid}/grants", json={"course_ids": [course], "material_ids": [ids[0]]}
    )
    assert [m["id"] for m in (await hired.get("/api/materials")).json()] == [ids[0]]
    s = await student_of(master, hired.uid)
    url = f"/api/lessons/{lesson}/assignments"
    r = await hired.post(url, json={"student_id": s["id"], "material_ids": [ids[1]]})
    assert r.status_code == 422
    r = await hired.post(url, json={"student_id": s["id"], "material_ids": [ids[0]]})
    assert r.status_code == 201
    t = next(x for x in (await master.get("/api/teachers")).json() if x["id"] == hired.uid)
    assert (t["courses"], t["materials"], t["can_author"]) == (1, 1, False)


async def test_sees_what_the_master_gives_to_their_student(master, teacher_b, hired):
    _, lesson, _ = await make_lesson(master)
    s = await student_of(master, hired.uid)
    await master.put(f"/api/teachers/{hired.uid}/grants", json={"course_ids": [], "material_ids": []})
    a = (await master.post(f"/api/lessons/{lesson}/assignments", json={"student_id": s["id"]})).json()["id"]
    assert a in [h["assignment_id"] for h in (await hired.get("/api/homework")).json()]
    assert a not in [h["assignment_id"] for h in (await teacher_b.get("/api/homework")).json()]

    # a class the master tied a lesson to: the teacher starts it without the course being opened
    slot = (
        await master.post(
            "/api/schedule",
            json={"student_id": s["id"], "starts_at": "2030-01-01T10:00:00Z", "lesson_id": lesson},
        )
    ).json()[0]
    assert slot["teacher_id"] == hired.uid
    live = (await hired.post(f"/api/schedule/{slot['id']}/start")).json()["assignment_id"]
    assert (await hired.get(f"/api/live/{live}/snapshot")).status_code == 200
    assert (await teacher_b.get(f"/api/live/{live}/snapshot")).status_code == 404


async def test_coming_classes_follow_the_student_to_a_new_teacher(master, hired):
    other, c = await hire("hired.two")
    await c.aclose()
    s = await student_of(master, hired.uid)
    slot = (
        await master.post("/api/schedule", json={"student_id": s["id"], "starts_at": "2030-01-01T10:00:00Z"})
    ).json()[0]
    await master.patch(f"/api/students/{s['id']}", json={"teacher_id": other})
    assert (await hired.post(f"/api/schedule/{slot['id']}/end", json={"on": True})).status_code == 404
    r = await master.get("/api/schedule?start=2029-12-31T00:00:00Z&exact=true")
    assert next(x for x in r.json() if x["id"] == slot["id"])["teacher_id"] == other

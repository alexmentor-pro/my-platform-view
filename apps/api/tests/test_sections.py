"""Sections of a course: a heading over its units."""

from tests.test_stage3 import make_lesson
from tests.test_transfer import _export, _import


async def test_section_is_kept_by_copy_and_transfer(master, teacher_a, teacher_b):
    course_id, _, _ = await make_lesson(teacher_a)
    unit = (await teacher_a.get(f"/api/courses/{course_id}")).json()["units"][0]
    assert unit["section"] == ""
    url = f"/api/units/{unit['id']}"
    assert (await teacher_b.patch(url, json={"section": "Mine"})).status_code == 404
    r = await teacher_a.patch(url, json={"section": " Reading "})
    assert r.json()["section"] == "Reading" and r.json()["title"] == unit["title"]
    assert (await teacher_a.patch(url, json={"title": "New"})).json()["section"] == "Reading"

    copy = (await teacher_a.post(f"/api/courses/{course_id}/copy", json={})).json()
    got = (await teacher_a.get(f"/api/courses/{copy['id']}")).json()
    assert got["units"][0]["section"] == "Reading"

    r = await _import(await _export(course_id), "master@example.com", title="Sections copy")
    got = (await master.get(f"/api/courses/{r['course_id']}")).json()
    assert got["units"][0]["section"] == "Reading"

    assert (await teacher_a.patch(url, json={"section": None})).json()["section"] == ""

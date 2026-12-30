"""Stage 3: courses/lessons/blocks API, assignments, student flow."""

import itertools
from datetime import timedelta

from httpx import ASGITransport, AsyncClient

from app.access import today
from app.main import app

_n = itertools.count(1)

GAP = {"type": "gap_fill", "content": {"text": "I [[1]] home."}, "answer_key": {"gaps": {"1": ["went"]}}}
CHOICE = {
    "type": "choice",
    "content": {"items": [{"id": "q1", "prompt": "2+2?", "options": ["3", "4"]}]},
    "answer_key": {"items": {"q1": [1]}},
}
NOTE = {"type": "text", "content": {"text": "Только для учителя", "teacher_only": True}}


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def make_lesson(staff, title="Урок") -> tuple[int, int, int]:
    c = (await staff.post("/api/courses", json={"title": f"Курс {next(_n)}", "exam_code": "ege"})).json()
    u = (await staff.post(f"/api/courses/{c['id']}/units", json={"title": "Unit 1"})).json()
    le = (await staff.post(f"/api/units/{u['id']}/lessons", json={"title": title})).json()
    lesson = (await staff.get(f"/api/lessons/{le['id']}")).json()
    return c["id"], le["id"], lesson["pages"][0]["id"]


async def student_with_access(master, staff) -> tuple[dict, AsyncClient]:
    s = (await staff.post("/api/students", json={"full_name": f"S{next(_n)}", "exam_code": "ege"})).json()
    d = (today() + timedelta(days=30)).isoformat()
    await master.put(f"/api/students/{s['id']}/access", json={"product": "ege", "valid_until": d})
    url = (await staff.post(f"/api/students/{s['id']}/invite")).json()["url"]
    c = client()
    r = await c.post(
        "/api/auth/invite/accept",
        json={"token": url.rsplit("/", 1)[-1], "email": f"s3_{s['id']}@example.com"},
    )
    assert r.status_code == 200, r.text
    return s, c


# ── content API ──────────────────────────────────────────────────────────


async def test_build_lesson_and_reorder(teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    b1 = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    b2 = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=CHOICE)).json()
    assert b2["position"] == b1["position"] + 1
    r = await teacher_a.post(f"/api/pages/{page_id}/reorder", json={"block_ids": [b2["id"], b1["id"]]})
    assert [b["id"] for b in r.json()] == [b2["id"], b1["id"]]
    lesson = (await teacher_a.get(f"/api/lessons/{lesson_id}")).json()
    assert [b["id"] for b in lesson["pages"][0]["blocks"]] == [b2["id"], b1["id"]]
    assert lesson["pages"][0]["blocks"][1]["answer_key"] == {"gaps": {"1": ["went"]}}  # staff sees keys


async def test_invalid_block_is_rejected_with_reason(teacher_a):
    _, _, page_id = await make_lesson(teacher_a)
    bad = {**GAP, "answer_key": {"gaps": {}}}
    r = await teacher_a.post(f"/api/pages/{page_id}/blocks", json=bad)
    assert r.status_code == 422 and "no answer for gaps" in r.json()["detail"]
    r = await teacher_a.post(f"/api/pages/{page_id}/blocks", json={"type": "nope"})
    assert r.status_code == 422


async def test_teacher_b_cannot_see_or_edit_teacher_a_course(teacher_a, teacher_b, master):
    course_id, lesson_id, page_id = await make_lesson(teacher_a)
    assert (await teacher_b.get(f"/api/courses/{course_id}")).status_code == 404
    assert (await teacher_b.get(f"/api/lessons/{lesson_id}")).status_code == 404
    assert (await teacher_b.post(f"/api/pages/{page_id}/blocks", json=GAP)).status_code == 404
    assert course_id not in {c["id"] for c in (await teacher_b.get("/api/courses")).json()}
    assert (await master.get(f"/api/lessons/{lesson_id}")).status_code == 200


async def test_library_course_is_read_only_for_teachers(master, teacher_a):
    c = (await master.post("/api/courses", json={"title": "Библиотека ЕГЭ", "in_library": True})).json()
    assert c["in_library"] is True
    got = (await teacher_a.get(f"/api/courses/{c['id']}")).json()
    assert got["editable"] is False
    r = await teacher_a.post(f"/api/courses/{c['id']}/units", json={"title": "x"})
    assert r.status_code == 403
    # teacher cannot publish own course to the library
    own = (await teacher_a.post("/api/courses", json={"title": "Мой", "in_library": True})).json()
    assert own["in_library"] is False
    assert (await teacher_a.patch(f"/api/courses/{own['id']}", json={"in_library": True})).status_code == 403


async def test_delete_course_cascades(teacher_a):
    course_id, lesson_id, page_id = await make_lesson(teacher_a)
    await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)
    assert (await teacher_a.delete(f"/api/courses/{course_id}")).status_code == 204
    assert (await teacher_a.get(f"/api/lessons/{lesson_id}")).status_code == 404


# ── assignments and the student ──────────────────────────────────────────


async def test_student_flow_homework(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a, "Past simple")
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    ch = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=CHOICE)).json()
    note = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=NOTE)).json()
    s, sc = await student_with_access(master, teacher_a)

    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    assert a["target"] == s["full_name"] and a["total"] == 1

    home = (await sc.get("/api/my/home")).json()
    assert [x["id"] for x in home["assignments"]] == [a["id"]]

    view = (await sc.get(f"/api/my/assignments/{a['id']}")).json()
    blocks = view["pages"][0]["blocks"]
    ids = [b["id"] for b in blocks]
    assert note["id"] not in ids  # teacher note hidden
    raw = str(view)
    assert "went" not in raw and "answer_key" not in raw  # no keys before submit

    assert (
        await sc.put(
            f"/api/my/assignments/{a['id']}/answers",
            json={"block_id": gap["id"], "value": {"gaps": {"1": "Went"}}},
        )
    ).status_code == 204
    await sc.put(
        f"/api/my/assignments/{a['id']}/answers", json={"block_id": ch["id"], "value": {"items": {"q1": [0]}}}
    )
    # teacher note is not answerable
    r = await sc.put(f"/api/my/assignments/{a['id']}/answers", json={"block_id": note["id"], "value": {}})
    assert r.status_code == 404

    sub = (await sc.post(f"/api/my/assignments/{a['id']}/submit")).json()
    assert sub == {"score": 1.0, "max_score": 2.0, "show_results": True}
    assert (await sc.post(f"/api/my/assignments/{a['id']}/submit")).status_code == 409
    r = await sc.put(f"/api/my/assignments/{a['id']}/answers", json={"block_id": gap["id"], "value": {}})
    assert r.status_code == 409

    view = (await sc.get(f"/api/my/assignments/{a['id']}")).json()
    assert view["submitted"] and view["results"][str(gap["id"])]["items"] == {"1": True}
    assert view["results"][str(ch["id"])]["solution"]["items"] == {"q1": [1]}

    res = (await teacher_a.get(f"/api/assignments/{a['id']}/results")).json()
    assert res[0]["status"] == "submitted" and res[0]["score"] == 1.0
    await sc.aclose()


async def test_group_assignment_and_hidden_results(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)
    s, sc = await student_with_access(master, teacher_a)
    other, oc = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": f"G{next(_n)}"})).json()
    await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})

    a = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"group_id": g["id"], "show_results": "after_review"},
        )
    ).json()
    assert a["total"] == 1
    assert (await oc.get(f"/api/my/assignments/{a['id']}")).status_code == 404  # not in group
    gap = (await sc.get(f"/api/my/assignments/{a['id']}")).json()["pages"][0]["blocks"][0]
    answer = {"block_id": gap["id"], "value": {"gaps": {"1": "go"}}}
    await sc.put(f"/api/my/assignments/{a['id']}/answers", json=answer)
    sub = (await sc.post(f"/api/my/assignments/{a['id']}/submit")).json()
    assert sub["show_results"] is False and sub["score"] is None
    view = (await sc.get(f"/api/my/assignments/{a['id']}")).json()
    assert view["results"] == {} and "went" not in str(view)
    await sc.aclose()
    await oc.aclose()


async def test_cannot_assign_to_foreign_student_or_group(teacher_a, teacher_b, master):
    _, lesson_id, _ = await make_lesson(teacher_a)
    sb, bc = await student_with_access(master, teacher_b)
    gb = (await teacher_b.post("/api/groups", json={"name": "B group"})).json()
    r = await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": sb["id"]})
    assert r.status_code == 404
    r = await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"group_id": gb["id"]})
    assert r.status_code == 404
    r = await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={})
    assert r.status_code == 422
    await bc.aclose()


async def test_expired_student_cannot_open_assignment(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    s, sc = await student_with_access(master, teacher_a)
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    old = (today() - timedelta(days=10)).isoformat()
    await master.put(f"/api/students/{s['id']}/access", json={"product": "ege", "valid_until": old})
    r = await sc.get(f"/api/my/assignments/{a['id']}")
    assert r.status_code == 403 and r.json()["detail"] == "access_expired"
    await sc.aclose()

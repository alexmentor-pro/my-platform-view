"""Stage 6: teacher cabinets — invites, 2FA, reassignment, library copy, schedule, summary, audit."""

import itertools
from datetime import UTC, datetime, timedelta

from app.core import totp
from tests.test_stage3 import GAP, client, make_lesson, student_with_access

_n = itertools.count(1)


async def new_teacher(master) -> tuple[dict, object]:
    """Master invites a teacher; the teacher sets a password from the link."""
    email = f"t6_{next(_n)}@example.com"
    t = (await master.post("/api/teachers", json={"email": email, "full_name": "New T"})).json()
    assert t["invite_url"] and not t["has_password"]
    token = t["invite_url"].rsplit("/", 1)[-1]
    c = client()
    assert (await c.get(f"/api/auth/invite/{token}")).json()["kind"] == "teacher"
    r = await c.post("/api/auth/teacher-invite/accept", json={"token": token, "password": "teacher-pass-123"})
    assert r.status_code == 200 and r.json()["role"] == "teacher"
    # the link works once
    again = await client().post(
        "/api/auth/teacher-invite/accept", json={"token": token, "password": "teacher-pass-123"}
    )
    assert again.status_code == 400
    return {**t, "email": email}, c


async def test_teacher_invite_and_password_login(master):
    t, c = await new_teacher(master)
    r = await client().post("/api/auth/login", json={"email": t["email"], "password": "teacher-pass-123"})
    assert r.status_code == 200
    # a student invite token is not accepted as a teacher invite
    s = (await master.post("/api/students", json={"full_name": "X"})).json()
    url = (await master.post(f"/api/students/{s['id']}/invite")).json()["url"]
    r = await client().post(
        "/api/auth/teacher-invite/accept", json={"token": url.rsplit("/", 1)[-1], "password": "x" * 12}
    )
    assert r.status_code == 400
    await c.aclose()


async def test_two_factor_login(master):
    t, c = await new_teacher(master)
    setup = (await c.post("/api/auth/2fa/setup")).json()
    assert setup["uri"].startswith("otpauth://totp/")
    assert (await c.post("/api/auth/2fa/enable", json={"code": "000000"})).status_code == 400
    me = (await c.post("/api/auth/2fa/enable", json={"code": totp.now_code(setup["secret"])})).json()
    assert me["totp_enabled"] is True

    creds = {"email": t["email"], "password": "teacher-pass-123"}
    r = await client().post("/api/auth/login", json=creds)
    assert r.status_code == 401 and r.json()["detail"] == "otp_required"
    r = await client().post("/api/auth/login", json={**creds, "code": "123456"})
    assert r.status_code == 401 and r.json()["detail"] == "otp_invalid"
    r = await client().post("/api/auth/login", json={**creds, "code": totp.now_code(setup["secret"])})
    assert r.status_code == 200

    # master resets 2FA (lost phone)
    await master.patch(f"/api/teachers/{t['id']}", json={"reset_2fa": True})
    assert (await client().post("/api/auth/login", json=creds)).status_code == 200
    await c.aclose()


async def test_password_change_and_deactivation(master):
    t, c = await new_teacher(master)
    r = await c.post("/api/auth/password", json={"old_password": "nope", "new_password": "x" * 12})
    assert r.status_code == 400
    r = await c.post(
        "/api/auth/password", json={"old_password": "teacher-pass-123", "new_password": "brand-new-pass"}
    )
    assert r.status_code == 200 and r.json()["has_password"] is True  # returns the fresh "me"
    assert (await c.get("/api/auth/me")).status_code == 200  # current session survives
    creds = {"email": t["email"], "password": "brand-new-pass"}
    assert (await client().post("/api/auth/login", json=creds)).status_code == 200

    await master.patch(f"/api/teachers/{t['id']}", json={"is_active": False})
    assert (await c.get("/api/auth/me")).status_code == 401
    assert (await client().post("/api/auth/login", json=creds)).status_code == 401
    await c.aclose()


async def test_teacher_endpoints_are_master_only(teacher_a):
    assert (await teacher_a.get("/api/teachers")).status_code == 403
    assert (await teacher_a.get("/api/teachers/summary")).status_code == 403
    assert (
        await teacher_a.post("/api/teachers", json={"email": "z@example.com", "full_name": "Z"})
    ).status_code == 403
    assert (await teacher_a.get("/api/audit")).status_code == 403


async def _teacher_id(master, email: str) -> int:
    return next(t["id"] for t in (await master.get("/api/teachers")).json() if t["email"] == email)


async def test_reassign_student_keeps_history_and_leaves_groups(master, teacher_a, teacher_b):
    b_id = await _teacher_id(master, "teacher.b@example.com")
    s = (await teacher_a.post("/api/students", json={"full_name": "Move me"})).json()
    g = (await teacher_a.post("/api/groups", json={"name": "A group"})).json()
    await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})

    # a teacher cannot reassign
    r = await teacher_a.patch(f"/api/students/{s['id']}", json={"teacher_id": b_id})
    assert r.status_code == 403
    r = await master.patch(f"/api/students/{s['id']}", json={"teacher_id": b_id})
    assert r.status_code == 200 and r.json()["teacher_id"] == b_id

    assert (await teacher_a.get(f"/api/students/{s['id']}")).status_code == 404
    assert (await teacher_b.get(f"/api/students/{s['id']}")).status_code == 200
    assert (await teacher_a.get(f"/api/groups/{g['id']}")).json()["member_ids"] == []
    hist = (await master.get(f"/api/students/{s['id']}/history")).json()
    assert [h["teacher_name"] for h in hist] == ["Teacher A", "Teacher B"]
    assert hist[0]["to_at"] is not None and hist[1]["to_at"] is None
    assert (await teacher_a.get(f"/api/students/{s['id']}/history")).status_code == 404


async def test_reassign_group_moves_members(master, teacher_a, teacher_b):
    b_id = await _teacher_id(master, "teacher.b@example.com")
    s = (await teacher_a.post("/api/students", json={"full_name": "In group"})).json()
    g = (await teacher_a.post("/api/groups", json={"name": "Moving group"})).json()
    await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    assert (await teacher_a.patch(f"/api/groups/{g['id']}", json={"teacher_id": b_id})).status_code == 403
    assert (await teacher_a.patch(f"/api/groups/{g['id']}", json={"call_url": "https://meet/x"})).json()[
        "call_url"
    ] == "https://meet/x"
    r = await master.patch(f"/api/groups/{g['id']}", json={"teacher_id": b_id})
    assert r.status_code == 200 and r.json()["member_ids"] == [s["id"]]
    assert (await teacher_b.get(f"/api/students/{s['id']}")).status_code == 200
    assert (await teacher_a.get(f"/api/groups/{g['id']}")).status_code == 404
    assert (await teacher_a.delete(f"/api/groups/{g['id']}")).status_code == 404
    assert (await teacher_b.delete(f"/api/groups/{g['id']}")).status_code == 204


async def test_copy_library_course(master, teacher_a, teacher_b):
    course_id, lesson_id, page_id = await make_lesson(master, "Lib lesson")
    gap = (await master.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    layout = {"preset": "reading", "columns": {str(gap["id"]): "left"}}
    await master.patch(f"/api/pages/{page_id}", json={"layout": layout})
    # not in the library yet → teacher cannot see or copy it
    assert (await teacher_a.post(f"/api/courses/{course_id}/copy", json={})).status_code == 404
    await master.patch(f"/api/courses/{course_id}", json={"in_library": True})
    lib = (await teacher_a.get(f"/api/courses/{course_id}")).json()
    assert lib["editable"] is False

    r = await teacher_a.post(f"/api/courses/{course_id}/copy", json={})
    assert r.status_code == 201
    copy = (await teacher_a.get(f"/api/courses/{r.json()['id']}")).json()
    assert copy["editable"] and copy["title"].endswith("(копия)")
    new_lesson = copy["units"][0]["lessons"][0]["id"]
    assert new_lesson != lesson_id
    blocks = (await teacher_a.get(f"/api/lessons/{new_lesson}")).json()["pages"][0]["blocks"]
    assert blocks[0]["answer_key"] == gap["answer_key"] and blocks[0]["id"] != gap["id"]
    layout = (await teacher_a.get(f"/api/lessons/{new_lesson}")).json()["pages"][0]["layout"]
    assert layout["columns"] == {str(blocks[0]["id"]): "left"}  # the column follows the copied block
    # editing the copy leaves the original alone
    await teacher_a.patch(f"/api/blocks/{blocks[0]['id']}", json={"content": {"text": "We [[1]] out."}})
    orig = (await master.get(f"/api/lessons/{lesson_id}")).json()["pages"][0]["blocks"][0]
    assert orig["content"]["text"] == "I [[1]] home."
    # the copy is private to teacher A
    assert (await teacher_b.get(f"/api/courses/{copy['id']}")).status_code == 404


async def test_schedule_scoped_and_visible_to_students(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": "Sched", "call_url": "https://meet/g"})).json()
    await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    start = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    r = await teacher_a.post(
        "/api/schedule", json={"group_id": g["id"], "starts_at": start.isoformat(), "repeat_weeks": 2}
    )
    assert r.status_code == 201 and len(r.json()) == 3
    first = r.json()[0]
    assert first["target"] == "Sched" and first["call_url"] == "https://meet/g"

    # teacher B: cannot see, change or schedule for A's group
    assert all(x["id"] != first["id"] for x in (await teacher_b.get("/api/schedule")).json())
    assert (await teacher_b.delete(f"/api/schedule/{first['id']}")).status_code == 404
    assert (await teacher_b.patch(f"/api/schedule/{first['id']}", json={"minutes": 30})).status_code == 404
    r = await teacher_b.post("/api/schedule", json={"group_id": g["id"], "starts_at": start.isoformat()})
    assert r.status_code == 404
    r = await teacher_b.post("/api/schedule", json={"student_id": s["id"], "starts_at": start.isoformat()})
    assert r.status_code == 404

    mine = (await sc.get("/api/my/schedule")).json()
    assert len([x for x in mine if x["group_id"] == g["id"]]) == 2  # within the next 14 days
    assert mine[0]["teacher_id"] == 0
    assert (
        await teacher_a.get("/api/schedule", params={"end": (start + timedelta(weeks=3)).isoformat()})
    ).json()
    assert (
        await teacher_a.delete(f"/api/schedule/{first['id']}", params={"following": True})
    ).status_code == 204
    assert not [x for x in (await sc.get("/api/my/schedule")).json() if x["group_id"] == g["id"]]
    await sc.aclose()


async def test_deleting_one_class_or_the_rest_of_the_series(master, teacher_a, teacher_b):
    """30.12.2026: one «OK» wiped out a student's whole January. The buttons say how many go."""
    s, sc = await student_with_access(master, teacher_a)
    _, lesson_id, _ = await make_lesson(teacher_a)
    start = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    body = {"student_id": s["id"], "starts_at": start.isoformat(), "repeat_weeks": 5}
    ids = [x["id"] for x in (await teacher_a.post("/api/schedule", json=body)).json()]
    other = (await teacher_a.post("/api/schedule", json={**body, "repeat_weeks": 1})).json()
    await teacher_a.patch(f"/api/schedule/{ids[4]}", json={"lesson_id": lesson_id})

    async def left():
        span = {"end": (start + timedelta(weeks=8)).isoformat()}
        mine = (await teacher_a.get("/api/schedule", params=span)).json()
        others = {o["id"] for o in other}
        return [x["id"] for x in mine if x["student_id"] == s["id"] and x["id"] not in others]

    r = (await teacher_a.get(f"/api/schedule/{ids[1]}/following")).json()
    assert r["count"] == 5 and r["with_lesson"] == 1
    assert datetime.fromisoformat(r["last"]).date() == (start + timedelta(weeks=5)).date()
    assert (await teacher_b.get(f"/api/schedule/{ids[1]}/following")).status_code == 404
    assert (await sc.get(f"/api/schedule/{ids[1]}/following")).status_code == 403

    assert (await teacher_a.delete(f"/api/schedule/{ids[1]}")).status_code == 204  # only this one
    assert await left() == [ids[0], *ids[2:]]

    # a class that is over is history: it stays when the rest of the series goes
    await teacher_a.post(f"/api/schedule/{ids[3]}/end", json={"on": True})
    assert (await teacher_a.get(f"/api/schedule/{ids[2]}/following")).json()["count"] == 3
    r = await teacher_a.delete(f"/api/schedule/{ids[2]}", params={"following": True})
    assert r.status_code == 204
    assert await left() == [ids[0], ids[3]]
    assert (await teacher_a.get(f"/api/schedule/{ids[0]}/following")).json()["count"] == 1
    await sc.aclose()


async def test_dashboard_summary_and_audit(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    _, lesson_id, page_id = await make_lesson(teacher_a)
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    await sc.put(
        f"/api/my/assignments/{a['id']}/answers",
        json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}},
    )
    await sc.post(f"/api/my/assignments/{a['id']}/submit")

    dash_a = (await teacher_a.get("/api/dashboard")).json()
    assert any(w["assignment_id"] == a["id"] and w["score"] == 1 for w in dash_a["recent"])
    dash_b = (await teacher_b.get("/api/dashboard")).json()
    assert all(w["assignment_id"] != a["id"] for w in dash_b["recent"])

    summary = {x["full_name"]: x for x in (await master.get("/api/teachers/summary")).json()}
    assert summary["Teacher A"]["submitted_30d"] >= 1 and summary["Teacher A"]["homework_30d"] >= 1

    log = (await master.get("/api/audit")).json()
    actions = {x["action"] for x in log}
    assert {"login", "assigned", "student_created", "access_set"} <= actions
    only_a = (await master.get("/api/audit", params={"user_id": log[0]["user_id"]})).json()
    assert all(x["user_id"] == log[0]["user_id"] for x in only_a)
    await sc.aclose()

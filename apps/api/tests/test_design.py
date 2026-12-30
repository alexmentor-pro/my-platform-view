"""Design 06.12.2026: staff photos for students, exam date, days in a row."""

from datetime import date, timedelta

from tests.test_stage3 import GAP, make_lesson, student_with_access

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def _upload(client, data: bytes = PNG, name: str = "me.png"):
    return await client.post("/api/auth/avatar", files={"file": (name, data, "image/png")})


async def test_teacher_photo_is_seen_only_by_own_students_and_staff(master, teacher_a, teacher_b, anon):
    r = await _upload(teacher_a)
    assert r.status_code == 200, r.text
    url = r.json()["avatar_url"]
    me = (await teacher_a.get("/api/auth/me")).json()
    assert me["avatar_url"] == url and url.startswith(f"/api/users/{me['id']}/avatar?v=")

    mine, c_mine = await student_with_access(master, teacher_a)
    other, c_other = await student_with_access(master, teacher_b)
    home = (await c_mine.get("/api/my/home")).json()
    assert home["teacher"] == {"id": me["id"], "full_name": me["full_name"], "avatar_url": url}

    got = await c_mine.get(url)
    assert got.status_code == 200 and got.content == PNG
    assert got.headers["x-content-type-options"] == "nosniff"
    assert (await c_other.get(url)).status_code == 404  # a student of teacher B
    assert (await teacher_b.get(url)).status_code == 200  # staff see colleagues
    assert (await anon.get(url)).status_code == 401
    # students have no photo endpoint of their own
    assert (await teacher_a.get(f"/api/users/{mine['id']}/avatar")).status_code == 404
    assert (
        await c_mine.post("/api/auth/avatar", files={"file": ("x.png", PNG, "image/png")})
    ).status_code == 403

    assert (await teacher_a.delete("/api/auth/avatar")).status_code == 204
    assert (await c_mine.get(url)).status_code == 404
    assert (await c_mine.get("/api/my/home")).json()["teacher"]["avatar_url"] is None
    for c in (c_mine, c_other):
        await c.aclose()


async def test_photo_must_be_a_real_image(teacher_a):
    assert (await _upload(teacher_a, b"MZ not a picture", "me.png")).status_code == 422
    assert (await _upload(teacher_a, PNG, "me.gif")).status_code == 422
    assert (
        await _upload(teacher_a, b"\xff\xd8\xff" + b"\x00" * 4 * 1024 * 1024, "big.jpg")
    ).status_code == 413
    webp = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 32
    assert (await _upload(teacher_a, webp, "me.webp")).status_code == 200
    await teacher_a.delete("/api/auth/avatar")


async def test_exam_date_reaches_the_student(master, teacher_a, teacher_b):
    s, c = await student_with_access(master, teacher_a)
    day = (date.today() + timedelta(days=186)).isoformat()
    r = await teacher_a.patch(f"/api/students/{s['id']}", json={"exam_date": day})
    assert r.status_code == 200 and r.json()["exam_date"] == day
    assert (await c.get("/api/my/home")).json()["exam_date"] == day
    assert (await teacher_b.patch(f"/api/students/{s['id']}", json={"exam_date": day})).status_code == 404
    r = await teacher_a.patch(f"/api/students/{s['id']}", json={"exam_date": None})
    assert r.json()["exam_date"] is None
    await c.aclose()


async def test_days_in_a_row(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    s, c = await student_with_access(master, teacher_a)
    assert (await c.get("/api/my/stats")).json()["summary"]["streak_days"] == 0
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    await c.put(
        f"/api/my/assignments/{a['id']}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "x"}}}
    )
    assert (await c.get("/api/my/stats")).json()["summary"]["streak_days"] == 1
    await c.aclose()


def test_streak_counts_back_from_today_or_yesterday():
    from app.stats import _streak

    today = date(2026, 12, 6)
    days = {d: 1 for d in ("2026-12-03", "2026-12-04", "2026-12-05")}
    assert _streak(days, today) == 3  # nothing yet today: the run up to yesterday still counts
    assert _streak({**days, "2026-12-06": 2}, today) == 4
    assert _streak({"2026-12-01": 1}, today) == 0

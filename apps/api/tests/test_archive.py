"""Students leave: archive (sign-in off, out of groups and future classes, history kept),
restore, and permanent deletion by the master (files and group-notes share included)."""

from datetime import UTC, datetime, timedelta

from app.core import db as dbmod
from app.core.media import private_path
from app.models import Recording
from tests.test_stage3 import make_lesson
from tests.test_stage7 import wav_bytes
from tests.test_stage8 import drain, setup

SPEAKING = {"type": "speaking", "content": {"prompt": "Describe your weekend.", "max_seconds": 60}}


async def _speaking_work(master, teacher):
    """A student with a submitted spoken answer (a private audio file) in a group with a future class."""
    a, b, s, sc = await setup(master, teacher, SPEAKING)
    url = f"/api/my/assignments/{a['id']}"
    r = await sc.post(
        f"{url}/speaking",
        data={"block_id": str(b["id"])},
        files={"file": ("a.webm", wav_bytes(2), "audio/webm")},
    )
    assert r.status_code == 204
    await sc.post(f"{url}/submit")
    await drain()
    rid = next(x["id"] for x in (await teacher.get("/api/reviews")).json() if x["assignment_id"] == a["id"])
    media = (await teacher.get(f"/api/reviews/{rid}")).json()["answer"]["media"]
    g = (await teacher.post("/api/groups", json={"name": "G-archive"})).json()
    assert (
        await teacher.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    ).status_code == 200
    soon = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    r = await teacher.post(
        "/api/schedule", json={"student_id": s["id"], "starts_at": soon, "repeat_weeks": 2}
    )
    assert r.status_code == 201
    return s, sc, g, media


def _ids(rows):
    return {x["id"] for x in rows}


async def test_archive_and_restore(master, teacher_a, teacher_b):
    s, sc, g, media = await _speaking_work(master, teacher_a)
    assert (await sc.get("/api/auth/me")).status_code == 200

    assert (await teacher_b.post(f"/api/students/{s['id']}/archive")).status_code == 404
    r = await teacher_a.post(f"/api/students/{s['id']}/archive")
    assert r.status_code == 200 and r.json()["archived"] is True

    # signed out, hidden from lists and access, out of the group and future classes
    assert (await sc.get("/api/auth/me")).status_code == 401
    assert s["id"] not in _ids((await teacher_a.get("/api/students")).json())
    assert s["id"] in _ids((await teacher_a.get("/api/students?archived=true")).json())
    assert s["id"] not in {x["student_id"] for x in (await teacher_a.get("/api/access")).json()}
    members = next(x for x in (await teacher_a.get("/api/groups")).json() if x["id"] == g["id"])["member_ids"]
    assert s["id"] not in members
    assert all(x.get("student_id") != s["id"] for x in (await teacher_a.get("/api/schedule")).json())
    # history stays: card and the submitted work are still there
    assert (await teacher_a.get(f"/api/students/{s['id']}")).status_code == 200
    assert private_path(media).is_file()

    # nothing new for an archived student
    _, lesson_id, _ = await make_lesson(teacher_a)
    r = await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})
    assert r.status_code == 422 and r.json()["detail"] == "student_archived"
    r = await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": s["id"]})
    assert r.status_code == 422
    invite = (await teacher_a.post(f"/api/students/{s['id']}/invite")).json()["url"]
    r = await sc.post(
        "/api/auth/invite/accept",
        json={"token": invite.rsplit("/", 1)[-1], "email": f"arch_{s['id']}@example.com"},
    )
    assert r.status_code == 400

    # restore: back in the group
    r = await teacher_a.post(f"/api/students/{s['id']}/restore")
    assert r.status_code == 200 and r.json()["archived"] is False
    assert s["id"] in _ids((await teacher_a.get("/api/students")).json())
    members = next(x for x in (await teacher_a.get("/api/groups")).json() if x["id"] == g["id"])["member_ids"]
    assert s["id"] in members
    await sc.aclose()


async def test_delete_only_by_master_and_only_from_archive(master, teacher_a):
    s, sc, g, media = await _speaking_work(master, teacher_a)
    # a group recording whose notes mention this student and another one
    async for db in dbmod.get_db():
        rec = Recording(
            teacher_id=(await teacher_a.get("/api/auth/me")).json()["id"],
            group_id=g["id"],
            title="t",
            held_at=datetime.now(UTC),
            file_name="x.mp3",
            kind="audio",
            size=1,
            status="ready",
            notes={
                "topic": "t",
                "students": [{"student_id": s["id"], "name": "S"}, {"student_id": 999, "name": "Z"}],
            },
        )
        db.add(rec)
        await db.commit()
        rec_id = rec.id
        break

    assert (await master.delete(f"/api/students/{s['id']}")).status_code == 409  # archive first
    await teacher_a.post(f"/api/students/{s['id']}/archive")
    assert (await teacher_a.delete(f"/api/students/{s['id']}")).status_code == 403
    assert (await master.delete(f"/api/students/{s['id']}")).status_code == 204

    assert (await master.get(f"/api/students/{s['id']}")).status_code == 404
    assert s["id"] not in _ids((await master.get("/api/students?archived=true")).json())
    assert not private_path(media).exists()
    assert all(x["student_id"] != s["id"] for x in (await master.get("/api/reviews")).json())
    async for db in dbmod.get_db():
        notes = (await db.get(Recording, rec_id)).notes
        assert [x["student_id"] for x in notes["students"]] == [999]
        break
    assert any(x["action"] == "student_deleted" for x in (await master.get("/api/audit")).json())
    await sc.aclose()


async def test_archived_students_do_not_count(master, teacher_a):
    before = (await teacher_a.get("/api/dashboard")).json()["students"]
    s = (await teacher_a.post("/api/students", json={"full_name": "Count me", "exam_code": "ege"})).json()
    assert (await teacher_a.get("/api/dashboard")).json()["students"] == before + 1
    await teacher_a.post(f"/api/students/{s['id']}/archive")
    assert (await teacher_a.get("/api/dashboard")).json()["students"] == before

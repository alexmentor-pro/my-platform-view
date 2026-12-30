"""Stage 7: recordings → transcript → notes; consent; scoping; student view."""

import io
import wave

from app.worker import process_once
from tests.test_stage3 import client, student_with_access


def wav_bytes(seconds: float = 1.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


def upload(c, **form):
    return c.post(
        "/api/recordings",
        data={k: str(v) for k, v in form.items()},
        files={"file": ("lesson.wav", wav_bytes(), "audio/wav")},
    )


async def test_recording_needs_consent_and_is_scoped(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    r = await upload(teacher_a, student_id=s["id"], title="Weather")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_recording_consent"
    await teacher_a.patch(f"/api/students/{s['id']}", json={"recording_consent": True})
    r = await upload(teacher_a, student_id=s["id"], title="Weather")
    assert r.status_code == 201 and r.json()["status"] == "queued"
    rid = r.json()["id"]

    assert (await teacher_b.get(f"/api/recordings/{rid}")).status_code == 404
    assert all(x["id"] != rid for x in (await teacher_b.get("/api/recordings")).json())
    assert (await teacher_b.get(f"/api/recordings/{rid}/media")).status_code == 404
    assert (await sc.get(f"/api/recordings/{rid}")).status_code == 403
    assert (await upload(teacher_b, student_id=s["id"])).status_code == 404
    bad = await teacher_a.post(
        "/api/recordings",
        data={"student_id": str(s["id"])},
        files={"file": ("x.exe", b"MZ", "application/x")},
    )
    assert bad.status_code == 422
    await sc.aclose()


async def test_notes_pipeline_publish_and_student_view(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    other, oc = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": "Rec group"})).json()
    for st in (s, other):
        await teacher_a.patch(f"/api/students/{st['id']}", json={"recording_consent": True})
        await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": st["id"]})
    rid = (await upload(teacher_a, group_id=g["id"], title="Weather")).json()["id"]

    while await process_once():
        pass
    rec = (await teacher_a.get(f"/api/recordings/{rid}")).json()
    assert rec["status"] == "ready", rec["error"]
    assert rec["transcript"] and rec["notes"]["topic"]
    assert "teacher" in rec["notes"]

    assert (await sc.get("/api/my/notes")).json() == []  # not published yet
    notes = rec["notes"]
    notes["students"] = [
        {
            "student_id": s["id"],
            "name": "S",
            "did_well": "ok",
            "mistakes": [{"said": "a", "better": "b", "why": "c"}],
        },
        {"student_id": other["id"], "name": "O", "did_well": "secret", "mistakes": []},
    ]
    await teacher_a.patch(f"/api/recordings/{rid}", json={"notes": notes})
    assert (await teacher_a.post(f"/api/recordings/{rid}/publish", json={"on": True})).status_code == 200

    mine = (await sc.get("/api/my/notes")).json()
    assert [n["id"] for n in mine] == [rid]
    note = (await sc.get(f"/api/my/notes/{rid}")).json()["notes"]
    assert "teacher" not in note and "students" not in note
    assert note["mine"]["mistakes"][0]["better"] == "b"
    assert "secret" not in str(note)
    # a student outside the group sees nothing
    stranger, xc = await student_with_access(master, teacher_a)
    assert (await xc.get(f"/api/my/notes/{rid}")).status_code == 404
    for c in (sc, oc, xc):
        await c.aclose()


async def test_private_files_are_not_public(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    await teacher_a.patch(f"/api/students/{s['id']}", json={"recording_consent": True})
    rid = (await upload(teacher_a, student_id=s["id"])).json()["id"]
    from app.core import db as dbmod
    from app.models import Recording

    async for db in dbmod.get_db():
        name = (await db.get(Recording, rid)).media_name
    assert (await sc.get(f"/api/media/{name}")).status_code == 404
    assert (await sc.get(f"/api/media/private%2F{name}")).status_code == 404
    assert (await teacher_a.get(f"/api/recordings/{rid}/media")).status_code == 200
    async with client() as anon:
        assert (await anon.get(f"/api/recordings/{rid}/media")).status_code == 401
    await sc.aclose()

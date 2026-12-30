"""16.12.2026: instant translation, «?» doubts on a live lesson, teacher-controlled audio and
materials of the bank attached to a homework."""

from sqlalchemy import func, select

from app.core.db import get_db
from app.models import AiCost
from tests.test_live import live_setup
from tests.test_stage3 import make_lesson, student_with_access

MATCH = {
    "type": "matching",
    "content": {
        "left": [{"id": "l1", "text": "Speaker 1"}],
        "right": [{"id": "r1", "text": "A"}, {"id": "r2", "text": "B"}],
    },
    "answer_key": {"pairs": {"l1": "r1"}},
}


async def _costs(kind: str) -> int:
    async for db in get_db():
        return await db.scalar(select(func.count()).select_from(AiCost).where(AiCost.kind == kind))
    return 0


async def test_instant_translation_is_asked_once(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    before = await _costs("vocab_translate")
    body = {"term": "lasting", "context": "These trees will leave a lasting impression on you."}
    r = await sc.post("/api/my/vocab/translate", json=body)
    assert r.status_code == 200 and r.json()["translation"]
    assert (await sc.post("/api/my/vocab/translate", json=body)).json() == r.json()  # from the cache
    assert await _costs("vocab_translate") == before + 1
    assert (await teacher_a.post("/api/my/vocab/translate", json=body)).status_code in (401, 403)
    await sc.aclose()


async def test_doubts_are_kept_clean_and_reach_the_teacher(master, teacher_a):
    a, _gap, ch, (s1, c1), (_s2, c2) = await live_setup(master, teacher_a)
    url = f"/api/my/assignments/{a['id']}/answers"
    value = {"items": {"q1": [1]}, "doubts": {"q1": [0, 1, 7], "nope": [0]}}
    assert (await c1.put(url, json={"block_id": ch["id"], "value": value})).status_code == 204
    snap = (await teacher_a.get(f"/api/live/{a['id']}/snapshot")).json()
    mine = next(s for s in snap["students"] if s["id"] == s1["id"])
    assert mine["answers"][str(ch["id"])]["value"]["doubts"] == {"q1": [0, 1]}

    _, lesson_id, page_id = await make_lesson(teacher_a)
    m = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=MATCH)).json()
    s, sc = await student_with_access(master, teacher_a)
    la = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"], "mode": "lesson"}
        )
    ).json()
    r = await sc.put(
        f"/api/my/assignments/{la['id']}/answers",
        json={
            "block_id": m["id"],
            "value": {"pairs": {"l1": "r1"}, "doubts": {"l1": ["r2", "zz"], "x": ["r1"]}},
        },
    )
    assert r.status_code == 204
    got = (await sc.get(f"/api/my/assignments/{la['id']}")).json()["answers"][str(m["id"])]
    assert got["doubts"] == {"l1": ["r2"]} and got["pairs"] == {"l1": "r1"}
    for c in (c1, c2, sc):
        await c.aclose()


async def test_teacher_controlled_audio(master, teacher_a, teacher_b):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    audio = (
        await teacher_a.post(
            f"/api/pages/{page_id}/blocks", json={"type": "audio", "content": {"url": "/api/media/x.mp3"}}
        )
    ).json()
    text = (
        await teacher_a.post(f"/api/pages/{page_id}/blocks", json={"type": "text", "content": {"text": "Hi"}})
    ).json()
    s, sc = await student_with_access(master, teacher_a)
    a = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"], "mode": "lesson"}
        )
    ).json()
    ctl = f"/api/live/{a['id']}/control"
    st = (
        await teacher_a.post(
            ctl,
            json={"action": "audio", "audio": {"block_id": audio["id"], "playing": True, "position": 12.5}},
        )
    ).json()
    assert (
        st["audio"]["block_id"] == audio["id"]
        and st["audio"]["playing"] is True
        and st["audio"]["position"] == 12.5
    )
    assert (await sc.get(f"/api/my/assignments/{a['id']}")).json()["live"]["audio"]["position"] == 12.5
    # only an audio block of this lesson; only this teacher
    assert (
        await teacher_a.post(ctl, json={"action": "audio", "audio": {"block_id": text["id"]}})
    ).status_code == 422
    assert (
        await teacher_b.post(ctl, json={"action": "audio", "audio": {"block_id": audio["id"]}})
    ).status_code == 404
    st = (await teacher_a.post(ctl, json={"action": "audio", "audio": None})).json()
    assert st["audio"] is None
    await sc.aclose()


async def test_materials_attached_to_a_homework(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    assert (await sc.post("/api/my/consent", json={"accept": True})).status_code == 200
    # an IELTS material: not in this ЕГЭ student's catalogue, opened only through the homework
    m = (
        await master.post(
            "/api/materials", json={"title": "Band 7 essays", "url": "https://a.b/c", "exam_code": "ielts"}
        )
    ).json()
    assert (await sc.get(f"/api/materials/{m['id']}")).status_code == 404
    _, lesson_id, _ = await make_lesson(teacher_a)
    hw = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"student_id": s["id"], "mode": "homework", "material_ids": [m["id"], m["id"]]},
        )
    ).json()
    assert hw["material_ids"] == [m["id"]]
    view = (await sc.get(f"/api/my/assignments/{hw['id']}")).json()
    assert view["materials"] == [{"id": m["id"], "title": "Band 7 essays", "kind": "link"}]
    assert (await sc.get(f"/api/materials/{m['id']}")).status_code == 200
    # another teacher cannot change it; the teacher takes it off — the material closes again
    assert (
        await teacher_b.patch(f"/api/assignments/{hw['id']}", json={"material_ids": []})
    ).status_code == 404
    assert (
        await teacher_a.patch(f"/api/assignments/{hw['id']}", json={"material_ids": [999999]})
    ).status_code == 422
    assert (await teacher_a.patch(f"/api/assignments/{hw['id']}", json={"material_ids": []})).json()[
        "material_ids"
    ] == []
    assert (await sc.get(f"/api/materials/{m['id']}")).status_code == 404
    assert any(r["assignment_id"] == hw["id"] for r in (await teacher_a.get("/api/homework")).json())
    await sc.aclose()


async def test_homework_only_material_opens_from_a_homework(master, teacher_a, teacher_b, tmp_path):
    """22.12.2026: two Vocabulary Databases; the second is not in the students' Materials —
    a teacher gives it with a homework. The import marks only a new entry and keeps the master's choice."""
    import json

    from app.materials.transfer import import_materials

    s, sc = await student_with_access(master, teacher_a)
    assert (await sc.post("/api/my/consent", json={"accept": True})).status_code == 200
    (tmp_path / "01.md").write_text("accommodation — жильё\n", encoding="utf-8")
    manifest = tmp_path / "materials.json"
    entry = {
        "key": "vocab-ege-test", "title": "Vocabulary Database (ЕГЭ, 12 topics)", "kind": "document",
        "exam_code": "ege", "homework_only": True,
        "files": [{"key": "topic-01", "kind": "markdown", "title": "1. Travel", "path": "01.md"}],
    }
    manifest.write_text(json.dumps({"materials": [entry]}), encoding="utf-8")
    async for db in get_db():
        assert await import_materials(db, tmp_path, manifest) == (1, 0)
    m = next(x for x in (await master.get("/api/materials")).json() if x["title"] == entry["title"])
    assert m["homework_only"] is True
    # teachers see it in the bank; the student with a paid period does not
    for staff in (teacher_a, teacher_b):
        bank = (await staff.get("/api/materials")).json()
        assert any(x["id"] == m["id"] and x["homework_only"] for x in bank)
    assert m["id"] not in {x["id"] for x in (await sc.get("/api/my/materials")).json()["items"]}
    text = f"/api/materials/{m['id']}/files/topic-01"
    assert (await sc.get(f"/api/materials/{m['id']}")).status_code == 404
    assert (await sc.get(text)).status_code == 404

    _, lesson_id, _ = await make_lesson(teacher_a)
    hw = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"student_id": s["id"], "mode": "homework", "material_ids": [m["id"]]},
        )
    ).json()
    assert (await sc.get(f"/api/my/assignments/{hw['id']}")).json()["materials"][0]["id"] == m["id"]
    assert (await sc.get(f"/api/materials/{m['id']}")).status_code == 200
    assert "жильё" in (await sc.get(text)).text
    assert m["id"] not in {x["id"] for x in (await sc.get("/api/my/materials")).json()["items"]}
    # teacher B cannot take it off; teacher A takes it off — closed again
    assert (
        await teacher_b.patch(f"/api/assignments/{hw['id']}", json={"material_ids": []})
    ).status_code == 404
    off = await teacher_a.patch(f"/api/assignments/{hw['id']}", json={"material_ids": []})
    assert off.status_code == 200
    assert (await sc.get(text)).status_code == 404

    # the master shows it to everyone; a repeated import keeps that choice
    shown = {"homework_only": False}
    assert (await teacher_a.patch(f"/api/materials/{m['id']}", json=shown)).status_code == 403
    r = await master.patch(f"/api/materials/{m['id']}", json=shown)
    assert r.status_code == 200 and r.json()["homework_only"] is False
    async for db in get_db():
        assert await import_materials(db, tmp_path, manifest) == (0, 1)
    assert (await master.get(f"/api/materials/{m['id']}")).json()["homework_only"] is False
    assert m["id"] in {x["id"] for x in (await sc.get("/api/my/materials")).json()["items"]}
    await sc.aclose()

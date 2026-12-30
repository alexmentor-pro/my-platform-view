"""IELTS writing: the AI draft waits for the teacher, the original figure is for staff only,
«First Draft» → «Review & Rewrite» keeps the learner's own original."""

from pathlib import Path

from app.content.blocks import student_view
from app.core.media import private_root
from app.worker import process_once
from tests.test_stage3 import make_lesson, student_with_access

LETTER = " ".join(f"w{i}" for i in range(160))
NAME = "ab" * 16 + ".png"


async def drain():
    while await process_once():
        pass


def task1(**extra):
    content = {"prompt": "Summarise the chart.", "exam_task": "ielts_t1a", "approve_feedback": True, **extra}
    return {"type": "writing", "content": content}


async def add(teacher, page_id, block):
    r = await teacher.post(f"/api/pages/{page_id}/blocks", json=block)
    assert r.status_code == 201, r.text
    return r.json()


async def give(teacher, lesson_id, student, **extra):
    r = await teacher.post(
        f"/api/lessons/{lesson_id}/assignments", json={"student_id": student["id"], **extra}
    )
    assert r.status_code == 201, r.text
    return f"/api/my/assignments/{r.json()['id']}", r.json()["id"]


async def review_of(teacher, aid):
    return next(r["id"] for r in (await teacher.get("/api/reviews")).json() if r["assignment_id"] == aid)


def original() -> Path:
    path = private_root() / "task1" / NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG original")
    return path


async def test_gated_review_and_private_figure(master, teacher_a, teacher_b):
    original()
    _, lesson_id, page_id = await make_lesson(teacher_a)
    await add(teacher_a, page_id, {"type": "image", "content": {"url": f"/api/media/{NAME}"}})
    b = await add(teacher_a, page_id, task1())
    s, sc = await student_with_access(master, teacher_a)
    # «immediately» must not show an unapproved draft either
    url, aid = await give(teacher_a, lesson_id, s, show_results="immediately")
    await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": LETTER}})
    assert (await sc.post(f"{url}/submit", json={"unfinished": True})).status_code == 200
    await drain()
    assert (await sc.get(url)).json()["reviews"][str(b["id"])] == {"status": "waiting_teacher"}

    rid = await review_of(teacher_a, aid)
    full = (await teacher_a.get(f"/api/reviews/{rid}")).json()
    assert [c["code"] for c in full["ai"]["criteria"]] == ["TA", "CC", "LR", "GRA"]
    assert full["figures"] == [f"/api/reviews/{rid}/figure/0"]
    got = await teacher_a.get(full["figures"][0])
    assert got.status_code == 200 and got.content == b"\x89PNG original"
    assert (await teacher_b.get(full["figures"][0])).status_code == 404
    assert (await sc.get(full["figures"][0])).status_code in (403, 404)
    assert (await teacher_a.get(f"/api/reviews/{rid}/figure/5")).status_code == 404

    path = f"/api/reviews/{rid}/approve"
    assert (await teacher_b.post(path, json={"score": 6})).status_code == 404
    assert (await teacher_a.post(path, json={"score": 6.3})).status_code == 422  # not a band
    assert (await teacher_a.post(path, json={"score": 6.5})).status_code == 200
    rv = (await sc.get(url)).json()["reviews"][str(b["id"])]
    assert rv["status"] == "ready" and rv["approved"] and rv["band"] == 6.5
    await sc.aclose()


async def test_task1_without_its_original_is_not_marked(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    await add(teacher_a, page_id, {"type": "image", "content": {"url": "/api/media/" + "cd" * 16 + ".png"}})
    b = await add(teacher_a, page_id, task1())
    s, sc = await student_with_access(master, teacher_a)
    url, aid = await give(teacher_a, lesson_id, s)
    await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": LETTER}})
    await sc.post(f"{url}/submit", json={"unfinished": True})
    await drain()
    full = (await teacher_a.get(f"/api/reviews/{await review_of(teacher_a, aid)}")).json()
    assert full["status"] == "failed" and full["ai"] == {}
    await sc.aclose()


async def test_clinic_uses_the_learners_own_draft(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    draft = await add(
        teacher_a,
        page_id,
        {
            "type": "writing",
            "content": {
                "prompt": "Draft",
                "draft_ref": "d1",
                "draft_fields": ["Intro", "Body"],
                "ai_feedback": False,
            },
        },
    )
    cfg = {
        "ref": "d1",
        "criteria": ["Clear?", "Linked?"],
        "targets": ["Intro", "Body"],
        "fields": ["Intro", "Body"],
        "example": "MODEL TEXT",
    }
    clinic = await add(
        teacher_a, page_id, {"type": "writing", "content": {"prompt": "Rewrite", "clinic": cfg}}
    )
    s, sc = await student_with_access(master, teacher_a)
    url, _ = await give(teacher_a, lesson_id, s)
    assert "MODEL TEXT" not in (await sc.get(url)).text
    value = {
        "ratings": ["Yes", "No"],
        "target": "Intro",
        "text": "Better",
        "changes": ["a", "b"],
        "original": "forged",
    }
    body = {"block_id": clinic["id"], "value": value}
    assert (await sc.put(f"{url}/answers", json=body)).status_code == 409  # no first draft yet
    r = await sc.put(f"{url}/answers", json={"block_id": draft["id"], "value": {"parts": ["one", "two"]}})
    assert r.status_code == 204
    assert (await sc.put(f"{url}/answers", json=body)).status_code == 204
    saved = (await sc.get(url)).json()["answers"][str(clinic["id"])]
    assert saved["original"] == "one\n\ntwo" and saved["original_parts"] == ["one", "two"]
    await sc.aclose()


def test_student_view_keeps_the_stored_block_intact():
    content = {"prompt": "x", "clinic": {"ref": "d", "example": "MODEL"}}
    assert "example" not in student_view("writing", content)["clinic"]
    assert content["clinic"]["example"] == "MODEL"

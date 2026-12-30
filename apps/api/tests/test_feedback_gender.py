"""Feedback says «ты сделала» to a girl (28.12.2026): the teacher sets it, every check passes it on."""

import pytest

from app.core import db as dbmod
from app.feedback import checks
from app.feedback.address import address_line, form
from app.recordings import notes
from app.vocab import exercises
from tests.test_stage3 import student_with_access


async def test_gender_set_in_the_card(master, teacher_a, teacher_b):
    s, client = await student_with_access(master, teacher_a)
    url = f"/api/students/{s['id']}"
    assert s["gender"] is None
    r = await teacher_a.patch(url, json={"gender": "f"})
    assert r.status_code == 200 and r.json()["gender"] == "f"
    assert (await teacher_a.patch(url, json={"notes": "x"})).json()["gender"] == "f"  # other edits keep it
    assert (await teacher_a.patch(url, json={"gender": "x"})).status_code == 422
    assert (await teacher_b.patch(url, json={"gender": "m"})).status_code == 404  # not their student
    assert (await client.patch(url, json={"gender": "m"})).status_code == 403
    assert (await teacher_a.patch(url, json={"gender": None})).json()["gender"] is None
    await client.aclose()


@pytest.mark.parametrize("gender", ["f", "m", None])
async def test_every_check_gets_it(master, teacher_a, monkeypatch, gender):
    s, client = await student_with_access(master, teacher_a)
    await client.aclose()
    await teacher_a.patch(f"/api/students/{s['id']}", json={"gender": gender})
    seen = {}

    async def fake(db, kind, *, content, demo, **kw):
        seen[kind] = str(content)
        return demo()

    for m in (checks, exercises):
        monkeypatch.setattr(m, "claude", fake)
    sid, essay = s["id"], " ".join(f"word{i}" for i in range(120))
    async for db in dbmod.get_db():
        await checks.ege_essay(db, "37", "task", essay, sid)
        await checks.ege_oral(db, "3", "task", "answer", 10, sid)
        await checks.ielts_writing(db, "ielts_t1g", "task", essay, sid)
        await checks.generic_answer(db, "task", "my answer is here", sid)
        await checks.generic_answer(db, "task", "my answer is here", sid, spoken=True)
        await checks.ielts_speaking(db, "task", "my answer is here", sid)
        await checks.explain(db, "task", "a", "b", sid)
        await checks.homework_summary(db, "digest", sid)
        await exercises.check_open(
            db, sid, [{"id": "1", "task": "t", "targets": ["word"], "model": "m", "answer": "word"}]
        )
        assert form(gender) in await notes.names_list(db, [(sid, "S")])
    kinds = {"ege_37", "errors_extract", "ege_oral_3", "ielts_t1g", "writing", "speaking"}
    assert kinds | {"ielts_speaking", "explain", "hw_summary", "vocab_check"} <= set(seen)
    for kind, content in seen.items():
        assert form(gender) in content, kind


async def test_no_student_no_line():
    assert await address_line(None, 0) == ""

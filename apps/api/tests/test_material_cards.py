"""Vocabulary Database topics with the course's own word-card sets (13.12.2026)."""

import itertools
import json

from app.core.db import get_db
from app.materials.transfer import import_materials
from tests.test_stage2 import client
from tests.test_telegram import SECRET, make_link

_tg = itertools.count(7_300_000_001)
CARDS = {
    "type": "cards",
    "content": {
        "instruction": "Household chores",
        "shuffle": True,
        "cards": [
            {"id": "c1", "front": "mop the floor", "back": "мыть пол", "example": "", "image": ""},
            {"id": "c2", "front": "sweep the floor", "back": "подметать пол", "example": "", "image": ""},
        ],
    },
}


async def _course(master, title: str) -> int:
    c = (await master.post("/api/courses", json={"title": title, "exam_code": "ege"})).json()
    unit = {"title": "Module 1 · Household Chores"}
    u = (await master.post(f"/api/courses/{c['id']}/units", json=unit)).json()
    for week in ("Week 1 · Before class", "Week 2 · Before class"):
        le = (await master.post(f"/api/units/{u['id']}/lessons", json={"title": week})).json()
        page = (await master.get(f"/api/lessons/{le['id']}")).json()["pages"][0]["id"]
        if week.startswith("Week 1"):
            grammar = {**CARDS, "content": {**CARDS["content"], "instruction": "have smth done"}}
            assert (await master.post(f"/api/pages/{page}/blocks", json=grammar)).status_code == 201
            assert (await master.post(f"/api/pages/{page}/blocks", json=CARDS)).status_code == 201
        else:
            second = {**CARDS, "content": {**CARDS["content"], "instruction": "Tools"}}
            assert (await master.post(f"/api/pages/{page}/blocks", json=second)).status_code == 201
    return c["id"]


def _manifest(tmp_path, course: str):
    (tmp_path / "01.md").write_text("# Module 1\n\n- **mop the floor** — мыть пол\n", encoding="utf-8")
    (tmp_path / "02.md").write_text("# Module 2\n", encoding="utf-8")
    path = tmp_path / "materials.json"
    path.write_text(json.dumps({"materials": [{
        "key": "vocab-cards-test", "title": "Vocabulary Database (cards test)", "kind": "document",
        "exam_code": "ege", "free": True,
        "files": [
            {"key": "topic-01", "kind": "markdown", "title": "Module 1 · Household Chores", "path": "01.md",
             "cards": {"course": course, "unit": "Module 1 · Household Chores",
                       "sets": ["Household chores", "Tools", "Missing set"]}},
            {"key": "topic-02", "kind": "markdown", "title": "Module 2 · Shopping", "path": "02.md"},
        ],
    }]}), encoding="utf-8")
    return path


async def test_topic_cards_come_from_the_course_without_copies(master, teacher_a, tmp_path, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "platform_login_secret", SECRET)
    title = "YeahGE cards test"
    await _course(master, title)
    manifest = _manifest(tmp_path, title)
    results = []
    for _ in range(2):  # a second import updates the same material, no duplicates
        async for db in get_db():
            results.append(await import_materials(db, tmp_path, manifest))
    assert results == [(1, 0), (0, 1)]
    mats = [m for m in (await master.get("/api/materials")).json() if m["title"].endswith("(cards test)")]
    assert len(mats) == 1
    mid = mats[0]["id"]
    assert [(f["key"], f["cards"]) for f in mats[0]["files"]] == [("topic-01", True), ("topic-02", False)]

    route = f"/api/materials/{mid}/files/topic-01/cards"
    sets = (await teacher_a.get(route)).json()
    # linked sets in the listed order; the unlinked grammar set and a missing title are left out
    assert [(s["title"], s["lesson"]) for s in sets] == [
        ("Household chores", "Week 1 · Before class"), ("Tools", "Week 2 · Before class"),
    ]
    assert [c["front"] for c in sets[0]["cards"]] == ["mop the floor", "sweep the floor"]
    assert sets[0]["cards"][0]["back"] == "мыть пол"
    assert (await teacher_a.get(f"/api/materials/{mid}/files/topic-02/cards")).json() == []
    assert (await teacher_a.get(f"/api/materials/{mid}/files/nope/cards")).status_code == 404

    async with client() as student:
        assert (await student.get(route)).status_code == 404  # signed out
        await student.post("/api/auth/telegram/link", json={"token": make_link(next(_tg))})
        assert (await student.get(route)).status_code == 404  # no consent yet
        assert (await student.post("/api/my/consent", json={"accept": True})).status_code == 200
        got = await student.get(route)
        assert got.status_code == 200 and [s["title"] for s in got.json()] == ["Household chores", "Tools"]
        assert "answer_key" not in got.text

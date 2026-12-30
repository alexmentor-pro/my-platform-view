"""Word cards (README 3.8): practice block — marks are saved, never scored, visible in the live lesson."""

from app.content.blocks import BlockError, grade, validate_block
from tests.test_stage3 import GAP, make_lesson, student_with_access

CARDS = {
    "type": "cards",
    "content": {
        "instruction": "Learn the words.",
        "cards": [
            {"id": "c1", "front": "commute", "back": "ездить на работу", "example": "I commute by train."},
            {"id": "c2", "front": "make redundant", "back": "уволить по сокращению"},
            {"id": "c3", "front": "overtime"},
        ],
    },
}


def test_validation():
    content, key = validate_block("cards", CARDS["content"], None)
    assert content["shuffle"] is True and key == {}
    for bad in (
        {"cards": []},
        {"cards": [{"id": "c1", "front": ""}]},
        {"cards": [{"id": "c1", "front": "a"}, {"id": "c1", "front": "b"}]},
    ):
        try:
            validate_block("cards", bad, None)
        except BlockError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_marks_are_items_without_points():
    g = grade("cards", CARDS["content"], {}, {"known": ["c1", "zzz"], "learning": ["c2", "c1"]})
    assert g.items == {"c1": True, "c2": False} and g.points == 0 and g.max_points == 0
    assert grade("cards", CARDS["content"], {}, None).items == {}


async def test_student_practice_does_not_change_the_score(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    cards = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=CARDS)).json()
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    s, sc = await student_with_access(master, teacher_a)
    a = (
        await teacher_a.post(
            f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"], "mode": "lesson"}
        )
    ).json()
    url = f"/api/my/assignments/{a['id']}"

    r = await sc.put(
        f"{url}/answers", json={"block_id": cards["id"], "value": {"known": ["c1"], "learning": ["c3"]}}
    )
    assert r.status_code == 204
    await sc.put(f"{url}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "went"}}})
    assert (await sc.get(url)).json()["answers"][str(cards["id"])] == {"known": ["c1"], "learning": ["c3"]}

    # the live panel lists the cards with the student's marks
    snap = (await teacher_a.get(f"/api/live/{a['id']}/snapshot")).json()
    live = next(b for b in snap["blocks"] if b["id"] == cards["id"])
    assert live["items"] == ["c1", "c2", "c3"]
    st = next(x for x in snap["students"] if x["id"] == s["id"])
    assert st["answers"][str(cards["id"])]["items"] == {"c1": True, "c3": False}

    for block_id, value in (await sc.get(url)).json()["answers"].items():
        r = await sc.put(f"{url}/answers", json={"block_id": int(block_id), "value": value, "hand_in": True})
        assert r.status_code == 204
    res = (await teacher_a.get(f"/api/assignments/{a['id']}/results")).json()
    row = next(x for x in res if x["student_id"] == s["id"])
    assert row["score"] == 1 and row["max_score"] == 1  # only the gap counts
    # «ещё учу» is not a mistake to explain
    r = await sc.post(f"{url}/explain", json={"block_id": cards["id"], "item": "c3"})
    assert r.status_code == 422
    await sc.aclose()

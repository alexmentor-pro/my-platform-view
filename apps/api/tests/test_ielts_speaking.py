"""IELTS Speaking in a live lesson: the teacher's questions stay with the teacher, the Part 2 card opens
on the teacher's press, and the teacher sets the Pronunciation band."""

from app.content.blocks import student_view, validate_block
from tests.test_ielts_review_gate import add, drain, give, review_of
from tests.test_stage3 import make_lesson, student_with_access
from tests.test_stage7 import wav_bytes

BASE = {"exam_task": "ielts_speaking", "approve_feedback": True, "vocabulary": ["split the bills"]}
PART1 = {"type": "speaking", "content": {
    **BASE, "part": "1", "prompt": "Your teacher will ask you about homes.",
    "teacher_questions": "1. SECRET question?"}}
CARD = {"type": "speaking", "content": {
    **BASE, "part": "2", "prompt": "Describe a home CARDTEXT.", "open_by_teacher": True,
    "teacher_questions": "SECRET follow-up?"}}


def block(view: dict, bid: int) -> dict:
    return next(b for p in view["pages"] for b in p["blocks"] if b["id"] == bid)["content"]


async def record(client, url, block_id):
    file = ("a.webm", wav_bytes(2), "audio/webm")
    return await client.post(f"{url}/speaking", data={"block_id": block_id}, files={"file": file})


def test_plain_speaking_blocks_do_not_change():
    content, _ = validate_block("speaking", {"prompt": "Say it."}, {})
    assert not {"part", "teacher_questions", "open_by_teacher", "vocabulary"} & set(content)
    assert student_view("speaking", content) == content


async def test_card_opens_on_the_teachers_press(master, teacher_a, teacher_b):
    _, lesson_id, page_id = await make_lesson(teacher_a, "Speaking")
    one = await add(teacher_a, page_id, PART1)
    card = await add(teacher_a, page_id, CARD)
    s, sc = await student_with_access(master, teacher_a)
    url, aid = await give(teacher_a, lesson_id, s, mode="lesson")

    view = (await sc.get(url)).json()
    assert "SECRET" not in str(view) and "CARDTEXT" not in str(view) and "split the bills" not in str(view)
    assert block(view, card["id"])["hidden"] is True
    assert "homes" in block(view, one["id"])["prompt"]

    control = f"/api/live/{aid}/control"
    press = {"action": "card", "block_id": card["id"], "on": True}
    assert (await teacher_b.post(control, json=press)).status_code == 404
    assert (await sc.post(control, json=press)).status_code == 403
    assert (await teacher_a.post(control, json={**press, "block_id": one["id"]})).status_code == 422
    # the teacher's panel has the questions
    assert "SECRET question" in (await teacher_a.get(f"/api/live/{aid}/snapshot")).text

    # «show to everyone» does not carry the questions or an unopened card either
    spot = {"action": "spotlight", "spotlight": {"block_id": card["id"], "value": {}, "label": ""}}
    st = (await teacher_a.post(control, json=spot)).json()
    assert "SECRET" not in str(st) and "CARDTEXT" not in str(st)

    assert (await teacher_a.post(control, json=press)).json()["cards_open"] == [card["id"]]
    view = (await sc.get(url)).json()
    assert "CARDTEXT" in block(view, card["id"])["prompt"] and "SECRET" not in str(view)

    r = await record(sc, url, card["id"])
    assert r.status_code == 204, r.text
    assert (await teacher_a.post(control, json={**press, "on": False})).json()["cards_open"] == []
    # the student who has answered keeps the card next to the recording
    assert "CARDTEXT" in block((await sc.get(url)).json(), card["id"])["prompt"]
    await sc.aclose()


async def test_other_speaking_reviews_keep_three_criteria(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a, "Old speaking")
    b = await add(teacher_a, page_id, {"type": "speaking", "content": {
        "prompt": "Talk about it.", "exam_task": "ielts_speaking"}})
    s, sc = await student_with_access(master, teacher_a)
    url, aid = await give(teacher_a, lesson_id, s)
    assert (await record(sc, url, b["id"])).status_code == 204
    assert (await sc.post(f"{url}/submit", json={"unfinished": True})).status_code == 200
    await drain()
    rid = await review_of(teacher_a, aid)
    ai = (await teacher_a.get(f"/api/reviews/{rid}")).json()["ai"]
    assert [c["code"] for c in ai["criteria"]] == ["FC", "LR", "GRA"]
    ai["criteria"][0]["score"] = 6.5  # as before: no whole-band rule for these
    r = await teacher_a.post(f"/api/reviews/{rid}/approve", json={"final": ai, "score": 6})
    assert r.status_code == 200
    await sc.aclose()


async def test_teacher_sets_pronunciation(master, teacher_a):
    _, lesson_id, page_id = await make_lesson(teacher_a, "Speaking review")
    b = await add(teacher_a, page_id, PART1)
    s, sc = await student_with_access(master, teacher_a)
    url, aid = await give(teacher_a, lesson_id, s)
    r = await record(sc, url, b["id"])
    assert r.status_code == 204, r.text
    assert (await sc.post(f"{url}/submit", json={"unfinished": True})).status_code == 200
    await drain()
    assert (await sc.get(url)).json()["reviews"][str(b["id"])] == {"status": "waiting_teacher"}
    rid = await review_of(teacher_a, aid)
    ai = (await teacher_a.get(f"/api/reviews/{rid}")).json()["ai"]
    bands = {c["code"]: c["score"] for c in ai["criteria"]}
    assert bands == {"FC": 6, "LR": 6, "GRA": 6, "P": None}

    path = f"/api/reviews/{rid}/approve"
    # no Pronunciation band yet
    assert (await teacher_a.post(path, json={"final": ai, "score": 6})).status_code == 422
    ai["criteria"][3]["score"] = 7
    assert (await teacher_a.post(path, json={"final": ai, "score": 6})).status_code == 200
    seen = (await sc.get(url)).json()["reviews"][str(b["id"])]
    assert seen["status"] == "ready" and seen["band"] == 6 and seen["criteria"][3]["score"] == 7
    await sc.aclose()

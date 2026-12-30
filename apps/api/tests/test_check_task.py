"""28.12.2026: a student checks one task of a homework at a time, without handing in the rest."""

from app.feedback import checks
from tests.test_stage3 import CHOICE, GAP, make_lesson, student_with_access
from tests.test_stage7 import wav_bytes
from tests.test_stage8 import LETTER, drain, writing

RIGHT = {"gaps": {"1": "went"}}
NOTES = {"type": "speaking", "content": {"prompt": "Talk.", "max_seconds": 60, "ai_feedback": False}}


async def homework(master, teacher, blocks, **body):
    _, lesson_id, page_id = await make_lesson(teacher)
    made = []
    for b in blocks:
        r = await teacher.post(f"/api/pages/{page_id}/blocks", json=b)
        assert r.status_code < 300, r.text
        made.append(r.json())
    s, sc = await student_with_access(master, teacher)
    body = {"mode": "homework", "student_id": s["id"], "show_results": "immediately", **body}
    a = (await teacher.post(f"/api/lessons/{lesson_id}/assignments", json=body)).json()
    return a, made, s, sc, f"/api/my/assignments/{a['id']}"


def put(sc, url, block, value, **extra):
    return sc.put(f"{url}/answers", json={"block_id": block["id"], "value": value, **extra})


async def test_one_task_is_checked_the_rest_stay_open(master, teacher_a, teacher_b):
    a, (gap, ch), s, sc, url = await homework(master, teacher_a, [GAP, CHOICE])
    d = (await sc.get(url)).json()
    assert d["check_tasks"] is True and d["results"] == {}
    assert (await put(sc, url, gap, RIGHT, hand_in=True)).status_code == 204

    d = (await sc.get(url)).json()
    assert d["submitted"] is False and d["submitted_blocks"] == [gap["id"]]
    assert d["score"] is None  # no result of the whole work yet
    assert list(d["results"]) == [str(gap["id"])]  # the key of the other task is not sent
    assert d["results"][str(gap["id"])]["points"] == 1
    assert "answer_key" not in str(d)
    r = await sc.post(f"{url}/blocks/{ch['id']}/explanations")
    assert r.status_code >= 400
    assert (await put(sc, url, gap, {"gaps": {"1": "goed"}})).status_code == 409  # final
    assert (await put(sc, url, ch, {"items": {"q1": [0]}})).status_code == 204  # still open

    # the teacher sees which task is handed in; the homework itself is not
    me = (await teacher_a.get(f"/api/live/{a['id']}/snapshot")).json()["students"][0]
    assert me["submitted"] is False
    assert me["answers"][str(gap["id"])]["submitted"] and not me["answers"][str(ch["id"])]["submitted"]
    bell = (await teacher_a.get("/api/handins")).json()["items"]
    assert not any(x["assignment_id"] == a["id"] for x in bell)
    assert (await teacher_b.get(f"/api/live/{a['id']}/snapshot")).status_code == 404

    r = await sc.post(f"{url}/submit", json={})
    assert r.status_code == 200 and r.json()["max_score"] == 2  # both tasks, each counted once
    await sc.aclose()


async def test_the_last_checked_task_hands_the_homework_in(master, teacher_a):
    a, (gap, ch), s, sc, url = await homework(master, teacher_a, [GAP, CHOICE])
    await put(sc, url, gap, RIGHT, hand_in=True)
    assert (await put(sc, url, ch, {"items": {"q1": [1]}}, hand_in=True)).status_code == 204
    d = (await sc.get(url)).json()
    assert d["submitted"] and (d["score"], d["max_score"]) == (2, 2) and d["check_tasks"] is False
    bell = (await teacher_a.get("/api/handins")).json()["items"]
    assert sum(x["assignment_id"] == a["id"] for x in bell) == 1
    assert (await sc.post(f"{url}/submit", json={})).status_code == 409
    await sc.aclose()


async def test_empty_fields_need_a_yes(master, teacher_a):
    two = {
        "type": "gap_fill",
        "content": {"text": "I [[1]] home, you [[2]] out.", "mode": "input"},
        "answer_key": {"gaps": {"1": ["went"], "2": ["go"]}},
    }
    a, (gap, letter), s, sc, url = await homework(master, teacher_a, [two, writing()])
    r = await put(sc, url, gap, RIGHT, hand_in=True)
    assert r.status_code == 409 and r.json()["detail"] == "not_complete:1"
    assert (await sc.get(url)).json()["results"] == {}
    assert (await put(sc, url, gap, RIGHT, hand_in=True, unfinished=True)).status_code == 204
    res = (await sc.get(url)).json()["results"][str(gap["id"])]
    assert (res["points"], res["max_points"]) == (1, 2)
    # there is nothing to check in an empty letter
    r = await put(sc, url, letter, {"text": " "}, hand_in=True, unfinished=True)
    assert r.status_code == 409
    # the checked task is not asked about again: only the letter is left
    assert (await sc.post(f"{url}/submit", json={})).json()["detail"] == "not_complete:1"
    await put(sc, url, letter, {"text": LETTER})
    debt = next(x for x in (await sc.get("/api/my/home")).json()["assignments"] if x["id"] == a["id"])
    # the gap task is done although one field stayed empty: only «Сдать» is left
    assert (debt["status"], debt["done"], debt["total"]) == ("in_progress", 2, 2)
    assert (await sc.post(f"{url}/submit", json={})).status_code == 200
    await sc.aclose()


async def test_ai_checks_a_letter_once(master, teacher_a, monkeypatch):
    calls = []
    real = checks.claude

    async def counted(db, kind, **kw):
        calls.append(kind)
        return await real(db, kind, **kw)

    monkeypatch.setattr(checks, "claude", counted)
    a, (letter, gap), s, sc, url = await homework(master, teacher_a, [writing(), GAP])
    assert (await put(sc, url, letter, {"text": LETTER}, hand_in=True)).status_code == 204
    assert (await sc.get(url)).json()["reviews"][str(letter["id"])]["status"] == "pending"
    await drain()
    before = (await sc.get(url)).json()
    ready = before["reviews"][str(letter["id"])]
    assert ready["status"] == "ready" and ready["score"] == 4 and before["submitted"] is False
    n = len(calls)
    assert n >= 1

    await put(sc, url, gap, RIGHT)
    assert (await sc.post(f"{url}/submit", json={})).status_code == 200
    after = (await sc.get(url)).json()["reviews"][str(letter["id"])]
    assert after == ready  # the ready feedback stays where it was
    await drain()
    assert len(calls) == n  # and is not paid for twice
    await sc.aclose()


async def test_returned_task_is_open_again(master, teacher_a):
    a, (letter, gap), s, sc, url = await homework(master, teacher_a, [writing(), GAP])
    await put(sc, url, letter, {"text": LETTER}, hand_in=True)
    await drain()
    rows = (await teacher_a.get(f"/api/reviews?student_id={s['id']}")).json()
    assert len(rows) == 1  # the teacher can check it before the whole homework is in
    r = await teacher_a.post(f"/api/reviews/{rows[0]['id']}/return", json={"teacher_comment": "Again"})
    assert r.status_code == 200, r.text
    assert (await sc.get(url)).json()["submitted_blocks"] == []
    assert (await put(sc, url, letter, {"text": LETTER + " more"}, hand_in=True)).status_code == 204
    await drain()
    assert (await sc.get(url)).json()["reviews"][str(letter["id"])]["status"] == "ready"
    await sc.aclose()


async def test_a_recording_can_be_sent_alone(master, teacher_a):
    talk = {"type": "speaking", "content": {"prompt": "Talk.", "max_seconds": 60}}
    a, (block, gap, notes), s, sc, url = await homework(master, teacher_a, [talk, GAP, NOTES])
    assert (await put(sc, url, block, {}, hand_in=True)).status_code == 422  # nothing recorded
    for b in (block, notes):
        r = await sc.post(
            f"{url}/speaking",
            data={"block_id": str(b["id"])},
            files={"file": ("a.webm", wav_bytes(2), "audio/webm")},
        )
        assert r.status_code == 204, r.text
    assert (await put(sc, url, block, {}, hand_in=True)).status_code == 204
    assert (await sc.get(url)).json()["reviews"][str(block["id"])]["status"] == "pending"
    # nobody checks this one: it goes in with the whole homework
    assert (await put(sc, url, notes, {}, hand_in=True)).status_code == 409
    await put(sc, url, gap, RIGHT, hand_in=True)
    assert (await sc.get(url)).json()["submitted"] is False
    await sc.aclose()


async def test_not_where_the_teacher_checks_first_and_not_in_a_test(master, teacher_a):
    for body in ({"show_results": "after_review"}, {"mode": "exam"}):
        a, (gap, ch), s, sc, url = await homework(master, teacher_a, [GAP, CHOICE], **body)
        d = (await sc.get(url)).json()
        assert d["check_tasks"] is False
        r = await put(sc, url, gap, RIGHT, hand_in=True)
        assert r.status_code == 409 and r.json()["detail"] == "whole_work_only"
        assert (await sc.get(url)).json()["results"] == {}
        await sc.aclose()


async def test_the_script_opens_when_the_page_is_checked(master, teacher_a):
    script = {"type": "text", "content": {"text": "He went home.", "script": True}}
    a, (_, gap, ch), s, sc, url = await homework(master, teacher_a, [script, GAP, CHOICE], hide_scripts=True)

    async def shown():
        return "He went home." in (await sc.get(url)).text

    assert not await shown()
    await put(sc, url, gap, RIGHT, hand_in=True)
    assert not await shown()  # it would give away the second task
    await put(sc, url, ch, {"items": {"q1": [1]}}, hand_in=True)
    assert await shown()
    await sc.aclose()

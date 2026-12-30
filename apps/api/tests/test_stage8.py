"""Stage 8: AI reviews of writing and speaking, teacher review, limits, costs."""

from app.feedback.checks import ege_word_tokens, truncate_if_needed
from app.worker import process_once
from tests.test_stage3 import GAP, make_lesson, student_with_access
from tests.test_stage7 import wav_bytes

LETTER = " ".join(["word"] * 0) + " ".join(f"w{i}" for i in range(120))


def writing(task="ege_37"):
    return {"type": "writing", "content": {"prompt": "Write a letter to Ben.", "exam_task": task}}


async def setup(master, teacher, block, show="immediately"):
    _, lesson_id, page_id = await make_lesson(teacher)
    b = (await teacher.post(f"/api/pages/{page_id}/blocks", json=block)).json()
    s, sc = await student_with_access(master, teacher)
    a = (
        await teacher.post(
            f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"], "show_results": show}
        )
    ).json()
    return a, b, s, sc


async def drain():
    while await process_once():
        pass


def test_ege_word_count_rules():
    assert len(ege_word_tokens("he / she said 50 % didn't didn't well-known")) == 5
    assert truncate_if_needed("a " * 50, "37")[2] == "below"
    text, n, v = truncate_if_needed(" ".join(f"w{i}" for i in range(160)), "37")
    assert n == 160 and v == 140 and len(text.split()) == 140
    assert truncate_if_needed(" ".join(f"w{i}" for i in range(150)), "37")[2] is None


async def test_ege_writing_review_shown_immediately(master, teacher_a):
    a, b, s, sc = await setup(master, teacher_a, writing())
    url = f"/api/my/assignments/{a['id']}"
    await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": LETTER}})
    await sc.post(f"{url}/submit")
    assert (await sc.get(url)).json()["reviews"][str(b["id"])]["status"] == "pending"
    await drain()
    rv = (await sc.get(url)).json()["reviews"][str(b["id"])]
    assert rv["status"] == "ready" and rv["format"] == "ege"
    assert rv["score"] == 4 and rv["max_score"] == 6 and rv["word_count"] == 120
    assert [c["code"] for c in rv["criteria"]] == ["К1", "К2", "К3"]
    assert all(e["quote"] in LETTER for e in rv["errors"])
    await sc.aclose()


async def test_short_work_scores_zero_without_ai(master, teacher_a):
    a, b, s, sc = await setup(master, teacher_a, writing())
    url = f"/api/my/assignments/{a['id']}"
    await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": "Too short."}})
    await sc.post(f"{url}/submit")
    await drain()
    rv = (await sc.get(url)).json()["reviews"][str(b["id"])]
    assert rv["score"] == 0 and "НИЖЕ" in rv["text"]
    await sc.aclose()


async def test_after_review_approve_and_return(master, teacher_a, teacher_b):
    a, b, s, sc = await setup(master, teacher_a, writing("ielts_t2"), show="after_review")
    url = f"/api/my/assignments/{a['id']}"
    await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": LETTER}})
    await sc.post(f"{url}/submit")
    await drain()
    assert (await sc.get(url)).json()["reviews"][str(b["id"])]["status"] == "waiting_teacher"

    rows = (await teacher_a.get("/api/reviews")).json()
    rid = next(r["id"] for r in rows if r["assignment_id"] == a["id"])
    assert (await teacher_b.get(f"/api/reviews/{rid}")).status_code == 404
    assert all(r["id"] != rid for r in (await teacher_b.get("/api/reviews")).json())
    full = (await teacher_a.get(f"/api/reviews/{rid}")).json()
    assert full["ai"]["band"] == 6 and full["answer"]["text"] == LETTER

    # return for rework → the student edits and submits again → checked again
    r = await teacher_a.post(f"/api/reviews/{rid}/return", json={"teacher_comment": "Add a conclusion"})
    assert r.status_code == 200
    view = (await sc.get(url)).json()
    assert (
        view["submitted"] is False and view["reviews"][str(b["id"])]["teacher_comment"] == "Add a conclusion"
    )
    assert (
        await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": LETTER + " end"}})
    ).status_code == 204
    await sc.post(f"{url}/submit")
    await drain()
    r = await teacher_a.post(
        f"/api/reviews/{rid}/approve", json={"score": 6.5, "teacher_comment": "Well done"}
    )
    assert r.json()["approved"] is True
    rv = (await sc.get(url)).json()["reviews"][str(b["id"])]
    assert (
        rv["status"] == "ready"
        and rv["approved"]
        and rv["score"] == 6.5
        and rv["teacher_comment"] == "Well done"
    )
    await sc.aclose()


async def test_weekly_limit(master, teacher_a):
    await master.put("/api/ai/settings", json={"weekly_limit": 0})
    try:
        a, b, s, sc = await setup(master, teacher_a, writing("ielts_t2"))
        url = f"/api/my/assignments/{a['id']}"
        await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": LETTER}})
        await sc.post(f"{url}/submit")
        rv = (await sc.get(url)).json()["reviews"][str(b["id"])]
        assert rv == {"status": "skipped", "reason": "weekly_limit"}
    finally:
        await master.put("/api/ai/settings", json={"weekly_limit": 30})
    await sc.aclose()


async def test_speaking_upload_and_review(master, teacher_a, teacher_b):
    block = {"type": "speaking", "content": {"prompt": "Describe your weekend.", "max_seconds": 60}}
    a, b, s, sc = await setup(master, teacher_a, block)
    url = f"/api/my/assignments/{a['id']}"
    r = await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"media": "../../etc/passwd"}})
    assert r.status_code == 422
    r = await sc.post(
        f"{url}/speaking",
        data={"block_id": str(b["id"])},
        files={"file": ("a.webm", wav_bytes(2), "audio/webm")},
    )
    assert r.status_code == 204
    assert (await sc.get(f"{url}/audio/{b['id']}")).status_code == 200
    await sc.post(f"{url}/submit")
    await drain()
    rv = (await sc.get(url)).json()["reviews"][str(b["id"])]
    assert rv["status"] == "ready" and rv["transcript"]
    rid = next(r["id"] for r in (await teacher_a.get("/api/reviews")).json() if r["assignment_id"] == a["id"])
    assert (await teacher_a.get(f"/api/reviews/{rid}/audio")).status_code == 200
    assert (await teacher_b.get(f"/api/reviews/{rid}/audio")).status_code == 404
    await sc.aclose()


async def test_explain_is_cached_and_costs_are_logged(master, teacher_a):
    a, b, s, sc = await setup(master, teacher_a, GAP)
    url = f"/api/my/assignments/{a['id']}"
    await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"gaps": {"1": "goed"}}})
    assert (await sc.post(f"{url}/explain", json={"block_id": b["id"], "item": "1"})).status_code == 409
    await sc.post(f"{url}/submit")
    r1 = await sc.post(f"{url}/explain", json={"block_id": b["id"], "item": "1"})
    assert r1.status_code == 200 and "went" in r1.json()["text"]
    before = (await master.get("/api/ai/costs")).json()["calls"]
    r2 = await sc.post(f"{url}/explain", json={"block_id": b["id"], "item": "1"})
    assert r2.json() == r1.json()
    assert (await master.get("/api/ai/costs")).json()["calls"] == before  # served from cache
    assert (await sc.post(f"{url}/summary")).status_code == 200
    assert (await teacher_a.get("/api/ai/costs")).status_code == 403
    usage = (await teacher_a.get(f"/api/ai/usage/{s['id']}")).json()
    assert usage["limit"] >= 1
    await sc.aclose()


async def test_interview_review_gets_the_questions(master, teacher_a, monkeypatch):
    """EGE oral 3: the questions are only in the audio; the AI takes them from the script, the student
    does not get them in the task."""
    from app.feedback import checks

    seen = []

    async def fake(db, task_no, task, transcript, duration, student_id, images=()):
        seen.append((task_no, task))
        return {"format": "ege", "text": "", "score": 3, "max_score": 5, "criteria": [], "errors": []}

    monkeypatch.setattr(checks, "ege_oral", fake)
    _, lesson_id, page_id = await make_lesson(teacher_a)

    async def add(type_, **content):
        r = await teacher_a.post(f"/api/pages/{page_id}/blocks", json={"type": type_, "content": content})
        assert r.status_code == 201, r.text
        return r.json()

    say = {"prompt": "Answer five questions.", "exam_task": "ege_oral_3"}
    await add("text", text="1 Where do you live?", script=True)
    first = await add("speaking", **say)
    await add("text", text="Exam task")
    await add("audio", url="/api/media/0123456789abcdef.mp3")
    second = await add("speaking", **say)
    await add("text", text="1 Do you like reading?", script=True)
    printed = await add("speaking", prompt="1 Who? 2 What? 3 Why?", exam_task="ege_oral_3")
    await add("text", text="Another script", script=True)
    s, sc = await student_with_access(master, teacher_a)
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    url = f"/api/my/assignments/{a['id']}"
    for b in (first, second, printed):
        up = await sc.post(
            f"{url}/speaking",
            data={"block_id": str(b["id"])},
            files={"file": ("a.webm", wav_bytes(2), "audio/webm")},
        )
        assert up.status_code == 204, up.text
    await sc.post(f"{url}/submit")
    await drain()
    tasks = [t for no, t in seen if no == "3"]
    assert len(tasks) == 3
    assert "Where do you live?" in tasks[0] and "reading" not in tasks[0]
    assert "Do you like reading?" in tasks[1] and "Where do you live?" not in tasks[1]
    assert tasks[2] == "1 Who? 2 What? 3 Why?"
    await sc.aclose()

"""The student's history (Progress) and «feedback is ready» notes on the home page (12.12.2026)."""

from app.learn.history import bot_history, review_state
from tests.test_stage3 import GAP, make_lesson, student_with_access
from tests.test_stage8 import LETTER, drain, setup, writing


async def test_feedback_note_and_history_follow_the_teacher(master, teacher_a):
    a, b, s, sc = await setup(master, teacher_a, writing())
    url = f"/api/my/assignments/{a['id']}"
    await sc.put(f"{url}/answers", json={"block_id": b["id"], "value": {"text": LETTER}})
    await sc.post(f"{url}/submit")

    # being checked: no note yet, the work is in the history once
    assert (await sc.get("/api/my/home")).json()["feedback"] == []
    rows = (await sc.get("/api/my/history")).json()
    mine = [r for r in rows if r["assignment_id"] == a["id"]]
    assert len(mine) == 1 and mine[0]["feedback"] == "pending" and mine[0]["kind"] == "homework"

    await drain()
    note = (await sc.get("/api/my/home")).json()["feedback"][0]
    assert note["assignment_id"] == a["id"] and note["block_id"] == b["id"]
    assert note["by_teacher"] is False and note["spoken"] is False
    row = next(r for r in (await sc.get("/api/my/history")).json() if r["assignment_id"] == a["id"])
    assert row["feedback"] == "ai" and row["block_id"] == b["id"] and row["source"] == "platform"
    assert row["status"] == "submitted" and row["score"] == 4 and row["max_score"] == 6

    # the teacher confirms with a new score: the note and the history show the teacher's review
    rid = next(r["id"] for r in (await teacher_a.get("/api/reviews")).json() if r["assignment_id"] == a["id"])
    await teacher_a.post(f"/api/reviews/{rid}/approve", json={"score": 5, "teacher_comment": "Good"})
    note = (await sc.get("/api/my/home")).json()["feedback"][0]
    assert note["by_teacher"] is True
    row = next(r for r in (await sc.get("/api/my/history")).json() if r["assignment_id"] == a["id"])
    assert row["feedback"] == "teacher"
    rv = (await sc.get(url)).json()["reviews"][str(b["id"])]
    assert rv["approved"] and rv["score"] == 5 and rv["teacher_comment"] == "Good"
    await sc.aclose()


async def test_history_is_the_students_own(master, teacher_a, teacher_b):
    _, lesson_id, page_id = await make_lesson(teacher_a)
    gap = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=GAP)).json()
    s, mine = await student_with_access(master, teacher_a)
    other, theirs = await student_with_access(master, teacher_b)
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    await mine.put(
        f"/api/my/assignments/{a['id']}/answers", json={"block_id": gap["id"], "value": {"gaps": {"1": "x"}}}
    )

    assert [r["assignment_id"] for r in (await mine.get("/api/my/history")).json()] == [a["id"]]
    assert (await theirs.get("/api/my/history")).json() == []
    assert (await teacher_a.get("/api/my/history")).status_code in (401, 403)
    await mine.aclose()
    await theirs.aclose()


def test_bot_rows_once_each_and_ai_only():
    bot = {
        "ege": {
            "writing": [
                {
                    "id": 7,
                    "at": "2026-12-10T10:00:00",
                    "task": "38",
                    "score": 9,
                    "max_score": 14,
                    "prompt": "Project",
                    "feedback": "K1: 3/4",
                }
            ],
            "variants": [{"id": 3, "at": "2026-12-09T10:00:00", "variant": 12, "total": 30}],
        },
        "ielts": {
            "writing": [
                {
                    "id": 7,
                    "at": "2026-12-08T10:00:00",
                    "task": "task2",
                    "band": 6.5,
                    "prompt": "Essay",
                    "feedback": "TR 6",
                }
            ]
        },
    }
    rows = bot_history(bot)
    assert [r["key"] for r in rows] == ["tg:ege:7", "tg:var:3", "tg:ielts:7"]  # same id, different works
    assert {r["source"] for r in rows} == {"telegram"}
    assert rows[0]["feedback"] == "ai" and rows[1]["feedback"] is None and rows[2]["band"] == 6.5
    assert bot_history(None) == []


def test_review_state():
    assert review_state([]) is None
    assert review_state([{"status": "pending"}]) == "pending"
    assert review_state([{"status": "ready", "approved": False}, {"status": "pending"}]) == "ai"
    assert review_state([{"status": "ready", "approved": True}, {"status": "ready"}]) == "teacher"

from tests.test_live_homework import course_with_homework
from tests.test_stage3 import CHOICE, student_with_access


async def test_optional_grade_after_core(master, teacher_a, teacher_b):
    _, lesson, _, _, core, _ = await course_with_homework(teacher_a)
    sid = lesson["id"]
    page = (
        await teacher_a.post(
            f"/api/lessons/{sid}/pages",
            json={
                "title": "Extension",
                "layout": {"optional_practice": True},
            },
        )
    ).json()
    path = f"/api/pages/{page['id']}/blocks"
    opt = (await teacher_a.post(path, json=CHOICE)).json()
    await teacher_a.post(path, json={"type": "text", "content": {"text": "script", "script": True}})
    student, c = await student_with_access(master, teacher_a)
    _, outsider = await student_with_access(master, teacher_b)
    for mode in ("homework", "lesson", "exam"):
        assignment = (
            await teacher_a.post(
                f"/api/lessons/{sid}/assignments",
                json={
                    "student_id": student["id"],
                    "mode": mode,
                    "hide_scripts": True,
                },
            )
        ).json()
        url = f"/api/my/assignments/{assignment['id']}"
        submit = f"{url}/submit?practice_page={page['id']}"
        assert (await outsider.post(submit)).status_code == 404
        if mode == "exam":
            assert (await c.post(submit)).status_code == 404
            continue
        assert (await c.post(submit)).status_code == 409
        if mode == "homework":
            await c.put(url + "/answers", json={"block_id": core["id"], "value": {"gaps": {"1": "went"}}})
            result = (await c.post(url + "/submit")).json()
            assert result["score"] == result["max_score"] == 1
        before = (await c.get(url)).json()
        assert str(opt["id"]) not in before["results"]
        assert next(p for p in before["pages"] if p["id"] == page["id"])["blocks"][-1]["content"]["hidden"]
        answer = {"block_id": opt["id"], "value": {"items": {"q1": [0]}}}
        assert (await c.put(url + "/answers", json=answer)).status_code == 204
        for _ in range(2):
            r = (await c.post(submit)).json()
            assert r["score"] == 0 and r["max_score"] == 1
        assert (await c.put(url + "/answers", json=answer)).status_code == 409
        after = (await c.get(url)).json()
        assert (
            next(p for p in after["pages"] if p["id"] == page["id"])["blocks"][-1]["content"]["text"]
            == "script"
        )
        assert after["results"][str(opt["id"])]["points"] == 0
        for k in ("submitted", "score", "max_score"):
            assert before[k] == after[k]

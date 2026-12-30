"""AI gets the task itself: its photos and the page; the teacher hears every recording (28.12.2026)."""

import secrets

from app.core.media import media_root
from app.feedback import checks
from tests.test_stage3 import make_lesson, student_with_access
from tests.test_stage7 import wav_bytes
from tests.test_stage8 import drain


def picture() -> tuple[dict, bytes]:
    name, data = secrets.token_hex(16) + ".png", b"\x89PNG\r\n\x1a\n" + secrets.token_bytes(40)
    (media_root() / name).write_bytes(data)
    return {"type": "image", "content": {"url": f"/api/media/{name}", "caption": ""}}, data


def text(value: str, **extra) -> dict:
    return {"type": "text", "content": {"text": value, **extra}}


def speaking(prompt: str, **extra) -> dict:
    return {"type": "speaking", "content": {"prompt": prompt, "max_seconds": 180, **extra}}


async def page_of(teacher, blocks: list[dict]) -> tuple[int, list[dict]]:
    _, lesson_id, page_id = await make_lesson(teacher)
    made = []
    for b in blocks:
        r = await teacher.post(f"/api/pages/{page_id}/blocks", json=b)
        assert r.status_code < 300, r.text
        made.append(r.json())
    return lesson_id, made


async def record(master, teacher, lesson_id: int, block: dict, mode="homework"):
    s, sc = await student_with_access(master, teacher)
    body = {"student_id": s["id"], "mode": mode, "show_results": "immediately"}
    a = (await teacher.post(f"/api/lessons/{lesson_id}/assignments", json=body)).json()
    url = f"/api/my/assignments/{a['id']}"
    r = await sc.post(
        f"{url}/speaking",
        data={"block_id": str(block["id"])},
        files={"file": ("a.webm", wav_bytes(2), "audio/webm")},
    )
    assert r.status_code == 204, r.text
    return a, s, sc, url


def catch(monkeypatch) -> list[dict]:
    """The AI requests as they are sent."""
    calls = []

    async def fake(db, kind, **kw):
        calls.append({"kind": kind, **kw})
        return kw["demo"]()

    monkeypatch.setattr(checks, "claude", fake)
    return calls


def sent(call: dict) -> tuple[str, list[str]]:
    c = call["content"]
    if isinstance(c, str):
        return c, []
    pictures = [x["source"]["data"] for x in c if x["type"] == "image"]
    return next(x["text"] for x in c if x["type"] == "text"), pictures


def b64(*data: bytes) -> list[str]:
    import base64

    return [base64.b64encode(x).decode() for x in data]


async def test_oral_4_gets_its_own_photos(master, teacher_a, monkeypatch):
    """Sixteen tasks can stand on one page: only the photos of this one are sent."""
    calls = catch(monkeypatch)
    (p1, _), (p2, _), (p3, d3), (p4, d4), (p5, _) = (picture() for _ in range(5))
    lesson_id, made = await page_of(teacher_a, [
        text("Set 1"), p1, p2, speaking("Ways to travel", exam_task="ege_oral_4"),
        text("Set 2"), p3, p4, text("Photo 1 (left), Photo 2 (right)"),
        speaking("Modern inventions", exam_task="ege_oral_4"),
        text("**Suggested answer.** Hi Lilia", teacher_only=True), text("Set 3"), p5,
    ])
    _, _, sc, url = await record(master, teacher_a, lesson_id, made[8])
    await sc.post(f"{url}/submit", json={"unfinished": True})
    await drain()
    call = next(c for c in calls if c["kind"] == "ege_oral_4")
    message, pictures = sent(call)
    assert pictures == b64(d3, d4)
    assert "Modern inventions" in message and "фотографии из задания" in message
    assert "Suggested answer" not in message
    # the teacher sees the same photos beside the recording
    row = next(r for r in (await teacher_a.get("/api/reviews")).json() if r["lesson_id"] == lesson_id)
    figures = (await teacher_a.get(f"/api/reviews/{row['id']}")).json()["figures"]
    assert [(await teacher_a.get(f)).content for f in figures] == [d3, d4]
    await sc.aclose()


async def test_oral_4_without_photos_says_so(master, teacher_a, monkeypatch):
    calls = catch(monkeypatch)
    gone, _ = picture()
    (media_root() / gone["content"]["url"].rsplit("/", 1)[1]).unlink()
    lesson_id, made = await page_of(teacher_a, [gone, speaking("Birthdays", exam_task="ege_oral_4")])
    _, _, sc, url = await record(master, teacher_a, lesson_id, made[1])
    await sc.post(f"{url}/submit")
    await drain()
    message, pictures = sent(next(c for c in calls if c["kind"] == "ege_oral_4"))
    assert not pictures and "Фотографии из задания недоступны" in message
    assert (await sc.get(url)).json()["reviews"][str(made[1]["id"])]["status"] == "ready"
    await sc.aclose()


async def test_other_answers_get_the_page(master, teacher_a, monkeypatch):
    """«Read the text above aloud»: the text, the script and the pictures; no model answers, no keys."""
    calls = catch(monkeypatch)
    p1, d1 = picture()
    gap = {
        "type": "gap_fill",
        "content": {"text": "Ranulph [[1]] the desert.", "mode": "input"},
        "answer_key": {"gaps": {"1": ["secretanswer"]}},
    }
    lesson_id, made = await page_of(teacher_a, [
        text("Noise pollution harms whales."), p1, gap,
        text("**Audioscript**\n\nWelcome back.", teacher_only=True),
        text("**Suggested answer:** I agree.", teacher_only=True),
        text("**Script & Keys** (1 yoga)", teacher_only=True),
        speaking("Read the text above aloud."),
        {"type": "writing", "content": {"prompt": "Write three questions about the text."}},
    ])
    _, _, sc, url = await record(master, teacher_a, lesson_id, made[6])
    answer = {"block_id": made[7]["id"], "value": {"text": "Why are whales in danger?"}}
    await sc.put(f"{url}/answers", json=answer)
    await sc.post(f"{url}/submit", json={"unfinished": True})
    await drain()
    for kind in ("speaking", "writing"):
        message, pictures = sent(next(c for c in calls if c["kind"] == kind))
        assert "harms whales" in message and "Welcome back" in message and "the desert" in message, kind
        assert pictures == b64(d1), kind
        assert not any(x in message for x in ("I agree", "1 yoga", "secretanswer")), kind
    await sc.aclose()


async def test_teacher_hears_recordings_in_class_and_homework(master, teacher_a, teacher_b):
    """Before the answer is handed in, and in tasks nobody checks («ЕГЭ Extended» discussions)."""
    for mode, extra in (("lesson", {"exam_task": "ege_oral_4"}), ("homework", {"ai_feedback": False})):
        lesson_id, made = await page_of(teacher_a, [text("Discuss."), speaking("Do you agree?", **extra)])
        a, s, sc, _ = await record(master, teacher_a, lesson_id, made[1], mode)
        path = f"/api/live/{a['id']}/audio/{s['id']}/{made[1]['id']}"
        assert (await teacher_a.get(path)).status_code == 200, mode
        assert (await master.get(path)).status_code == 200, mode
        assert (await teacher_b.get(path)).status_code == 404, mode
        assert (await sc.get(path)).status_code == 403, mode
        assert (await teacher_a.get(path.replace(f"/audio/{s['id']}/", "/audio/999999/"))).status_code == 404
        assert (await teacher_a.get(path.rsplit("/", 1)[0] + f"/{made[0]['id']}")).status_code == 404
        await sc.aclose()

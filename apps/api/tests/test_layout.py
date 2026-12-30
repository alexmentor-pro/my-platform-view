"""Page layouts: the text on the left, the tasks on the right on reading pages (app/content/layout.py)."""

from types import SimpleNamespace as B

from app.content.layout import fix_reading_pages, reading_layout
from app.core import db as dbmod
from app.importer.run import choose_layout
from tests.test_stage3 import CHOICE, make_lesson

PASSAGE = "The town hall reopened last spring. " * 20  # ~700 characters


def test_reading_layout_puts_passages_and_media_left():
    blocks = [
        B(id=1, type="text", content={"text": "Read the text and answer the questions."}),
        B(id=2, type="text", content={"text": PASSAGE}),
        B(id=3, type="image", content={"url": "/media/x.png"}),
        B(id=4, type="choice", content={}),
        B(id=5, type="text", content={"text": PASSAGE, "script": True}),  # audioscripts never count
        B(id=6, type="text", content={"text": PASSAGE, "teacher_only": True}),
    ]
    assert reading_layout(blocks) == {
        "preset": "reading",
        "columns": {"1": "right", "2": "left", "3": "left", "4": "right", "5": "right", "6": "right"},
    }
    assert reading_layout(blocks, left={2})["columns"]["3"] == "right"


def test_an_audioscript_alone_does_not_make_a_reading_page():
    script = B(id=1, type="text", content={"text": PASSAGE * 2, "script": True})
    task = B(id=2, type="choice", content={})
    assert choose_layout([script, task]) == {"preset": "single"}
    assert choose_layout([B(id=1, type="text", content={"text": PASSAGE * 2}), task]) == {"preset": "reading"}


async def test_fix_reading_pages_moves_the_text_left(teacher_a):
    course_id, lesson_id, page_id = await make_lesson(teacher_a, "Reading fix")
    title = "Reading-layout course"
    await teacher_a.patch(f"/api/courses/{course_id}", json={"title": title})
    url = f"/api/pages/{page_id}/blocks"

    def text_block(t: str) -> dict:
        return {"type": "text", "content": {"text": t}}

    head = (await teacher_a.post(url, json=text_block("Task 1. Choose A, B or C."))).json()
    ch = (await teacher_a.post(url, json=CHOICE)).json()
    text = (await teacher_a.post(url, json=text_block("**Town hall**\n\n" + PASSAGE))).json()
    spec = {title: ["**Town hall**", "**Not in this course**"]}

    async for db in dbmod.get_db():
        rows = await fix_reading_pages(db, apply=False, pages=spec)
    assert [r["status"] for r in rows] == ["changed", "missing"]
    assert rows[0]["page_id"] == page_id and rows[0]["before"] == "single" and rows[0]["right"] == 2
    lesson = (await teacher_a.get(f"/api/lessons/{lesson_id}")).json()
    assert lesson["pages"][0]["layout"].get("preset", "single") == "single"  # a dry run writes nothing

    async for db in dbmod.get_db():
        await fix_reading_pages(db, apply=True, pages=spec)
    lesson = (await teacher_a.get(f"/api/lessons/{lesson_id}")).json()
    assert lesson["pages"][0]["layout"] == {
        "preset": "reading",
        "columns": {str(head["id"]): "right", str(ch["id"]): "right", str(text["id"]): "left"},
    }
    async for db in dbmod.get_db():
        rows = await fix_reading_pages(db, apply=False, pages=spec)
    assert rows[0]["status"] == "ok"  # a second run changes nothing

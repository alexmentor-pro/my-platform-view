"""Stage 4: docx → blocks conversion rules and the batch import."""

import io
from pathlib import Path

import docx
from sqlalchemy import select

from app.content.blocks import grade
from app.core import db as dbmod
from app.importer.convert import convert_task, gap_source_from_runs, parse_key_line
from app.importer.run import run
from app.models import Block, Course, Lesson, Page


def p(text, roles=None, runs=None, lst=None, **kw):
    e = {"type": "p", "text": text, **kw}
    if roles:
        e["roles"] = roles
    if runs:
        e["runs"] = runs
    if lst is not None:
        e["list"] = {"num_id": lst, "level": 0}
    return e


def task(*els, title="Vocabulary", num="2"):
    return {"num": num, "title": title, "elements": list(els)}


def types(r):
    return [b.type for b in r.blocks]


# ── unit rules ───────────────────────────────────────────────────────────


def test_parse_key_line_shapes():
    assert parse_key_line("1b 2b 3c") == [(1, "b"), (2, "b"), (3, "c")]
    assert parse_key_line("1C, 2D, 3C") == [(1, "C"), (2, "D"), (3, "C")]
    assert parse_key_line("1. False 2. Not stated") == [(1, "False"), (2, "Not stated")]


def test_underlined_words_become_gaps_but_not_underlined_instructions():
    sent = p(
        "He flooded the bathroom.",
        runs=[{"t": "He ", "m": []}, {"t": "flooded", "m": ["u"]}, {"t": " the bathroom.", "m": []}],
    )
    assert gap_source_from_runs(sent) == "He {flooded} the bathroom."
    whole = p("Watch the video", runs=[{"t": "Watch the video", "m": ["u"]}])
    assert gap_source_from_runs(whole) is None


def test_gap_group_with_word_bank():
    r = convert_task(
        task(
            p("Fill in the gaps:"),
            p("Urban/suburban/rural/smog"),
            p(
                "A rural setting.",
                runs=[{"t": "A ", "m": []}, {"t": "rural", "m": ["u"]}, {"t": " setting.", "m": []}],
                lst=7,
            ),
            p("Urban areas.", runs=[{"t": "Urban", "m": ["u"]}, {"t": " areas.", "m": []}], lst=7),
        )
    )
    gap = next(b for b in r.blocks if b.type == "gap_fill")
    assert gap.content["bank"] == ["Urban", "suburban", "rural", "smog"]
    assert gap.answer_key["gaps"] == {"1": ["rural"], "2": ["Urban"]}
    assert grade("gap_fill", gap.content, gap.answer_key, {"gaps": {"1": "rural", "2": "urban"}}).points == 2


def test_blank_items_plus_key_list_become_gaps():
    r = convert_task(
        task(
            p("We're having a \tIt isn't usually so hot.", lst=3),
            p("There may be a \tif the river rises.", lst=3),
            p("KEYS:", roles=["key_header"]),
            p("heatwave", roles=["key"], lst=4),
            p("flood", roles=["key"], lst=4),
        )
    )
    gap = next(b for b in r.blocks if b.type == "gap_fill")
    assert gap.answer_key["gaps"] == {"1": ["heatwave"], "2": ["flood"]}
    assert "[[1]]" in gap.content["text"]


def test_questions_with_options_and_key_before_them():
    r = convert_task(
        task(
            p("Read the text and choose the correct option."),
            p("KEYS: 1B, 2A"),
            p("What did Braille invent?", lst=15),
            p("a language", lst=16),
            p("a way to read", lst=16),
            p("a dog", lst=16),
            p("Option B - explained here."),
            p("Where is the dog?", lst=15),
            p("at home", lst=17),
            p("in the park", lst=17),
            title="Reading Part 3",
        )
    )
    ch = next(b for b in r.blocks if b.type == "choice")
    assert [len(i["options"]) for i in ch.content["items"]] == [3, 2]
    assert ch.answer_key["items"] == {"q1": [1], "q2": [0]}
    notes = [b for b in r.blocks if b.content.get("teacher_only")]
    assert any("Option B" in b.content["text"] for b in notes)  # explanation kept for the teacher


def test_true_false_statements():
    r = convert_task(
        task(
            p("Are the sentences true, false or not stated?"),
            p("Braille was born blind.", lst=19),
            p("Keller taught.", lst=19),
            p("Keys: 1. False 2. Not stated"),
        )
    )
    ch = next(b for b in r.blocks if b.type == "choice")
    assert ch.content["variant"] == "tfng" and ch.answer_key["items"] == {"q1": [1], "q2": [2]}


def test_unmatched_key_is_kept_as_flagged_teacher_note():
    r = convert_task(task(p("Discuss the questions."), p("Keys: 1a 2b")))
    note = r.blocks[-1]
    assert note.content["teacher_only"] and "1a 2b" in note.content["text"]
    assert note.flags


def test_writing_task_with_sample():
    r = convert_task(
        task(
            p("You have received an email from Ben. Write 100-140 words."),
            p("Suggested answers:", roles=["key_header"]),
            p("Dear Ben, thanks for your letter...", roles=["key"]),
            title="Writing an email",
        )
    )
    w = r.blocks[0]
    assert w.type == "writing" and (w.content["min_words"], w.content["max_words"]) == (100, 140)
    assert w.content["exam_task"] == "ege_37" and "Dear Ben" in w.answer_key["sample"]


def test_teacher_notes_video_and_source_lines():
    r = convert_task(
        task(
            p("Ask your students what a forecast is.", roles=["teacher_note"]),
            p("https://youtu.be/nxtaMdu55Ug", urls=["https://youtu.be/nxtaMdu55Ug"]),
        )
    )
    assert types(r) == ["text", "video"] and r.blocks[0].content["teacher_only"]
    assert r.source[0].startswith("Ask your students")


# ── batch import ─────────────────────────────────────────────────────────


def _make_docx(path: Path):
    d = docx.Document()
    d.add_paragraph("Lesson 1")
    d.add_paragraph("TASK 1. Vocabulary")
    para = d.add_paragraph("It was a ")
    para.add_run("heatwave").underline = True
    para.add_run(" last week.")
    d.add_paragraph("TASK 2. Speaking")
    d.add_paragraph("Discuss the weather with your partner.")
    buf = io.BytesIO()
    d.save(buf)
    path.write_bytes(buf.getvalue())


async def test_import_folder_creates_course_and_skips_duplicates(tmp_path, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "media_dir", str(tmp_path / "media"))
    src = tmp_path / "src"
    src.mkdir()
    _make_docx(src / "U3.docx")

    assert await run(src, "Импорт-тест", "master@example.com", "ege", dry=False) == 0
    assert await run(src, "Импорт-тест", "master@example.com", "ege", dry=False) == 0  # second time: skipped

    async for db in dbmod.get_db():
        course = (await db.execute(select(Course).where(Course.title == "Импорт-тест"))).scalar_one()
        lessons = (await db.execute(select(Lesson))).scalars().all()
        mine = [le for le in lessons if (le.source or {}).get("file_name") == "U3.docx"]
        assert len(mine) == 1 and mine[0].title == "Lesson 1"
        assert mine[0].source["reviewed"] is False
        pages = (
            (await db.execute(select(Page).where(Page.lesson_id == mine[0].id).order_by(Page.position)))
            .scalars()
            .all()
        )
        assert [pg.title for pg in pages] == ["TASK 1. Vocabulary", "TASK 2. Speaking"]
        blocks = (await db.execute(select(Block).where(Block.page_id == pages[0].id))).scalars().all()
        assert [b.type for b in blocks] == ["gap_fill"]
        assert blocks[0].answer_key == {"gaps": {"1": ["heatwave"]}}
        assert course.exam_code == "ege"


async def test_review_flags_and_reviewed_mark(master, tmp_path, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "media_dir", str(tmp_path / "media"))
    src = tmp_path / "src2"
    src.mkdir()
    d = docx.Document()
    d.add_paragraph("Lesson 1")
    d.add_paragraph("TASK 1. Listening")
    d.add_paragraph("Keys: 1a 2b")  # key without questions → flagged
    d.save(str(src / "U9.docx"))
    await run(src, "Флаги-тест", "master@example.com", None, dry=False)

    courses = (await master.get("/api/courses")).json()
    c = next(x for x in courses if x["title"] == "Флаги-тест")
    course = (await master.get(f"/api/courses/{c['id']}")).json()
    brief = course["units"][0]["lessons"][0]
    assert brief["imported"] and not brief["reviewed"] and brief["flags"] == 1

    lesson = (await master.get(f"/api/lessons/{brief['id']}")).json()
    flagged_id = next(iter(lesson["source"]["flags"]))
    assert lesson["source"]["pages"]  # source text for the review screen
    await master.patch(
        f"/api/blocks/{flagged_id}", json={"content": {"text": "Ключи: 1a 2b", "teacher_only": True}}
    )
    await master.patch(f"/api/lessons/{brief['id']}", json={"reviewed": True})
    brief = (await master.get(f"/api/courses/{c['id']}")).json()["units"][0]["lessons"][0]
    assert brief["reviewed"] and brief["flags"] == 0


async def test_convert_text_block_to_task_and_media_access(master, teacher_b, anon, tmp_path, monkeypatch):
    from app.core.config import get_settings
    from app.core.media import save_bytes

    monkeypatch.setattr(get_settings(), "media_dir", str(tmp_path / "m"))
    c = (await master.post("/api/courses", json={"title": "Конвертация"})).json()
    u = (await master.post(f"/api/courses/{c['id']}/units", json={"title": "U"})).json()
    le = (await master.post(f"/api/units/{u['id']}/lessons", json={"title": "L"})).json()
    page = (await master.get(f"/api/lessons/{le['id']}")).json()["pages"][0]
    b = (
        await master.post(
            f"/api/pages/{page['id']}/blocks",
            json={"type": "text", "content": {"text": "It was a heatwave."}},
        )
    ).json()
    r = await master.post(
        f"/api/blocks/{b['id']}/convert",
        json={
            "type": "gap_fill",
            "content": {"text": "It was a [[1]]."},
            "answer_key": {"gaps": {"1": ["heatwave"]}},
        },
    )
    assert r.status_code == 200 and r.json()["type"] == "gap_fill" and r.json()["id"] == b["id"]
    bad = await master.post(
        f"/api/blocks/{b['id']}/convert", json={"type": "gap_fill", "content": {"text": "no gaps"}}
    )
    assert bad.status_code == 422
    assert (
        await teacher_b.post(
            f"/api/blocks/{b['id']}/convert", json={"type": "text", "content": {"text": "x"}}
        )
    ).status_code == 404

    url = save_bytes(b"\x89PNG fake", ".png")
    assert (await anon.get(url)).status_code == 401
    assert (await master.get(url)).status_code == 200
    assert (await master.get("/api/media/..%2F..%2Fetc%2Fpasswd")).status_code == 404

"""«Почему ошибка?» explains the place the student asked about (30.12.2026): the AI gets that gap marked,
the other gaps filled in, and the texts of the page."""

from types import SimpleNamespace

import pytest

from app.feedback import checks
from app.feedback.evidence import gap_line, one_gap
from tests.test_stage3 import make_lesson, student_with_access

RESEARCH = {
    "type": "gap_fill",
    "content": {
        "instruction": "Fill in the gaps: research / experiment.",
        "bank": ["research", "experiment"],
        "text": "1. They are carrying out some fascinating [[1]] on the language of dolphins.\n"
        "2. Some people believe that [[2]] on animals should be banned.\n"
        "3. We can only find the best solution by [[3]].",
    },
    "answer_key": {"gaps": {"1": ["research"], "2": ["experiments"], "3": ["experiment", "experimenting"]}},
}
HEADINGS = {
    "type": "matching",
    "content": {
        "instruction": "Match the titles to the texts.",
        "left": [{"id": "l1", "text": "Text F"}, {"id": "l2", "text": "Text G"}],
        "right": [{"id": "r1", "text": "Danger for space missions"}, {"id": "r2", "text": "Costly junk"}],
    },
    "answer_key": {"pairs": {"l1": "r1", "l2": "r2"}},
}


@pytest.fixture
def seen(monkeypatch):
    calls = []

    async def fake(db, kind, **kw):
        calls.append((kind, kw["content"]))
        return "**ok**"

    monkeypatch.setattr(checks, "claude", fake)
    return calls


async def handed_in(master, teacher, answers, *blocks):
    """A lesson with these blocks, given as homework and handed in with `answers` ({block number: value})."""
    _, lesson_id, page_id = await make_lesson(teacher)
    made = []
    for b in blocks:
        r = await teacher.post(f"/api/pages/{page_id}/blocks", json=b)
        assert r.status_code == 201, r.text
        made.append(r.json())
    s, sc = await student_with_access(master, teacher)
    body = {"student_id": s["id"], "show_results": "immediately"}
    a = (await teacher.post(f"/api/lessons/{lesson_id}/assignments", json=body)).json()
    url = f"/api/my/assignments/{a['id']}"
    for n, value in answers.items():
        r = await sc.put(f"{url}/answers", json={"block_id": made[n]["id"], "value": value})
        assert r.status_code == 204, r.text
    assert (await sc.post(f"{url}/submit")).status_code in (200, 204)
    return url, made, sc


async def test_the_gap_asked_about_is_marked(master, teacher_a, seen):
    value = {"gaps": {"1": "Researches", "2": "experiments", "3": "Researching"}}
    url, (b,), sc = await handed_in(master, teacher_a, {0: value}, RESEARCH)
    r = await sc.post(f"{url}/explain", json={"block_id": b["id"], "item": "3"})
    assert r.json() == {"text": "**ok**"}
    kind, content = seen[-1]
    assert kind == "explain" and "[[" not in content
    assert "(его пропуск отмечен [___]): 3. We can only find the best solution by [___]." in content
    assert "some fascinating research on the language" in content  # the other gaps are filled in
    assert "Инструкция: Fill in the gaps" in content and "Слова на выбор: research; experiment" in content
    assert "Ответ ученика в этом месте: Researching" in content
    # the other mistake of the same task is a question of its own
    await sc.post(f"{url}/explain", json={"block_id": b["id"], "item": "1"})
    assert "[___]): 1. They are carrying out some fascinating [___] on" in seen[-1][1]

    # the summary names the sentence of every mistake, not the beginning of the exercise
    assert (await sc.post(f"{url}/summary")).status_code == 200
    kind, digest = seen[-1]
    assert kind == "hw_summary"
    assert "«3. We can only find the best solution by [___].» — ответ «Researching»" in digest
    await sc.aclose()


async def test_an_edited_task_gets_a_new_explanation(master, teacher_a, seen):
    value = {"gaps": {"1": "research", "2": "experiments", "3": "by hand"}}
    url, (b,), sc = await handed_in(master, teacher_a, {0: value}, RESEARCH)
    ask = {"block_id": b["id"], "item": "3"}
    for _ in range(2):
        await sc.post(f"{url}/explain", json=ask)
    assert len(seen) == 1  # the same mistake is explained once
    key = {"gaps": {**RESEARCH["answer_key"]["gaps"], "3": ["trial and error"]}}
    assert (await teacher_a.patch(f"/api/blocks/{b['id']}", json={"answer_key": key})).status_code == 200
    await sc.post(f"{url}/explain", json=ask)
    assert len(seen) == 2 and "Правильный ответ: trial and error" in seen[-1][1]
    await sc.aclose()


async def test_headings_come_with_the_texts(master, teacher_a, seen):
    texts = {"type": "text", "content": {"text": "F. Old satellites may hit a rocket.\nG. Cleaning is dear."}}
    note = {"type": "text", "content": {"text": "Private note for the teacher.", "teacher_only": True}}
    url, made, sc = await handed_in(
        master, teacher_a, {2: {"pairs": {"l1": "r2", "l2": "r1"}}}, texts, note, HEADINGS
    )
    r = await sc.post(f"{url}/explain", json={"block_id": made[2]["id"], "item": "l1"})
    assert r.status_code == 200
    content = seen[-1][1]
    assert "ученик: Text F" in content and "Old satellites may hit a rocket." in content
    assert "Варианты: Danger for space missions; Costly junk" in content
    assert "Private note" not in content
    await sc.aclose()


async def test_no_text_is_said_plainly(master, teacher_a, seen):
    url, (b,), sc = await handed_in(master, teacher_a, {0: {"pairs": {"l1": "r2", "l2": "r1"}}}, HEADINGS)
    assert (await sc.post(f"{url}/explain", json={"block_id": b["id"], "item": "l1"})).status_code == 200
    assert "Текста или записи к заданию здесь нет." in seen[-1][1]
    await sc.aclose()


def _gaps(text, **gaps):
    return SimpleNamespace(content={"text": text}, answer_key={"gaps": {k[1:]: v for k, v in gaps.items()}})


def test_a_passage_gives_only_the_sentence():
    text = (
        "[[1]] police arrested Smith for [[2]] attempted theft. He was caught breaking into [[3]] store. "
        + "The front door was forced open. " * 10
        + "A passer-by had telephoned [[4]] police station."
    )
    b = _gaps(text, _1=["The"], _2=["-", "no article"], _3=["a"], _4=["the"])
    assert gap_line(b, "3") == "He was caught breaking into [___] store."
    assert gap_line(b, "2") == "The police arrested Smith for [___] attempted theft."
    assert "for attempted theft" in one_gap(b, "4")  # «no article» leaves no dash in the text


def test_a_very_long_sentence_is_cut_around_the_gap():
    b = _gaps("word " * 200 + "[[1]]" + " word" * 200, _1=["x"])
    line = gap_line(b, "1", 160)
    assert "[___]" in line and len(line) <= 160

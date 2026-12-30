"""EGE task 38: the check gets the survey (a table or a chart) the student writes about."""

import pytest

from app.feedback import checks
from app.feedback.evidence import _survey_table
from tests.test_stage3 import make_lesson, student_with_access
from tests.test_stage8 import drain

TABLE = {
    "rows": [["Food", "Number of respondents (%)"], ["Meat", "34"], ["Eggs", "27%"], ["Vegetables", "10"]],
    "header": True,
    "caption": "The survey question: What is your favourite kind of food?",
}
CHECKLIST = {"rows": [["Criterion", "Done?"], ["1. Opening statement", ""], ["2. Facts with %", "2–3"]]}
CHART = "Television: 30%\nThe radio: 15%"
PICTURE = {"url": "/api/media/0123456789abcdef.png", "caption": "What mass media?"}


@pytest.fixture
def seen(monkeypatch):
    tasks = []

    async def fake(db, no, task, work, student_id):
        tasks.append((work, task))
        return {"format": "ege", "text": "", "score": 9, "max_score": 14, "criteria": [], "errors": []}

    monkeypatch.setattr(checks, "ege_essay", fake)
    return tasks


async def hand_in(master, teacher, blocks):
    """A page of (type, content, answer_key); the student answers every written task with its number.
    Returns what the student's lesson looked like before and after the check."""
    _, lesson_id, page_id = await make_lesson(teacher)
    written = []
    for type_, content, *key in blocks:
        body = {"type": type_, "content": content, "answer_key": key[0] if key else {}}
        r = await teacher.post(f"/api/pages/{page_id}/blocks", json=body)
        assert r.status_code == 201, r.text
        if type_ == "writing":
            written.append(r.json()["id"])
    s, sc = await student_with_access(master, teacher)
    a = (
        await teacher.post(
            f"/api/lessons/{lesson_id}/assignments",
            json={"student_id": s["id"], "show_results": "immediately"},
        )
    ).json()
    url = f"/api/my/assignments/{a['id']}"
    before = (await sc.get(url)).text
    for n, bid in enumerate(written):
        r = await sc.put(f"{url}/answers", json={"block_id": bid, "value": {"text": str(n)}})
        assert r.status_code == 204, r.text
    await sc.post(f"{url}/submit")
    await drain()
    after = (await sc.get(url)).text
    await sc.aclose()
    return before, after


def essay(prompt, task="ege_38", sample=""):
    content = {"instruction": "Write 200–250 words.", "prompt": prompt, "exam_task": task}
    return "writing", content, {"sample": sample}


async def test_each_task_gets_its_own_data_and_nothing_else(master, teacher_a, seen):
    before, after = await hand_in(
        master,
        teacher_a,
        [
            ("text", {"text": "Useful phrases for the page"}),
            ("table", TABLE),
            ("table", CHECKLIST),
            ("text", {"text": "Teacher's note: 34% is the key", "teacher_only": True}),
            essay("Food project.", sample="Sample one: people like meat"),
            ("text", {"text": "**Sample answer** Many people like meat"}),
            ("image", PICTURE, {"data": CHART}),
            essay("Media project."),
            essay("Project without data."),
        ],
    )
    tasks = [task for _, task in sorted(seen)]
    assert tasks == [
        "Write 200–250 words.\nFood project.\n\nData (table):\n"
        "The survey question: What is your favourite kind of food?\n"
        "Food: Number of respondents (%)\nMeat: 34%\nEggs: 27%\nVegetables: 10%",
        f"Write 200–250 words.\nMedia project.\n\nData (chart):\nWhat mass media?\n{CHART}",
        "Write 200–250 words.\nProject without data.",
    ]
    # the figures of the chart are for the check and the teacher only
    for page in (before, after):
        assert "What mass media?" in page and "Television" not in page and "answer_key" not in page


async def test_chart_without_figures_does_not_borrow_a_table(master, teacher_a, seen):
    await hand_in(master, teacher_a, [("table", TABLE), ("image", PICTURE), essay("Media project.")])
    assert seen == [("0", "Write 200–250 words.\nMedia project.")]


async def test_letter_gets_no_survey(master, teacher_a, seen):
    await hand_in(master, teacher_a, [("table", TABLE), essay("Write to Ben.", task="ege_37")])
    assert seen == [("0", "Write 200–250 words.\nWrite to Ben.")]


async def test_teacher_edits_the_figures_of_a_chart(teacher_a):
    _, _, page_id = await make_lesson(teacher_a)
    picture = {"type": "image", "content": PICTURE}
    b = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=picture)).json()
    assert b["answer_key"] == {}
    for data, saved in ((CHART, {"data": CHART}), (" ", {})):
        r = await teacher_a.patch(f"/api/blocks/{b['id']}", json={"answer_key": {"data": data}})
        assert r.status_code == 200 and r.json()["answer_key"] == saved


def test_only_a_survey_counts_as_data():
    rows = [["Fantasy, sci-fi", "42 %"], ["**Comedy**", "18 %"]]
    assert _survey_table({"rows": rows}) == "Fantasy, sci-fi: 42 %\nComedy: 18 %"  # no header, no caption
    two = {"rows": [["", "Boys (%)", "Girls (%)"], ["Football", "40", "12,5"], ["Chess", "8", "9"]]}
    assert _survey_table(two).endswith("Football: 40%, 12,5%\nChess: 8%, 9%")
    for other in (
        CHECKLIST,
        {"rows": [["Student A", "Student B"], ["Describe the data", "Compare 2 options"]]},
        {"rows": [["Criterion", "Points"], ["K1", "3"], ["K2", "3"]], "header": True},
        {"rows": [["", ""]]},
    ):
        assert _survey_table(other) == ""

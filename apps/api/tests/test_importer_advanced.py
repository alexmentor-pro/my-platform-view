"""EGE Advanced importer: answer-position balance, spelling variants and proofreading fixes."""

from collections import Counter

import pytest

from app.importer import advanced
from app.importer.advanced import apply_fixes, balance_answers, page_code, with_spelling_variants
from app.importer.advanced_fixes import Fix
from app.importer.convert import Draft, TaskResult


def _choice_page(title: str, count: int = 7) -> TaskResult:
    # Like the DOCX keys: the right answer is always option 1.
    numbers = [str(n) for n in range(1, count + 1)]
    items = [{"id": n, "prompt": f"Gap {n}", "options": [f"right{n}", "b", "c", "d"]} for n in numbers]
    block = Draft("choice", {"instruction": "", "items": items}, {"items": {n: [0] for n in numbers}})
    return TaskResult(title, [block], [])


def test_choice_answers_are_spread_and_keys_follow_the_options():
    page = _choice_page("Task 6 · Multiple Choice — Vocabulary (ЕГЭ format) · SET A")
    report = balance_answers(1, [("Core Skills Practice", [page])])

    block = page.blocks[0]
    positions = [block.answer_key["items"][item["id"]][0] for item in block.content["items"]]
    assert sorted(Counter(positions).values()) == [1, 2, 2, 2]  # 7 questions over 4 positions
    for item in block.content["items"]:
        (right,) = block.answer_key["items"][item["id"]]
        assert item["options"][right] == f"right{item['id']}"
        assert sorted(item["options"]) == sorted([f"right{item['id']}", "b", "c", "d"])
    assert report == [(page.title, "1111111", "".join(str(p + 1) for p in positions))]


def test_balance_is_deterministic_per_unit_and_page():
    def run(unit):
        page = _choice_page("Task 3 · Reading — Multiple Choice (ЕГЭ Tasks 12–18 format)")
        return balance_answers(unit, [("Core", [page])])[0][2]

    assert run(4) == run(4)
    assert len({run(unit) for unit in range(1, 13)}) > 1


def test_reading_fragments_are_relettered_with_the_key():
    texts = {letter: f"fragment {letter}" for letter in "ABCDEFG"}
    pairs = {"1": "B", "2": "A", "3": "C", "4": "D", "5": "E", "6": "F"}
    block = Draft(
        "matching",
        {"left": [], "right": [{"id": k, "text": f"{k}. {v}"} for k, v in texts.items()], "shuffle": False},
        {"pairs": dict(pairs)},
    )
    page = TaskResult("Task 2 · Reading — Gap-fill (ЕГЭ Task 11 format)", [block], [])
    balance_answers(7, [("Core", [page])])

    right = {option["id"]: option["text"] for option in block.content["right"]}
    assert [option["id"] for option in block.content["right"]] == list("ABCDEFG")
    for gap, old in pairs.items():
        assert right[block.answer_key["pairs"][gap]] == f"{block.answer_key['pairs'][gap]}. fragment {old}"


def test_spelling_variants():
    assert with_spelling_variants(["democratisation"]) == ["democratisation", "democratization"]
    assert with_spelling_variants(["neighbourhoods"]) == ["neighbourhoods", "neighborhoods"]
    words = ["surprise", "advertising", "visitors"]
    assert with_spelling_variants(words) == words


def test_page_codes():
    assert page_code("Task 4 · Grammar · SET B — Inversion") == "4B"
    assert page_code("Task 2 · Reading — Gap-fill (ЕГЭ Task 11 format)") == "2"
    assert page_code("Task 38 — Collaborative Writing") == "38"
    assert page_code("Task 4 — Speaking Pairwork") == "pair"


def test_fix_that_finds_nothing_stops_the_import(monkeypatch):
    page = TaskResult("Task 7 · Speaking — Pair Discussion", [Draft("text", {"text": "Discuss."})], [])
    monkeypatch.setattr(advanced, "TEXT_FIXES", [Fix(99, "7", "Discuss.", "Talk.", "note")])
    monkeypatch.setattr(advanced, "FORMATION_FIXES", {})
    monkeypatch.setattr(advanced, "FORMATION_EXTRA", {})
    monkeypatch.setattr(advanced, "OPTION_FIXES", {})
    apply_fixes(99, [("Core", [page])])
    assert page.blocks[0].content["text"] == "Talk." and page.blocks[0].flags == ["note"]
    with pytest.raises(ValueError, match="not found"):
        apply_fixes(99, [("Core", [page])])


def test_unsuitable_pairwork_photos_are_replaced(tmp_path, monkeypatch):
    from app.importer.advanced import replace_photos

    blocks = [Draft("image", {"url": f"old{n}", "caption": f"Old {n}"}) for n in range(1, 5)]
    page = TaskResult("Task 4 — Speaking Pairwork", blocks, [])
    monkeypatch.setattr(advanced, "PHOTO_REPLACEMENTS", {(5, 3): "New caption"})
    saved = []

    with pytest.raises(ValueError, match="photo missing"):
        replace_photos(5, [("Pair", [page])], tmp_path, lambda data, ext: "x")

    (tmp_path / "u05_3.jpg").write_bytes(b"jpeg")
    replace_photos(5, [("Pair", [page])], tmp_path, lambda data, ext: saved.append((data, ext)) or "new-url")
    assert saved == [(b"jpeg", ".jpg")]
    assert blocks[2].content == {"url": "new-url", "caption": "New caption"}
    assert [b.content["url"] for b in blocks] == ["old1", "old2", "new-url", "old4"]
    replace_photos(6, [("Pair", [page])], tmp_path, lambda data, ext: "unused")  # unit without replacements


def test_every_option_gets_a_note_in_shown_order(monkeypatch):
    from app.importer.advanced import explain_options

    item = {"id": "1", "prompt": "Gap 1", "options": ["b", "right", "c", "d"]}
    block = Draft("choice", {"instruction": "", "items": [item]}, {"items": {"1": [1]}})
    page = TaskResult("Task 6 · Multiple Choice — Vocabulary (ЕГЭ format) · SET A", [block], [])
    notes = {"right": "fits", "b": "wrong form", "c": "other meaning", "d": "no such phrase"}
    monkeypatch.setattr(advanced, "EXPLANATIONS", {"9A1": notes})
    explain_options(9, [("Core", [page])])
    assert block.answer_key["explanations"]["1"] == (
        "✗ **b**: wrong form. ✓ **right**: fits. ✗ **c**: other meaning. ✗ **d**: no such phrase."
    )
    monkeypatch.setattr(advanced, "EXPLANATIONS", {"9A1": {**notes, "e": "extra"}})
    with pytest.raises(ValueError, match="do not match"):
        explain_options(9, [("Core", [page])])

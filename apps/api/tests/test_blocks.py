"""Unit tests for block validation and grading (no HTTP)."""

import pytest

from app.content.blocks import BlockError, grade, norm, validate_block

GAP = {
    "text": "Yesterday I [[1]] to school. It was [[2]].",
    "bases": {"2": "WONDER"},
}
GAP_KEY = {"gaps": {"1": ["went"], "2": ["wonderful", "wondrous"]}}


def test_norm_is_lenient():
    assert norm("  Don’t  Know. ") == "don't know"
    assert norm(None) == ""


def test_gap_fill_grading():
    c, k = validate_block("gap_fill", GAP, GAP_KEY)
    g = grade("gap_fill", c, k, {"gaps": {"1": " Went ", "2": "wondrous"}})
    assert (g.points, g.max_points, g.items) == (2, 2, {"1": True, "2": True})
    g = grade("gap_fill", c, k, {"gaps": {"1": "go"}})
    assert (g.points, g.max_points) == (0, 2)
    assert grade("gap_fill", c, k, None).points == 0


@pytest.mark.parametrize(
    "content,key,msg",
    [
        ({"text": "no gaps"}, {"gaps": {}}, "no [[gaps]]"),
        (GAP, {"gaps": {"1": ["went"]}}, "no answer for gaps"),
        (GAP, {"gaps": {"1": ["went"], "2": ["x"], "3": ["y"]}}, "unknown gaps"),
        (GAP, {"gaps": {"1": ["  "], "2": ["x"]}}, "empty answer"),
        ({"text": "a [[1]]", "mode": "select"}, {"gaps": {"1": ["x"]}}, "word bank"),
    ],
)
def test_gap_fill_validation(content, key, msg):
    with pytest.raises(BlockError, match=msg.replace("[", r"\[").replace("]", r"\]")):
        validate_block("gap_fill", content, key)


CHOICE = {
    "items": [
        {"id": "q1", "prompt": "Capital of UK?", "options": ["Paris", "London", "Rome"]},
        {"id": "q2", "prompt": "The sky is green.", "options": ["True", "False", "Not Given"]},
    ],
    "variant": "mc",
}


def test_choice_single_and_validation():
    c, k = validate_block("choice", CHOICE, {"items": {"q1": [1], "q2": [1]}})
    g = grade("choice", c, k, {"items": {"q1": [1], "q2": [2]}})
    assert g.items == {"q1": True, "q2": False}
    with pytest.raises(BlockError, match="exactly one"):
        validate_block("choice", CHOICE, {"items": {"q1": [0, 1], "q2": [1]}})
    with pytest.raises(BlockError, match="bad option"):
        validate_block("choice", CHOICE, {"items": {"q1": [5], "q2": [1]}})
    with pytest.raises(BlockError, match="every question"):
        validate_block("choice", CHOICE, {"items": {"q1": [1]}})


def test_choice_multiple_needs_exact_set():
    c, k = validate_block("choice", {**CHOICE, "multiple": True}, {"items": {"q1": [0, 1], "q2": [1]}})
    assert grade("choice", c, k, {"items": {"q1": [1, 0], "q2": [1]}}).points == 2
    assert grade("choice", c, k, {"items": {"q1": [1], "q2": [1]}}).points == 1
    assert grade("choice", c, k, {"items": {"q1": ["x"], "q2": [1]}}).points == 1  # garbage → wrong, no crash


MATCH = {
    "left": [{"id": "l1", "text": "Paragraph A"}, {"id": "l2", "text": "Paragraph B"}],
    "right": [
        {"id": "r1", "text": "Heading 1"},
        {"id": "r2", "text": "Heading 2"},
        {"id": "r3", "text": "Extra"},
    ],
}


def test_matching():
    c, k = validate_block("matching", MATCH, {"pairs": {"l1": "r2", "l2": "r1"}})
    assert grade("matching", c, k, {"pairs": {"l1": "r2", "l2": "r3"}}).items == {"l1": True, "l2": False}
    with pytest.raises(BlockError, match="used twice"):
        validate_block("matching", MATCH, {"pairs": {"l1": "r1", "l2": "r1"}})
    with pytest.raises(BlockError, match="every left"):
        validate_block("matching", MATCH, {"pairs": {"l1": "r1"}})


def test_matching_shuffle_flag():
    # old blocks have no flag: the options are shuffled as before
    c, _ = validate_block("matching", MATCH, {"pairs": {"l1": "r2", "l2": "r1"}})
    assert c["shuffle"] is True
    # categories (Text A / Text B / both) keep their order; grading does not depend on it
    ordered = {**MATCH, "shuffle": False, "reuse": True}
    c, k = validate_block("matching", ordered, {"pairs": {"l1": "r1", "l2": "r1"}})
    assert c["shuffle"] is False
    assert grade("matching", c, k, {"pairs": {"l1": "r1", "l2": "r2"}}).items == {"l1": True, "l2": False}
    with pytest.raises(BlockError):
        validate_block("matching", {**MATCH, "shuffle": "maybe"}, {"pairs": {"l1": "r2", "l2": "r1"}})


def test_short_answer_and_writing():
    c, k = validate_block(
        "short_answer", {"items": [{"id": "a", "prompt": "2+2"}]}, {"items": {"a": ["four", "4"]}}
    )
    assert grade("short_answer", c, k, {"items": {"a": "Four"}}).points == 1
    c, k = validate_block("writing", {"prompt": "Write an email", "min_words": 100}, {"sample": "Dear..."})
    g = grade("writing", c, k, {"text": "hello"})
    assert g.auto is False and g.max_points == 0


def test_unknown_type_and_extra_fields():
    with pytest.raises(BlockError, match="unknown block type"):
        validate_block("hologram", {}, {})
    with pytest.raises(BlockError, match="Extra inputs"):
        validate_block("text", {"text": "x", "evil": 1}, {})

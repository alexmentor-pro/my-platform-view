"""IELTS answer pairs carry one mark per correct option in either order."""

import pytest

from app.content.blocks import BlockError, grade, is_complete, validate_block

QUESTION = {
    "items": [{"id": "pair", "options": ["A", "B", "C", "D", "E"]}],
    "multiple": True,
    "selections_per_item": 2,
}
KEY = {"items": {"pair": [0, 3]}}


@pytest.mark.parametrize(
    ("choices", "score", "complete"),
    [
        ([0, 3], 2, True),
        ([3, 0], 2, True),
        ([0, 2], 1, True),
        ([0], 1, False),
        ([3, 3], 1, False),
        ([0, 3, 4], 0, False),
        ([], 0, False),
    ],
)
def test_ielts_answer_pair(choices, score, complete):
    c, k = validate_block("choice", QUESTION, KEY)
    value = {"items": {"pair": choices}}
    result = grade("choice", c, k, value)
    assert (result.points, result.max_points) == (score, 2)
    assert is_complete("choice", c, value) is complete


def test_standard_multiple_choice_keeps_exact_set_scoring():
    question = {k: v for k, v in QUESTION.items() if k != "selections_per_item"}
    c, k = validate_block("choice", question, KEY)
    result = grade("choice", c, k, {"items": {"pair": [0, 2]}})
    assert (result.points, result.max_points) == (0, 1)


def test_scored_pair_requires_two_distinct_keys():
    with pytest.raises(BlockError, match="distinct selections"):
        validate_block("choice", QUESTION, {"items": {"pair": [0, 0]}})

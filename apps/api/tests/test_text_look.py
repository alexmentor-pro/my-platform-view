"""A text block says what it is for; blocks without a look stay as they were."""

import pytest

from app.content.blocks import BlockError, validate_block


def test_look_is_optional_and_checked():
    plain, _ = validate_block("text", {"text": "A passage"}, None)
    assert "look" not in plain
    box, _ = validate_block("text", {"text": "rise :: It **rose**.", "look": "vocab"}, None)
    assert box["look"] == "vocab" and box["teacher_only"] is False
    with pytest.raises(BlockError):
        validate_block("text", {"text": "x", "look": "pink"}, None)

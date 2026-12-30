"""Evidence in reading tasks (10.12.2026): does a student's quote point at the right place?

The key of a choice block may hold, per question, the words of the text that prove the answer
(`answer_key.evidence`, written by the teacher or proposed by AI and confirmed). A student's quote
counts as found when it covers most of one of those quotes and is not a whole paragraph.
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
COVER = 0.6  # share of the key quote's words the student's quote must contain
SLACK = 12  # extra words allowed beyond three times the key quote


def words(text: str) -> list[str]:
    return _WORD.findall((text or "").lower().replace("’", "'"))


def quote_matches(student: str, key: str) -> bool:
    s, k = words(student), words(key)
    if not s or not k or len(s) > 3 * len(k) + SLACK:
        return False
    have = set(s)
    return sum(w in have for w in k) / len(k) >= COVER


def auto_marks(content: dict, key: dict | None, value: dict | None) -> dict[str, bool]:
    """{question: found} for the questions that have both a student's quote and key quotes."""
    ev = (value or {}).get("evidence") or {}
    places = (key or {}).get("evidence") or {}
    out: dict[str, bool] = {}
    for q, quote in ev.items():
        keys = places.get(q) or []
        if quote and keys:
            out[q] = any(quote_matches(quote, k) for k in keys)
    return out


def in_text(quote: str, text: str) -> bool:
    """The quote really is in the text (spaces and quotes marks aside)."""
    w = " ".join(words(quote))
    return bool(w) and w in " ".join(words(text))

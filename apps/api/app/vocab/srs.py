"""Review schedule: Leitner stages 0–6 (README stage 13, agreed 2026-12-05).

A correct answer moves a word one stage up, a mistake two stages down (not below 1)
and brings it back tomorrow. Intervals after reaching a stage: 1, 3, 7, 14, 30, 60
days; a correct answer at stage 6 makes the word «выучено», checked again in
4 months. Days are counted in Moscow time and a word is due from the start of its day.

The exercise type grows with the stage: recognise (0–1) → recall (2–3) → produce (4+).
From stage 4 up only a productive exercise (own sentence, translation, word
formation) moves a word higher; a correct easier answer keeps it where it is.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3))  # no DST since 2014
INTERVALS = {1: 1, 2: 3, 3: 7, 4: 14, 5: 30, 6: 60}  # days after reaching the stage
TOP = 6
LEARNED_DAYS = 120  # control check of a learned word
PRODUCE_FROM = 4
TIERS = ("recognize", "recall", "produce")
# whose words enter the dictionary first when new words wait for their day
PRIORITY = {"student": 0, "mistake": 1, "notes": 2, "cards": 3, "teacher": 4, "list": 5}


def aware(dt: datetime | None) -> datetime | None:
    """SQLite gives naive datetimes back; they are UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def day_start(now: datetime) -> datetime:
    """Midnight (Moscow) of the day `now` falls on, as an aware UTC datetime."""
    d = now.astimezone(MSK).date()
    return datetime(d.year, d.month, d.day, tzinfo=MSK).astimezone(UTC)


def due_in(days: int, now: datetime) -> datetime:
    return day_start(now) + timedelta(days=days)


def tier_for(status: str, stage: int) -> str:
    """The kind of exercise a word needs now."""
    if status in ("check", "learned") or stage >= PRODUCE_FROM:
        return "produce"
    return "recall" if stage >= 2 else "recognize"


def tier_rank(tier: str) -> int:
    return TIERS.index(tier) if tier in TIERS else 0


def is_due(sw, now: datetime) -> bool:
    return sw.status in ("learning", "check", "learned") and sw.due_at is not None and aware(sw.due_at) <= now


def apply(sw, correct: bool, tier: str, now: datetime) -> None:
    """Move one StudentWord after a practice round: `tier` is the hardest exercise it was in."""
    sw.reviewed_at = now
    if correct:
        sw.correct_count = (sw.correct_count or 0) + 1
    else:
        sw.wrong_count = (sw.wrong_count or 0) + 1

    if sw.status == "check":  # «я его знаю»: one check decides
        if correct:
            sw.status, sw.stage, sw.due_at = "learned", TOP, due_in(LEARNED_DAYS, now)
        else:
            sw.status, sw.stage, sw.due_at = "learning", 1, due_in(1, now)
            sw.lapses = (sw.lapses or 0) + 1
        return

    if sw.status == "learned":
        if correct:
            sw.due_at = due_in(LEARNED_DAYS, now)
        else:
            sw.status, sw.stage, sw.due_at = "learning", TOP - 2, due_in(1, now)
            sw.lapses = (sw.lapses or 0) + 1
        return

    sw.status = "learning"
    s = sw.stage or 0
    if not correct:
        if s >= 2:
            sw.lapses = (sw.lapses or 0) + 1
        sw.stage = max(1, s - 2) if s >= 1 else 0
        sw.due_at = due_in(1, now)
        return
    if s >= PRODUCE_FROM and tier_rank(tier) < tier_rank("produce"):
        # right, but not yet used actively: stays, comes back sooner for a productive exercise
        sw.due_at = due_in(max(1, INTERVALS[s] // 2), now)
        return
    if s >= TOP:
        sw.status, sw.due_at = "learned", due_in(LEARNED_DAYS, now)
        return
    sw.stage = s + 1
    sw.due_at = due_in(INTERVALS[sw.stage], now)


def introduce(sw, now: datetime) -> None:
    """A new word enters practice today at stage 0."""
    sw.status, sw.stage, sw.due_at, sw.introduced_at = "learning", 0, day_start(now), now


def mark_known(sw, now: datetime) -> None:
    """«Я его знаю»: the next practice checks it once (a productive exercise)."""
    sw.status, sw.due_at = "check", day_start(now)
    if sw.introduced_at is None:
        sw.introduced_at = now

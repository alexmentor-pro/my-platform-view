"""ЕГЭ in English: the day of the exam and the scale of points (25.12.2026).

SCALE is the only copy of the scale in the project. Checked on 25.12.2026: it is the scale of 2026, and
https://4ege.ru/novosti-ege/4023-shkala-perevoda-ballov-ege.html («Шкала перевода баллов ЕГЭ 2027»,
«Иностранные языки») gives it for 2027 too; the same 82 values are printed in
https://lenta.ru/articles/2026/04/17/shkala-perevoda-ballov-ege/ (which refers to Rosobrnadzor's table) and
https://t-j.ru/perevod-ballov-ege-english/. Rosobrnadzor sets the scale of a year in spring, after
the early exams: check it again in April 2027.
"""

from collections import defaultdict
from datetime import date

# the owner, 25.12.2026; a date in the student's card is stronger
EXAM_DATE = date(2027, 6, 15)

# test points for 0, 1, 2 … 82 primary points
SCALE = (
    *(0, 2, 3, 4, 5, 7, 8, 9, 10, 11, 13),  # 0–10
    *(14, 15, 16, 18, 19, 20, 21, 22, 24, 25),  # 11–20
    *(26, 27, 28, 29, 30, 31, 32, 33, 34, 36),  # 21–30
    *(37, 38, 39, 40, 41, 42, 43, 44, 45, 46),  # 31–40
    *(48, 49, 50, 51, 52, 53, 54, 55, 56, 57),  # 41–50
    *(58, 60, 61, 62, 63, 64, 65, 66, 67, 68),  # 51–60
    *(69, 70, 71, 73, 74, 75, 76, 77, 78, 79),  # 61–70
    *(80, 81, 82, 84, 86, 88, 90, 92, 94, 96),  # 71–80
    *(98, 100),  # 81–82
)
PRIMARY_MAX = len(SCALE) - 1

# primary points of the parts of the exam: tasks 1–36, 37, 38, the oral part
PARTS = {"test": 42, "37": 6, "38": 14, "oral_exam": 20}


def to_test_points(primary: float) -> int:
    """Primary points → test points («вторичные баллы»), halves rounded up."""
    return SCALE[max(0, min(PRIMARY_MAX, int(primary + 0.5)))]


def mock_forecast(ege: dict | None) -> dict | None:
    """The average result of the student's mock tests in the ЕГЭ bot (`student_bot_stats()["ege"]`).

    Hardly anyone does a variant with the letter, the essay and the oral part at once, so each part has
    its own average and the parts are added up; a part never done counts at the level of the others
    (`estimated`). Only the first try of each variant counts: later ones are done knowing the answers.
    The bot does not mark reading aloud (1 point), so its oral part, out of 19, is brought to 20.
    None — no mock test yet."""
    tests = [v for v in (ege or {}).get("variants", []) if v["first"]]
    if not tests:
        return None
    parts: dict[str, list[float]] = defaultdict(list)
    parts["test"] = [v["total"] / PARTS["test"] for v in tests]
    first: dict[tuple, dict] = {}
    for w in sorted(ege["writing"], key=lambda w: w["at"] or ""):
        # work with a variant's number only: the rest is homework on the teacher's own tasks
        if w["task"] in PARTS and w["variant"] and w["max_score"] and w["score"] is not None:
            first.setdefault((w["task"], w["variant"]), w)
    for (task, _), w in first.items():
        parts[task].append(w["score"] / w["max_score"])
    points = {k: PARTS[k] * sum(parts[k]) / len(parts[k]) for k in PARTS if parts[k]}
    known = sum(PARTS[k] for k in points)
    primary = int(PRIMARY_MAX * sum(points.values()) / known + 0.5)
    return {
        "mocks": len(tests),
        "primary": primary,
        "primary_max": PRIMARY_MAX,
        "test_points": to_test_points(primary),
        "parts": [
            {"part": k, "points": round(points[k], 1) if k in points else None, "max": mx}
            for k, mx in PARTS.items()
        ],
        "estimated": [k for k in PARTS if k not in points],
    }

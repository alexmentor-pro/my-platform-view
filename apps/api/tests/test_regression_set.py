"""The EGE regression set itself (no AI calls): data is sound, names are gone, comparison works."""

import re

from app.feedback.regression.run import compare, load


def test_anchors_are_sound():
    works = load()
    assert len(works) == 22
    assert {w["task_type"] for w in works} == {"37", "38"}
    for w in works:
        assert w["task"].strip() and w["work"].strip()
        k = w["ref_criteria"]
        assert len(k) == (3 if w["task_type"] == "37" else 5)
        assert sum(k) == w["ref"], w["name"]


def test_student_names_removed():
    names = ["Ulyana", "Daria", "Alina", "Ira", "Ilya", "Sasha", "Dana"]
    for w in load():
        text = w["name"] + w["task"] + w["work"]
        for n in names:
            assert not re.search(rf"\b{n}\b", text), (n, w["name"])


def test_compare_tolerance():
    w = {"ref": 9, "ref_criteria": [2, 2, 2, 1, 2]}
    crit = lambda *s: [{"code": f"К{i + 1}", "score": v} for i, v in enumerate(s)]  # noqa: E731
    assert compare(w, {"score": 8, "criteria": crit(2, 2, 1, 1, 2)})["ok"]
    r = compare(w, {"score": 10, "criteria": crit(2, 2, 2, 3, 1)})
    assert r["ok_total"] and not r["ok"]
    assert not compare(w, {"score": 11, "criteria": crit(3, 3, 2, 1, 2)})["ok_total"]
    assert not compare(w, {"score": None, "criteria": []})["ok"]
    assert load("chess") and all("chess" in x["name"].lower() for x in load("chess"))

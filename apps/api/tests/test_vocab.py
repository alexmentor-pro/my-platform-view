"""Personal vocabulary (stage 13): schedule, dictionary, rounds, AI exercises, teacher view, access."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sqlalchemy import select, update

from app.core import db as dbmod
from app.models import StudentWord, VocabSession, VocabWord, WordList
from app.vocab import srs
from app.vocab.exercises import gap_in_example
from app.vocab.library import seed
from app.worker import process_once
from tests.test_stage3 import student_with_access

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)  # 15:00 in Moscow


def sw(**kw):
    base = dict(
        status="learning", stage=0, due_at=None, correct_count=0, wrong_count=0, lapses=0, reviewed_at=None
    )
    return SimpleNamespace(**{**base, **kw})


async def drain():
    while await process_once():
        pass


async def db_session():
    async for db in dbmod.get_db():
        return db


# ── schedule ─────────────────────────────────────────────────────────────


def test_days_are_counted_in_moscow():
    late = datetime(2026, 12, 5, 22, 30, tzinfo=UTC)  # already 6 December in Moscow
    assert srs.day_start(late) == datetime(2026, 12, 5, 21, 0, tzinfo=UTC)
    assert srs.due_in(1, NOW) == datetime(2026, 12, 5, 21, 0, tzinfo=UTC)


def test_leitner_steps_up_and_down():
    w = sw(stage=0)
    srs.apply(w, True, "recognize", NOW)
    assert (w.stage, w.due_at) == (1, srs.due_in(1, NOW))
    for want, days in ((2, 3), (3, 7), (4, 14)):
        srs.apply(w, True, "recall", NOW)
        assert (w.stage, w.due_at) == (want, srs.due_in(days, NOW))
    # from stage 4 only a productive exercise moves it up; an easier right answer keeps it
    srs.apply(w, True, "recall", NOW)
    assert w.stage == 4 and w.due_at == srs.due_in(7, NOW)
    srs.apply(w, True, "produce", NOW)
    assert w.stage == 5 and w.due_at == srs.due_in(30, NOW)
    srs.apply(w, False, "produce", NOW)
    assert (w.stage, w.lapses, w.due_at) == (3, 1, srs.due_in(1, NOW))
    w2 = sw(stage=1)
    srs.apply(w2, False, "recognize", NOW)
    assert w2.stage == 1 and w2.lapses == 0
    w3 = sw(stage=0)
    srs.apply(w3, False, "recognize", NOW)
    assert w3.stage == 0


def test_learned_and_known_words():
    w = sw(stage=6)
    srs.apply(w, True, "produce", NOW)
    assert w.status == "learned" and w.due_at == srs.due_in(120, NOW)
    srs.apply(w, False, "recall", NOW)
    assert (w.status, w.stage) == ("learning", 4)
    k = sw(stage=0, status="new", introduced_at=None)
    srs.mark_known(k, NOW)
    assert k.status == "check" and srs.tier_for(k.status, k.stage) == "produce"
    srs.apply(k, True, "produce", NOW)
    assert k.status == "learned"
    k2 = sw(status="check")
    srs.apply(k2, False, "produce", NOW)
    assert (k2.status, k2.stage) == ("learning", 1)


def test_gap_in_example():
    assert gap_in_example("book in advance", "We booked in advance to save money.") == (
        "We [[g]] to save money.",
        "booked in advance",
    )
    assert gap_in_example("to apply", "She applied for the job.")[1] == "applied"
    assert gap_in_example("accuse sb of sth", "He accused me of lying.") is None
    assert gap_in_example("rainbow", "No such word here.") is None


# ── dictionary ───────────────────────────────────────────────────────────


async def test_student_adds_words_and_ai_fills_them(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    r = await sc.post("/api/my/vocab/words", json={"term": "  Commute  "})
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["created"] and e["word_state"] == "pending" and e["status"] == "learning" and e["due"]
    assert (await sc.post("/api/my/vocab/words", json={"term": "commute"})).json()["created"] is False
    await drain()  # the worker fills the entry (demo mode in tests)
    words = (await sc.get("/api/my/vocab")).json()["words"]
    assert words[0]["word_state"] == "ready" and words[0]["translation"]
    # own words can be deleted, the teacher's cannot
    await teacher_a.post(f"/api/students/{s['id']}/vocab/words", json={"text": "overtime = сверхурочные"})
    mine = {w["term"]: w for w in (await sc.get("/api/my/vocab")).json()["words"]}
    assert (await sc.delete(f"/api/my/vocab/words/{mine['overtime']['id']}")).status_code == 403
    assert (await sc.delete(f"/api/my/vocab/words/{mine['Commute']['id']}")).status_code == 204


async def test_new_words_enter_a_few_a_day(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    await master.put("/api/vocab/settings", json={"weekly_ai": 5, "new_per_day": 3})
    text = "\n".join(f"word{i} = слово{i} | I use word{i} every day." for i in range(5))
    assert (await teacher_a.post(f"/api/students/{s['id']}/vocab/words", json={"text": text})).json() == {
        "added": 5
    }
    sm = (await sc.get("/api/my/vocab/summary")).json()
    assert (sm["learning"], sm["new"], sm["due"]) == (3, 2, 3)
    await master.put("/api/vocab/settings", json={"weekly_ai": 5, "new_per_day": 10})


async def test_known_word_and_teacher_actions(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    await teacher_a.post(
        f"/api/students/{s['id']}/vocab/words",
        json={"items": [{"term": "gorgeous", "translation": "великолепный"}]},
    )
    v = (await teacher_a.get(f"/api/students/{s['id']}/vocab")).json()
    wid = v["words"][0]["id"]
    assert (await sc.post(f"/api/my/vocab/words/{wid}/known")).json()["status"] == "check"
    # teacher B sees nothing of teacher A's student
    assert (await teacher_b.get(f"/api/students/{s['id']}/vocab")).status_code == 404
    assert (
        await teacher_b.post(f"/api/students/{s['id']}/vocab/words", json={"text": "x = y"})
    ).status_code == 404
    assert (await teacher_b.patch(f"/api/vocab/student-words/{wid}", json={"note": "x"})).status_code == 404
    assert (await teacher_b.delete(f"/api/vocab/student-words/{wid}")).status_code == 404
    word_id = v["words"][0]["word_id"]
    assert (
        await teacher_b.patch(f"/api/vocab/words/{word_id}", json={"translation": "x"})
    ).status_code == 404
    r = await teacher_a.patch(f"/api/vocab/words/{word_id}", json={"translation": "потрясающий"})
    assert r.json()["translation"] == "потрясающий"
    assert (await teacher_a.patch(f"/api/vocab/student-words/{wid}", json={"action": "reset"})).json()[
        "stage"
    ] == 0
    assert (await teacher_a.delete(f"/api/vocab/student-words/{wid}")).status_code == 204
    # a student opens only their own words
    other, oc = await student_with_access(master, teacher_a)
    await teacher_a.post(f"/api/students/{other['id']}/vocab/words", json={"text": "fierce = свирепый"})
    owid = (await teacher_a.get(f"/api/students/{other['id']}/vocab")).json()["words"][0]["id"]
    assert (await sc.post(f"/api/my/vocab/words/{owid}/known")).status_code == 404
    assert (await sc.delete(f"/api/my/vocab/words/{owid}")).status_code == 404


async def test_word_lists_library_and_group(master, teacher_a, teacher_b):
    db = await db_session()
    assert await seed(db, ("ege-verbs.json",)) == 1
    assert await seed(db, ("ege-verbs.json",)) == 0  # only once
    lib = next(
        x for x in (await teacher_a.get("/api/vocab/lists")).json() if x["title"].startswith("ЕГЭ · Common")
    )
    assert lib["in_library"] and lib["count"] > 150
    detail = (await teacher_b.get(f"/api/vocab/lists/{lib['id']}")).json()
    # the library comes ready: translations and examples are in the data files, no AI at start
    assert all(w["state"] == "ready" and w["translation"] and w["example"] for w in detail["words"])
    # a teacher's own list is private
    own = (
        await teacher_a.post(
            "/api/vocab/lists",
            json={"title": "Unit 5 extra", "exam_code": "ege", "text": "thrive = процветать\nfade - угасать"},
        )
    ).json()
    assert [w["term"] for w in own["words"]] == ["thrive", "fade"]
    assert (await teacher_b.get(f"/api/vocab/lists/{own['id']}")).status_code == 404
    assert (await teacher_b.put(f"/api/vocab/lists/{lib['id']}", json={"title": "x"})).status_code == 403
    # give it to a group
    s1, sc1 = await student_with_access(master, teacher_a)
    s2, _ = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": "Vocab group"})).json()
    for x in (s1, s2):
        await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": x["id"]})
    r = await teacher_a.post(f"/api/vocab/lists/{own['id']}/assign", json={"group_id": g["id"]})
    assert r.json() == {"students": 2, "added": 4}
    assert (
        await teacher_b.post(f"/api/vocab/lists/{own['id']}/assign", json={"group_id": g["id"]})
    ).status_code == 404
    assert (
        await teacher_b.post(f"/api/vocab/lists/{lib['id']}/assign", json={"group_id": g["id"]})
    ).status_code == 404
    gv = (await teacher_a.get(f"/api/groups/{g['id']}/vocab")).json()
    assert [x["total"] for x in gv["students"]] == [2, 2]
    assert (await teacher_b.get(f"/api/groups/{g['id']}/vocab")).status_code == 404
    words = {w["term"] for w in (await sc1.get("/api/my/vocab")).json()["words"]}
    assert words == {"thrive", "fade"}
    assert (await sc1.get("/api/vocab/lists")).status_code == 403
    await db.close()


# ── practice rounds ──────────────────────────────────────────────────────


def _correct_value(item: dict) -> dict:
    t, k = item["type"], item["answer_key"]
    if t == "gap_fill":
        return {"gaps": {g: acc[0] for g, acc in k["gaps"].items()}}
    if t == "choice":
        return {"items": {q: idx for q, idx in k["items"].items()}}
    if t == "matching":
        return {"pairs": dict(k["pairs"])}
    if t == "short_answer":
        return {"items": {q: acc[0] for q, acc in k["items"].items()}}
    return {}


async def _items_with_keys(sid: int) -> list[dict]:
    db = await db_session()
    s = await db.get(VocabSession, sid)
    items = list(s.items)
    await db.close()
    return items


async def _set_stage(student_id: int, stage: int, terms: list[str] | None = None):
    db = await db_session()
    q = update(StudentWord).where(StudentWord.student_id == student_id)
    if terms:
        ids = select(VocabWord.id).where(VocabWord.term.in_(terms))
        q = q.where(StudentWord.word_id.in_(ids))
    await db.execute(q.values(status="learning", stage=stage, due_at=datetime.now(UTC) - timedelta(hours=1)))
    await db.commit()
    await db.close()


WORDS = "\n".join(
    [
        "destination = место назначения | Our destination was a small island in Greece.",
        "commute = ездить на работу | I commute to school by bus every day.",
        "reliable = надёжный | My old bike is still very reliable.",
        "postpone = отложить | They decided to postpone the match.",
        "crowded = переполненный | The beach was crowded in July.",
        "afford = позволить себе | We can't afford a new car.",
    ]
)


async def test_quick_round_moves_words(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    await teacher_a.post(f"/api/students/{s['id']}/vocab/words", json={"text": WORDS})
    r = await sc.post("/api/my/vocab/sessions", json={"kind": "quick"})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["status"] == "ready" and view["kind"] == "quick"
    assert "answer_key" not in str(view) and "answer_key" not in view["items"][0]
    kinds = [i["kind"] for i in view["items"]]
    assert kinds[0] == "cards" and "match" in kinds
    items = await _items_with_keys(view["id"])
    for it in items:
        if it["type"] != "cards":
            await sc.put(
                f"/api/my/vocab/sessions/{view['id']}/answers",
                json={"item_id": it["id"], "value": _correct_value(it)},
            )
    done = (await sc.post(f"/api/my/vocab/sessions/{view['id']}/finish")).json()
    assert done["status"] == "done" and done["score"] == done["max_score"] > 0
    assert all(c["to"] == 1 for c in done["changes"]) and len(done["changes"]) == 6
    assert (
        await sc.put(f"/api/my/vocab/sessions/{view['id']}/answers", json={"item_id": "i1", "value": {}})
    ).status_code == 409
    # nothing due now
    assert (await sc.post("/api/my/vocab/sessions", json={"kind": "quick"})).status_code == 409
    # recall without AI: the words come back at stage 2 as gaps in their examples
    await _set_stage(s["id"], 2)
    v2 = (await sc.post("/api/my/vocab/sessions", json={"kind": "quick"})).json()
    assert {i["kind"] for i in v2["items"]} <= {"gap_hint", "type_en"}
    items = await _items_with_keys(v2["id"])
    first = items[0]
    wrong = (
        {"gaps": {"g": "zzz"}}
        if first["type"] == "gap_fill"
        else {"items": {k: "zzz" for k in first["answer_key"]["items"]}}
    )
    await sc.put(f"/api/my/vocab/sessions/{v2['id']}/answers", json={"item_id": first["id"], "value": wrong})
    done = (await sc.post(f"/api/my/vocab/sessions/{v2['id']}/finish")).json()
    assert done["results"][first["id"]]["solution"]  # keys come after the end
    moved = {c["term"]: c for c in done["changes"]}
    assert len(moved) >= 1 and all(not c["ok"] and c["to"] == 1 for c in moved.values())
    st = (await sc.get("/api/my/vocab/summary")).json()
    assert st["streak"] == 1


async def test_ai_round_writes_and_checks_exercises(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    await teacher_a.post(f"/api/students/{s['id']}/vocab/words", json={"text": WORDS})
    # only new words: an "AI" round needs no AI and becomes a free one
    v = (await sc.post("/api/my/vocab/sessions", json={"kind": "ai"})).json()
    assert v["kind"] == "quick"
    await sc.post(f"/api/my/vocab/sessions/{v['id']}/finish")
    await _set_stage(s["id"], 2, ["destination", "commute", "reliable"])
    await _set_stage(s["id"], 4, ["postpone", "crowded", "afford"])
    v = (await sc.post("/api/my/vocab/sessions", json={"kind": "ai"})).json()
    assert v["kind"] == "ai" and v["status"] == "queued" and v["items"][0]["kind"] == "cards"
    assert (await sc.post(f"/api/my/vocab/sessions/{v['id']}/finish")).status_code == 409
    await drain()
    v = (await sc.get(f"/api/my/vocab/sessions/{v['id']}")).json()
    assert v["status"] == "ready"
    kinds = {i["kind"] for i in v["items"]}
    assert "cloze" in kinds and kinds & {"translate", "sentence", "word_formation"}
    items = await _items_with_keys(v["id"])
    for it in items:
        if it["type"] == "cards":
            continue
        if it.get("open"):
            term = it["targets"][0]
            value = {"items": {"a": f"I really think {term} matters here."}}
        else:
            value = _correct_value(it)
        await sc.put(f"/api/my/vocab/sessions/{v['id']}/answers", json={"item_id": it["id"], "value": value})
    done = (await sc.post(f"/api/my/vocab/sessions/{v['id']}/finish")).json()
    assert done["status"] == "done" and not done["check_failed"]
    by = {c["term"]: c for c in done["changes"]}
    assert by["destination"]["to"] == 3 and by["postpone"]["to"] == 5
    open_res = [done["results"][i["id"]] for i in items if i.get("open")]
    assert open_res and all(r["feedback"]["ok"] for r in open_res)
    # costs are logged under the student, the weekly limit holds
    await master.put("/api/vocab/settings", json={"weekly_ai": 1, "new_per_day": 10})
    await _set_stage(s["id"], 3)
    r = await sc.post("/api/my/vocab/sessions", json={"kind": "ai"})
    assert r.status_code == 429 and r.json()["detail"] == "vocab_limit"
    assert (await sc.get("/api/my/vocab/summary")).json()["ai_left"] == 0
    await master.put("/api/vocab/settings", json={"weekly_ai": 5, "new_per_day": 10})
    costs = (await master.get("/api/ai/costs")).json()
    assert {"vocab_gen", "vocab_check"} <= {k["kind"] for k in costs["by_kind"]}
    # the teacher sees the round and the progress
    tv = (await teacher_a.get(f"/api/students/{s['id']}/vocab")).json()
    assert len(tv["sessions"]) >= 2 and tv["summary"]["total"] == 6


async def test_rounds_are_private(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    other, oc = await student_with_access(master, teacher_a)
    await teacher_a.post(f"/api/students/{s['id']}/vocab/words", json={"text": WORDS})
    v = (await sc.post("/api/my/vocab/sessions", json={"kind": "quick"})).json()
    assert (await oc.get(f"/api/my/vocab/sessions/{v['id']}")).status_code == 404
    assert (await oc.post(f"/api/my/vocab/sessions/{v['id']}/finish")).status_code == 404
    assert (
        await oc.put(f"/api/my/vocab/sessions/{v['id']}/answers", json={"item_id": "i1", "value": {}})
    ).status_code == 404
    assert (await teacher_a.post("/api/my/vocab/sessions", json={"kind": "quick"})).status_code == 403


async def test_seeded_lists_link_to_course_units(master):
    db = await db_session()
    c = (
        await master.post("/api/courses", json={"title": "Outcomes Intermediate extra", "exam_code": "ielts"})
    ).json()
    for i in range(8):
        await master.post(f"/api/courses/{c['id']}/units", json={"title": f"Units {2 * i + 1}–{2 * i + 2}"})
    await seed(db, ("outcomes-int.json",))
    lists = (
        (await db.execute(select(WordList).where(WordList.source_key.like("outcomes-int-%")))).scalars().all()
    )
    assert len(lists) == 16 and all(x.course_id == c["id"] and x.unit_id for x in lists)
    by_key = {x.source_key: x for x in lists}
    assert (
        by_key["outcomes-int-01"].unit_id
        == by_key["outcomes-int-02"].unit_id
        != by_key["outcomes-int-03"].unit_id
    )
    await db.close()


# ── where words come from ────────────────────────────────────────────────


async def test_cards_marked_learning_go_to_the_dictionary(master, teacher_a):
    from tests.test_cards import CARDS
    from tests.test_stage3 import make_lesson

    _, lesson_id, page_id = await make_lesson(teacher_a)
    b = (await teacher_a.post(f"/api/pages/{page_id}/blocks", json=CARDS)).json()
    s, sc = await student_with_access(master, teacher_a)
    a = (await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": s["id"]})).json()
    r = await sc.put(
        f"/api/my/assignments/{a['id']}/answers",
        json={"block_id": b["id"], "value": {"known": ["c1"], "learning": ["c2", "c3"]}},
    )
    assert r.status_code == 204, r.text
    words = {w["term"]: w for w in (await sc.get("/api/my/vocab")).json()["words"]}
    assert set(words) == {"make redundant", "overtime"}
    assert words["make redundant"]["source"] == "cards" and words["make redundant"]["status"] == "learning"
    assert words["make redundant"]["translation"] == "уволить по сокращению"


async def test_published_notes_add_the_lesson_vocabulary(master, teacher_a, teacher_b):
    from app.models import Recording

    s, sc = await student_with_access(master, teacher_a)
    me = (await teacher_a.get("/api/auth/me")).json()
    db = await db_session()
    rec = Recording(
        teacher_id=me["id"],
        student_id=s["id"],
        title="Weather",
        status="ready",
        notes={
            "topic": "Weather",
            "vocabulary": [
                {"item": "heatwave", "meaning": "сильная жара", "example": "There was a heatwave last July."},
                {"item": "drizzle", "meaning": "морось", "example": "It drizzled all morning."},
            ],
            "students": [],
        },
    )
    db.add(rec)
    await db.commit()
    rid = rec.id
    await db.close()
    assert (await teacher_b.post(f"/api/recordings/{rid}/publish", json={"on": True})).status_code == 404
    r = await teacher_a.post(f"/api/recordings/{rid}/publish", json={"on": True})
    assert r.status_code == 200, r.text
    words = {w["term"]: w for w in (await sc.get("/api/my/vocab")).json()["words"]}
    assert set(words) == {"heatwave", "drizzle"}
    assert words["heatwave"]["source"] == "notes" and words["heatwave"]["source_ref"] == {"recording_id": rid}
    # sent again: nothing doubles
    await teacher_a.post(f"/api/recordings/{rid}/publish", json={"on": False})
    await teacher_a.post(f"/api/recordings/{rid}/publish", json={"on": True, "add_vocab": True})
    assert len((await sc.get("/api/my/vocab")).json()["words"]) == 2


async def test_vocabulary_mistakes_become_suggestions(master, teacher_a):
    from app.vocab.hooks import from_review

    s, sc = await student_with_access(master, teacher_a)
    db = await db_session()
    fake = SimpleNamespace(id=999, student_id=s["id"])
    n = await from_review(
        db,
        fake,
        {
            "errors": [
                {
                    "quote": "make a photo",
                    "correction": "take a photo",
                    "type": "vocabulary",
                    "explanation": "take",
                },
                {"quote": "He go", "correction": "He goes", "type": "grammar", "explanation": "-s"},
                {
                    "quote": "x",
                    "correction": "a very long correction that is a whole sentence really",
                    "type": "vocabulary",
                    "explanation": "",
                },
            ]
        },
    )
    await db.commit()
    await db.close()
    assert n == 1
    v = (await sc.get("/api/my/vocab")).json()
    sug = [w for w in v["words"] if w["status"] == "suggested"]
    assert [w["term"] for w in sug] == ["take a photo"] and sug[0]["source_ref"]["quote"] == "make a photo"
    assert v["summary"]["suggested"] == 1 and v["summary"]["total"] == 0
    assert (await sc.post(f"/api/my/vocab/words/{sug[0]['id']}/accept")).json()["status"] in (
        "new",
        "learning",
    )


async def test_finish_takes_the_answers_still_on_the_page(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    await teacher_a.post(f"/api/students/{s['id']}/vocab/words", json={"text": WORDS})
    v = (await sc.post("/api/my/vocab/sessions", json={"kind": "quick"})).json()
    items = [i for i in await _items_with_keys(v["id"]) if i["type"] != "cards"]
    # one answer saved earlier, the rest only sent with the check (and an unknown item is ignored)
    await sc.put(
        f"/api/my/vocab/sessions/{v['id']}/answers",
        json={"item_id": items[0]["id"], "value": _correct_value(items[0])},
    )
    body = {"answers": {i["id"]: _correct_value(i) for i in items[1:]} | {"zzz": {"gaps": {}}}}
    done = (await sc.post(f"/api/my/vocab/sessions/{v['id']}/finish", json=body)).json()
    assert done["score"] == done["max_score"] == 6 and all(c["ok"] for c in done["changes"])


def test_cloze_answers_may_come_in_any_order():
    import random

    from app.vocab.exercises import to_item

    def w(i, term, forms=()):
        return SimpleNamespace(id=i, status="learning", stage=2, note=""), SimpleNamespace(
            id=i, term=term, forms=list(forms), translation="x"
        )

    words = [w(1, "jet lag"), w(2, "layover"), w(3, "check in"), w(4, "boarding pass")]
    ex = {
        "prompt": "I showed my ___, then ___ at the desk. After a ___ in Paris I had ___ for days.",
        "answers": ["boarding pass", "checked in", "layover", "jet lag"],
        "options": [],
        "accepted": [],
        "base": "",
        "model_answer": "",
    }
    it = to_item({"kind": "cloze", "words": words}, ex, random.Random(1), words)
    assert it["words"] == {"g1": 4, "g2": 3, "g3": 2, "g4": 1}
    assert it["answer_key"]["gaps"]["g2"] == ["checked in"]
    bad = {**ex, "answers": ["boarding pass", "checked in", "layover", "sunburn"]}
    assert to_item({"kind": "cloze", "words": words}, bad, random.Random(1), words) is None

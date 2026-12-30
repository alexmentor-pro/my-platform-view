"""The season table of quizzes (app/live/season.py): what is written down, points, who sees what."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.core import db as dbm
from app.core.clock import msk_day
from app.live.season import place_points, table
from app.models import LessonSlot, QuizResult, QuizSeason
from tests.test_quiz import QUIZ, act, clock, setup

NOW = datetime.now(UTC)
TODAY = msk_day(NOW)


def dates(**kw):
    body = {"starts_on": str(TODAY - timedelta(days=60)), "ends_on": str(TODAY + timedelta(days=60))}
    return {**body, **{k: str(v) if isinstance(v, date) else v for k, v in kw.items()}}


async def group_of(aid: int) -> int:
    from app.models import Assignment

    async with dbm._sessionmaker() as db:
        return (await db.get(Assignment, aid)).group_id


async def add_slot(teacher, aid: int, gid: int, at: datetime = NOW - timedelta(minutes=1)) -> int:
    body = {"group_id": gid, "starts_at": at.isoformat(), "minutes": 90}
    r = await teacher.post("/api/schedule", json=body)
    assert r.status_code < 300, r.text
    sid = r.json()[0]["id"]
    async with dbm._sessionmaker() as db:
        (await db.get(LessonSlot, sid)).assignment_id = aid
        await db.commit()
    return sid


async def play(teacher, aid, bid, answers, questions=2):
    """answers: [(client, seconds from the start | None — silent)]; everyone is right."""
    await act(teacher, aid, "start", block_id=bid)
    for i in range(questions):
        await act(teacher, aid, "next")
        for c, ago in answers:
            if ago is None:
                continue
            await clock(aid, ago=ago, left=20 - ago)
            value = [0] if i == 0 else "unhappy"
            r = await c.put(f"/api/my/live/{aid}/quiz/answer", json={"question": f"q{i + 1}", "value": value})
            assert r.status_code == 204, r.text
        await act(teacher, aid, "close")
    await act(teacher, aid, "next" if questions == 2 else "stop")


def cell(t, sid, day=TODAY):
    return next(r for r in t["rows"] if r["student_id"] == sid)["cells"].get(str(day))


async def test_first_game_is_written_down(master, teacher_a):
    aid, bid, _, [(s1, c1), (s2, c2), (s3, c3)] = await setup(master, teacher_a, students=3)
    gid = await group_of(aid)
    url = f"/api/groups/{gid}/season"
    assert (await teacher_a.get(url)).json() is None
    r = await teacher_a.put(url, json=dates(title="Весна"))
    assert r.status_code == 200, r.text
    assert (await c1.get("/api/my/season")).json() == []  # nothing played yet

    # not in the schedule, then before the class: trial runs
    await play(teacher_a, aid, bid, [(c1, 5), (c2, 10), (c3, None)])
    slot = await add_slot(teacher_a, aid, gid, NOW + timedelta(minutes=30))
    await play(teacher_a, aid, bid, [(c1, 5), (c2, 10), (c3, None)])
    t = (await teacher_a.get(url)).json()
    later = str(msk_day(NOW + timedelta(minutes=30)))
    assert [(d["day"], d["played"]) for d in t["days"]] == [(later, False)]
    async with dbm._sessionmaker() as db:
        (await db.get(LessonSlot, slot)).starts_at = NOW - timedelta(minutes=5)
        await db.commit()
    day = msk_day(NOW - timedelta(minutes=5))

    await play(teacher_a, aid, bid, [(c1, 5), (c2, 10), (c3, None)])
    t = (await teacher_a.get(url)).json()
    assert [r["total"] for r in t["rows"]] == [10, 8, 0] and [r["place"] for r in t["rows"]] == [1, 2, 3]
    assert cell(t, s1["id"], day)["place"] == 1 and cell(t, s3["id"], day) is None  # silent: was not playing

    # played again: the table stays, until the teacher asks for a recount
    await play(teacher_a, aid, bid, [(c1, 12), (c2, 3), (c3, 15)])
    assert cell((await teacher_a.get(url)).json(), s1["id"], day)["place"] == 1
    r = await teacher_a.put(f"{url}/{day}/{s3['id']}", json={"place": 1})
    assert cell(r.json(), s3["id"], day) == {
        "place": 1, "points": 10, "score": None, "manual": True, "counted": True,
    }  # fmt: skip
    t = (await teacher_a.post(f"{url}/{day}", json={"action": "recount"})).json()
    assert [cell(t, s["id"], day)["place"] for s in (s1, s2, s3)] == [2, 1, 1]
    t = (await teacher_a.put(f"{url}/{day}/{s3['id']}", json={"place": None})).json()
    assert cell(t, s3["id"], day)["place"] == 3 and not cell(t, s3["id"], day)["manual"]
    t = (await teacher_a.put(f"{url}/{day}/{s3['id']}", json={"place": 0})).json()
    assert cell(t, s3["id"], day)["points"] == 0

    # a student: the table, own quizzes, no ids and no quiz scores of the others
    [m] = (await c1.get("/api/my/season")).json()
    assert (m["title"], m["played"], m["total"], m["best"]) == ("Весна", 1, 1, 12)
    assert [(x["total"], x["me"]) for x in m["rows"]] == [(10, False), (8, True), (0, False)]
    assert m["quizzes"] == [{"day": str(day), "final": False, "place": 2, "points": 8, "counted": True}]
    assert set(m["rows"][0]) == {"name", "place", "total", "me"}

    t = (await teacher_a.post(f"{url}/{day}", json={"action": "clear"})).json()
    assert all(not r["cells"] for r in t["rows"])
    # stopped before half of the questions — nothing; the end of the lesson closes a quiz as usual
    await act(teacher_a, aid, "start", block_id=bid)
    await act(teacher_a, aid, "stop")
    assert (await teacher_a.post(f"{url}/{day}", json={"action": "recount"})).status_code == 409
    for c in (c1, c2, c3):
        await c.aclose()


async def test_day_off_and_early_stop(master, teacher_a):
    aid, bid, page, [(s1, c1)] = await setup(master, teacher_a, students=1)
    gid = await group_of(aid)
    await add_slot(teacher_a, aid, gid)
    day = msk_day(NOW - timedelta(minutes=1))
    url = f"/api/groups/{gid}/season"
    await teacher_a.put(url, json=dates(skip=[str(day)]))
    await play(teacher_a, aid, bid, [(c1, 5)])
    t = (await teacher_a.get(url)).json()
    assert t["days"] == [] and t["rows"][0]["cells"] == {}
    assert (await teacher_a.post(f"{url}/{day}", json={"action": "recount"})).status_code == 404
    # half of the questions is enough
    await teacher_a.put(url, json=dates())
    await play(teacher_a, aid, bid, [(c1, 5)], questions=1)
    assert cell((await teacher_a.get(url)).json(), s1["id"], day)["points"] == 10
    bad = dates(final_on=TODAY)
    assert (await teacher_a.put(url, json=bad)).status_code == 422
    await c1.aclose()


async def test_superfinal_adds_up_its_halves(master, teacher_a):
    aid, bid, page, [(s1, c1), (s2, c2)] = await setup(master, teacher_a)
    second = (await teacher_a.post(f"/api/pages/{page}/blocks", json=QUIZ)).json()["id"]
    gid = await group_of(aid)
    await add_slot(teacher_a, aid, gid)
    day = msk_day(NOW - timedelta(minutes=1))
    url = f"/api/groups/{gid}/season"
    await teacher_a.put(url, json=dates(ends_on=day - timedelta(days=1), final_on=day))
    await play(teacher_a, aid, bid, [(c1, 5), (c2, 8)])
    await play(teacher_a, aid, second, [(c1, 18), (c2, 2)])
    t = (await teacher_a.get(url)).json()
    assert [cell(t, s["id"], day)["place"] for s in (s1, s2)] == [2, 1]
    assert [r["total"] for r in t["rows"]] == [20, 16]
    again = (await teacher_a.post(f"{url}/{day}", json={"action": "recount"})).json()
    assert again["rows"] == t["rows"]
    for c in (c1, c2):
        await c.aclose()


async def test_best_quizzes_and_ties(master, teacher_a):
    """12 best of the usual ones + the final twice; equal totals: the higher in the final."""
    aid, _, _, [(s1, c1), (s2, c2)] = await setup(master, teacher_a)
    gid = await group_of(aid)
    final = TODAY + timedelta(days=30)
    url = f"/api/groups/{gid}/season"
    await teacher_a.put(url, json=dates(ends_on=TODAY, final_on=final, best=2))
    days = [TODAY - timedelta(days=7 * i) for i in range(1, 4)]
    async with dbm._sessionmaker() as db:
        s = await db.scalar(select(QuizSeason).where(QuizSeason.group_id == gid))
        #           usual                final
        table_of = {s1["id"]: ([1, 9, 1], 2), s2["id"]: ([2, 2, 2], 1)}
        for sid, (usual, last) in table_of.items():
            for d, p in [*zip(days, usual, strict=True), (final, last)]:
                db.add(QuizResult(season_id=s.id, day=d, student_id=sid, scores={"1": 10 - p}, place=p))
        await db.commit()
        t = await table(db, s)
    assert [(r.student_id, r.total, r.place) for r in t.rows] == [(s2["id"], 36, 1), (s1["id"], 36, 2)]
    dropped = next(r for r in t.rows if r.student_id == s1["id"]).cells[str(days[1])]
    assert dropped.points == 2 and not dropped.counted
    [m] = (await c1.get("/api/my/season")).json()
    assert [q["counted"] for q in m["quizzes"]] == [True, False, True, True]
    for c in (c1, c2):
        await c.aclose()


async def test_season_rights(master, teacher_a, teacher_b, anon):
    aid, _, _, [(s1, c1)] = await setup(master, teacher_a, students=1)
    _, _, _, [(s2, c2)] = await setup(master, teacher_b, students=1)
    gid = await group_of(aid)
    url = f"/api/groups/{gid}/season"
    await teacher_a.put(url, json=dates())
    r = await teacher_a.put(f"{url}/{TODAY}/{s1['id']}", json={"place": 1})
    assert r.status_code == 200
    calls = [
        ("GET", url, None), ("PUT", url, dates()),
        ("POST", f"{url}/{TODAY}", {"action": "clear"}), ("PUT", f"{url}/{TODAY}/{s1['id']}", {"place": 2}),
    ]  # fmt: skip
    for m, u, body in calls:
        assert (await teacher_b.request(m, u, json=body)).status_code == 404, u
        assert (await c1.request(m, u, json=body)).status_code == 403, u
        assert (await anon.request(m, u, json=body)).status_code == 401, u
    # a student of another group: neither in the table nor able to see it
    assert (await teacher_a.put(f"{url}/{TODAY}/{s2['id']}", json={"place": 1})).status_code == 404
    assert (await c2.get("/api/my/season")).json() == []
    assert (await teacher_a.get("/api/my/season")).status_code == 403
    assert len((await c1.get("/api/my/season")).json()) == 1
    assert (await master.get(url)).json()["rows"][0]["total"] == 10
    for c in (c1, c2):
        await c.aclose()


def test_place_points():
    assert [place_points(p) for p in (None, 0, 1, 2, 3, 4)] == [0, 0, 10, 8, 7, 6]
    assert [place_points(p) for p in (5, 6, 7, 8, 40)] == [5, 4, 3, 2, 2]

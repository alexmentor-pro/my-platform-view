"""Teams on a live lesson (app/live/team.py): roles A / B / C, an essay written together."""

import asyncio

from app.live.bus import class_channel, get_bus, state_key
from app.live.router import for_student
from app.live.team import owners
from tests.test_quiz import setup as quiz_setup
from tests.test_stage3 import student_with_access

BLOCK = {
    "type": "team_writing",
    "content": {"instruction": "Together", "parts": [{"id": f"p{i}", "title": f"§{i}"} for i in range(1, 4)]},
    "answer_key": {"sample": "KEY-SAMPLE"},
}


async def setup(master, teacher, students=4):
    aid, _, page_id, people = await quiz_setup(master, teacher, students)
    r = await teacher.post(f"/api/pages/{page_id}/blocks", json=BLOCK)
    assert r.status_code < 300, r.text
    return aid, r.json()["id"], page_id, people


async def test_team_essay(master, teacher_a):
    aid, bid, _, people = await setup(master, teacher_a)
    ids = [s["id"] for s, _ in people]
    a, b, c, d = [x for _, x in people]
    url = f"/api/my/live/{aid}/team/{bid}"

    # no teams yet: everyone works alone
    assert (await a.put(f"{url}/p1", json={"text": "ALONE-A"})).status_code == 200
    r = (await b.get(url)).json()
    assert r["n"] is None and [m["id"] for m in r["members"]] == [ids[1]] and r["parts"] == {}

    heard = []

    async def listen():
        async for m in get_bus().subscribe(class_channel(aid)):
            heard.append(m)

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    r = await teacher_a.put(f"/api/live/{aid}/teams", json={"teams": [ids[:3], [ids[3]], []]})
    assert r.status_code == 200 and r.json()["teams"] == [ids[:3], [ids[3]]]

    # what was written before the split comes along
    r = (await b.get(url)).json()
    assert r["n"] == 1 and r["me"] == ids[1] and list(r["parts"]) == ["p1"]
    assert (r["parts"]["p1"]["text"], r["parts"]["p1"]["by"]) == ("ALONE-A", ids[0])

    # a teammate's part is read only; a free one becomes mine with the first letter
    r = await b.put(f"{url}/p1", json={"text": "spoiled"})
    assert r.status_code == 409 and r.json()["detail"] == "part_taken"
    assert (await b.put(f"{url}/p2", json={"text": "TEXT-B"})).json()["parts"]["p2"]["by"] == ids[1]
    assert (await c.get(url)).json()["parts"]["p2"]["text"] == "TEXT-B"

    # taking over moves the text, and the old author can no longer change it
    r = (await c.put(f"{url}/p1", json={"take": True, "text": "ignored"})).json()
    assert (r["parts"]["p1"]["text"], r["parts"]["p1"]["by"]) == ("ALONE-A", ids[2])
    assert (await a.put(f"{url}/p1", json={"text": "late autosave"})).status_code == 409
    assert (await c.put(f"{url}/p1", json={"text": "ALONE-A, better"})).status_code == 200

    # another team sees nothing of it: neither in its page, nor in the socket, nor in the lesson
    assert (await d.get(url)).json()["parts"] == {}
    await asyncio.sleep(0)
    task.cancel()
    texts = [m for m in heard if m["type"] == "team"]
    assert texts and all(m["to"] in ids[:3] and m["to"] != m["by"] for m in texts)
    assert not any(for_student(m, ids[3]) for m in texts)
    for x in (a, b, c, d):
        assert "KEY-SAMPLE" not in (await x.get(f"/api/my/assignments/{aid}")).text
    assert "TEXT-B" not in (await d.get(f"/api/my/assignments/{aid}")).text

    # the teacher sees every team
    r = (await teacher_a.get(f"/api/live/{aid}/team/{bid}")).json()
    assert [(t["n"], len(t["members"])) for t in r] == [(1, 3), (2, 1)]
    assert {p: v["text"] for p, v in r[0]["parts"].items()} == {"p1": "ALONE-A, better", "p2": "TEXT-B"}

    # locked, then ended: read only; the essay stays, even when the live state is gone
    await teacher_a.post(f"/api/live/{aid}/control", json={"action": "lock", "on": True})
    assert (await b.put(f"{url}/p2", json={"text": "x"})).status_code == 409
    await teacher_a.post(f"/api/live/{aid}/control", json={"action": "lock", "on": False})
    await teacher_a.post(f"/api/live/{aid}/end", json={"on": True})
    assert (await b.put(f"{url}/p2", json={"take": True})).status_code == 409
    await get_bus().set_state(state_key(aid), {})
    r = (await b.get(url)).json()
    assert len(r["members"]) == 3 and r["parts"]["p1"]["text"] == "ALONE-A, better"


async def test_roles(master, teacher_a):
    aid, _, page_id, people = await setup(master, teacher_a, 4)
    ids = [s["id"] for s, _ in people]
    for role in ("", "A", "B", "C"):
        block = {"type": "text", "content": {"text": f"TEXT-{role or 'ALL'}", "role": role}}
        r = await teacher_a.post(f"/api/pages/{page_id}/blocks", json=block)
        assert r.status_code < 300 and ("role" in r.json()["content"]) == bool(role)

    async def sees(client):
        r = (await client.get(f"/api/my/assignments/{aid}")).json()
        texts = [b["content"].get("text", "") for p in r["pages"] for b in p["blocks"]]
        texts = [x.removeprefix("TEXT-") for x in texts if x.startswith("TEXT-")]
        return (r["team"] or {}).get("role"), texts

    everything = (None, ["ALL", "A", "B", "C"])
    assert [await sees(c) for _, c in people] == [everything] * 4  # no teams yet
    await teacher_a.put(f"/api/live/{aid}/teams", json={"teams": [ids[:3]]})
    assert [await sees(c) for _, c in people] == [
        ("A", ["ALL", "A"]),
        ("B", ["ALL", "B"]),
        ("C", ["ALL", "C"]),
        everything,
    ]
    # four in a team: the fourth works as C; two swapped — the roles are swapped
    await teacher_a.put(f"/api/live/{aid}/teams", json={"teams": [[ids[1], ids[0], ids[2], ids[3]]]})
    assert [(await sees(c))[0] for _, c in people] == ["B", "A", "C", "C"]
    # after the lesson every material is open
    await teacher_a.post(f"/api/live/{aid}/end", json={"on": True})
    assert [await sees(c) for _, c in people] == [everything] * 4


async def test_team_rights(master, teacher_a, teacher_b, anon):
    aid, bid, _, people = await setup(master, teacher_a, 2)
    (s1, c1), (s2, _) = people
    other, stranger = await student_with_access(master, teacher_a)
    mine, all_ = f"/api/my/live/{aid}/team/{bid}", f"/api/live/{aid}/team/{bid}"
    split = f"/api/live/{aid}/teams"
    body = {"teams": [[s1["id"], s2["id"]]]}
    # teacher A's lesson does not exist for teacher B
    assert (await teacher_b.get(all_)).status_code == 404
    assert (await teacher_b.put(split, json=body)).status_code == 404
    assert (await master.get(all_)).status_code == 200
    # a student of another group; a student on the teacher's side; nobody
    assert (await stranger.get(mine)).status_code == 404
    assert (await stranger.put(f"{mine}/p1", json={"text": "x"})).status_code == 404
    assert (await c1.get(all_)).status_code == 403
    assert (await c1.put(split, json=body)).status_code == 403
    assert (await anon.get(mine)).status_code == 401
    # only students of this lesson, each in one team
    assert (await teacher_a.put(split, json={"teams": [[s1["id"], other["id"]]]})).status_code == 404
    assert (await teacher_a.put(split, json={"teams": [[s1["id"]], [s1["id"]]]})).status_code == 422
    # not through the ordinary autosave; unknown parts and blocks
    save = {"block_id": bid, "value": {"parts": {"p1": "x"}, "team": [s2["id"]]}}
    assert (await c1.put(f"/api/my/assignments/{aid}/answers", json=save)).status_code == 404
    assert (await c1.put(f"{mine}/p9", json={"text": "x"})).status_code == 404
    assert (await c1.get(f"/api/my/live/{aid}/team/{bid - 1}")).status_code == 404  # the quiz block


def test_owner_after_teams_were_mixed():
    texts = {1: {"p1": ""}, 2: {"p1": "written"}, 3: {"p1": "later", "p2": ""}}
    assert owners(["p1", "p2", "p3"], [1, 2, 3], texts) == {"p1": 2, "p2": 3}

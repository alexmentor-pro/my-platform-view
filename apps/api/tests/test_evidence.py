"""Evidence in reading tasks (10.12.2026): a student attaches a quote to a question, the teacher
confirms it or not; a new quote needs a new verdict; another teacher cannot touch it."""

import itertools

from tests.test_stage3 import student_with_access

_n = itertools.count(1)

PASSAGE = {
    "type": "text",
    "content": {"text": ("The cottage stands on the bank of a wide river. " * 12).strip()},
}
QUESTIONS = {
    "type": "choice",
    "content": {
        "items": [
            {"id": "12", "prompt": "Where is the cottage?", "options": ["In a forest", "By a river"]},
            {"id": "13", "prompt": "How wide is the river?", "options": ["Wide", "Narrow"]},
        ]
    },
    "answer_key": {"items": {"12": [1], "13": [0]}},
}


async def _setup(teacher, master, mode="lesson"):
    c = (await teacher.post("/api/courses", json={"title": f"R{next(_n)}", "exam_code": "ege"})).json()
    u = (await teacher.post(f"/api/courses/{c['id']}/units", json={"title": "U"})).json()
    les = (await teacher.post(f"/api/units/{u['id']}/lessons", json={"title": "L"})).json()
    pid = (await teacher.get(f"/api/lessons/{les['id']}")).json()["pages"][0]["id"]
    await teacher.post(f"/api/pages/{pid}/blocks", json=PASSAGE)
    q = (await teacher.post(f"/api/pages/{pid}/blocks", json=QUESTIONS)).json()
    s, client = await student_with_access(master, teacher)
    a = (
        await teacher.post(
            f"/api/lessons/{les['id']}/assignments", json={"student_id": s["id"], "mode": mode}
        )
    ).json()
    return a["id"], q["id"], s["id"], client


async def test_quote_verdict_and_new_quote(master, teacher_a, teacher_b):
    aid, bid, sid, client = await _setup(teacher_a, master)
    url = f"/api/my/assignments/{aid}"
    value = {
        "items": {"12": [1]},
        "evidence": {"12": "  stands on the bank   of a wide river ", "99": "not a question", "13": ""},
    }
    assert (await client.put(f"{url}/answers", json={"block_id": bid, "value": value})).status_code == 204
    view = (await client.get(url)).json()
    assert view["answers"][str(bid)]["evidence"] == {"12": "stands on the bank of a wide river"}
    assert view["evidence_marks"] == {}

    mark = {"student_id": sid, "block_id": bid, "item": "12", "ok": True}
    assert (await teacher_a.put(f"/api/live/{aid}/evidence", json=mark)).status_code == 204
    assert (await client.get(url)).json()["evidence_marks"] == {str(bid): {"12": True}}
    snap = (await teacher_a.get(f"/api/live/{aid}/snapshot")).json()
    st = next(x for x in snap["students"] if x["id"] == sid)
    assert st["answers"][str(bid)]["marks"] == {"12": True}

    # no quote for 13 → nothing to mark; another teacher → not found
    assert (await teacher_a.put(f"/api/live/{aid}/evidence", json={**mark, "item": "13"})).status_code == 404
    assert (await teacher_b.put(f"/api/live/{aid}/evidence", json=mark)).status_code == 404

    # the answer changes but not the quote → the verdict stays; a new quote → it goes
    value = {"items": {"12": [0]}, "evidence": {"12": "stands on the bank of a wide river"}}
    await client.put(f"{url}/answers", json={"block_id": bid, "value": value})
    assert (await client.get(url)).json()["evidence_marks"] == {str(bid): {"12": True}}
    value = {"items": {"12": [0]}, "evidence": {"12": "The cottage"}}
    await client.put(f"{url}/answers", json={"block_id": bid, "value": value})
    assert (await client.get(url)).json()["evidence_marks"] == {}

    # clearing a verdict
    await teacher_a.put(f"/api/live/{aid}/evidence", json={**mark, "ok": False})
    assert (await client.get(url)).json()["evidence_marks"] == {str(bid): {"12": False}}
    await teacher_a.put(f"/api/live/{aid}/evidence", json={**mark, "ok": None})
    assert (await client.get(url)).json()["evidence_marks"] == {}
    await client.aclose()


async def test_homework_has_no_live_verdicts(master, teacher_a):
    aid, bid, sid, client = await _setup(teacher_a, master, mode="homework")
    mark = {"student_id": sid, "block_id": bid, "item": "12", "ok": True}
    assert (await teacher_a.put(f"/api/live/{aid}/evidence", json=mark)).status_code == 422
    await client.aclose()


def test_quote_matching():
    from app.content.evidence import auto_marks, in_text, quote_matches

    key = "the cottage stands on the bank of a wide river"
    assert quote_matches("The cottage stands on the bank of a wide river.", key)
    assert quote_matches("stands on the bank of a wide river", key)  # most of it
    assert not quote_matches("the cottage", key)  # too little
    assert not quote_matches(" ".join(["word"] * 60) + " " + key, key)  # a whole paragraph
    assert in_text("stands on  the bank", "The cottage stands on the bank of a river.")
    assert not in_text("stands by the bank", "The cottage stands on the bank of a river.")
    marks = auto_marks({}, {"evidence": {"12": [key]}}, {"evidence": {"12": key, "13": "x"}})
    assert marks == {"12": True}


async def test_ai_suggests_key_quotes_and_auto_check(master, teacher_a, teacher_b):
    from sqlalchemy import select

    from app.core.db import get_db
    from app.models import Block

    aid, bid, sid, client = await _setup(teacher_a, master)
    async for db in get_db():  # the page of the questions block
        page_id = (await db.execute(select(Block.page_id).where(Block.id == bid))).scalar_one()

    # another teacher cannot run it on this page; the owner can (AI in demo mode)
    assert (await teacher_b.post(f"/api/pages/{page_id}/evidence/suggest")).status_code == 404
    r = await teacher_a.post(f"/api/pages/{page_id}/evidence/suggest")
    assert r.status_code == 200, r.text
    assert r.json() == {"questions": 2, "found": 2, "already": 0}
    # a second run keeps what is there
    assert (await teacher_a.post(f"/api/pages/{page_id}/evidence/suggest")).json()["already"] == 2

    url = f"/api/my/assignments/{aid}"
    value = {
        "items": {"12": [1], "13": [0]},
        "evidence": {"12": "The cottage stands on the bank of a", "13": "wide"},
    }
    assert (await client.put(f"{url}/answers", json={"block_id": bid, "value": value})).status_code == 204
    # before the check the student sees no verdict, the teacher sees the platform's suggestion
    assert (await client.get(url)).json()["evidence_auto"] == {}
    snap = (await teacher_a.get(f"/api/live/{aid}/snapshot")).json()
    st = next(x for x in snap["students"] if x["id"] == sid)
    assert st["answers"][str(bid)]["auto"] == {"12": True, "13": False}
    # after handing in: the verdict and the key's place
    await client.put(f"{url}/answers", json={"block_id": bid, "value": value, "hand_in": True})
    view = (await client.get(url)).json()
    assert view["evidence_auto"] == {str(bid): {"12": True, "13": False}}
    assert view["results"][str(bid)]["solution"]["evidence"]["12"]
    await client.aclose()

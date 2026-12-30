"""Consents to personal data processing (README 10.3): the student's own and the parent's via a link."""

from tests.test_stage3 import client, student_with_access


async def current(c, doc: str) -> str:
    return (await c.get(f"/api/legal/{doc}")).json()["version"]


async def test_student_gives_own_consent_once(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    version = await current(sc, "consent")
    assert (await sc.get("/api/my/consent")).json() == {"needed": True, "version": version, "renewal": False}
    r = await sc.post("/api/my/consent", json={"accept": False})
    assert r.status_code == 422
    assert (await sc.post("/api/my/consent", json={"accept": True})).json()["needed"] is False
    await sc.post("/api/my/consent", json={"accept": True})  # idempotent
    items = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()["items"]
    assert [(c["kind"], c["current"]) for c in items] == [("student", True)]
    # staff do not need it
    assert (await teacher_a.get("/api/my/consent")).json()["needed"] is False
    assert (await teacher_a.post("/api/my/consent", json={"accept": True})).status_code == 403
    await sc.aclose()


async def test_parent_link_flow(master, teacher_a, teacher_b):
    s, sc = await student_with_access(master, teacher_a)
    assert (await teacher_b.post(f"/api/students/{s['id']}/parent-link")).status_code == 404
    first = (await teacher_a.post(f"/api/students/{s['id']}/parent-link")).json()["url"]
    url = (await teacher_a.post(f"/api/students/{s['id']}/parent-link")).json()["url"]
    old, token = first.rsplit("/", 1)[-1], url.rsplit("/", 1)[-1]

    anon = client()
    assert (await anon.get(f"/api/parent-consent/{old}")).status_code == 400  # replaced by the new link
    info = (await anon.get(f"/api/parent-consent/{token}")).json()
    assert info["student_name"] == s["full_name"] and info["version"] == await current(anon, "parent-consent")
    r = await anon.post(f"/api/parent-consent/{token}", json={"parent_name": "Ив", "accept": True})
    assert r.status_code == 422  # name too short
    r = await anon.post(f"/api/parent-consent/{token}", json={"parent_name": "Иванова Анна", "accept": False})
    assert r.status_code == 422
    r = await anon.post(
        f"/api/parent-consent/{token}",
        json={"parent_name": "Иванова Анна Петровна", "accept": True, "recording": True},
    )
    assert r.status_code == 204
    # one-time
    r = await anon.post(f"/api/parent-consent/{token}", json={"parent_name": "Кто-то другой", "accept": True})
    assert r.status_code == 400 and r.json()["detail"] == "link_used"

    items = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()["items"]
    parent = next(c for c in items if c["kind"] == "parent")
    assert parent["given_by"] == "Иванова Анна Петровна" and parent["recording"] is True
    assert (await teacher_a.get(f"/api/students/{s['id']}")).json()["recording_consent"] is True
    assert (await teacher_b.get(f"/api/students/{s['id']}/consents")).status_code == 404
    await anon.aclose()
    await sc.aclose()


async def test_consents_go_with_a_deleted_student(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    await sc.post("/api/my/consent", json={"accept": True})
    await teacher_a.post(f"/api/students/{s['id']}/archive")
    assert (await teacher_a.post(f"/api/students/{s['id']}/parent-link")).status_code == 422
    assert (await master.delete(f"/api/students/{s['id']}")).status_code == 204
    assert (await master.get(f"/api/students/{s['id']}/consents")).status_code == 404
    await sc.aclose()

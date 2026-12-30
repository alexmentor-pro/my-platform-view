"""Legal documents edited on the site (README 10.3): public read, drafts, editions, consent re-ask."""

import itertools
from datetime import UTC, datetime

from app.legal import FIRST_VERSION, MSK, first_edition
from tests.test_stage3 import client, student_with_access

_n = itertools.count(1)


def today_msk() -> str:
    return datetime.now(UTC).astimezone(MSK).date().isoformat()


async def publish(master, doc: str, reconsent: bool | None = None, text: str | None = None) -> dict:
    text = text or f"**Документ {doc}**\n\nНовая редакция № {next(_n)}.\n\n- пункт один\n- пункт два"
    body: dict = {"text": text}
    if reconsent is not None:
        body["reconsent"] = reconsent
    r = await master.post(f"/api/legal-docs/{doc}/publish", json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def test_public_read(anon):
    r = await anon.get("/api/legal/offer")
    assert r.status_code == 200
    d = r.json()
    assert d["doc"] == "offer" and d["title"] == "Договор-оферта" and d["current"] is True
    assert "Редакция от" not in d["text"].split("\n\n")[1]  # the edition line comes from the edition
    first = (await anon.get(f"/api/legal/offer?version={FIRST_VERSION}")).json()
    assert first["text"] == first_edition()["offer"]
    assert first["text"].startswith("**ДОГОВОР-ОФЕРТА")
    assert (await anon.get("/api/legal/nope")).status_code == 404
    assert (await anon.get("/api/legal/offer?version=1999-01-01")).status_code == 404


async def test_only_master_edits(anon, master, teacher_a):
    _, sc = await student_with_access(master, teacher_a)
    for c, code in [(anon, 401), (teacher_a, 403), (sc, 403)]:
        assert (await c.get("/api/legal-docs")).status_code == code
        assert (await c.get("/api/legal-docs/offer")).status_code == code
        assert (await c.put("/api/legal-docs/offer/draft", json={"text": "x"})).status_code == code
        assert (await c.delete("/api/legal-docs/offer/draft")).status_code == code
        r = await c.post("/api/legal-docs/offer/publish", json={"text": "x"})
        assert r.status_code == code
    assert (await master.get("/api/legal-docs/nope")).status_code == 404
    await sc.aclose()


async def test_draft_publish_and_history(anon, master):
    before = (await master.get("/api/legal-docs/privacy")).json()
    assert before["consent_kind"] is None and before["next_version"].startswith(today_msk())

    # a draft is kept on the server and is not visible to anyone else
    draft = "**ПОЛИТИКА**\n\nЧерновик правки."
    assert (await master.put("/api/legal-docs/privacy/draft", json={"text": draft})).status_code == 200
    adm = (await master.get("/api/legal-docs/privacy")).json()
    assert adm["draft"]["text"] == draft and adm["text"] == before["text"]
    assert (await anon.get("/api/legal/privacy")).json()["text"] == before["text"]
    summary = {d["doc"]: d for d in (await master.get("/api/legal-docs")).json()}
    assert summary["privacy"]["draft"] is True and len(summary) == 4

    # nothing changed / empty text cannot be published
    r = await master.post("/api/legal-docs/privacy/publish", json={"text": before["text"] + "\r\n"})
    assert r.status_code == 422 and r.json()["detail"] == "legal_text_unchanged"
    r = await master.post("/api/legal-docs/privacy/publish", json={"text": "  \n "})
    assert r.status_code == 422 and r.json()["detail"] == "legal_text_empty"

    new = "**ПОЛИТИКА обработки персональных данных**\r\n\r\nНовая редакция.\r\n"
    adm = await publish(master, "privacy", text=new)
    assert adm["text"] == "**ПОЛИТИКА обработки персональных данных**\n\nНовая редакция."
    assert adm["draft"] is None  # publishing clears the draft
    v = adm["version"]
    assert v == before["next_version"] and v.startswith(today_msk())
    assert [e["version"] for e in adm["editions"]][:2] == [v, before["version"]]
    assert adm["editions"][0]["current"] and not adm["editions"][1]["current"]
    assert adm["editions"][0]["published_by"] == "Master"

    # everyone reads the new edition; the earlier one stays available
    pub = (await anon.get("/api/legal/privacy")).json()
    assert pub["version"] == v and pub["text"] == adm["text"]
    old = (await anon.get(f"/api/legal/privacy?version={before['version']}")).json()
    assert old["text"] == before["text"] and old["current"] is False

    # a second edition the same day gets its own version
    again = await publish(master, "privacy")
    assert again["version"] != v and again["version"].startswith(today_msk() + ".")
    assert len(again["editions"]) == len(before["editions"]) + 2


async def test_offer_and_policy_do_not_reset_consents(master, teacher_a):
    _, sc = await student_with_access(master, teacher_a)
    await sc.post("/api/my/consent", json={"accept": True})
    await publish(master, "offer", reconsent=True)  # ignored for the offer
    await publish(master, "privacy")
    assert (await sc.get("/api/my/consent")).json()["needed"] is False
    adm = (await master.get("/api/legal-docs/offer")).json()
    assert adm["editions"][0]["reconsent"] is False
    await sc.aclose()


async def test_consent_edition_with_and_without_asking_again(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    v0 = (await sc.get("/api/legal/consent")).json()["version"]
    assert (await sc.post("/api/my/consent", json={"accept": True, "version": v0})).json()["needed"] is False

    # a consent document needs an explicit choice
    r = await master.post("/api/legal-docs/consent/publish", json={"text": "Новое согласие"})
    assert r.status_code == 422 and r.json()["detail"] == "reconsent_choice_required"

    # a small fix: earlier consents stay valid
    v1 = (await publish(master, "consent", reconsent=False))["version"]
    assert (await sc.get("/api/my/consent")).json() == {"needed": False, "version": v1, "renewal": False}
    items = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()
    assert items["student_version"] == v1 and items["items"][0]["current"] is True

    # the student read the old text while the edition changed → asked to reload, nothing saved
    _, late = await student_with_access(master, teacher_a)
    r = await late.post("/api/my/consent", json={"accept": True, "version": v0})
    assert r.status_code == 409 and r.json()["detail"] == "legal_edition_changed"
    assert (await late.get("/api/my/consent")).json()["needed"] is True
    await late.post("/api/my/consent", json={"accept": True, "version": v1})

    # ask again: everyone agrees to the new edition on the next sign-in
    adm = await publish(master, "consent", reconsent=True)
    v2 = adm["version"]
    assert adm["consent_version"] == v2 and adm["editions"][0]["reconsent"] is True
    assert (await sc.get("/api/my/consent")).json() == {"needed": True, "version": v2, "renewal": True}
    assert (await late.get("/api/my/consent")).json()["needed"] is True
    rows = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()["items"]
    assert [(c["version"], c["current"]) for c in rows] == [(v0, False)]

    assert (await sc.post("/api/my/consent", json={"accept": True, "version": v2})).json()["needed"] is False
    rows = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()["items"]
    assert [(c["version"], c["current"]) for c in rows] == [(v2, True), (v0, False)]

    # a later small fix keeps the re-asked consents valid
    v3 = (await publish(master, "consent", reconsent=False))["version"]
    assert (await sc.get("/api/my/consent")).json() == {"needed": False, "version": v3, "renewal": False}
    adm = (await master.get("/api/legal-docs/consent")).json()
    assert adm["consent_version"] == v2
    await sc.aclose()
    await late.aclose()


async def test_parent_consent_asked_again(master, teacher_a):
    s, sc = await student_with_access(master, teacher_a)
    await sc.post("/api/my/consent", json={"accept": True})

    async def parent_gives(version: str | None = None) -> int:
        url = (await teacher_a.post(f"/api/students/{s['id']}/parent-link")).json()["url"]
        token = url.rsplit("/", 1)[-1]
        anon = client()
        info = (await anon.get(f"/api/parent-consent/{token}")).json()
        body = {"parent_name": "Иванова Анна Петровна", "accept": True, "version": version or info["version"]}
        r = await anon.post(f"/api/parent-consent/{token}", json=body)
        if r.status_code == 409:  # the link survives a stale page
            assert (await anon.get(f"/api/parent-consent/{token}")).status_code == 200
        await anon.aclose()
        return r.status_code

    def parent_row(items):
        return next(c for c in items if c["kind"] == "parent")

    assert await parent_gives() == 204
    p0 = (await sc.get("/api/legal/parent-consent")).json()["version"]
    data = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()
    assert parent_row(data["items"])["current"] is True and data["parent_version"] == p0

    p1 = (await publish(master, "parent-consent", reconsent=True))["version"]
    data = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()
    assert data["parent_version"] == p1
    assert parent_row(data["items"])["current"] is False  # the teacher sees: no parent's consent yet
    assert next(c for c in data["items"] if c["kind"] == "student")["current"] is True
    assert (await sc.get("/api/my/consent")).json()["needed"] is False  # the student's own is unaffected

    assert await parent_gives(version=p0) == 409
    assert await parent_gives() == 204
    data = (await teacher_a.get(f"/api/students/{s['id']}/consents")).json()
    newest = parent_row(data["items"])
    assert newest["version"] == p1 and newest["current"] is True
    await sc.aclose()


async def test_publication_is_in_the_audit_log(master):
    adm = await publish(master, "offer")
    log = (await master.get("/api/audit?limit=20")).json()
    row = next(r for r in log if r["action"] == "legal_published")
    assert row["details"] == {"doc": "offer", "version": adm["version"], "reconsent": False}

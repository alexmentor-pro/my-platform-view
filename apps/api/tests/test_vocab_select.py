"""Selected on a page → «В словарь» (10.12.2026): the word comes back translated, with its sentence."""

from tests.test_stage3 import student_with_access


async def test_selected_word_is_filled_at_once_with_its_sentence(master, teacher_a):
    s, client = await student_with_access(master, teacher_a)
    sentence = "They sat on the bank of the river and watched the boats."
    r = await client.post("/api/my/vocab/words", json={"term": "riverbank-test", "context": sentence})
    assert r.status_code == 200, r.text
    w = r.json()
    assert w["created"] and w["word_state"] == "ready" and w["translation"]  # filled now, not by the worker
    assert w["note"] == f"«{sentence}»"

    # the same word again: nothing new, the first note stays
    r = await client.post("/api/my/vocab/words", json={"term": "riverbank-test", "context": "Another one."})
    assert r.status_code == 200 and not r.json()["created"]
    assert r.json()["note"] == f"«{sentence}»"

    # without a context it works as before (the worker fills it later)
    r = await client.post("/api/my/vocab/words", json={"term": "plainword-test"})
    assert r.status_code == 200 and r.json()["word_state"] == "pending"
    await client.aclose()


SENTENCE = "Although the coach was late, we started on time and nobody missed the first performance."


async def test_sentences_are_translated_up_to_a_limit(master, teacher_a):
    _, client = await student_with_access(master, teacher_a)
    url = "/api/my/vocab/translate"
    r = await client.post(url, json={"term": SENTENCE})
    assert r.status_code == 200 and SENTENCE in r.json()["translation"]
    assert (await client.post(url, json={"term": "word " * 120})).status_code == 200  # 600 characters
    assert (await client.post(url, json={"term": "x" * 601})).status_code == 422
    await client.aclose()


async def test_translation_does_not_think_and_failures_are_a_503(master, teacher_a, monkeypatch):
    """Thinking used up the 300 tokens of the answer: 4 of 114 requests ended in an error."""
    from app.ai import AiError
    from app.vocab import enrich as en

    seen = []

    async def fake(db, kind, **kw):
        seen.append(kw)
        if len(seen) > 1:
            raise AiError("unavailable")
        return "  на берегу "

    monkeypatch.setattr(en, "claude", fake)
    _, client = await student_with_access(master, teacher_a)
    url = "/api/my/vocab/translate"
    r = await client.post(url, json={"term": "on the bank", "context": "We sat on the bank (no-think)."})
    assert r.json() == {"translation": "на берегу"}
    assert seen[0]["think"] is False and seen[0]["timeout"] <= 15
    r = await client.post(url, json={"term": "another", "context": "Another one (no-think)."})
    assert r.status_code == 503 and r.json()["detail"] == "ai_unavailable"
    await client.aclose()


async def test_the_same_word_from_two_classmates_at_once(master, teacher_a, monkeypatch):
    import asyncio

    from app.vocab import enrich as en

    async def slow(db, kind, **kw):
        await asyncio.sleep(0.2)
        return "одновременно"

    monkeypatch.setattr(en, "claude", slow)
    _, c1 = await student_with_access(master, teacher_a)
    _, c2 = await student_with_access(master, teacher_a)
    body = {"term": "at once", "context": "Two classmates select it at once."}
    rs = await asyncio.gather(*(c.post("/api/my/vocab/translate", json=body) for c in (c1, c2)))
    assert [r.status_code for r in rs] == [200, 200]
    for c in (c1, c2):
        await c.aclose()


async def test_a_translated_word_is_added_without_asking_ai_again(master, teacher_a, monkeypatch):
    from app.vocab import router as vr

    async def never(*a, **kw):
        raise AssertionError("the translation is known already")

    monkeypatch.setattr(vr, "enrich", never)
    _, client = await student_with_access(master, teacher_a)
    url = "/api/my/vocab/words"
    body = {"term": "bank-meaning", "context": "They sat on the bank.", "translation": "берег, берег реки"}
    w = (await client.post(url, json=body)).json()
    assert w["created"] and w["translation"] == "берег, берег реки" and w["status"] == "learning"
    # the same meaning in other words: still one entry, for this student and for the next one
    again = (await client.post(url, json={**body, "translation": "берег"})).json()
    assert not again["created"] and again["word_id"] == w["word_id"]
    _, other = await student_with_access(master, teacher_a)
    same = (await other.post(url, json={**body, "translation": "берег"})).json()
    assert same["created"] and same["word_id"] == w["word_id"]
    # another meaning gets an entry of its own
    _, third = await student_with_access(master, teacher_a)
    money = (
        await third.post(url, json={**body, "context": "A bank gave a loan.", "translation": "банк"})
    ).json()
    assert money["word_id"] != w["word_id"] and money["translation"] == "банк"
    for c in (client, other, third):
        await c.aclose()


async def test_ai_timeout_becomes_an_ai_error(monkeypatch):
    import pytest

    from app import ai

    class Client:
        def with_options(self, **kw):
            assert kw["max_retries"] == 1
            return self

        @property
        def messages(self):
            return self

        def stream(self, **kw):
            assert kw["thinking"] == {"type": "disabled"}

            class S:
                async def __aenter__(self):
                    raise TimeoutError("slow")

                async def __aexit__(self, *a):
                    return False

            return S()

    monkeypatch.setattr(ai, "_anthropic", lambda: Client())
    monkeypatch.setattr(
        ai, "get_settings", lambda: type("S", (), {"ai_demo": False, "anthropic_api_key": "k"})()
    )
    with pytest.raises(ai.AiError):
        await ai.claude(None, "t", model="claude-haiku-5-5", system="", content="", think=False, timeout=1)

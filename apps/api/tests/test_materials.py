"""Materials bank (app/materials/router.py): the master keeps the links; free accounts see only free ones."""

import itertools
import json
from datetime import timedelta
from zipfile import ZipFile

import httpx

from app.access import today
from app.core.db import get_db
from app.materials import storage
from app.materials.transfer import import_materials
from tests.test_stage2 import client
from tests.test_telegram import SECRET, make_link  # noqa: F401  (secret_on fixture below)

_n = itertools.count(1)
_tg = itertools.count(7_100_000_001)


async def _material(master, **kw) -> dict:
    body = {"title": f"Материал {next(_n)}", "url": "https://drive.google.com/x", **kw}
    r = await master.post("/api/materials", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_master_keeps_the_list_teacher_reads_it(master, teacher_a):
    m = await _material(master, description="видео", free=True)
    assert m["free"] is True and m["position"] >= 1
    r = await master.patch(f"/api/materials/{m['id']}", json={"title": "Grammar video course", "free": False})
    assert r.json()["title"] == "Grammar video course" and r.json()["free"] is False
    assert any(x["id"] == m["id"] for x in (await teacher_a.get("/api/materials")).json())
    assert (
        await teacher_a.post("/api/materials", json={"title": "x", "url": "https://a.b/c"})
    ).status_code == 403
    assert (await teacher_a.delete(f"/api/materials/{m['id']}")).status_code == 403
    assert (
        await master.post("/api/materials", json={"title": "x", "url": "javascript:alert(1)"})
    ).status_code == 422
    assert (await master.delete(f"/api/materials/{m['id']}")).status_code == 204
    assert (await master.patch(f"/api/materials/{m['id']}", json={"title": "y"})).status_code == 404


async def test_free_account_sees_only_free_materials_of_its_exam(master, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "platform_login_secret", SECRET)
    free = await _material(master, free=True)
    paid = await _material(master, free=False)
    free_ielts = await _material(master, free=True, exam_code="ielts")
    c = client()
    r = await c.post("/api/auth/telegram/link", json={"token": make_link(next(_tg))})
    sid = r.json()["id"]

    # consent to personal data processing comes first, for free accounts too
    assert (await c.get("/api/my/consent")).json()["needed"] is True
    assert (await c.get("/api/my/materials")).json()["detail"] == "consent_needed"
    assert (await c.post("/api/my/consent", json={"accept": True})).status_code == 200

    mine = (await c.get("/api/my/materials")).json()
    ids = {x["id"] for x in mine["items"]}
    assert mine["full"] is False and free["id"] in ids
    assert paid["id"] not in ids and free_ielts["id"] not in ids  # paid; another exam

    d = (today() + timedelta(days=30)).isoformat()
    await master.put(f"/api/students/{sid}/access", json={"product": "ege", "valid_until": d})
    mine = (await c.get("/api/my/materials")).json()
    ids = {x["id"] for x in mine["items"]}
    assert mine["full"] is True and {free["id"], paid["id"]} <= ids and free_ielts["id"] not in ids
    await c.aclose()


async def test_staff_have_no_my_materials(master):
    assert (await master.get("/api/my/materials")).status_code == 403


async def _upload(master, material, contents=b"%PDF-1.7\nmaterials test", filename="workbook.pdf"):
    return await master.post(
        f"/api/materials/{material['id']}/files",
        data={"title": "Workbook", "kind": "pdf"},
        files={"file": (filename, contents, "application/pdf")},
    )


async def test_private_files_follow_the_catalogue_access(master, teacher_a, teacher_b, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "platform_login_secret", SECRET)
    free = await _material(master, url="", kind="pdf", free=True, exam_code="ege")
    paid = await _material(master, url="", kind="pdf", exam_code="ege")
    other = await _material(master, url="", kind="pdf", free=True, exam_code="ielts")
    for material in (free, paid, other):
        uploaded = await _upload(master, material)
        assert uploaded.status_code == 200, uploaded.text
        expected = [{"key": "pdf", "kind": "pdf", "title": "Workbook", "cards": False}]
        assert uploaded.json()["files"] == expected
    route = f"/api/materials/{free['id']}/files/pdf"
    assert (await _upload(teacher_a, free)).status_code == 403
    for staff in (teacher_a, teacher_b, master):
        assert (await staff.get(route)).status_code == 200
    # Even knowing a storage name does not make the file available via the lesson media router.
    name = next(storage.materials_root().glob("*.pdf")).name
    assert (await teacher_b.get(f"/api/media/{name}")).status_code == 404

    async with client() as student:
        assert (await student.get(route)).status_code == 404
        login = await student.post("/api/auth/telegram/link", json={"token": make_link(next(_tg))})
        sid = login.json()["id"]
        assert (await student.get(route)).status_code == 404
        assert (await student.post("/api/my/consent", json={"accept": True})).status_code == 200
        response = await student.get(route, headers={"Range": "bytes=0-4"})
        assert (response.status_code, response.content) == (206, b"%PDF-")
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-frame-options"] == "SAMEORIGIN"
        assert (await student.head(route)).status_code == 200
        assert (await student.get(f"/api/materials/{paid['id']}")).status_code == 404
        paid_file = f"/api/materials/{paid['id']}/files/pdf"
        other_file = f"/api/materials/{other['id']}/files/pdf"
        assert (await student.get(paid_file)).status_code == 404
        assert (await student.get(other_file)).status_code == 404

        until = (today() + timedelta(days=30)).isoformat()
        assert (await master.put(
            f"/api/students/{sid}/access", json={"product": "ege", "valid_until": until},
        )).status_code == 200
        assert (await student.get(paid_file)).status_code == 200
        assert (await student.get(other_file)).status_code == 404
        assert (await student.get(f"/api/materials/{other['id']}")).status_code == 404


async def test_master_replaces_and_removes_files(master):
    material = await _material(master, url="", kind="pdf")
    route = f"/api/materials/{material['id']}/files/pdf"
    assert (await _upload(master, material, b"<script>bad</script>")).status_code == 422
    assert (await master.get(route)).status_code == 404
    assert (await _upload(master, material)).status_code == 200
    replacement = b"%PDF-1.7\nreplacement"
    response = await _upload(master, material, replacement)
    assert response.status_code == 200 and len(response.json()["files"]) == 1
    downloaded = await master.get(f"{route}?download=true")
    assert downloaded.content == replacement
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert (await master.delete(route)).json()["files"] == []
    assert (await master.get(route)).status_code == 404


async def test_import_reuses_links_and_converts_google_documents(master, tmp_path):
    old = await _material(
        master, url="https://docs.google.com/document/d/import-demo/edit?usp=sharing", free=True,
    )
    with ZipFile(tmp_path / "doc.html.zip", "w") as archive:
        archive.writestr(
            "doc.html",
            "<head><style>.secret{}</style></head><body><script>hidden();</script>"
            "<table><tr><td>Topic</td><td>Travel</td></tr></table><p>Examples</p></body>",
        )
    (tmp_path / "doc.pdf").write_bytes(b"%PDF-1.7\n")
    manifest = tmp_path / "materials.json"
    manifest.write_text(json.dumps({"materials": [{
        "key": "import-test", "title": "Vocabulary", "kind": "document", "exam_code": "ege",
        "url": "https://docs.google.com/document/d/import-demo/edit",
        "files": [
            {"key": "text", "kind": "markdown", "title": "Document", "path": "doc.html.zip"},
            {"key": "pdf", "kind": "pdf", "title": "Document", "path": "doc.pdf"},
        ],
    }]}), encoding="utf-8")
    for _ in range(2):
        async for db in get_db():
            assert await import_materials(db, tmp_path, manifest) == (0, 1)
    matching = [m for m in (await master.get("/api/materials")).json() if m["title"] == "Vocabulary"]
    assert len(matching) == 1 and matching[0]["id"] == old["id"]
    assert matching[0]["free"] is True and matching[0]["url"] == ""
    response = await master.get(f"/api/materials/{old['id']}/files/text")
    assert "Topic | Travel" in response.text and "Examples" in response.text
    assert "hidden();" not in response.text and ".secret" not in response.text


async def test_video_import_uses_private_s3_namespace_and_range(master, tmp_path, monkeypatch):
    from app.core import s3

    manifest = tmp_path / "materials.json"
    manifest.write_text(json.dumps({"materials": [{
        "key": "video-test", "title": "Video lessons", "kind": "video_course",
        "files": [{"key": "intro", "kind": "video", "title": "Intro", "s3_name": "1. Intro.mp4"}],
    }]}), encoding="utf-8")
    async for db in get_db():
        assert await import_materials(db, tmp_path, manifest) == (1, 0)
    material = next(m for m in (await master.get("/api/materials")).json() if m["title"] == "Video lessons")

    async def open_object(name, method, range_header):
        assert (name, method, range_header) == ("materials/1. Intro.mp4", "GET", "bytes=0-2")
        return httpx.Response(206, headers={"Content-Range": "bytes 0-2/9"}, stream=httpx.ByteStream(b"abc"))

    monkeypatch.setattr(s3, "enabled", lambda: True)
    monkeypatch.setattr(s3, "open_object", open_object)
    route = f"/api/materials/{material['id']}/files/intro"
    response = await master.get(route, headers={"Range": "bytes=0-2"})
    assert (response.status_code, response.content) == (206, b"abc")
    assert response.headers["content-range"] == "bytes 0-2/9"

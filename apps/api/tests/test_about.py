"""«About the tutor» (11.12.2026): the teacher edits their page, their students read it, others get 404."""

from tests.test_stage3 import student_with_access

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def test_teacher_page_files_and_access(master, teacher_a, teacher_b):
    me = (await teacher_a.get("/api/auth/me")).json()
    url = f"/api/users/{me['id']}/about"

    r = await teacher_a.put(
        "/api/auth/about",
        json={
            "headline": " ЕГЭ 99 ",
            "bio": "Hello!",
            "items": [{"title": "Interview", "url": "https://youtu.be/abcdefghijk"}],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["headline"] == "ЕГЭ 99" and r.json()["items"][0]["kind"] == "link"

    r = await teacher_a.post(
        "/api/auth/about/files", files={"file": ("me.png", PNG, "image/png")}, data={"title": "Me"}
    )
    assert r.status_code == 200, r.text
    photo = r.json()["items"][-1]
    assert photo["kind"] == "image" and photo["url"].endswith(photo["id"])
    r = await teacher_a.post(
        "/api/auth/about/files", files={"file": ("cv.pdf", b"%PDF-1.4 test", "application/pdf")}
    )
    doc = r.json()["items"][-1]
    assert doc["kind"] == "file" and doc["file_name"] == "cv.pdf"
    # not an image under an image name; a type that is not allowed
    bad = await teacher_a.post("/api/auth/about/files", files={"file": ("x.png", b"<svg/>", "image/png")})
    assert bad.status_code == 422
    assert (
        await teacher_a.post("/api/auth/about/files", files={"file": ("x.exe", b"MZ", "x")})
    ).status_code == 422

    # a student of this teacher sees the page and the files
    _, mine = await student_with_access(master, teacher_a)
    page = (await mine.get(url)).json()
    assert page["full_name"] == me["full_name"] and len(page["items"]) == 3
    assert (await mine.get(photo["url"])).content == PNG
    assert (await mine.get(doc["url"])).status_code == 200

    # another teacher's student, a student's own page: 404; staff can look
    _, other = await student_with_access(master, teacher_b)
    assert (await other.get(url)).status_code == 404
    assert (await other.get(photo["url"])).status_code == 404
    assert (await teacher_b.get(url)).status_code == 200

    # reorder and drop the PDF: its file goes too
    keep = [{"id": photo["id"], "title": "Me, 2026"}, {"id": page["items"][0]["id"], "title": "Interview"}]
    r = await teacher_a.put("/api/auth/about", json={"headline": "ЕГЭ 99", "bio": "Hi", "items": keep})
    assert [x["id"] for x in r.json()["items"]] == [photo["id"], page["items"][0]["id"]]
    assert r.json()["items"][0]["title"] == "Me, 2026"
    assert (await mine.get(doc["url"])).status_code == 404
    # a link must be a web address
    bad = await teacher_a.put("/api/auth/about", json={"items": [{"url": "javascript:alert(1)"}]})
    assert bad.status_code == 422
    # students cannot edit
    assert (await mine.put("/api/auth/about", json={"bio": "x"})).status_code in (401, 403)
    await mine.aclose()
    await other.aclose()

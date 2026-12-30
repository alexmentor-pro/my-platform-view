"""Course export/import between databases (app/content/transfer.py, `app.cli export-course`)."""

import io
import itertools
import tarfile

import pytest

from app.content.transfer import TransferError, export_course, import_course
from app.core import db as dbmod
from app.core.media import media_root, save_bytes
from tests.test_stage3 import CHOICE, GAP, make_lesson

_n = itertools.count(1)


async def _course_with_media(staff) -> tuple[int, int, str]:
    course_id, lesson_id, page_id = await make_lesson(staff, "Transfer lesson")
    await staff.patch(f"/api/courses/{course_id}", json={"title": f"Transfer course {next(_n)}"})
    url = save_bytes(f"picture {next(_n)}".encode(), ".png")
    for block in (GAP, CHOICE, {"type": "image", "content": {"url": url, "caption": "cat"}}):
        r = await staff.post(f"/api/pages/{page_id}/blocks", json=block)
        assert r.status_code == 201, r.text
    await staff.patch(f"/api/lessons/{lesson_id}", json={"reviewed": False})
    return course_id, lesson_id, url.rsplit("/", 1)[-1]


async def _export(course_id: int) -> bytes:
    buf = io.BytesIO()
    async for db in dbmod.get_db():
        summary = await export_course(db, course_id, buf)
    assert summary["missing_media"] == []
    return buf.getvalue()


async def _import(raw: bytes, owner: str, title: str | None = None) -> dict:
    async for db in dbmod.get_db():
        return await import_course(db, io.BytesIO(raw), owner, title)
    raise AssertionError


async def test_export_import_round_trip(master, teacher_a):
    course_id, _, media_name = await _course_with_media(teacher_a)
    raw = await _export(course_id)
    names = tarfile.open(fileobj=io.BytesIO(raw)).getnames()
    assert names == ["course.json", f"media/{media_name}"]

    # The file is gone on the receiving side, as on a fresh server.
    (media_root() / media_name).unlink()
    r = await _import(raw, "master@example.com", title="Imported copy")
    assert (r["units"], r["lessons"], r["pages"], r["blocks"]) == (1, 1, 1, 3)
    assert r["media_written"] == 1 and (media_root() / media_name).is_file()

    src = (await teacher_a.get(f"/api/courses/{course_id}")).json()
    new = (await master.get(f"/api/courses/{r['course_id']}")).json()
    assert new["title"] == "Imported copy" and new["exam_code"] == src["exam_code"]
    old_lesson = src["units"][0]["lessons"][0]
    new_lesson = new["units"][0]["lessons"][0]
    assert new_lesson["id"] != old_lesson["id"]
    assert new_lesson["reviewed"] is False  # the "reviewed" mark travels with the lesson
    a = (await teacher_a.get(f"/api/lessons/{old_lesson['id']}")).json()
    b = (await master.get(f"/api/lessons/{new_lesson['id']}")).json()
    strip = lambda blocks: [{k: v for k, v in x.items() if k not in ("id", "page_id")} for x in blocks]  # noqa: E731
    assert strip(b["pages"][0]["blocks"]) == strip(a["pages"][0]["blocks"])  # answer keys included


async def test_import_refuses_duplicate_title_and_unknown_owner(teacher_a):
    course_id, _, _ = await _course_with_media(teacher_a)
    raw = await _export(course_id)
    title = (await teacher_a.get(f"/api/courses/{course_id}")).json()["title"]
    with pytest.raises(TransferError, match="already has a course"):
        await _import(raw, "teacher.a@example.com")
    with pytest.raises(TransferError, match="no teacher or master"):
        await _import(raw, "nobody@example.com", title=f"{title} 2")


async def test_import_rejects_damaged_media(teacher_a):
    course_id, _, media_name = await _course_with_media(teacher_a)
    raw = await _export(course_id)
    src = tarfile.open(fileobj=io.BytesIO(raw))
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for m in src.getmembers():
            data = src.extractfile(m).read()
            if m.name.startswith("media/"):
                data = b"tampered" + data
                m.size = len(data)
            tar.addfile(m, io.BytesIO(data))
    with pytest.raises(TransferError, match="does not match its name"):
        await _import(out.getvalue(), "master@example.com", title="Damaged")


async def test_import_moves_page_columns_to_new_block_ids(master, teacher_a):
    """Columns of a "reading" page are keyed by block id; imported blocks get new ids."""
    course_id, lesson_id, _ = await _course_with_media(teacher_a)
    lesson = (await teacher_a.get(f"/api/lessons/{lesson_id}")).json()
    page = lesson["pages"][0]
    gap, choice, image = (b["id"] for b in page["blocks"])
    cols = {str(image): "left", str(gap): "right", str(choice): "right", "999999": "left"}
    await teacher_a.patch(f"/api/pages/{page['id']}", json={"layout": {"preset": "reading", "columns": cols}})

    r = await _import(await _export(course_id), "master@example.com", title="Columns copy")
    new = (await master.get(f"/api/courses/{r['course_id']}")).json()
    copied = (await master.get(f"/api/lessons/{new['units'][0]['lessons'][0]['id']}")).json()["pages"][0]
    ids = [b["id"] for b in copied["blocks"]]
    assert copied["layout"] == {
        "preset": "reading",
        "columns": {str(ids[2]): "left", str(ids[0]): "right", str(ids[1]): "right"},  # stale key dropped
    }

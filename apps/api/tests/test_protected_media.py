"""Protected lesson videos (app/content/protected.py) and videos streamed from S3 (app/core/s3.py)."""

import hashlib
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.content.protected import set_protected
from app.core import db as dbmod
from app.core import s3
from app.core.config import get_settings
from app.core.media import media_root
from tests.test_stage3 import _n, make_lesson, student_with_access

VIDEO = bytes(range(256)) * 400  # 102 400 bytes


def name_for(tag: str) -> str:
    return hashlib.sha256(f"{tag}-{next(_n)}".encode()).hexdigest()[:32] + ".mp4"


async def protect(*names: str, on: bool = True) -> None:
    async for db in dbmod.get_db():
        await set_protected(db, list(names), on=on)


def video_block(name: str) -> dict:
    return {"type": "video", "content": {"url": f"/api/media/{name}", "caption": ""}}


async def add_lesson_with_video(staff, name: str, course_id: int | None = None) -> int:
    if course_id is None:
        _, lesson_id, page_id = await make_lesson(staff, "По решению учителя")
    else:
        u = (await staff.post(f"/api/courses/{course_id}/units", json={"title": "U"})).json()
        le = (await staff.post(f"/api/units/{u['id']}/lessons", json={"title": "Again"})).json()
        lesson_id = le["id"]
        page_id = (await staff.get(f"/api/lessons/{lesson_id}")).json()["pages"][0]["id"]
    await staff.post(f"/api/pages/{page_id}/blocks", json=video_block(name))
    await staff.post(
        f"/api/pages/{page_id}/blocks",
        json={"type": "speaking", "content": {"prompt": "Speak about the video"}},
    )
    return lesson_id


@pytest.fixture
def on_disk():
    def put(name: str) -> None:
        (media_root() / name).write_bytes(VIDEO)

    return put


async def test_protected_video_only_through_assignment(master, teacher_a, teacher_b, anon, on_disk):
    name = name_for("speaking-task-4")
    on_disk(name)
    lesson_id = await add_lesson_with_video(teacher_a, name)
    await protect(name)
    a_info, a = await student_with_access(master, teacher_a)
    b_info, b = await student_with_access(master, teacher_a)
    url = f"/api/media/{name}"

    # before any assignment: staff see it, students do not, signed out → 401
    assert (await teacher_a.get(url)).status_code == 200
    assert (await teacher_b.get(url)).status_code == 200  # «учитель видит всё»
    assert (await master.get(url)).status_code == 200
    assert (await anon.get(url)).status_code == 401
    assert (await a.get(url)).status_code == 404
    assert (await b.get(url)).status_code == 404

    # assigned to A only
    asg = (
        await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": a_info["id"]})
    ).json()
    r = await a.get(url, headers={"Range": "bytes=100-199"})
    assert r.status_code == 206 and r.content == VIDEO[100:200]
    assert r.headers["content-type"] == "video/mp4"
    assert r.headers["content-range"] == f"bytes 100-199/{len(VIDEO)}"
    assert "no-store" in r.headers["cache-control"]
    view = (await a.get(f"/api/my/assignments/{asg['id']}")).json()
    assert [x["type"] for x in view["pages"][0]["blocks"]] == ["video", "speaking"]
    assert (await b.get(url)).status_code == 404
    assert (await b.get(f"/api/my/assignments/{asg['id']}")).status_code == 404

    # taken back → closed again
    assert (await teacher_a.delete(f"/api/assignments/{asg['id']}")).status_code == 204
    assert (await a.get(url)).status_code == 404
    for c in (a, b):
        await c.aclose()


async def test_protected_video_through_group_and_several_lessons(master, teacher_a, on_disk):
    name = name_for("email-review")
    on_disk(name)
    course_id, lesson1, _ = await make_lesson(teacher_a, "Week 1")
    lesson2 = await add_lesson_with_video(teacher_a, name, course_id)
    lesson3 = await add_lesson_with_video(teacher_a, name, course_id)
    await protect(name)
    inside, sc = await student_with_access(master, teacher_a)
    _, outside = await student_with_access(master, teacher_a)
    g = (await teacher_a.post("/api/groups", json={"name": f"G{next(_n)}"})).json()
    await teacher_a.post(f"/api/groups/{g['id']}/members", json={"student_id": inside["id"]})
    url = f"/api/media/{name}"

    # a lesson without the video gives nothing
    other = (await teacher_a.post(f"/api/lessons/{lesson1}/assignments", json={"group_id": g["id"]})).json()
    assert (await sc.get(url)).status_code == 404

    g2 = (await teacher_a.post(f"/api/lessons/{lesson2}/assignments", json={"group_id": g["id"]})).json()
    own = (
        await teacher_a.post(f"/api/lessons/{lesson3}/assignments", json={"student_id": inside["id"]})
    ).json()
    assert (await sc.get(url)).status_code == 200
    assert (await outside.get(url)).status_code == 404  # not in the group

    # one of two assignments taken back: still open; the last one → closed
    await teacher_a.delete(f"/api/assignments/{g2['id']}")
    assert (await sc.get(url)).status_code == 200
    await teacher_a.delete(f"/api/assignments/{own['id']}")
    assert (await sc.get(url)).status_code == 404
    await teacher_a.delete(f"/api/assignments/{other['id']}")
    for c in (sc, outside):
        await c.aclose()


async def test_picked_homework_without_the_video_page_keeps_it_closed(master, teacher_a, on_disk):
    name = name_for("picked")
    on_disk(name)
    _, lesson_id, page_id = await make_lesson(teacher_a)
    await teacher_a.post(f"/api/pages/{page_id}/blocks", json=video_block(name))
    lesson = (await teacher_a.get(f"/api/lessons/{lesson_id}")).json()
    p2 = (await teacher_a.post(f"/api/lessons/{lesson_id}/pages", json={"title": "Other"})).json()
    task = (
        await teacher_a.post(
            f"/api/pages/{p2['id']}/blocks", json={"type": "speaking", "content": {"prompt": "Talk"}}
        )
    ).json()
    assert lesson["pages"][0]["id"] == page_id
    await protect(name)
    s, sc = await student_with_access(master, teacher_a)
    r = await teacher_a.post(
        f"/api/lessons/{lesson_id}/assignments",
        json={"student_id": s["id"], "mode": "homework", "block_ids": [task["id"]]},
    )
    assert r.status_code == 201, r.text
    assert (await sc.get(f"/api/media/{name}")).status_code == 404
    await sc.aclose()


async def test_unprotected_media_stays_open_to_signed_in_users(master, teacher_a, anon, on_disk):
    name = name_for("open")
    on_disk(name)
    _, sc = await student_with_access(master, teacher_a)
    assert (await sc.get(f"/api/media/{name}")).status_code == 200
    assert (await anon.get(f"/api/media/{name}")).status_code == 401
    await sc.aclose()


async def test_protect_media_can_be_undone(master, teacher_a, on_disk):
    name = name_for("undo")
    on_disk(name)
    _, sc = await student_with_access(master, teacher_a)
    await protect(name)
    assert (await sc.get(f"/api/media/{name}")).status_code == 404
    await protect(name, on=False)
    assert (await sc.get(f"/api/media/{name}")).status_code == 200
    await sc.aclose()


# ── S3 ───────────────────────────────────────────────────────────────────


@pytest.fixture
def fake_s3(monkeypatch):
    """A bucket in memory behind httpx.MockTransport; records the requests it got."""
    st = get_settings()
    for k, v in {
        "s3_endpoint": "https://s3.example.test",
        "s3_bucket": "bucket",
        "s3_access_key": "AKTEST",
        "s3_secret_key": "secret",
        "media_s3_prefix": "lesson-media",
    }.items():
        monkeypatch.setattr(st, k, v)
    objects: dict[str, bytes] = {}
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        q = parse_qs(urlsplit(str(req.url)).query)
        if "X-Amz-Signature" not in q or q["X-Amz-Credential"][0].split("/")[0] != "AKTEST":
            return httpx.Response(403)
        key = req.url.path.removeprefix("/bucket/")
        data = objects.get(key)
        if data is None:
            return httpx.Response(404)
        head = {"Content-Type": "binary/octet-stream", "Accept-Ranges": "bytes", "ETag": '"x"'}
        rng = req.headers.get("range")
        if rng:
            a, _, b = rng.removeprefix("bytes=").partition("-")
            a = int(a)
            b = min(int(b) if b else len(data) - 1, len(data) - 1)
            if a >= len(data):
                return httpx.Response(416, headers={"Content-Range": f"bytes */{len(data)}"})
            body = data[a : b + 1]
            head["Content-Range"] = f"bytes {a}-{b}/{len(data)}"
            head["Content-Length"] = str(len(body))
            return httpx.Response(
                206, headers=head, stream=httpx.ByteStream(b"" if req.method == "HEAD" else body)
            )
        head["Content-Length"] = str(len(data))
        return httpx.Response(
            200, headers=head, stream=httpx.ByteStream(b"" if req.method == "HEAD" else data)
        )

    monkeypatch.setattr(s3, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return objects, seen


async def test_video_streams_from_s3_with_ranges(master, teacher_a, fake_s3):
    objects, seen = fake_s3
    name = name_for("s3")
    objects[f"lesson-media/{name}"] = VIDEO
    _, sc = await student_with_access(master, teacher_a)
    url = f"/api/media/{name}"

    r = await sc.get(url)
    assert r.status_code == 200 and r.content == VIDEO
    assert r.headers["content-type"] == "video/mp4"  # by the name, not what S3 says
    r = await sc.get(url, headers={"Range": "bytes=1000-"})
    assert r.status_code == 206 and r.content == VIDEO[1000:]
    assert r.headers["content-range"] == f"bytes 1000-{len(VIDEO) - 1}/{len(VIDEO)}"
    assert r.headers["content-length"] == str(len(VIDEO) - 1000)
    assert (await sc.get(url, headers={"Range": f"bytes={len(VIDEO) + 5}-"})).status_code == 416
    h = await sc.head(url)
    assert h.status_code == 200 and h.headers["content-length"] == str(len(VIDEO)) and not h.content
    assert (await sc.get(f"/api/media/{name_for('missing')}")).status_code == 404
    assert all("X-Amz-Signature=" in str(q.url) for q in seen)
    assert "s3.example.test" not in r.headers.get("location", "")
    await sc.aclose()


async def test_protected_video_in_s3_is_checked_before_s3_is_asked(master, teacher_a, fake_s3):
    objects, seen = fake_s3
    name = name_for("s3-protected")
    objects[f"lesson-media/{name}"] = VIDEO
    lesson_id = await add_lesson_with_video(teacher_a, name)
    await protect(name)
    a_info, a = await student_with_access(master, teacher_a)
    before = len(seen)
    assert (await a.get(f"/api/media/{name}")).status_code == 404
    assert len(seen) == before  # refused without touching the bucket
    await teacher_a.post(f"/api/lessons/{lesson_id}/assignments", json={"student_id": a_info["id"]})
    r = await a.get(f"/api/media/{name}", headers={"Range": "bytes=0-1"})
    assert r.status_code == 206 and r.content == VIDEO[:2]
    await a.aclose()

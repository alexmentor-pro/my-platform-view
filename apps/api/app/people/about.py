"""«About the tutor» (11.12.2026): a teacher's own page for their students.

  GET    /users/{id}/about               the page: themself, any staff, or a student of that teacher
  PUT    /auth/about                     staff: headline, text and the order / titles of the items, links
  POST   /auth/about/files               staff: add a photo, a video or a document
  GET    /users/{id}/about/files/{item}  a file of the page (same access as the page)

Files are personal: MEDIA_DIR/private, never /api/media. Later the public site alexmentor.ru can read
the same data. Anyone else gets 404, like every other record they may not see.
"""

from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.audit import audit
from app.auth.deps import DB, CurrentUser, Staff
from app.core.media import private_path, save_upload
from app.models import Role, StudentProfile, User
from app.people.avatars import _drop_file, _is_image, avatar_url
from app.people.scope import not_found

router = APIRouter(tags=["about"])

IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEOS = {".mp4", ".webm", ".mov"}
DOCS = {".pdf", ".docx", ".pptx", ".doc", ".ppt", ".xlsx"}
MAX_MB = {"image": 10, "video": 150, "file": 25}
MAX_ITEMS = 30
MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".pdf": "application/pdf",
}


class AboutItem(BaseModel):
    id: str
    kind: str  # image | video | file | link
    title: str = ""
    url: str  # a file: /api/users/{id}/about/files/{item}; a link: as given
    file_name: str = ""  # the original name of an uploaded document


class AboutOut(BaseModel):
    id: int
    full_name: str
    avatar_url: str | None
    headline: str
    bio: str
    items: list[AboutItem]


class ItemIn(BaseModel):
    id: str | None = None  # an existing item (keeps its file); None — a new link
    title: str = Field(default="", max_length=200)
    url: str | None = Field(default=None, max_length=1000)  # links only


class AboutIn(BaseModel):
    headline: str = Field(default="", max_length=200)
    bio: str = Field(default="", max_length=10000)
    items: list[ItemIn] = Field(default=[], max_length=MAX_ITEMS)


def _data(u: User) -> dict:
    d = dict(u.about or {})
    return {"headline": d.get("headline", ""), "bio": d.get("bio", ""), "items": list(d.get("items") or [])}


def about_out(u: User) -> AboutOut:
    d = _data(u)
    items = []
    for it in d["items"]:
        url = it["url"] if it["kind"] == "link" else f"/api/users/{u.id}/about/files/{it['id']}"
        items.append(
            AboutItem(
                id=it["id"],
                kind=it["kind"],
                title=it.get("title", ""),
                url=url,
                file_name=it.get("file_name", ""),
            )
        )
    return AboutOut(
        id=u.id,
        full_name=u.full_name,
        avatar_url=avatar_url(u),
        headline=d["headline"],
        bio=d["bio"],
        items=items,
    )


async def _owner_for(db, user: User, uid: int) -> User:
    """The staff member whose page it is, if `user` may see it (themself, staff, their student)."""
    owner = await db.get(User, uid)
    if owner is None or owner.role == Role.student:
        raise not_found()
    if user.id != uid and user.role == Role.student:
        prof = await db.get(StudentProfile, user.id)
        if prof is None or prof.teacher_id != uid:
            raise not_found()
    return owner


@router.get("/users/{uid}/about", response_model=AboutOut)
async def get_about(uid: int, user: CurrentUser, db: DB):
    return about_out(await _owner_for(db, user, uid))


@router.put("/auth/about", response_model=AboutOut)
async def save_about(data: AboutIn, user: Staff, db: DB):
    """The page as the teacher arranged it: items in this order; a file item left out is deleted."""
    d = _data(user)
    old = {it["id"]: it for it in d["items"]}
    items = []
    for it in data.items:
        if it.id and it.id in old:
            items.append({**old.pop(it.id), "title": it.title.strip()})
        elif it.id is None and it.url:
            url = it.url.strip()
            if not url.startswith(("https://", "http://")):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_link")
            items.append({"id": secrets.token_hex(6), "kind": "link", "title": it.title.strip(), "url": url})
    for gone in old.values():
        _drop_file(gone.get("name"))
    user.about = {"headline": data.headline.strip(), "bio": data.bio.strip(), "items": items}
    audit(db, user, "about_changed", "user", user.id)
    await db.commit()
    return about_out(user)


@router.post("/auth/about/files", response_model=AboutOut)
async def add_about_file(user: Staff, db: DB, file: UploadFile = File(...), title: str = Form("")):
    d = _data(user)
    if len(d["items"]) >= MAX_ITEMS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "too_many_items")
    ext = Path(file.filename or "").suffix.lower()
    kind = "image" if ext in IMAGES else "video" if ext in VIDEOS else "file" if ext in DOCS else None
    if kind is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "file_type_not_allowed")
    name, _ = await save_upload(file, IMAGES | VIDEOS | DOCS, MAX_MB[kind])
    if kind == "image":
        with private_path(name).open("rb") as f:
            head = f.read(16)
        if not _is_image(head):  # the extension alone proves nothing
            private_path(name).unlink(missing_ok=True)
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_an_image")
    d["items"].append(
        {
            "id": secrets.token_hex(6),
            "kind": kind,
            "title": title.strip()[:200],
            "name": name,
            "file_name": Path(file.filename or "").name[:200],
        }
    )
    user.about = d
    audit(db, user, "about_file_added", "user", user.id)
    await db.commit()
    return about_out(user)


@router.get("/users/{uid}/about/files/{item_id}")
async def get_about_file(uid: int, item_id: str, user: CurrentUser, db: DB):
    owner = await _owner_for(db, user, uid)
    it = next((x for x in _data(owner)["items"] if x["id"] == item_id and x.get("name")), None)
    if it is None:
        raise not_found()
    path = private_path(it["name"])
    if not path.is_file():
        raise not_found()
    ext = path.suffix.lower()
    headers = {"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"}
    if ext in MEDIA_TYPES:
        return FileResponse(path, media_type=MEDIA_TYPES[ext], headers=headers)
    # documents other than PDF are downloaded under their own name
    return FileResponse(path, filename=it.get("file_name") or path.name, headers=headers)

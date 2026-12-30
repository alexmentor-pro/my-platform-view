"""Staff photos shown to students (design 06.12.2026).

  POST   /auth/avatar        staff: upload own photo (jpg / png / webp, up to 3 MB)
  DELETE /auth/avatar        staff: remove it
  GET    /users/{id}/avatar  the photo: the person themself, any staff, or a student of that teacher

A photo is a personal file: it lives in MEDIA_DIR/private and is never served by /api/media.
Anyone else gets 404, like every other record they may not see.
"""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.audit import audit
from app.auth.deps import DB, CurrentUser, Staff
from app.core.media import private_path, save_upload
from app.models import Role, StudentProfile, User
from app.people.scope import not_found

router = APIRouter(tags=["avatars"])

ALLOWED = {".jpg", ".jpeg", ".png", ".webp"}
MAX_MB = 3
# what the first bytes of a real image look like (the extension alone proves nothing)
SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")


def _is_image(head: bytes) -> bool:
    return head.startswith(SIGNATURES) or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")


def avatar_url(u: User) -> str | None:
    """Changes with every new photo, so browsers do not show a cached old one."""
    return f"/api/users/{u.id}/avatar?v={u.avatar[:8]}" if u.avatar else None


def _drop_file(name: str | None) -> None:
    if name:
        try:
            private_path(name).unlink(missing_ok=True)
        except HTTPException:
            pass


@router.post("/auth/avatar")
async def upload_avatar(user: Staff, db: DB, file: UploadFile = File(...)):
    name, _ = await save_upload(file, ALLOWED, MAX_MB)
    path = private_path(name)
    with path.open("rb") as f:
        head = f.read(16)
    if not _is_image(head):
        path.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_an_image")
    old, user.avatar = user.avatar, name
    audit(db, user, "avatar_changed", "user", user.id)
    await db.commit()
    _drop_file(old)
    return {"avatar_url": avatar_url(user)}


@router.delete("/auth/avatar", status_code=204)
async def delete_avatar(user: Staff, db: DB):
    old, user.avatar = user.avatar, None
    await db.commit()
    _drop_file(old)


@router.get("/users/{uid}/avatar")
async def get_avatar(uid: int, user: CurrentUser, db: DB):
    owner = await db.get(User, uid)
    if owner is None or not owner.avatar or owner.role == Role.student:
        raise not_found()
    if user.id != uid and user.role == Role.student:
        prof = await db.get(StudentProfile, user.id)
        if prof is None or prof.teacher_id != uid:
            raise not_found()
    path = private_path(owner.avatar)
    if not path.is_file():
        raise not_found()
    return FileResponse(
        path, headers={"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"}
    )

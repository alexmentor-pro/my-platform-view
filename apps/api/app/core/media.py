"""File storage for images/audio used in lessons.

A local folder (MEDIA_DIR), served by the API to signed-in users; big lesson videos may
live in S3 instead (app/core/s3.py) under the same /api/media/<name> address.
Names are content hashes, so the same picture is stored once.
"""

import hashlib
import re
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask

from app.auth.deps import DB, CurrentUser
from app.core import s3
from app.core.config import get_settings

ALLOWED = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".mp3",
    ".m4a",
    ".ogg",
    ".wav",
    ".mp4",
    ".emf",
    ".wmf",
}
NAME_RE = re.compile(r"^[0-9a-f]{16,64}\.[a-z0-9]{2,5}$")


def media_root() -> Path:
    p = Path(get_settings().media_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_bytes(data: bytes, ext: str) -> str:
    """Store a file, return its public URL path (/api/media/<name>)."""
    ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
    if ext not in ALLOWED:
        raise ValueError(f"file type not allowed: {ext}")
    name = hashlib.sha256(data).hexdigest()[:32] + ext
    path = media_root() / name
    if not path.exists():
        path.write_bytes(data)
    return f"/api/media/{name}"


# ── private files: lesson recordings, spoken answers ──────────────────────
# Kept under MEDIA_DIR/private, which /api/media never serves (names there
# can't contain "/"). They are streamed only by endpoints that check access.

PRIVATE_AUDIO = {".mp3", ".m4a", ".ogg", ".oga", ".wav", ".webm", ".opus", ".aac", ".flac"}
PRIVATE_VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
PRIVATE_IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".heic"}


def private_root() -> Path:
    p = media_root() / "private"
    p.mkdir(parents=True, exist_ok=True)
    return p


def private_path(name: str) -> Path:
    if not NAME_RE.match(name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return private_root() / name


async def save_upload(upload, allowed: set[str], max_mb: int) -> tuple[str, int]:
    """Stream an UploadFile to the private folder; returns (name, size)."""
    import secrets

    ext = Path(upload.filename or "").suffix.lower()
    if ext not in allowed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "file_type_not_allowed")
    name = secrets.token_hex(16) + ext
    path = private_root() / name
    size = 0
    with path.open("wb") as f:
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > max_mb * 1024 * 1024:
                f.close()
                path.unlink(missing_ok=True)
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large")
            f.write(chunk)
    return name, size


router = APIRouter(tags=["media"])

TYPES = {".mp4": "video/mp4", ".mp3": "audio/mpeg", ".m4a": "audio/mp4"}
PASS_ON = ("content-length", "content-range", "accept-ranges", "etag", "last-modified")


@router.api_route("/media/{name}", methods=["GET", "HEAD"])
async def get_media(name: str, user: CurrentUser, db: DB, request: Request):
    """Lesson files. Protected ones (app/content/protected.py) only to staff and to students
    with an assignment that shows them. Files not on the disk come from S3 (app/core/s3.py)."""
    from app.content.protected import may_open, protected_names

    if not NAME_RE.match(name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if not await may_open(db, user, name):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    cache = "private, no-store" if name in await protected_names(db) else "private, max-age=86400"
    await db.close()  # a video may stream for minutes: do not hold a database connection
    path = media_root() / name
    if path.is_file():
        return FileResponse(path, headers={"Cache-Control": cache})
    return await stream_s3_media(name, request, cache, TYPES.get(Path(name).suffix))


async def stream_s3_media(name: str, request: Request, cache: str, content_type: str | None = None):
    """Stream a key already authorised by the calling endpoint, including Range requests."""
    if not s3.enabled():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    try:
        r = await s3.open_object(name, request.method, request.headers.get("range"))
    except httpx.HTTPError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "storage_unavailable") from None
    if r.status_code not in (200, 206, 416):
        await r.aclose()
        if r.status_code in (403, 404):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "storage_unavailable")
    headers = {k: r.headers[k] for k in PASS_ON if k in r.headers}
    headers["Cache-Control"] = cache
    media_type = content_type or r.headers.get("content-type", "application/octet-stream")
    if r.status_code == 416 or request.method == "HEAD":
        await r.aclose()
        return Response(status_code=r.status_code, headers=headers, media_type=media_type)
    return StreamingResponse(
        r.aiter_raw(64 * 1024),
        status_code=r.status_code,
        headers=headers,
        media_type=media_type,
        background=BackgroundTask(r.aclose),
    )

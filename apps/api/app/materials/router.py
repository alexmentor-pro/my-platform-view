"""Materials bank: private files and external links.

Master: keeps the list (add, edit, order, delete). Teachers see it read-only — a hired one only
the materials the master opened to them (people/scope.py scope_materials).
Student: GET /my/materials — with a paid period (or an open exam) every material of their
exam; without one (a free account from Telegram, or the period ran out) only `free` ones.
A `homework_only` material is not listed: the student opens it only from a homework it is
attached to (22.12.2026, the second Vocabulary Database — the teacher chooses which to give).
Deliberately not behind ActiveStudent: this is what a free account can open
(after the consent to personal data processing, like everyone).
"""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Cookie, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import or_, select
from sqlalchemy.orm.exc import StaleDataError
from starlette.concurrency import run_in_threadpool

from app.access import student_access
from app.audit import audit
from app.auth.deps import DB, CurrentUser, Master, Staff, current_user
from app.core.config import get_settings
from app.core.media import NAME_RE, stream_s3_media
from app.legal import has_consent
from app.materials import storage
from app.models import (
    Assignment,
    Block,
    Course,
    Exam,
    Lesson,
    Material,
    Page,
    Role,
    StudentProfile,
    Unit,
    User,
)
from app.people.scope import not_found, scope_materials

router = APIRouter(tags=["materials"])
MaterialKind = Literal["link", "pdf", "document", "video_course"]
MaterialSection = Literal["resources", "webinar_notes"]


class MaterialIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)
    url: str = Field(default="", max_length=1000)
    free: bool = False
    homework_only: bool = False
    exam_code: str | None = None
    kind: MaterialKind = "link"
    section: MaterialSection = "resources"
    topic: str | None = Field(default=None, max_length=200)
    webinar_date: date | None = None

    @field_validator("url")
    @classmethod
    def _http(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if v and not v.startswith(("https://", "http://")):
            raise ValueError("url must start with https://")
        return v

    @model_validator(mode="after")
    def _link_url(self):
        if self.kind == "link" and not self.url:
            raise ValueError("links require a URL")
        return self


class MaterialPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    url: str | None = Field(default=None, max_length=1000)
    free: bool | None = None
    homework_only: bool | None = None
    exam_code: str | None = None
    position: int | None = None
    kind: MaterialKind | None = None
    section: MaterialSection | None = None
    topic: str | None = Field(default=None, max_length=200)
    webinar_date: date | None = None

    _http = field_validator("url")(MaterialIn._http.__func__)


class MaterialFileOut(BaseModel):
    key: str
    kind: storage.FileKind
    title: str
    cards: bool = False  # the text has word-card sets from a course (GET …/files/{key}/cards)

    @field_validator("cards", mode="before")
    @classmethod
    def _has_cards(cls, v) -> bool:
        return bool(v)


class MaterialOut(BaseModel):
    id: int
    title: str
    description: str
    url: str
    free: bool
    homework_only: bool
    exam_code: str | None
    position: int
    kind: MaterialKind
    section: MaterialSection
    topic: str | None
    webinar_date: date | None
    files: list[MaterialFileOut]


class MyMaterialsOut(BaseModel):
    full: bool  # False: a free account (or no paid period) — only free materials are listed
    items: list[MaterialOut]


def _out(m: Material) -> MaterialOut:
    return MaterialOut(
        id=m.id,
        title=m.title,
        description=m.description,
        url=m.url if m.kind == "link" else "",
        free=m.free,
        homework_only=m.homework_only,
        exam_code=m.exam_code,
        position=m.position,
        kind=m.kind,
        section=m.section,
        topic=m.topic,
        webinar_date=m.webinar_date,
        files=[MaterialFileOut.model_validate(f) for f in m.files],
    )


async def _check_exam(db, code: str | None) -> None:
    if code is not None and await db.get(Exam, code) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_exam")


def _ordered():
    return select(Material).order_by(Material.position, Material.id)


async def _commit(db: DB) -> None:
    try:
        await db.commit()
    except StaleDataError:
        await db.rollback()
        raise HTTPException(409, "material_changed") from None


async def _student_catalogue(db: DB, user: CurrentUser):
    profile = await db.get(StudentProfile, user.id)
    exam = profile.exam_code if profile else None
    full = (await student_access(db, user)).allowed
    query = _ordered().where(
        or_(Material.exam_code.is_(None), Material.exam_code == exam), Material.homework_only.is_(False)
    )
    return full, query if full else query.where(Material.free.is_(True))


async def _attached_to_mine(db: DB, user: User, mid: int) -> bool:
    """Is the material attached to a homework of this student (or of their group)?"""
    from app.learn.router import my_assignments_stmt  # the learn router imports this one late

    stmt = (await my_assignments_stmt(db, user)).where(Assignment.material_ids.is_not(None))
    return any(mid in (a.material_ids or []) for a in (await db.execute(stmt)).scalars())


async def _accessible(mid: int, db: DB, user: CurrentUser) -> Material:
    if user.role in {Role.teacher, Role.master}:
        material = await db.scalar(scope_materials(select(Material).where(Material.id == mid), user))
    else:
        if not await has_consent(db, user.id):
            raise not_found()
        _, query = await _student_catalogue(db, user)
        material = await db.scalar(query.where(Material.id == mid))
        if material is None and await _attached_to_mine(db, user, mid):
            material = await db.get(Material, mid)  # given with a homework of theirs (16.12.2026)
    if material is None:
        raise not_found()
    return material


async def _reader(
    db: DB,
    sid: Annotated[str | None, Cookie(alias=get_settings().session_cookie)] = None,
) -> User:
    try:
        return await current_user(db, sid)
    except HTTPException as exc:
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        raise not_found() from None


MaterialReader = Annotated[User, Depends(_reader)]


@router.get("/materials", response_model=list[MaterialOut])
async def list_materials(db: DB, user: Staff):
    return [_out(m) for m in (await db.execute(scope_materials(_ordered(), user))).scalars()]


@router.post("/materials", response_model=MaterialOut, status_code=201)
async def create_material(data: MaterialIn, db: DB, user: Master):
    await _check_exam(db, data.exam_code)
    last = (await db.execute(select(Material.position).order_by(Material.position.desc()).limit(1))).scalar()
    m = Material(**data.model_dump(), position=(last or 0) + 1)
    db.add(m)
    await db.flush()
    audit(db, user, "material_created", "material", m.id)
    await db.commit()
    return _out(m)


@router.patch("/materials/{mid}", response_model=MaterialOut)
async def update_material(mid: int, data: MaterialPatch, db: DB, user: Master):
    m = await db.get(Material, mid)
    if m is None:
        raise not_found()
    f = data.model_dump(exclude_unset=True)
    if "exam_code" in f:
        await _check_exam(db, f["exam_code"])
    kind = f.get("kind") or m.kind
    if kind == "link" and not (m.url if f.get("url") is None else f["url"]):
        raise HTTPException(422, "material_url_required")
    if any(item["kind"] not in storage.ALLOWED_FILES[kind] for item in m.files):
        raise HTTPException(422, "material_file_type_mismatch")
    for k, v in f.items():
        if v is not None or k in {"exam_code", "topic", "webinar_date"}:
            setattr(m, k, v)
    audit(db, user, "material_updated", "material", m.id)
    await _commit(db)
    return _out(m)


@router.delete("/materials/{mid}", status_code=204)
async def delete_material(mid: int, db: DB, user: Master):
    m = await db.get(Material, mid)
    if m is None:
        raise not_found()
    await db.delete(m)
    audit(db, user, "material_deleted", "material", mid)
    await _commit(db)


@router.get("/my/materials", response_model=MyMaterialsOut)
async def my_materials(db: DB, user: CurrentUser):
    if user.role != Role.student:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    if not await has_consent(db, user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "consent_needed")
    full, q = await _student_catalogue(db, user)
    return MyMaterialsOut(full=full, items=[_out(m) for m in (await db.execute(q)).scalars()])


@router.get("/materials/{mid}", response_model=MaterialOut)
async def get_material(mid: int, db: DB, user: MaterialReader):
    return _out(await _accessible(mid, db, user))


@router.api_route("/materials/{mid}/files/{key}", methods=["GET", "HEAD"])
async def get_file(
    mid: int,
    key: str,
    db: DB,
    user: MaterialReader,
    request: Request,
    download: bool = False,
):
    m = await _accessible(mid, db, user)
    item = next((f for f in m.files if f["key"] == key), None)
    if item is None:
        raise not_found()
    asset = storage.MaterialFile.model_validate(item)
    suffix, mime, _ = storage.TYPES[asset.kind]
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if asset.kind == "pdf" and not download:
        # Caddy defaults to DENY. Allow this viewer only within AlexMentor.
        headers["X-Frame-Options"] = "SAMEORIGIN"
        headers["Content-Security-Policy"] = "frame-ancestors 'self'"
    await db.close()
    if asset.storage == "s3":
        response = await stream_s3_media(
            storage.S3_PREFIX + asset.name,
            request,
            headers["Cache-Control"],
            mime,
        )
        response.headers["X-Content-Type-Options"] = headers["X-Content-Type-Options"]
        if download:
            response.headers["Content-Disposition"] = 'attachment; filename="video.mp4"'
        return response
    if not NAME_RE.fullmatch(asset.name):
        raise not_found()
    path = storage.materials_root() / asset.name
    if not path.is_file():
        raise not_found()
    return FileResponse(
        path,
        media_type=mime,
        headers=headers,
        filename=asset.title + suffix,
        content_disposition_type="attachment" if download else "inline",
    )


class CardOut(BaseModel):
    id: str
    front: str
    back: str = ""
    example: str = ""
    image: str = ""


class CardSetOut(BaseModel):
    id: int  # the cards block in the course
    title: str
    lesson: str  # the week: «Week 1 · Before class»
    shuffle: bool = True
    cards: list[CardOut]


@router.get("/materials/{mid}/files/{key}/cards", response_model=list[CardSetOut])
async def file_cards(mid: int, key: str, db: DB, user: MaterialReader):
    """The word-card sets linked to a text of the material, read from the course itself."""
    m = await _accessible(mid, db, user)
    item = next((f for f in m.files if f["key"] == key), None)
    if item is None:
        raise not_found()
    link = storage.MaterialFile.model_validate(item).cards
    if link is None or not link.sets:
        return []
    course = await db.scalar(select(Course).where(Course.title == link.course).order_by(Course.id).limit(1))
    unit = course and await db.scalar(
        select(Unit).where(Unit.course_id == course.id, Unit.title == link.unit).order_by(Unit.id).limit(1)
    )
    if unit is None:
        return []
    rows = (
        await db.execute(
            select(Block, Lesson.title)
            .join(Page, Page.id == Block.page_id)
            .join(Lesson, Lesson.id == Page.lesson_id)
            .where(Lesson.unit_id == unit.id, Block.type == "cards")
            .order_by(Lesson.position, Lesson.id, Page.position, Page.id, Block.position, Block.id)
        )
    ).all()
    out, used = [], set()
    for title in link.sets:
        found = next(
            (
                (b, lesson)
                for b, lesson in rows
                if b.id not in used and (b.content or {}).get("instruction") == title
            ),
            None,
        )
        if found is None:
            continue
        b, lesson = found
        used.add(b.id)
        out.append(
            CardSetOut(
                id=b.id,
                title=title,
                lesson=lesson,
                shuffle=(b.content or {}).get("shuffle", True) is not False,
                cards=[CardOut.model_validate(c) for c in (b.content or {}).get("cards", [])],
            )
        )
    return out


@router.post("/materials/{mid}/files", response_model=MaterialOut)
async def upload_file(
    mid: int,
    db: DB,
    user: Master,
    file: Annotated[UploadFile, File()],
    kind: Annotated[storage.FileKind, Form()],
    title: Annotated[str, Form(min_length=1, max_length=200)],
    key: Annotated[str | None, Form(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")] = None,
):
    m = await db.get(Material, mid)
    if m is None:
        raise not_found()
    suffix = Path(file.filename or "").suffix.lower()
    if kind not in storage.ALLOWED_FILES[m.kind] or suffix != storage.TYPES[kind][0]:
        raise HTTPException(422, "material_file_type_mismatch")
    key = key or (uuid4().hex if kind == "video" else kind)
    try:
        name = await run_in_threadpool(storage.store, file.file, kind)
    except storage.InvalidMaterialFile as exc:
        raise HTTPException(413 if str(exc) == "file_too_large" else 422, str(exc)) from None
    value = storage.MaterialFile(key=key, kind=kind, title=title, name=name).model_dump()
    files = {f["key"]: f for f in m.files}
    files[key] = value
    m.files = list(files.values())
    audit(db, user, "material_file_uploaded", "material", mid)
    await _commit(db)
    return _out(m)


@router.delete("/materials/{mid}/files/{key}", response_model=MaterialOut)
async def delete_file(mid: int, key: str, db: DB, user: Master):
    m = await db.get(Material, mid)
    if m is None or not any(f["key"] == key for f in m.files):
        raise not_found()
    m.files = [f for f in m.files if f["key"] != key]
    audit(db, user, "material_file_removed", "material", mid)
    await _commit(db)
    return _out(m)

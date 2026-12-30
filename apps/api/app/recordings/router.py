"""Lesson recordings and notes (README §9, stage 7.2–7.5).

Teacher uploads a recording for a group or a student → worker transcribes and
writes notes → teacher edits and publishes → students read their notes.
Recording is allowed only if every student involved has consent (§9.5).
"""

from datetime import UTC, datetime

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import or_, select

from app.access.router import ActiveStudent
from app.audit import audit
from app.auth.deps import DB, Staff
from app.content.router import _visible_group, _visible_student
from app.core.config import get_settings
from app.core.media import PRIVATE_AUDIO, PRIVATE_VIDEO, private_path, save_upload
from app.models import Group, GroupMember, LessonSlot, Recording, Role, StudentProfile, User
from app.people.scope import not_found
from app.recordings.notes import for_student
from app.vocab import hooks as vocab_hooks

router = APIRouter(tags=["recordings"])


class RecordingOut(BaseModel):
    id: int
    teacher_id: int
    group_id: int | None
    student_id: int | None
    target: str
    slot_id: int | None
    title: str
    held_at: datetime
    file_name: str
    kind: str
    size: int
    duration: float | None
    status: str
    error: str
    published_at: datetime | None
    media_available: bool
    transcript: list | None = None
    notes: dict | None = None


async def rec_out(db, r: Recording, full: bool = False) -> RecordingOut:
    if r.group_id:
        g = await db.get(Group, r.group_id)
        target = g.name if g else "?"
    else:
        u = await db.get(User, r.student_id)
        target = u.full_name if u else "?"
    return RecordingOut(
        id=r.id,
        teacher_id=r.teacher_id,
        group_id=r.group_id,
        student_id=r.student_id,
        target=target,
        slot_id=r.slot_id,
        title=r.title,
        held_at=r.held_at,
        file_name=r.file_name,
        kind=r.kind,
        size=r.size,
        duration=r.duration,
        status=r.status,
        error=r.error,
        published_at=r.published_at,
        media_available=bool(r.audio_name or (r.media_name and not r.media_deleted_at)),
        transcript=r.transcript if full else None,
        notes=r.notes if full else None,
    )


async def rec_for(db, user, rid: int) -> Recording:
    r = await db.get(Recording, rid)
    if r is None or (user.role != Role.master and r.teacher_id != user.id):
        raise not_found()
    return r


async def _students_without_consent(db, group_id, student_id) -> list[str]:
    if student_id:
        ids = [student_id]
    else:
        ids = list(
            (
                await db.execute(select(GroupMember.student_id).where(GroupMember.group_id == group_id))
            ).scalars()
        )
    rows = await db.execute(
        select(User.full_name)
        .join(StudentProfile, StudentProfile.user_id == User.id)
        .where(User.id.in_(ids), StudentProfile.recording_consent.is_(False))
    )
    return list(rows.scalars())


@router.post("/recordings", response_model=RecordingOut, status_code=201)
async def upload_recording(
    db: DB,
    user: Staff,
    file: UploadFile = File(...),
    group_id: int | None = Form(default=None),
    student_id: int | None = Form(default=None),
    slot_id: int | None = Form(default=None),
    title: str = Form(default=""),
    held_at: datetime | None = Form(default=None),
):
    if slot_id:
        slot = await db.get(LessonSlot, slot_id)
        if slot is None or (user.role != Role.master and slot.teacher_id != user.id):
            raise not_found()
        group_id, student_id = slot.group_id, slot.student_id
        title = title or slot.title
        held_at = held_at or slot.starts_at
    if (group_id is None) == (student_id is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "group_or_student")
    if group_id:
        teacher_id = (await _visible_group(db, user, group_id)).teacher_id
    else:
        await _visible_student(db, user, student_id)
        teacher_id = (await db.get(StudentProfile, student_id)).teacher_id
    missing = await _students_without_consent(db, group_id, student_id)
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, {"code": "no_recording_consent", "students": missing}
        )
    name, size = await save_upload(file, PRIVATE_AUDIO | PRIVATE_VIDEO, get_settings().max_upload_mb)
    ext = "." + name.rsplit(".", 1)[-1]
    kind = "video" if ext in PRIVATE_VIDEO and ext != ".webm" else "audio"
    r = Recording(
        teacher_id=teacher_id,
        group_id=group_id,
        student_id=student_id,
        slot_id=slot_id,
        title=title[:200],
        held_at=held_at or datetime.now(UTC),
        file_name=(file.filename or "")[:255],
        media_name=name,
        kind=kind,
        size=size,
    )
    db.add(r)
    await db.flush()
    audit(db, user, "recording_uploaded", "recording", r.id, size=size)
    await db.commit()
    return await rec_out(db, r)


@router.get("/recordings", response_model=list[RecordingOut])
async def list_recordings(db: DB, user: Staff, student_id: int | None = None, group_id: int | None = None):
    stmt = select(Recording).order_by(Recording.held_at.desc()).limit(200)
    if user.role != Role.master:
        stmt = stmt.where(Recording.teacher_id == user.id)
    if student_id is not None:
        groups = select(GroupMember.group_id).where(GroupMember.student_id == student_id)
        stmt = stmt.where(or_(Recording.student_id == student_id, Recording.group_id.in_(groups)))
    if group_id is not None:
        stmt = stmt.where(Recording.group_id == group_id)
    return [await rec_out(db, r) for r in (await db.execute(stmt)).scalars()]


@router.get("/recordings/{rid}", response_model=RecordingOut)
async def get_recording(rid: int, db: DB, user: Staff):
    return await rec_out(db, await rec_for(db, user, rid), full=True)


class RecordingPatch(BaseModel):
    title: str | None = None
    notes: dict | None = None


@router.patch("/recordings/{rid}", response_model=RecordingOut)
async def update_recording(rid: int, data: RecordingPatch, db: DB, user: Staff):
    r = await rec_for(db, user, rid)
    if data.title is not None:
        r.title = data.title[:200]
    if data.notes is not None:
        r.notes = data.notes
    await db.commit()
    return await rec_out(db, r, full=True)


class PublishIn(BaseModel):
    on: bool = True
    add_vocab: bool = True  # the lesson's new vocabulary → every participant's dictionary (stage 13)


@router.post("/recordings/{rid}/publish", response_model=RecordingOut)
async def publish_notes(rid: int, data: PublishIn, db: DB, user: Staff):
    r = await rec_for(db, user, rid)
    if data.on and (r.status != "ready" or not r.notes):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "notes_not_ready")
    r.published_at = datetime.now(UTC) if data.on else None
    if data.on:
        added = await vocab_hooks.from_notes(db, r, user.id) if data.add_vocab else 0
        audit(db, user, "notes_published", "recording", r.id, vocab_added=added)
    await db.commit()
    return await rec_out(db, r, full=True)


@router.post("/recordings/{rid}/retry", response_model=RecordingOut)
async def retry_recording(rid: int, db: DB, user: Staff, redo_notes: bool = True):
    r = await rec_for(db, user, rid)
    if r.status == "processing":
        raise HTTPException(status.HTTP_409_CONFLICT, "busy")
    r.status, r.error = "queued", ""
    if redo_notes:
        r.notes, r.published_at = {}, None
    await db.commit()
    return await rec_out(db, r, full=True)


@router.delete("/recordings/{rid}", status_code=204)
async def delete_recording(rid: int, db: DB, user: Staff):
    r = await rec_for(db, user, rid)
    for n in (r.media_name, r.audio_name):
        if n:
            private_path(n).unlink(missing_ok=True)
    await db.delete(r)
    await db.commit()


@router.get("/recordings/{rid}/media")
async def recording_media(rid: int, db: DB, user: Staff):
    r = await rec_for(db, user, rid)
    name = r.audio_name or (r.media_name if not r.media_deleted_at else None)
    if not name or not private_path(name).is_file():
        raise not_found()
    return FileResponse(private_path(name), headers={"Cache-Control": "private, no-store"})


# ── students ─────────────────────────────────────────────────────────────


class MyNote(BaseModel):
    id: int
    title: str
    held_at: datetime
    notes: dict | None = None


def _my_recordings(user):
    groups = select(GroupMember.group_id).where(GroupMember.student_id == user.id)
    return select(Recording).where(
        Recording.published_at.is_not(None),
        or_(Recording.student_id == user.id, Recording.group_id.in_(groups)),
    )


@router.get("/my/notes", response_model=list[MyNote])
async def my_notes(db: DB, user: ActiveStudent):
    rows = await db.execute(_my_recordings(user).order_by(Recording.held_at.desc()).limit(100))
    return [
        MyNote(id=r.id, title=r.title or r.notes.get("topic", ""), held_at=r.held_at) for r in rows.scalars()
    ]


@router.get("/my/notes/{rid}", response_model=MyNote)
async def my_note(rid: int, db: DB, user: ActiveStudent):
    r = (await db.execute(_my_recordings(user).where(Recording.id == rid))).scalar_one_or_none()
    if r is None:
        raise not_found()
    return MyNote(
        id=r.id,
        title=r.title or r.notes.get("topic", ""),
        held_at=r.held_at,
        notes=for_student(r.notes, user.id),
    )

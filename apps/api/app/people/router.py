from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app import pay
from app.audit import audit
from app.auth.deps import DB, Master, Staff
from app.core.config import get_settings
from app.core.media import private_path
from app.core.security import hash_password, new_token, token_hash
from app.models import (
    Answer,
    Assignment,
    AssignmentMode,
    Attempt,
    AuditLog,
    AuthSession,
    Course,
    CourseGrant,
    Group,
    GroupMember,
    LessonSlot,
    LoginToken,
    Material,
    MaterialGrant,
    Recording,
    Role,
    StudentProfile,
    StudentTeacherHistory,
    User,
)
from app.people.scope import can_manage_teacher_records, not_found, scope_groups, scope_students

router = APIRouter(tags=["people"])


# ── teachers (master only) ───────────────────────────────────────────────


class TeacherIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    # Empty → the teacher gets an invite link and sets the password themselves.
    password: str | None = Field(default=None, min_length=10)


class TeacherPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None
    reset_2fa: bool = False  # lost phone
    can_author: bool | None = None


class TeacherOut(BaseModel):
    id: int
    email: str | None
    full_name: str
    role: Role = Role.teacher
    is_active: bool
    students: int = 0
    totp_enabled: bool = False
    has_password: bool = True
    last_login_at: datetime | None = None
    invite_url: str | None = None  # only right after creating / re-inviting
    can_author: bool = False  # may make and copy courses of their own (hired teachers may not)
    courses: int = 0  # opened to them by the master
    materials: int = 0


def teacher_out(u: User, students: int = 0, invite_url: str | None = None) -> TeacherOut:
    return TeacherOut(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        role=u.role,
        is_active=u.is_active,
        students=students,
        totp_enabled=u.totp_enabled,
        has_password=bool(u.password_hash),
        last_login_at=u.last_login_at,
        invite_url=invite_url,
        can_author=u.can_author,
    )


async def _teacher_invite(db, master: User, t: User) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    await db.execute(
        update(LoginToken)
        .where(LoginToken.user_id == t.id, LoginToken.kind == "teacher_invite", LoginToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = new_token()
    db.add(
        LoginToken(
            token_hash=token_hash(raw),
            user_id=t.id,
            kind="teacher_invite",
            created_by=master.id,
            expires_at=now + timedelta(days=s.invite_days),
        )
    )
    return f"{s.public_url}/invite/{raw}"


async def _get_teacher(db, teacher_id: int) -> User:
    t = await db.get(User, teacher_id)
    if t is None or t.role != Role.teacher:
        raise not_found()
    return t


@router.get("/teachers", response_model=list[TeacherOut])
async def list_teachers(db: DB, _: Master):
    counts = (
        select(StudentProfile.teacher_id, func.count().label("n"))
        .join(User, User.id == StudentProfile.user_id)
        .where(User.is_active)
        .group_by(StudentProfile.teacher_id)
        .subquery()
    )
    rows = await db.execute(
        select(User, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.teacher_id == User.id)
        .where(User.role.in_([Role.teacher, Role.master]))
        .order_by(User.full_name)
    )
    out = [teacher_out(u, n) for u, n in rows]
    for grant, field in ((CourseGrant, "courses"), (MaterialGrant, "materials")):
        stmt = select(grant.teacher_id, func.count()).group_by(grant.teacher_id)
        n = {tid: k for tid, k in await db.execute(stmt)}
        for t in out:
            setattr(t, field, n.get(t.id, 0))
    return out


class GrantsIO(BaseModel):
    course_ids: list[int] = Field(max_length=1000)
    material_ids: list[int] = Field(max_length=5000)


async def _grants(db, teacher_id: int) -> GrantsIO:
    courses = select(CourseGrant.course_id).where(CourseGrant.teacher_id == teacher_id)
    materials = select(MaterialGrant.material_id).where(MaterialGrant.teacher_id == teacher_id)
    return GrantsIO(
        course_ids=sorted((await db.execute(courses)).scalars()),
        material_ids=sorted((await db.execute(materials)).scalars()),
    )


@router.get("/teachers/{teacher_id}/grants", response_model=GrantsIO)
async def get_grants(teacher_id: int, db: DB, _: Master):
    await _get_teacher(db, teacher_id)
    return await _grants(db, teacher_id)


@router.put("/teachers/{teacher_id}/grants", response_model=GrantsIO)
async def set_grants(teacher_id: int, data: GrantsIO, db: DB, master: Master):
    """Which courses and materials the teacher sees (25.12.2026). Lessons and homework already
    given stay workable after a course is closed (content/router.py assignment_for_staff)."""
    t = await _get_teacher(db, teacher_id)
    for model, ids in ((Course, data.course_ids), (Material, data.material_ids)):
        found = set((await db.execute(select(model.id).where(model.id.in_(ids)))).scalars())
        if found != set(ids):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_course_or_material")
    await db.execute(delete(CourseGrant).where(CourseGrant.teacher_id == t.id))
    await db.execute(delete(MaterialGrant).where(MaterialGrant.teacher_id == t.id))
    db.add_all(CourseGrant(teacher_id=t.id, course_id=i) for i in set(data.course_ids))
    db.add_all(MaterialGrant(teacher_id=t.id, material_id=i) for i in set(data.material_ids))
    audit(
        db, master, "teacher_grants", "user", t.id, courses=sorted(set(data.course_ids)),
        materials=len(set(data.material_ids)),
    )
    await db.commit()
    return await _grants(db, t.id)


@router.post("/teachers", response_model=TeacherOut, status_code=201)
async def create_teacher(data: TeacherIn, db: DB, master: Master):
    u = User(
        email=data.email.lower(),
        full_name=data.full_name,
        role=Role.teacher,
        password_hash=hash_password(data.password) if data.password else None,
    )
    db.add(u)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "email_taken") from None
    url = None if data.password else await _teacher_invite(db, master, u)
    audit(db, master, "teacher_created", "user", u.id, email=u.email)
    await db.commit()
    return teacher_out(u, invite_url=url)


@router.post("/teachers/{teacher_id}/invite", response_model=TeacherOut)
async def reinvite_teacher(teacher_id: int, db: DB, master: Master):
    t = await _get_teacher(db, teacher_id)
    url = await _teacher_invite(db, master, t)
    audit(db, master, "teacher_invited", "user", t.id)
    await db.commit()
    return teacher_out(t, invite_url=url)


@router.patch("/teachers/{teacher_id}", response_model=TeacherOut)
async def update_teacher(teacher_id: int, data: TeacherPatch, db: DB, master: Master):
    t = await _get_teacher(db, teacher_id)
    if data.full_name is not None:
        t.full_name = data.full_name
    if data.is_active is not None and data.is_active != t.is_active:
        t.is_active = data.is_active
        if not t.is_active:
            await db.execute(delete(AuthSession).where(AuthSession.user_id == t.id))
        audit(db, master, "teacher_activated" if t.is_active else "teacher_deactivated", "user", t.id)
    if data.can_author is not None and data.can_author != t.can_author:
        t.can_author = data.can_author
        audit(db, master, "teacher_author", "user", t.id, on=t.can_author)
    if data.reset_2fa:
        t.totp_enabled = False
        t.totp_secret = None
        audit(db, master, "teacher_2fa_reset", "user", t.id)
    await db.commit()
    return teacher_out(t)


class TeacherSummary(BaseModel):
    teacher_id: int
    full_name: str
    is_active: bool
    last_login_at: datetime | None
    students: int
    groups: int
    lessons_30d: int  # live lessons started
    homework_30d: int  # homework assigned
    submitted_30d: int  # works submitted by their students
    avg_percent_30d: float | None  # average score of those works
    upcoming_7d: int  # scheduled classes


@router.get("/teachers/summary", response_model=list[TeacherSummary])
async def teachers_summary(db: DB, _: Master):
    """Master's overview (stage 6.5): what each teacher did in the last 30 days."""
    now = datetime.now(UTC)
    since = now - timedelta(days=30)
    staff = (
        (
            await db.execute(
                select(User).where(User.role.in_([Role.teacher, Role.master])).order_by(User.full_name)
            )
        )
        .scalars()
        .all()
    )

    async def per_teacher(stmt) -> dict[int, int]:
        return {k: v for k, v in await db.execute(stmt)}

    students = await per_teacher(
        select(StudentProfile.teacher_id, func.count())
        .join(User, User.id == StudentProfile.user_id)
        .where(User.is_active)
        .group_by(StudentProfile.teacher_id)
    )
    groups = await per_teacher(select(Group.teacher_id, func.count()).group_by(Group.teacher_id))
    modes = await db.execute(
        select(Assignment.assigned_by, Assignment.mode, func.count())
        .where(Assignment.created_at >= since, Assignment.practice.is_(False))
        .group_by(Assignment.assigned_by, Assignment.mode)
    )
    lessons: dict[int, int] = {}
    homework: dict[int, int] = {}
    for tid, mode, n in modes:
        (lessons if mode == AssignmentMode.lesson else homework)[tid] = (
            lessons if mode == AssignmentMode.lesson else homework
        ).get(tid, 0) + n
    subs = await db.execute(
        select(Assignment.assigned_by, Attempt.score, Attempt.max_score)
        .join(Assignment, Assignment.id == Attempt.assignment_id)
        .where(Attempt.submitted_at >= since, Assignment.practice.is_(False))
    )
    submitted: dict[int, int] = {}
    pct: dict[int, list[float]] = {}
    for tid, score, mx in subs:
        submitted[tid] = submitted.get(tid, 0) + 1
        if mx:
            pct.setdefault(tid, []).append(100 * (score or 0) / mx)
    upcoming = await per_teacher(
        select(LessonSlot.teacher_id, func.count())
        .where(LessonSlot.starts_at >= now, LessonSlot.starts_at < now + timedelta(days=7))
        .group_by(LessonSlot.teacher_id)
    )
    return [
        TeacherSummary(
            teacher_id=t.id,
            full_name=t.full_name,
            is_active=t.is_active,
            last_login_at=t.last_login_at,
            students=students.get(t.id, 0),
            groups=groups.get(t.id, 0),
            lessons_30d=lessons.get(t.id, 0),
            homework_30d=homework.get(t.id, 0),
            submitted_30d=submitted.get(t.id, 0),
            avg_percent_30d=round(sum(pct[t.id]) / len(pct[t.id]), 1) if pct.get(t.id) else None,
            upcoming_7d=upcoming.get(t.id, 0),
        )
        for t in staff
    ]


# ── students ─────────────────────────────────────────────────────────────


class StudentIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None
    exam_code: str | None = None
    telegram_id: int | None = None
    teacher_id: int | None = None  # master may assign; teacher always gets themselves
    notes: str = ""
    call_url: str | None = Field(default=None, max_length=500)
    recording_consent: bool = False
    exam_date: date | None = None


class StudentPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: EmailStr | None = None
    exam_code: str | None = None
    telegram_id: int | None = None
    teacher_id: int | None = None  # reassignment: master only
    notes: str | None = None
    call_url: str | None = Field(default=None, max_length=500)
    recording_consent: bool | None = None
    exam_date: date | None = None
    call_name: str | None = Field(default=None, max_length=60)  # «Как обращаться»; "" — guess from the name
    gender: Literal["f", "m"] | None = None  # feedback says «сделала» / «сделал»; null — no gender shown


class StudentOut(BaseModel):
    id: int
    full_name: str
    email: str | None
    exam_code: str | None
    telegram_id: int | None
    teacher_id: int
    notes: str
    call_url: str | None = None
    recording_consent: bool = False
    exam_date: date | None = None
    call_name: str | None = None
    gender: str | None = None
    archived: bool = False  # is_active = False: cannot sign in, hidden from lists, history kept


def student_out(u: User, p: StudentProfile) -> StudentOut:
    return StudentOut(
        id=u.id,
        full_name=u.full_name,
        email=u.email,
        exam_code=p.exam_code,
        telegram_id=p.telegram_id,
        teacher_id=p.teacher_id,
        notes=p.notes,
        call_url=p.call_url,
        recording_consent=bool(p.recording_consent),
        exam_date=p.exam_date,
        call_name=p.call_name,
        gender=p.gender,
        archived=not u.is_active,
    )


def _students_stmt():
    return select(User, StudentProfile).join(StudentProfile, StudentProfile.user_id == User.id)


async def _get_student(db, user: User, student_id: int):
    row = (await db.execute(scope_students(_students_stmt().where(User.id == student_id), user))).first()
    if row is None:
        raise not_found()
    return row


async def _ensure_teacher(db, teacher_id: int):
    t = await db.get(User, teacher_id)
    if t is None or t.role not in (Role.teacher, Role.master):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_teacher")


async def reassign_student(db, actor: User, u: User, p: StudentProfile, teacher_id: int, now: datetime):
    """Move a student to another teacher; history is kept (README §4).

    Groups hold only students of the group's teacher, so the student leaves
    groups of other teachers.
    """
    for h in (
        await db.execute(
            select(StudentTeacherHistory).where(
                StudentTeacherHistory.student_id == u.id, StudentTeacherHistory.to_at.is_(None)
            )
        )
    ).scalars():
        h.to_at = now
    db.add(StudentTeacherHistory(student_id=u.id, teacher_id=teacher_id, from_at=now))
    old = p.teacher_id
    p.teacher_id = teacher_id
    p.assigned_at = now
    other_groups = select(Group.id).where(Group.teacher_id != teacher_id)
    await db.execute(
        delete(GroupMember).where(GroupMember.student_id == u.id, GroupMember.group_id.in_(other_groups))
    )
    await move_classes(db, LessonSlot.student_id == u.id, teacher_id, now)
    audit(db, actor, "student_reassigned", "student", u.id, from_teacher=old, to_teacher=teacher_id)


@router.get("/students", response_model=list[StudentOut])
async def list_students(db: DB, user: Staff, archived: bool = False):
    """Current students; `archived=true` → the archive instead."""
    stmt = scope_students(_students_stmt(), user).where(User.is_active.is_(not archived))
    rows = await db.execute(stmt.order_by(User.full_name))
    return [student_out(u, p) for u, p in rows]


@router.post("/students", response_model=StudentOut, status_code=201)
async def create_student(data: StudentIn, db: DB, user: Staff):
    teacher_id = user.id
    if user.role == Role.master and data.teacher_id is not None:
        await _ensure_teacher(db, data.teacher_id)
        teacher_id = data.teacher_id
    u = User(full_name=data.full_name, email=data.email.lower() if data.email else None, role=Role.student)
    db.add(u)
    try:
        await db.flush()
        p = StudentProfile(
            user_id=u.id,
            teacher_id=teacher_id,
            exam_code=data.exam_code,
            telegram_id=data.telegram_id,
            notes=data.notes,
            call_url=data.call_url or None,
            recording_consent=data.recording_consent,
            exam_date=data.exam_date,
        )
        db.add(p)
        db.add(StudentTeacherHistory(student_id=u.id, teacher_id=teacher_id))
        audit(db, user, "student_created", "student", u.id)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "duplicate_email_or_telegram") from None
    return student_out(u, p)


@router.get("/students/{student_id}", response_model=StudentOut)
async def get_student(student_id: int, db: DB, user: Staff):
    u, p = await _get_student(db, user, student_id)
    return student_out(u, p)


@router.post("/students/{student_id}/archive", response_model=StudentOut)
async def archive_student(student_id: int, db: DB, user: Staff):
    """Student left: no sign-in, out of groups and future classes; work and stats are kept."""
    u, p = await _get_student(db, user, student_id)
    if not u.is_active:
        return student_out(u, p)
    groups = list(
        (await db.execute(select(GroupMember.group_id).where(GroupMember.student_id == u.id))).scalars()
    )
    await db.execute(delete(GroupMember).where(GroupMember.student_id == u.id))
    slots = await db.execute(
        delete(LessonSlot).where(LessonSlot.student_id == u.id, LessonSlot.starts_at >= datetime.now(UTC))
    )
    await db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))
    await db.execute(delete(LoginToken).where(LoginToken.user_id == u.id))
    u.is_active = False
    audit(db, user, "student_archived", "student", u.id, groups=groups, future_slots=slots.rowcount)
    await db.commit()
    return student_out(u, p)


@router.post("/students/{student_id}/restore", response_model=StudentOut)
async def restore_student(student_id: int, db: DB, user: Staff):
    """Back from the archive, into the groups they left (if those still exist).

    Access dates and invites are not touched: set "оплачено до" and send a new link."""
    u, p = await _get_student(db, user, student_id)
    if u.is_active:
        return student_out(u, p)
    u.is_active = True
    last = (
        await db.execute(
            select(AuditLog)
            .where(
                AuditLog.action == "student_archived",
                AuditLog.object_type == "student",
                AuditLog.object_id == u.id,
            )
            .order_by(AuditLog.at.desc(), AuditLog.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    back = []
    for gid in (last.details or {}).get("groups", []) if last else []:
        g = await db.get(Group, gid)
        if g is not None and g.teacher_id == p.teacher_id:
            db.add(GroupMember(group_id=gid, student_id=u.id))
            back.append(gid)
    audit(db, user, "student_restored", "student", u.id, groups=back)
    await db.commit()
    return student_out(u, p)


@router.delete("/students/{student_id}", status_code=204)
async def delete_student(student_id: int, db: DB, master: Master):
    """Erase a student for good (mistakes, tests, a request to delete personal data).

    Only from the archive. The database removes the profile, history, groups, access,
    assignments, answers, reviews and own recordings (ON DELETE CASCADE); here we also
    remove their files and their part of group lesson notes. AI cost rows stay, unlinked."""
    u, _p = await _get_student(db, master, student_id)
    if u.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "archive_first")
    await pay.ensure_settled(db, LessonSlot.student_id == u.id, master)
    files: list[str] = []
    answers = await db.execute(
        select(Answer.value).join(Attempt, Attempt.id == Answer.attempt_id).where(Attempt.student_id == u.id)
    )
    files += [v["media"] for (v,) in answers if isinstance(v, dict) and v.get("media")]
    for r in (await db.execute(select(Recording).where(Recording.student_id == u.id))).scalars():
        files += [n for n in (r.media_name, r.audio_name) if n]
    for r in (await db.execute(select(Recording).where(Recording.group_id.is_not(None)))).scalars():
        mine = [x for x in (r.notes or {}).get("students") or [] if x.get("student_id") == u.id]
        if mine:
            r.notes = {**r.notes, "students": [x for x in r.notes["students"] if x.get("student_id") != u.id]}
    await db.execute(delete(User).where(User.id == u.id))
    audit(db, master, "student_deleted", "student", student_id, files=len(files))
    await db.commit()
    for name in files:
        private_path(name).unlink(missing_ok=True)


async def move_classes(db, whose, teacher_id: int, now: datetime) -> None:
    """Classes still ahead go to the new teacher; past ones stay with whoever taught them (app/pay)."""
    await db.execute(
        update(LessonSlot)
        .where(whose, LessonSlot.starts_at > now, LessonSlot.ended_at.is_(None))
        .values(teacher_id=teacher_id)
    )


@router.patch("/students/{student_id}", response_model=StudentOut)
async def update_student(student_id: int, data: StudentPatch, db: DB, user: Staff):
    u, p = await _get_student(db, user, student_id)
    fields = data.model_dump(exclude_unset=True)
    if "teacher_id" in fields and fields["teacher_id"] != p.teacher_id:
        if user.role != Role.master:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only_master_reassigns")
        await _ensure_teacher(db, fields["teacher_id"])
        await reassign_student(db, user, u, p, fields["teacher_id"], datetime.now(UTC))
    if "full_name" in fields:
        u.full_name = fields["full_name"]
    if "email" in fields:
        u.email = fields["email"].lower() if fields["email"] else None
    for k in ("exam_code", "telegram_id", "notes", "call_url", "recording_consent", "exam_date", "gender"):
        if k in fields:
            setattr(p, k, fields[k])
    if "call_name" in fields:
        p.call_name = (fields["call_name"] or "").strip() or None
    if "recording_consent" in fields:
        audit(db, user, "recording_consent", "student", u.id, on=bool(fields["recording_consent"]))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "duplicate_email_or_telegram") from None
    return student_out(u, p)


class HistoryOut(BaseModel):
    teacher_id: int
    teacher_name: str
    from_at: datetime
    to_at: datetime | None


@router.get("/students/{student_id}/history", response_model=list[HistoryOut])
async def student_history(student_id: int, db: DB, user: Staff):
    await _get_student(db, user, student_id)
    rows = await db.execute(
        select(StudentTeacherHistory, User.full_name)
        .join(User, User.id == StudentTeacherHistory.teacher_id)
        .where(StudentTeacherHistory.student_id == student_id)
        .order_by(StudentTeacherHistory.from_at)
    )
    return [
        HistoryOut(teacher_id=h.teacher_id, teacher_name=n, from_at=h.from_at, to_at=h.to_at) for h, n in rows
    ]


# ── groups ───────────────────────────────────────────────────────────────


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    exam_code: str | None = None
    call_url: str | None = None
    teacher_id: int | None = None  # master may assign


class GroupPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    exam_code: str | None = None
    call_url: str | None = None
    teacher_id: int | None = None  # master only: moves the group with its students


class GroupOut(BaseModel):
    id: int
    name: str
    exam_code: str | None
    call_url: str | None
    teacher_id: int
    member_ids: list[int]


def group_out(g: Group) -> GroupOut:
    return GroupOut(
        id=g.id,
        name=g.name,
        exam_code=g.exam_code,
        call_url=g.call_url,
        teacher_id=g.teacher_id,
        member_ids=sorted(m.student_id for m in g.members),
    )


async def _get_group(db, user: User, group_id: int) -> Group:
    g = (
        await db.execute(
            scope_groups(select(Group).options(selectinload(Group.members)).where(Group.id == group_id), user)
        )
    ).scalar_one_or_none()
    if g is None:
        raise not_found()
    return g


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(db: DB, user: Staff):
    rows = await db.execute(
        scope_groups(select(Group).options(selectinload(Group.members)), user).order_by(Group.name)
    )
    return [group_out(g) for g in rows.scalars()]


@router.post("/groups", response_model=GroupOut, status_code=201)
async def create_group(data: GroupIn, db: DB, user: Staff):
    teacher_id = user.id
    if user.role == Role.master and data.teacher_id is not None:
        await _ensure_teacher(db, data.teacher_id)
        teacher_id = data.teacher_id
    g = Group(name=data.name, exam_code=data.exam_code, call_url=data.call_url, teacher_id=teacher_id)
    db.add(g)
    await db.commit()
    return group_out(await _get_group(db, user, g.id))


@router.get("/groups/{group_id}", response_model=GroupOut)
async def get_group(group_id: int, db: DB, user: Staff):
    return group_out(await _get_group(db, user, group_id))


@router.patch("/groups/{group_id}", response_model=GroupOut)
async def update_group(group_id: int, data: GroupPatch, db: DB, user: Staff):
    g = await _get_group(db, user, group_id)
    f = data.model_dump(exclude_unset=True)
    new_teacher = f.pop("teacher_id", None)
    for k, v in f.items():
        setattr(g, k, v)
    if new_teacher is not None and new_teacher != g.teacher_id:
        if user.role != Role.master:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "only_master_reassigns")
        await _ensure_teacher(db, new_teacher)
        old = g.teacher_id
        g.teacher_id = new_teacher
        await db.flush()
        now = datetime.now(UTC)
        await move_classes(db, LessonSlot.group_id == g.id, new_teacher, now)
        member_ids = [m.student_id for m in g.members]
        for u, p in await db.execute(_students_stmt().where(User.id.in_(member_ids))):
            if p.teacher_id != new_teacher:
                await reassign_student(db, user, u, p, new_teacher, now)
        audit(db, user, "group_reassigned", "group", g.id, from_teacher=old, to_teacher=new_teacher)
    await db.commit()
    await db.refresh(g, ["members"])
    return group_out(g)


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: int, db: DB, user: Staff):
    g = await _get_group(db, user, group_id)
    await pay.ensure_settled(db, LessonSlot.group_id == g.id, user)
    audit(db, user, "group_deleted", "group", g.id, name=g.name)
    await db.delete(g)
    await db.commit()


class MemberIn(BaseModel):
    student_id: int


@router.post("/groups/{group_id}/members", response_model=GroupOut)
async def add_member(group_id: int, data: MemberIn, db: DB, user: Staff):
    g = await _get_group(db, user, group_id)
    s, p = await _get_student(db, user, data.student_id)
    if not s.is_active:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "student_archived")
    # A group holds only students of the group's teacher (also for master).
    if p.teacher_id != g.teacher_id or not can_manage_teacher_records(user, g.teacher_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "student_of_other_teacher")
    if all(m.student_id != data.student_id for m in g.members):
        g.members.append(GroupMember(group_id=g.id, student_id=data.student_id))
        await db.commit()
    return group_out(await _get_group(db, user, group_id))


@router.delete("/groups/{group_id}/members/{student_id}", response_model=GroupOut)
async def remove_member(group_id: int, student_id: int, db: DB, user: Staff):
    g = await _get_group(db, user, group_id)
    g.members[:] = [m for m in g.members if m.student_id != student_id]
    await db.commit()
    return group_out(await _get_group(db, user, group_id))

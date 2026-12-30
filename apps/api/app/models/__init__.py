"""Data model v1 (README §5, stage 1.2).

Portable types: JSON becomes JSONB on PostgreSQL; tests run on SQLite.
Every teacher-owned record has an owner column so access can be scoped
in one place (app/people/scope.py).
"""

from __future__ import annotations

import enum
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Role(enum.StrEnum):
    master = "master"
    teacher = "teacher"
    student = "student"


class AssignmentMode(enum.StrEnum):
    lesson = "lesson"
    homework = "homework"
    exam = "exam"


# ── people ───────────────────────────────────────────────────────────────


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(Enum(Role, name="role", native_enum=False, length=16), index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Two-factor (TOTP) for staff: secret is set on setup, enabled once a code is confirmed.
    totp_secret: Mapped[str | None] = mapped_column(String(64))
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # Staff: hand-ins after this moment are new in the «Сдано» bell (11.12.2026).
    handins_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Staff photo shown to their students: a file in MEDIA_DIR/private (served by /users/{id}/avatar).
    avatar: Mapped[str | None] = mapped_column(String(80))
    # «About the tutor» (11.12.2026): {headline, bio, items: [...]}, see people/about.py
    about: Mapped[dict | None] = mapped_column(JSONType)
    # Teachers (25.12.2026): may make, copy and edit courses of their own and sees the library. A hired
    # teacher may not: they work with the courses and materials the master opened to them (*_grants).
    can_author: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    student_profile: Mapped[StudentProfile | None] = relationship(
        back_populates="user", foreign_keys="StudentProfile.user_id", uselist=False
    )


class CourseGrant(Base):
    """A course the master opened to a teacher: read-only, to teach and to set homework from."""

    __tablename__ = "course_grants"

    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True)


class MaterialGrant(Base):
    """A material of the bank the master opened to a teacher."""

    __tablename__ = "material_grants"

    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id", ondelete="CASCADE"), primary_key=True)


class StudentProfile(Base):
    """Student-specific data. `teacher_id` is the owning teacher (README §4)."""

    __tablename__ = "student_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    exam_code: Mapped[str | None] = mapped_column(ForeignKey("exams.code"))
    # Link to the bots later (stage 11); filled by hand in the MVP.
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    call_url: Mapped[str | None] = mapped_column(String(500))  # personal call room (README §9.1)
    # Consent to record lessons (README §9.5; a parent's consent for minors).
    recording_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    # Date of the student's exam (the teacher sets it); the student sees "до экзамена N дней".
    exam_date: Mapped[date | None] = mapped_column(Date)
    # How the platform addresses the student («Елена»); empty — guessed from full_name (10.12.2026).
    call_name: Mapped[str | None] = mapped_column(String(60))
    # "f" / "m": «ты сделала» / «ты сделал» in feedback; empty — written without gender (feedback/address.py).
    gender: Mapped[str | None] = mapped_column(String(1))
    # Pays past the platform and never owes: every class held counts as paid that day (app/pay).
    always_paid: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(back_populates="student_profile", foreign_keys=[user_id])


class StudentTeacherHistory(Base):
    """Keeps who taught the student when (reassignment keeps history)."""

    __tablename__ = "student_teacher_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    from_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    to_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    exam_code: Mapped[str | None] = mapped_column(ForeignKey("exams.code"))
    call_url: Mapped[str | None] = mapped_column(String(500))  # external call room (README §9.1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    members: Mapped[list[GroupMember]] = relationship(cascade="all, delete-orphan")


class GroupMember(Base):
    __tablename__ = "group_members"

    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuthSession(Base):
    """Server-side login session; the cookie holds a random token, we keep its hash."""

    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str] = mapped_column(String(300), default="")


class LoginToken(Base):
    """One-time login links (README §10.2).

    kind=invite — personal link the teacher hands to a student (long-lived);
    kind=email  — sign-in link sent to the student's e-mail (short-lived).
    Only the hash of the token is stored; a token works once.
    """

    __tablename__ = "login_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Entitlement(Base):
    """Access period per product (README §10.3). MVP: set by hand (source=manual)."""

    __tablename__ = "entitlements"
    __table_args__ = (UniqueConstraint("user_id", "product"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    product: Mapped[str] = mapped_column(String(32))  # ege | ielts | ...
    valid_until: Mapped[date] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(32), default="manual")  # manual | bot_ege | bot_ielts
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ── content ──────────────────────────────────────────────────────────────


class Exam(Base):
    """Exam is data, not code (README §5.3). Rubrics/scales come in later stages."""

    __tablename__ = "exams"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict] = mapped_column(JSONType, default=dict)


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    exam_code: Mapped[str | None] = mapped_column(ForeignKey("exams.code"))
    title: Mapped[str] = mapped_column(String(200))
    in_library: Mapped[bool] = mapped_column(Boolean, default=False)  # master's shared library
    theme: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Unit(Base):
    __tablename__ = "units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(200))
    # heading that groups units on the course page (IELTS: Listening, Reading…); "" — no section
    section: Mapped[str] = mapped_column(String(100), default="", server_default="")


class Lesson(Base):
    __tablename__ = "lessons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(200))
    source: Mapped[dict] = mapped_column(JSONType, default=dict)  # import provenance (file, sha256)
    # The lesson's own homework (ЕГЭ course: Lesson N → Homework N of the same unit). Its pages
    # follow the lesson's on a live lesson (app/content/homework.py).
    homework_id: Mapped[int | None] = mapped_column(ForeignKey("lessons.id", ondelete="SET NULL"))


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(200), default="")
    layout: Mapped[dict] = mapped_column(JSONType, default=dict)  # grid placement, kept apart from content


class Block(Base):
    __tablename__ = "blocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[str] = mapped_column(String(48))
    version: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[dict] = mapped_column(JSONType, default=dict)
    answer_key: Mapped[dict] = mapped_column(JSONType, default=dict)  # never sent to students
    scoring: Mapped[dict] = mapped_column(JSONType, default=dict)


# ── work ─────────────────────────────────────────────────────────────────


class Assignment(Base):
    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lesson_id: Mapped[int] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"), index=True)
    assigned_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    mode: Mapped[AssignmentMode] = mapped_column(
        Enum(AssignmentMode, name="assignment_mode", native_enum=False, length=16)
    )
    group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    max_attempts: Mapped[int | None] = mapped_column(Integer)
    show_results: Mapped[str] = mapped_column(String(24), default="immediately")  # | after_review
    # audioscripts (text blocks with content.script) hidden until results are shown; in a live
    # lesson the teacher can also show / hide them (live state "scripts_hidden")
    hide_scripts: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # a live lesson the teacher finished («Закончить урок»): answers are closed, it leaves
    # «Идут живые уроки»; null — still going (or never a live lesson)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # homework picked task by task (ticks in the live lesson panel): only these tasks, with the
    # texts / audio of their pages, from the lesson and its linked homework; null — the whole lesson
    block_ids: Mapped[list | None] = mapped_column(JSONType)
    # «Работа над ошибками» (30.12.2026): {task id: [its questions to answer again]}; the rest of the
    # task is not asked (content/homework.py as_given); a task missing here is given whole
    block_items: Mapped[dict | None] = mapped_column(JSONType)
    # more lessons taken in the same class (13.12.2026): their pages follow the main lesson's
    extra_lesson_ids: Mapped[list | None] = mapped_column(JSONType)
    # materials of the bank attached to a homework (16.12.2026): the student opens them from it
    material_ids: Mapped[list | None] = mapped_column(JSONType)
    # «Работа над ошибками» (25.12.2026): made by the platform from the student's own mistakes
    # (app/learn/practice.py); not a homework the teacher set, so nobody owes it
    practice: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class Attempt(Base):
    __tablename__ = "attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assignment_id: Mapped[int] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[float | None]
    max_score: Mapped[float | None]


class Answer(Base):
    __tablename__ = "answers"
    __table_args__ = (UniqueConstraint("attempt_id", "block_id", "item_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), index=True)
    block_id: Mapped[int] = mapped_column(ForeignKey("blocks.id", ondelete="CASCADE"))
    item_key: Mapped[str] = mapped_column(String(64), default="")
    value: Mapped[dict] = mapped_column(JSONType, default=dict)
    is_correct: Mapped[bool | None]
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    points: Mapped[float | None]
    # Evidence in reading tasks (10.12.2026): the student's quotes live in value["evidence"]
    # {question: quote}; the teacher's verdicts here {question: true | false}.
    evidence_marks: Mapped[dict | None] = mapped_column(JSONType)
    # The teacher writes in the answer and marks words in it on a live lesson (30.12.2026):
    # app/live/notes.py. `rev` counts the changes of the answer.
    rev: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notes: Mapped[dict | None] = mapped_column(JSONType)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# ── schedule & audit (stage 6) ───────────────────────────────────────────


class LessonSlot(Base):
    """A scheduled class in the teacher's calendar (one row per occurrence)."""

    __tablename__ = "lesson_slots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    minutes: Mapped[int] = mapped_column(Integer, default=60)
    title: Mapped[str] = mapped_column(String(200), default="")
    lesson_id: Mapped[int | None] = mapped_column(ForeignKey("lessons.id", ondelete="SET NULL"))
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("assignments.id", ondelete="SET NULL"))
    # more lessons for the same class (two sections of a course in one class, 13.12.2026)
    extra_lesson_ids: Mapped[list | None] = mapped_column(JSONType)
    series: Mapped[str | None] = mapped_column(String(32), index=True)  # weekly repeats share it
    # set only by hand («Закончить урок» / «закончить» in the schedule): a class past its time
    # stays on the schedule and the home page until the teacher ends it
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # how it went (25.12.2026): held | no_show | cancelled; null on an ended class means held.
    # Only a held class counts: the student is charged for it, the teacher is paid (app/pay)
    outcome: Mapped[str | None] = mapped_column(String(16))
    # who was in the group on the day of the class, so that later changes of the group do not touch it
    attendees: Mapped[list | None] = mapped_column(JSONType)
    payout_id: Mapped[int | None] = mapped_column(ForeignKey("payouts.id", ondelete="SET NULL"), index=True)
    # True: marked held by the platform (schedule/presence.py); False: a person brought the class
    # back, so the platform leaves it alone; null: neither
    auto_held: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClassPresence(Base):
    """How long a person was in the live lesson of a class, in seconds (25.12.2026)."""

    __tablename__ = "class_presence"

    slot_id: Mapped[int] = mapped_column(
        ForeignKey("lesson_slots.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    online: Mapped[int] = mapped_column(Integer, default=0)
    together: Mapped[int] = mapped_column(Integer, default=0)  # a student: while the teacher was there too


class QuizSeason(Base):
    """The season of quizzes of a group (27.12.2026, app/live/season.py): which days count."""

    __tablename__ = "quiz_seasons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), unique=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    final_on: Mapped[date | None] = mapped_column(Date)  # the superfinal: counts twice
    skip: Mapped[list | None] = mapped_column(JSONType)  # ISO days without a quiz
    best: Mapped[int] = mapped_column(Integer, default=12)  # how many usual quizzes count
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class QuizResult(Base):
    """A student's place in the quiz of one day, written once when the quiz is over."""

    __tablename__ = "quiz_results"

    season_id: Mapped[int] = mapped_column(
        ForeignKey("quiz_seasons.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)  # Moscow day of the class
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    scores: Mapped[dict | None] = mapped_column(JSONType)  # {quiz block id: points}; null — did not play
    place: Mapped[int | None] = mapped_column(Integer)
    manual_place: Mapped[int | None] = mapped_column(Integer)  # set by the teacher; 0 — no points
    changed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# ── lessons and money (25.12.2026, app/pay) ──────────────────────────────


class Rate(Base):
    """What one class costs a student and what the teacher gets for it, from a given day on.
    Money is kept in kopecks / cents. For a group: student_rate is per member, teacher_rate per class."""

    __tablename__ = "rates"
    __table_args__ = (UniqueConstraint("teacher_id", "student_id", "group_id", "valid_from"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    student_rate: Mapped[int] = mapped_column(Integer, default=0)  # kopecks
    teacher_rate: Mapped[int] = mapped_column(Integer, default=0)  # kopecks or cents
    currency: Mapped[str] = mapped_column(String(3), default="RUB")  # of teacher_rate: RUB | USD
    valid_from: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Payout(Base):
    """Money given to a teacher for their classes (lesson_slots.payout_id). The platform only keeps
    the record: the master pays by hand."""

    __tablename__ = "payouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    amount: Mapped[int] = mapped_column(Integer)  # kopecks or cents
    currency: Mapped[str] = mapped_column(String(3))
    lessons: Mapped[int] = mapped_column(Integer)
    until: Mapped[date] = mapped_column(Date)  # classes up to this day
    usd_rate: Mapped[float | None]  # roubles for a dollar on the day of the payout
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StudentPayment(Base):
    """A payment typed in by the master: cash or a transfer past the bot.
    Payments made in the bots come with bot_rows («shared.payments») and are never edited here."""

    __tablename__ = "student_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    paid_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[int] = mapped_column(Integer)  # kopecks; negative: a refund
    note: Mapped[str] = mapped_column(String(200), default="")
    # what the student came with on pay.BALANCE_FROM: prepaid (+) or owed (−); one a student, no income
    opening: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ParentReport(Base):
    """A month of a student in numbers, ready for the teacher to send to the parents
    (app/stats/parents.py). The platform sends nothing itself."""

    __tablename__ = "parent_reports"
    __table_args__ = (UniqueConstraint("student_id", "month"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    data: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # ticked by the teacher


class AuditLog(Base):
    """Who did what (README stage 6.6). Read by the master only."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(64))
    object_type: Mapped[str] = mapped_column(String(32), default="")
    object_id: Mapped[int | None] = mapped_column(Integer)
    details: Mapped[dict] = mapped_column(JSONType, default=dict)


# ── recordings, AI feedback, costs (stages 7–8) ──────────────────────────


class Recording(Base):
    """A lesson recording uploaded by the teacher → transcript → lesson notes."""

    __tablename__ = "recordings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    slot_id: Mapped[int | None] = mapped_column(ForeignKey("lesson_slots.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), default="")
    held_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    file_name: Mapped[str] = mapped_column(String(255), default="")
    media_name: Mapped[str | None] = mapped_column(String(255))  # original upload (deleted later for video)
    audio_name: Mapped[str | None] = mapped_column(String(255))  # compressed audio kept for re-runs
    kind: Mapped[str] = mapped_column(String(8), default="audio")  # audio | video
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    duration: Mapped[float | None]
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued..ready
    error: Mapped[str] = mapped_column(Text, default="")
    transcript: Mapped[list] = mapped_column(JSONType, default=list)  # [{start, end, text}]
    notes: Mapped[dict] = mapped_column(JSONType, default=dict)  # see app/recordings/notes.py
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    media_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Review(Base):
    """AI (and then teacher) review of one written or spoken answer (stage 8)."""

    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("attempt_id", "block_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("attempts.id", ondelete="CASCADE"), index=True)
    block_id: Mapped[int] = mapped_column(ForeignKey("blocks.id", ondelete="CASCADE"))
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # ege_37 | ielts_t2 | speaking | writing ...
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # see app/feedback
    ai: Mapped[dict] = mapped_column(JSONType, default=dict)  # model output, normalised
    final: Mapped[dict] = mapped_column(JSONType, default=dict)  # teacher-edited copy shown to the student
    score: Mapped[float | None]
    max_score: Mapped[float | None]
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    returned: Mapped[bool] = mapped_column(Boolean, default=False)  # sent back for rework
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AiCost(Base):
    """Every AI call: tokens / audio and the estimated price (README §8.3)."""

    __tablename__ = "ai_costs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(32))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    teacher_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    model: Mapped[str] = mapped_column(String(48))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    audio_seconds: Mapped[float] = mapped_column(default=0)
    usd: Mapped[float] = mapped_column(default=0)


class Consent(Base):
    """Consent to personal data processing (README 10.3), one row per acceptance.

    kind=student — the student's own consent on first sign-in;
    kind=parent  — a parent's consent for a minor, given via a one-time link
                   (`given_by` = the parent's full name, `recording` = also agreed to lesson recording).
    `version` is the edition of the document that was accepted (LegalDoc.version of `consent`
    or `parent-consent`); an edition published with `reconsent` asks again."""

    __tablename__ = "consents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    version: Mapped[str] = mapped_column(String(16))
    given_by: Mapped[str] = mapped_column(String(200), default="")
    recording: Mapped[bool] = mapped_column(Boolean, default=False)
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LegalDoc(Base):
    """A published edition of a legal document (README 10.3). Editions are never changed or
    deleted: consents refer to them by `version`.

    doc       — offer | privacy | consent | parent-consent;
    version   — edition date in Moscow time, "2026-12-04" (a second edition that day: "2026-12-04.2");
    reconsent — only for consent documents: this edition asks students (consent) or parents
                (parent-consent) to agree again; otherwise earlier consents stay valid."""

    __tablename__ = "legal_docs"
    __table_args__ = (UniqueConstraint("doc", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    reconsent: Mapped[bool] = mapped_column(Boolean, default=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LegalDraft(Base):
    """The master's unpublished draft of a legal document, one per document."""

    __tablename__ = "legal_drafts"

    doc: Mapped[str] = mapped_column(String(32), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class AiCache(Base):
    """Same question → same answer (explanations of wrong answers)."""

    __tablename__ = "ai_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    result: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Material(Base):
    """A resource or webinar in the materials bank, scoped by exam and access."""

    __tablename__ = "materials"
    __table_args__ = (UniqueConstraint("import_key", name="uq_materials_import_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(500), default="")
    url: Mapped[str] = mapped_column(String(1000))
    free: Mapped[bool] = mapped_column(Boolean, default=False)
    # not in the students' Materials list: they open it only from a homework it is attached to
    homework_only: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    exam_code: Mapped[str | None] = mapped_column(ForeignKey("exams.code"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    kind: Mapped[str] = mapped_column(String(20), default="link", server_default="link")
    section: Mapped[str] = mapped_column(String(20), default="resources", server_default="resources")
    topic: Mapped[str | None] = mapped_column(String(200))
    webinar_date: Mapped[date | None] = mapped_column(Date)
    import_key: Mapped[str | None] = mapped_column(String(100))
    files: Mapped[list[dict]] = mapped_column(JSONType, default=list, server_default="[]")
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    __mapper_args__ = {"version_id_col": revision}


class AppSetting(Base):
    """Small settings the master changes in the app (e.g. AI limits)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONType, default=dict)


class BotRow(Base):
    """A row copied from the bots' databases by bot-bridge (stage 11, app/botsync).

    `tbl` names the source ("ege.assessments", "ielts.students", …). Each sync replaces
    all rows of the tables it sends, so the copy matches the bots, deletions included.
    The bots stay the source of truth; nothing here is written back."""

    __tablename__ = "bot_rows"
    __table_args__ = (UniqueConstraint("tbl", "row_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tbl: Mapped[str] = mapped_column(String(40))
    row_id: Mapped[int] = mapped_column(BigInteger)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    data: Mapped[dict] = mapped_column(JSONType, default=dict)


class BotMessage(Base):
    """A message the ЕГЭ / IELTS bot sends to a student for the platform (stage 11).

    The platform only queues it; bot-bridge on the bots' server picks it up every minute,
    checks it, formats the text from its own templates and sends it with the bot's token
    (the token never leaves the bots' server). kind: invite | login | test (to the teacher) and
    the reminders of app/reminders.py, which wait for `not_before` and carry `ref` against repeats.
    status: queued → sending → sent | failed."""

    __tablename__ = "bot_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger)  # 0 → the bot's teacher chat (kind=test)
    bot: Mapped[str] = mapped_column(String(8))  # ege | ielts
    kind: Mapped[str] = mapped_column(String(16))
    url: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(300), default="")
    data: Mapped[dict | None] = mapped_column(JSONType)  # a date, or the figures of the weekly report
    ref: Mapped[str | None] = mapped_column(String(80), index=True)
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ── personal vocabulary (stage 13) ───────────────────────────────────────


class VocabWord(Base):
    """A word or phrase in one meaning, shared by everyone who learns it (see app/vocab).

    Filled once: from a course list (the bots' data), by the teacher, or by AI
    (`state`: pending → ready | failed). Students' own notes live in StudentWord."""

    __tablename__ = "vocab_words"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    term: Mapped[str] = mapped_column(String(200))
    key: Mapped[str] = mapped_column(String(200), index=True)  # normalised term for lookups
    pos: Mapped[str] = mapped_column(String(40), default="")
    ipa: Mapped[str] = mapped_column(String(120), default="")
    translation: Mapped[str] = mapped_column(String(300), default="")
    definition: Mapped[str] = mapped_column(Text, default="")
    example: Mapped[str] = mapped_column(Text, default="")
    forms: Mapped[list] = mapped_column(JSONType, default=list)  # word family: appear, appearance, ...
    collocations: Mapped[list] = mapped_column(JSONType, default=list)  # incl. verb patterns
    state: Mapped[str] = mapped_column(String(12), default="ready", index=True)  # pending | ready | failed
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WordList(Base):
    """A vocabulary list (a course unit's words or the teacher's own) to give to students."""

    __tablename__ = "word_lists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    exam_code: Mapped[str | None] = mapped_column(ForeignKey("exams.code"))
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="SET NULL"))
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("units.id", ondelete="SET NULL"))
    in_library: Mapped[bool] = mapped_column(Boolean, default=False)  # every teacher sees it
    source_key: Mapped[str | None] = mapped_column(String(64), unique=True)  # library seed id
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class WordListItem(Base):
    __tablename__ = "word_list_items"

    list_id: Mapped[int] = mapped_column(ForeignKey("word_lists.id", ondelete="CASCADE"), primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("vocab_words.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class StudentWord(Base):
    """A word in a student's dictionary with its review schedule (app/vocab/srs.py).

    status: suggested (from a mistake, waits for a click) | new (queued, a few a day) |
            learning (stage 0–6, due_at) | check («я его знаю»: one check decides) | learned."""

    __tablename__ = "student_words"
    __table_args__ = (UniqueConstraint("student_id", "word_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("vocab_words.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="new", index=True)
    stage: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # student | teacher | list | notes | mistake | cards
    source: Mapped[str] = mapped_column(String(16), default="student")
    source_ref: Mapped[dict] = mapped_column(JSONType, default=dict)  # list_id, recording_id, quote…
    note: Mapped[str] = mapped_column(Text, default="")  # own translation / note
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    introduced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    correct_count: Mapped[int] = mapped_column(Integer, default=0)
    wrong_count: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)  # times it slipped down after a mistake


class VocabSession(Base):
    """One practice round over the student's words.

    kind=quick — built by code, no AI; kind=ai — personal exercises written by AI
    (status queued → processing → ready, the worker writes them) and checked at the end.
    items: [{id, kind, tier, type, content, answer_key, words, targets}] — `type`/`content`/`answer_key`
    are lesson-block shapes (app/content/blocks.py); answer keys never go to the student before the end."""

    __tablename__ = "vocab_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))
    # queued → processing → ready (AI part written) | failed; done when finished
    status: Mapped[str] = mapped_column(String(12), default="ready", index=True)
    words: Mapped[list] = mapped_column(JSONType, default=list)  # StudentWord ids
    items: Mapped[list] = mapped_column(JSONType, default=list)
    answers: Mapped[dict] = mapped_column(JSONType, default=dict)  # item id -> block value
    results: Mapped[dict] = mapped_column(JSONType, default=dict)  # item id -> {items, ok, feedback}
    score: Mapped[float | None]
    max_score: Mapped[float | None]
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

"""Single place for "who may see what" (README §4).

master  — everything;
teacher — only records where they are the owner (teacher_id);
student — only themselves.

Out-of-scope records are reported as 404, not 403, so their existence
does not leak.
"""

from fastapi import HTTPException, status
from sqlalchemy import Select, or_, select

from app.models import (
    Assignment,
    Course,
    CourseGrant,
    Group,
    Material,
    MaterialGrant,
    Role,
    StudentProfile,
    User,
)


def not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "not_found")


def scope_students(stmt: Select, user: User) -> Select:
    """`stmt` must already join StudentProfile."""
    if user.role == Role.master:
        return stmt
    if user.role == Role.teacher:
        return stmt.where(StudentProfile.teacher_id == user.id)
    return stmt.where(StudentProfile.user_id == user.id)


def scope_groups(stmt: Select, user: User) -> Select:
    if user.role == Role.master:
        return stmt
    if user.role == Role.teacher:
        return stmt.where(Group.teacher_id == user.id)
    raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")


def scope_assignments(stmt: Select, user: User) -> Select:
    """Lessons and homework a member of staff works with: those they gave, and those given (by the
    master too) to their own students and groups. `stmt` must select from Assignment."""
    if user.role == Role.master:
        return stmt
    if user.role != Role.teacher:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    students = select(StudentProfile.user_id).where(StudentProfile.teacher_id == user.id)
    groups = select(Group.id).where(Group.teacher_id == user.id)
    return stmt.where(
        or_(
            Assignment.assigned_by == user.id,
            Assignment.student_id.in_(students),
            Assignment.group_id.in_(groups),
        )
    )


def may_author(user: User) -> bool:
    """May make and copy courses of their own (and sees the whole library). Hired teachers may not."""
    return user.role == Role.master or (user.role == Role.teacher and bool(user.can_author))


def scope_courses(stmt: Select, user: User) -> Select:
    """Courses a member of staff may read: the master — all; a teacher — own ones, the library if
    they may author, and the ones the master opened to them."""
    if user.role == Role.master:
        return stmt
    granted = select(CourseGrant.course_id).where(CourseGrant.teacher_id == user.id)
    mine = or_(Course.owner_id == user.id, Course.id.in_(granted))
    return stmt.where(or_(mine, Course.in_library) if may_author(user) else mine)


def scope_materials(stmt: Select, user: User) -> Select:
    """Materials of the bank: a hired teacher sees only the ones opened to them."""
    if may_author(user):
        return stmt
    granted = select(MaterialGrant.material_id).where(MaterialGrant.teacher_id == user.id)
    return stmt.where(Material.id.in_(granted))


def can_manage_teacher_records(user: User, teacher_id: int) -> bool:
    return user.role == Role.master or (user.role == Role.teacher and user.id == teacher_id)

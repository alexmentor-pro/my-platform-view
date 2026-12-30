"""Protected lesson files: open to students only through an assignment.

Some videos must not reach every student of a course (YeahGE Extended: recordings with the
author on screen, materials put aside for review). Their names (content hashes, as in
/api/media/<name>) are listed in the app setting "protected_media"
(`python -m app.cli protect-media`). Lessons keep plain /api/media/<name> links.

Who gets the bytes of a protected file:
- master and teachers — always (they prepare and preview lessons);
- a student — while some assignment of theirs (to them or to their group, the same rule as
  «Мои задания») shows a block that refers to the file: the assigned lesson, the homework
  linked to a live lesson, only the picked tasks' pages of a picked homework. A file used in
  several lessons counts every such assignment; deleting the last one closes the file again;
- nobody else (signed out → 401, any other student → 404, as if the file did not exist).

The check runs on every request, Range requests of a playing video included, so taking an
assignment back closes the file at once.
"""

from __future__ import annotations

from sqlalchemy import String, cast, or_, select

from app.access import student_access
from app.content.blocks import is_visible_to_student
from app.content.homework import assignment_pages, picked
from app.models import AppSetting, Assignment, Block, GroupMember, Page, Role, User

SETTING = "protected_media"


async def protected_names(db) -> set[str]:
    row = await db.get(AppSetting, SETTING)
    return set((row.value or {}).get("names", [])) if row else set()


async def set_protected(db, names: list[str], on: bool = True) -> set[str]:
    row = await db.get(AppSetting, SETTING)
    if row is None:
        row = AppSetting(key=SETTING, value={"names": []})
        db.add(row)
    cur = set((row.value or {}).get("names", []))
    cur = cur | set(names) if on else cur - set(names)
    row.value = {"names": sorted(cur)}
    await db.commit()
    return cur


def _refers_to(name: str):
    return cast(Block.content, String).contains(f"/api/media/{name}")


async def student_may_open(db, user: User, name: str) -> bool:
    """Does an assignment of this student show a block with /api/media/<name>?"""
    if not (await student_access(db, user)).allowed:
        return False
    using = (
        await db.execute(
            select(Page.lesson_id, Block.id).join(Page, Page.id == Block.page_id).where(_refers_to(name))
        )
    ).all()
    if not using:
        return False
    lessons = {lid for lid, _ in using}
    groups = select(GroupMember.group_id).where(GroupMember.student_id == user.id)
    mine = (
        await db.execute(
            select(Assignment).where(or_(Assignment.student_id == user.id, Assignment.group_id.in_(groups)))
        )
    ).scalars()
    for a in mine:
        pages = await assignment_pages(db, a)  # the assigned lesson and its linked homework
        page_ids = [p.id for p, _ in pages]
        if not page_ids or not lessons & {p.lesson_id for p, _ in pages}:
            continue
        blocks = (await db.execute(select(Block).where(Block.page_id.in_(page_ids)))).scalars().all()
        shown = picked(a, [b for b in blocks if is_visible_to_student(b.type, b.content)])
        if any(f"/api/media/{name}" in str(b.content) for b in shown):
            return True
    return False


async def may_open(db, user: User, name: str) -> bool:
    if name not in await protected_names(db):
        return True
    if user.role in (Role.master, Role.teacher):
        return True
    return await student_may_open(db, user, name)

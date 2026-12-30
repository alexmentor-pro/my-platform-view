"""Teams on a live lesson: roles A / B / C and an essay written together (26.12.2026).

The teacher splits the class into teams once, it holds for the whole lesson. Teams are live state:
`state["teams"]`, lists of student ids; the place in the list is the role (A, B, C). A text, table
or picture with content.role is shown to that role only (learn/router.py), so partners can describe
to each other what the other one does not see. A student outside any team sees and does everything.

A `team_writing` block has parts (paragraphs): everyone in a team sees the whole essay as it is
being written and edits only the parts they have taken. The text is ordinary rows of `answers`, a
part lives with its author:
  value = {"parts": {"p1": "text"}, "team": [ids]}
so who wrote what is known, and after the lesson the team still sees its essay. A student never
gets the text of another team; the teacher may show an essay to everybody (the usual spotlight).

HTTP
  PUT  /live/{aid}/teams                       teacher: the split
  GET  /live/{aid}/team/{block}                teacher: every team with its essay
  GET  /my/live/{aid}/team/{block}             student: own team and its essay
  PUT  /my/live/{aid}/team/{block}/{part}      student: save own part, or take it over
Sockets: a saved part goes to the author's teammates only ({"type": "team", "to": id, …}).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.access.router import ActiveStudent
from app.auth.deps import DB, Staff
from app.content.homework import assignment_lesson_ids
from app.content.router import assignment_for_staff, assignment_students
from app.learn.router import assignment_for_student, editable_attempt
from app.live.bus import class_channel, get_bus, safe_publish, state_key, teacher_channel
from app.live.notes import check_rev, follow_spotlight, marks_of, set_value, student_answer
from app.models import Answer, Assignment, AssignmentMode, Attempt, Block, Page, User
from app.people.scope import not_found

router = APIRouter(tags=["live"])

MAX_TEAM = 6
MAX_TEXT = 5000


class Member(BaseModel):
    id: int
    name: str


class PartText(BaseModel):
    text: str
    by: int  # who has taken the part: only they and the teacher edit it
    rev: int = 0  # app/live/notes.py
    notes: list[list] = []  # what the teacher wrote and marked in it


class TeamOut(BaseModel):
    n: int | None = None  # «Team 2»; null — works alone
    members: list[Member]
    parts: dict[str, PartText]  # parts nobody has taken are absent


class MyTeam(TeamOut):
    me: int


class TeamsIn(BaseModel):
    teams: list[list[int]] = Field(max_length=100)


class PartIn(BaseModel):
    text: str = Field(default="", max_length=MAX_TEXT)
    take: bool = False  # take the part (free, or a teammate's with its text) instead of saving
    rev: int | None = None  # the change of my answer this text was made from


async def _live(db, user, aid: int) -> Assignment:
    a = await assignment_for_staff(db, user, aid)
    if a.mode != AssignmentMode.lesson:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_a_live_lesson")
    return a


async def _block(db, a: Assignment, block_id: int) -> Block:
    b = await db.get(Block, block_id)
    page = await db.get(Page, b.page_id) if b else None
    if (
        b is None
        or b.type != "team_writing"
        or a.mode != AssignmentMode.lesson
        or page.lesson_id not in await assignment_lesson_ids(db, a)
    ):
        raise not_found()
    return b


async def _answers(db, a: Assignment, block_id: int) -> dict[int, Answer]:
    rows = await db.execute(
        select(Attempt.student_id, Answer)
        .join(Answer, Answer.attempt_id == Attempt.id)
        .where(Attempt.assignment_id == a.id, Answer.block_id == block_id, Answer.item_key == "")
        .execution_options(populate_existing=True)
    )
    return {sid: ans for sid, ans in rows}


def _own(ans: Answer | None) -> dict[str, str]:
    return ((ans.value if ans else None) or {}).get("parts") or {}


def owners(parts: list[str], team: list[int], texts: dict[int, dict[str, str]]) -> dict[str, int]:
    """part → who holds it. Teams changed in the middle may bring two authors of one part together:
    then the one who has written something, the first in the team."""
    out = {}
    for p in parts:
        have = [sid for sid in team if p in texts.get(sid, {})]
        if have:
            out[p] = next((sid for sid in have if texts[sid][p].strip()), have[0])
    return out


def _essay(b: Block, team: list[int], answers: dict[int, Answer]) -> dict[str, PartText]:
    texts = {sid: _own(answers.get(sid)) for sid in team}
    held = owners([p["id"] for p in b.content["parts"]], team, texts)
    return {p: _part(answers[sid], p, sid) for p, sid in held.items()}


def _part(ans: Answer, part: str, sid: int) -> PartText:
    return PartText(text=_own(ans)[part], by=sid, rev=ans.rev or 0, notes=marks_of(ans).get(part) or [])


async def _team_of(
    a: Assignment, uid: int, known: set[int], mine: Answer | None
) -> tuple[int | None, list[int]]:
    teams = (await get_bus().get_state(state_key(a.id))).get("teams")
    if teams is None:  # the live state is kept for a week, the essay for good
        team = ((mine.value if mine else None) or {}).get("team") or []
        team = [sid for sid in team if sid in known]
        return None, team if uid in team else [uid]
    for n, team in enumerate(teams, 1):
        if uid in team:
            return n, [sid for sid in team if sid in known]
    return None, [uid]


async def tell_team(db, a: Assignment, b: Block, author: int, parts: list[str]) -> None:
    """The teacher has changed these parts of the author's: the whole team sees it, the author too."""
    people = {s.id for s in await assignment_students(db, a)}
    answers = await _answers(db, a, b.id)
    ans = answers[author]
    _, team = await _team_of(a, author, people, ans)
    for p in parts:
        note = {"type": "team", "block_id": b.id, "part": p, **_part(ans, p, author).model_dump()}
        for sid in team:
            await safe_publish(class_channel(a.id), {**note, "to": sid})


def _members(team: list[int], people: dict[int, User]) -> list[Member]:
    return [Member(id=sid, name=people[sid].full_name) for sid in team if sid in people]


# ── teacher ──────────────────────────────────────────────────────────────


@router.put("/live/{aid}/teams")
async def set_teams(aid: int, data: TeamsIn, db: DB, user: Staff):
    a = await _live(db, user, aid)
    teams = [t for t in data.teams if t]
    ids = [sid for t in teams for sid in t]
    if len(ids) != len(set(ids)) or any(len(t) > MAX_TEAM for t in teams):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "bad_teams")
    if set(ids) - {s.id for s in await assignment_students(db, a)}:
        raise not_found()
    st = await get_bus().get_state(state_key(a.id))
    st["teams"] = teams
    st["teams_seq"] = int(st.get("teams_seq") or 0) + 1  # screens load their page and essay again
    await get_bus().set_state(state_key(a.id), st)
    for channel in (class_channel(a.id), teacher_channel(a.id)):
        await safe_publish(channel, {"type": "state", "state": st})
    return st


@router.get("/live/{aid}/team/{block_id}", response_model=list[TeamOut])
async def all_teams(aid: int, block_id: int, db: DB, user: Staff):
    a = await _live(db, user, aid)
    b = await _block(db, a, block_id)
    people = {s.id: s for s in await assignment_students(db, a)}
    answers = await _answers(db, a, b.id)
    teams = (await get_bus().get_state(state_key(a.id))).get("teams") or []
    placed = {sid for t in teams for sid in t}
    rows = [(n, [sid for sid in t if sid in people]) for n, t in enumerate(teams, 1)]
    rows += [(None, [sid]) for sid in people if sid not in placed]
    return [
        TeamOut(n=n, members=_members(team, people), parts=_essay(b, team, answers))
        for n, team in rows
        if team
    ]


# ── student ──────────────────────────────────────────────────────────────


async def _mine(db, a: Assignment, b: Block, user: User) -> tuple[MyTeam, dict[int, Answer]]:
    people = {s.id: s for s in await assignment_students(db, a)}
    people[user.id] = user
    answers = await _answers(db, a, b.id)
    n, team = await _team_of(a, user.id, set(people), answers.get(user.id))
    out = MyTeam(n=n, members=_members(team, people), parts=_essay(b, team, answers), me=user.id)
    return out, answers


@router.get("/my/live/{aid}/team/{block_id}", response_model=MyTeam)
async def my_team(aid: int, block_id: int, user: ActiveStudent, db: DB):
    a = await assignment_for_student(db, user, aid)
    return (await _mine(db, a, await _block(db, a, block_id), user))[0]


@router.put("/my/live/{aid}/team/{block_id}/{part}", response_model=MyTeam)
async def save_part(aid: int, block_id: int, part: str, data: PartIn, user: ActiveStudent, db: DB):
    a = await assignment_for_student(db, user, aid)
    b = await _block(db, a, block_id)
    if part not in {p["id"] for p in b.content["parts"]}:
        raise not_found()
    # one at a time per lesson: two teammates cannot take the same part
    if db.get_bind().dialect.name == "sqlite":
        await db.execute(update(Assignment).where(Assignment.id == a.id).values(mode=a.mode))
    else:
        # key_share: new attempts of this lesson, which refer to the row, do not wait for us
        await db.execute(select(Assignment.id).where(Assignment.id == a.id).with_for_update(key_share=True))
    t = await editable_attempt(db, a, user)
    await student_answer(db, a, user.id, b.id, lock=True)  # the teacher may be writing in it
    seen, answers = await _mine(db, a, b, user)
    held = seen.parts.get(part)
    if held and held.by != user.id and not data.take:
        raise HTTPException(status.HTTP_409_CONFLICT, "part_taken")
    if held and held.by == user.id and not data.take:
        check_rev(answers.get(user.id), data.rev)
    text = (held.text if held else "") if data.take else data.text
    team = [m.id for m in seen.members]
    for sid in team:  # the part has one author
        if sid != user.id and part in _own(answers.get(sid)):
            old = answers[sid]
            set_value(b, old, {**old.value, "parts": {p: x for p, x in _own(old).items() if p != part}})
    ans = answers.get(user.id)
    value = {"parts": {**_own(ans), part: text}, "team": team}
    if ans is None:
        ans = Answer(attempt_id=t.id, block_id=b.id, item_key="", value=value, rev=1)
        db.add(ans)
    else:
        set_value(b, ans, value)
    if data.take and held and held.notes:  # the teacher's marks go with the text
        ans.notes = {**(ans.notes or {}), "marks": {**marks_of(ans), part: held.notes}}
    for p, x in seen.parts.items():
        if x.by == user.id or p == part:
            seen.parts[p] = _part(ans, p, user.id)
    seen.parts[part] = _part(ans, part, user.id)
    await db.commit()
    note = {"type": "team", "block_id": b.id, "part": part, **seen.parts[part].model_dump()}
    for sid in team:
        if sid != user.id:
            await safe_publish(class_channel(a.id), {**note, "to": sid})
    await follow_spotlight(db, a, b, user.id)
    return seen

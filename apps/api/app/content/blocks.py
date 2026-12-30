"""Block types: content schema, answer-key schema, student view, grading.

README §5.2. Adding a type = one entry in REGISTRY (+ View/Editor on the web).
`answer_key` never leaves the server for students (see `student_view`).

Values a student sends (stored in answers.value):
  gap_fill      {"gaps": {"1": "went", ...}}
  choice        {"items": {"q1": [0], ...}}            option indexes
  matching      {"pairs": {"l1": "r3", ...}}
  short_answer  {"items": {"q1": "text", ...}}
  writing       {"text": "..."}
  cards         {"known": ["c1", ...], "learning": ["c4", ...]}   practice: no points
  quiz          written only by app/live/quiz.py, question by question
  team_writing  {"parts": {"p1": "text"}, "team": [ids]}   written only by app/live/team.py
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

# ── helpers ──────────────────────────────────────────────────────────────

_APOS = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def norm(s: Any) -> str:
    """Lenient comparison: case, spaces, typographic quotes, trailing dot."""
    s = unicodedata.normalize("NFKC", str(s or "")).translate(_APOS).lower().strip()
    s = re.sub(r"\s+", " ", s)
    return s.rstrip(".!")


GAP_RE = re.compile(r"\[\[(\w+)\]\]")


@dataclass
class Grade:
    points: float = 0.0
    max_points: float = 0.0
    items: dict[str, bool] = field(default_factory=dict)  # item id -> correct
    auto: bool = True  # False → needs teacher / AI (stage 8)


class BlockError(ValueError):
    pass


# ── content / key models ─────────────────────────────────────────────────


class _M(BaseModel):
    model_config = {"extra": "forbid"}


Role = Literal["", "A", "B", "C"]  # the place in a team on a live lesson


class TextContent(_M):
    text: str = ""
    teacher_only: bool = False  # teacher note: never shown to students
    script: bool = False  # audioscript: the teacher can hide it from students (assignment / live lesson)
    # what the text is for, "" — a passage to read (apps/web/src/blocks/Views.tsx, LOOKS)
    look: Literal["", "goal", "rule", "tip", "talk", "vocab", "task", "note", "section"] = ""
    role: Role = ""  # shown to this member of a team only (app/live/team.py)


class Highlight(_M):
    quote: str = ""  # exact words of the text to mark; empty = a note without a mark
    note: str = Field(min_length=1)  # why this is the answer, e.g. "Task 1, 3 — FALSE: …"


class TextKey(_M):
    """Highlights with explanations of the answers. Like every key, students get them only
    when results are shown (after submission or when the teacher reveals the answers)."""

    highlights: list[Highlight] = []


class TableContent(_M):
    rows: list[list[str]] = Field(min_length=1)
    header: bool = False  # first row is a header
    caption: str = ""
    role: Role = ""  # shown to this member of a team only (app/live/team.py)


class ImageContent(_M):
    url: str
    caption: str = ""
    zoomable: bool = False
    role: Role = ""  # shown to this member of a team only (app/live/team.py)


class ImageKey(_M):
    """The figures of a chart, one per line («Cinema: 2%»): the check of EGE task 38 cannot read them
    from the picture. Like every key, only the teacher and the check see them."""

    data: str = ""


class AudioContent(_M):
    url: str
    caption: str = ""
    max_plays: int | None = Field(default=None, ge=1)


class VideoContent(_M):
    url: str
    caption: str = ""


class GapFillContent(_M):
    instruction: str = ""
    text: str  # with [[1]], [[2]] … placeholders
    mode: Literal["input", "select"] = "input"
    bank: list[str] = []  # select mode / word box shown to the student
    bases: dict[str, str] = {}  # word formation: gap -> base word (GO, HAPPY)

    @model_validator(mode="after")
    def _gaps(self):
        ids = GAP_RE.findall(self.text)
        if not ids:
            raise ValueError("text has no [[gaps]]")
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate gap ids")
        if self.mode == "select" and not self.bank:
            raise ValueError("select mode needs a word bank")
        return self


class GapFillKey(_M):
    gaps: dict[str, list[str]]  # gap id -> accepted answers


class ChoiceItem(_M):
    id: str
    prompt: str = ""
    options: list[str] = Field(min_length=2)


class ChoiceContent(_M):
    instruction: str = ""
    variant: Literal["mc", "tfng", "yng"] = "mc"  # UI hint only
    multiple: bool = False
    selections_per_item: int | None = Field(default=None, ge=2)
    items: list[ChoiceItem] = Field(min_length=1)


class ChoiceKey(_M):
    items: dict[str, list[int]]
    # The teacher's own «why» per question (10.12.2026); students see it with the result.
    # Without it: a note in the page's text (tasks 30–36), else AI.
    explanations: dict[str, str] = {}
    # Reading tasks: the words of the text that prove the answer (one or more quotes per question);
    # a student's evidence quote is checked against them (10.12.2026).
    evidence: dict[str, list[str]] = {}


class MatchSide(_M):
    id: str
    text: str


class MatchingContent(_M):
    instruction: str = ""
    left: list[MatchSide] = Field(min_length=1)
    right: list[MatchSide] = Field(min_length=1)  # may contain extra distractors
    reuse: bool = False
    # False: the right items keep their order and are shown without letters — for fixed categories
    # ("Text A only", "Paragraph 1", a speaker's name), where re-lettering them would confuse.
    shuffle: bool = True


class MatchingKey(_M):
    pairs: dict[str, str]


class ShortItem(_M):
    id: str
    prompt: str


class ShortAnswerContent(_M):
    instruction: str = ""
    items: list[ShortItem] = Field(min_length=1)


class ShortAnswerKey(_M):
    items: dict[str, list[str]]


class Clinic(_M):
    ref: str = Field(min_length=1)
    criteria: list[str] = Field(min_length=2, max_length=20)
    source_review: bool = False
    targets: list[str] = Field(min_length=2)
    fields: list[str] = Field(default_factory=list)
    example: str = ""


class WritingContent(_M):
    clinic: Clinic | None = None
    draft_ref: str | None = None
    read_ref: str | None = None
    read_label: str | None = None
    draft_fields: list[str] = Field(default_factory=list)
    instruction: str = ""
    prompt: str
    min_words: int | None = None
    max_words: int | None = None
    exam_task: str | None = None  # ege_37 | ege_38 | ielts_t1a | ielts_t1g | ielts_t2 | None
    ai_feedback: bool = True  # AI review after submit (stage 8)
    teacher_feedback: bool = False
    approve_feedback: bool = False


class WritingKey(_M):
    sample: str = ""  # model answer / "Suggested answers" for teacher and AI


class EmptyKey(_M):
    pass


class Card(_M):
    id: str
    front: str = Field(min_length=1)  # word or phrase
    back: str = ""  # translation / definition
    example: str = ""  # example sentence
    image: str = ""  # optional illustration on the reverse


class CardsContent(_M):
    """Word cards (README 3.8): the student flips them and marks «знаю» / «ещё учу».
    Practice only — no points; the teacher sees the marks in the live lesson."""

    instruction: str = ""
    cards: list[Card] = Field(min_length=1)
    shuffle: bool = True

    @model_validator(mode="after")
    def _ids(self):
        ids = [c.id for c in self.cards]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate card ids")
        return self


class SpeakingContent(_M):
    """Spoken answer recorded in the browser (stage 8.4)."""

    instruction: str = ""
    prompt: str
    max_seconds: int = 120
    exam_task: str | None = None  # ege_oral_2 | ege_oral_3 | ege_oral_4 | ielts_speaking | None
    ai_feedback: bool = True
    teacher_feedback: bool = False
    approve_feedback: bool = False
    # IELTS Speaking in a live lesson (24.12.2026). `part` tells the examiner prompt what to expect;
    # `teacher_questions` are read aloud by the teacher and never sent to a student;
    # `open_by_teacher`: the student sees `prompt` (the Part 2 card) only after the teacher opens it;
    # `vocabulary`: the lesson's expressions, so that the review can say which ones were used.
    part: Literal["", "1", "2", "3"] = ""
    teacher_questions: str = ""
    open_by_teacher: bool = False
    vocabulary: list[str] = []


class QuizQuestion(_M):
    id: str
    prompt: str = Field(min_length=1)
    options: list[str] = Field(default=[], max_length=6)  # none — the student types the answer
    seconds: int = Field(default=20, ge=5, le=600)
    round: str = ""  # «Round 1 · Traditions»: shown above the question


class QuizContent(_M):
    """A timed quiz for a live lesson (26.12.2026, app/live/quiz.py): the teacher opens the
    questions one by one, the points make a leaderboard. Never counts in the lesson's score."""

    instruction: str = ""
    speed: bool = True  # a quicker right answer brings more points
    questions: list[QuizQuestion] = Field(min_length=1, max_length=100)


class QuizKey(_M):
    options: dict[str, list[int]] = {}  # question → right options (all of them must be chosen)
    texts: dict[str, list[str]] = {}  # question → accepted typed answers
    explanations: dict[str, str] = {}


class TeamPart(_M):
    id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=200)  # «§1 · Introduction»
    hint: str = Field(default="", max_length=500)


class TeamWritingContent(_M):
    """One essay written by a team on a live lesson (26.12.2026, app/live/team.py): everyone in the
    team sees all the parts and edits their own."""

    instruction: str = ""
    parts: list[TeamPart] = Field(min_length=1, max_length=12)


SPEAKING_EXTRA = ("part", "teacher_questions", "open_by_teacher", "vocabulary")


# ── per-type behaviour ───────────────────────────────────────────────────


def _cross_check(btype: str, c: BaseModel, k: BaseModel) -> None:
    if btype == "text":
        for h in k.highlights:
            if h.quote and h.quote not in c.text:
                raise BlockError(f"highlight not found in the text: {h.quote[:60]!r}")
    elif btype == "gap_fill":
        ids = set(GAP_RE.findall(c.text))
        missing = ids - set(k.gaps)
        if missing:
            raise BlockError(f"no answer for gaps: {sorted(missing)}")
        if extra := set(k.gaps) - ids:
            raise BlockError(f"answers for unknown gaps: {sorted(extra)}")
        for gid, acc in k.gaps.items():
            if not [a for a in acc if a.strip()]:
                raise BlockError(f"empty answer for gap {gid}")
    elif btype == "choice":
        ids = {i.id: len(i.options) for i in c.items}
        if set(k.items) != set(ids):
            raise BlockError("answer key must cover every question")
        for qid, idx in k.items.items():
            if not idx or any(not 0 <= i < ids[qid] for i in idx):
                raise BlockError(f"bad option index for {qid}")
            if not c.multiple and len(idx) != 1:
                raise BlockError(f"{qid}: single-choice needs exactly one answer")
            if c.selections_per_item is not None and (
                not c.multiple or len(idx) != c.selections_per_item or len(set(idx)) != len(idx)
            ):
                raise BlockError(f"{qid}: the key must contain the specified number of distinct selections")
    elif btype == "matching":
        lids, rids = {x.id for x in c.left}, {x.id for x in c.right}
        if set(k.pairs) != lids or not set(k.pairs.values()) <= rids:
            raise BlockError("pairs must map every left item to a right item")
        if not c.reuse and len(set(k.pairs.values())) != len(k.pairs):
            raise BlockError("right item used twice")
    elif btype == "short_answer":
        if set(k.items) != {i.id for i in c.items}:
            raise BlockError("answer key must cover every question")
    elif btype == "team_writing":
        if len({p.id for p in c.parts}) != len(c.parts):
            raise BlockError("duplicate part ids")
    elif btype == "quiz":
        ids = [q.id for q in c.questions]
        if len(ids) != len(set(ids)):
            raise BlockError("duplicate question ids")
        if (set(k.options) | set(k.texts) | set(k.explanations)) - set(ids):
            raise BlockError("answers for unknown questions")
        for n, q in enumerate(c.questions, 1):
            if len(q.options) == 1 or any(not o.strip() for o in q.options):
                raise BlockError(f"question {n}: at least two options, none of them empty")
            right = k.options.get(q.id) or []
            if q.options and (not right or any(not 0 <= i < len(q.options) for i in right)):
                raise BlockError(f"question {n}: mark the right option")
            if not q.options and not [x for x in k.texts.get(q.id) or [] if x.strip()]:
                raise BlockError(f"question {n}: no right answer")


def _grade(btype: str, c: BaseModel, k: BaseModel, v: dict) -> Grade:
    g = Grade()
    if btype == "gap_fill":
        given = (v or {}).get("gaps", {}) or {}
        for gid, acc in k.gaps.items():
            ok = norm(given.get(gid)) in {norm(a) for a in acc}
            g.items[gid] = ok
    elif btype == "choice":
        given = (v or {}).get("items", {}) or {}
        for qid, idx in k.items.items():
            try:
                chosen = sorted({int(x) for x in given.get(qid, [])})
            except (TypeError, ValueError):
                chosen = []
            g.items[qid] = chosen == sorted(idx)
            if c.selections_per_item is not None:
                g.max_points += c.selections_per_item
                if len(chosen) <= c.selections_per_item:
                    g.points += len(set(chosen).intersection(idx))
        if c.selections_per_item is not None:
            return g
    elif btype == "matching":
        given = (v or {}).get("pairs", {}) or {}
        for lid, rid in k.pairs.items():
            g.items[lid] = given.get(lid) == rid
    elif btype == "short_answer":
        given = (v or {}).get("items", {}) or {}
        for qid, acc in k.items.items():
            g.items[qid] = norm(given.get(qid)) in {norm(a) for a in acc}
    else:
        g.auto = False
        return g
    g.max_points = float(len(g.items))
    g.points = float(sum(g.items.values()))
    return g


def quiz_right(content: dict, key: dict, qid: str, given: list | str) -> bool:
    """Is this answer to a quiz question right? Several right options: all of them, nothing else."""
    if isinstance(given, list):
        return bool(given) and sorted(given) == sorted((key.get("options") or {}).get(qid) or [])
    return norm(given) in {norm(x) for x in (key.get("texts") or {}).get(qid) or []}


def quiz_review(content: dict, key: dict, value: dict | None) -> tuple[dict, dict]:
    """After the quiz: the questions that were played, with their answers."""
    played = set((value or {}).get("played") or [])
    shown = {**content, "questions": [q for q in content.get("questions") or [] if q["id"] in played]}
    return shown, {part: {q: v for q, v in (key.get(part) or {}).items() if q in played} for part in key}


@dataclass
class BlockType:
    content: type[BaseModel]
    key: type[BaseModel] = EmptyKey
    gradable: bool = False


REGISTRY: dict[str, BlockType] = {
    "text": BlockType(TextContent, TextKey),
    "table": BlockType(TableContent),
    "image": BlockType(ImageContent, ImageKey),
    "audio": BlockType(AudioContent),
    "video": BlockType(VideoContent),
    "gap_fill": BlockType(GapFillContent, GapFillKey, gradable=True),
    "choice": BlockType(ChoiceContent, ChoiceKey, gradable=True),
    "matching": BlockType(MatchingContent, MatchingKey, gradable=True),
    "short_answer": BlockType(ShortAnswerContent, ShortAnswerKey, gradable=True),
    "writing": BlockType(WritingContent, WritingKey),
    "speaking": BlockType(SpeakingContent),
    "cards": BlockType(CardsContent),
    "quiz": BlockType(QuizContent, QuizKey),
    "team_writing": BlockType(TeamWritingContent, WritingKey),
}


def validate_block(btype: str, content: dict, key: dict | None) -> tuple[dict, dict]:
    """Validate and normalise; raises BlockError with a readable message."""
    t = REGISTRY.get(btype)
    if t is None:
        raise BlockError(f"unknown block type: {btype}")
    try:
        c = t.content.model_validate(content or {})
        k = t.key.model_validate(key or {})
    except ValidationError as e:
        first = e.errors()[0]
        loc = ".".join(str(x) for x in first["loc"])
        raise BlockError(f"{loc}: {first['msg']}" if loc else first["msg"]) from None
    _cross_check(btype, c, k)
    public = c.model_dump()
    if btype == "writing":
        for name in ("clinic", "draft_ref", "read_ref", "read_label", "draft_fields"):
            if not public[name]:
                del public[name]
    if btype == "text" and not public["look"]:
        del public["look"]
    if public.get("role") == "":
        del public["role"]
    if btype == "speaking":
        for name in SPEAKING_EXTRA:
            if not public[name]:
                del public[name]
    private = k.model_dump()
    if btype == "image" and not private["data"].strip():
        private = {}
    return public, private


def _carry_own_numbers(texts: list[str]) -> bool:
    """The questions come with numbers or letters of their own («14 …», «A …») — the same rule as
    ownNumbers in apps/web/src/blocks/Views.tsx."""
    found = [re.match(r"\s*(?:\*\*)?(\d{1,3}|[A-Z])[.)]?(?:\*\*)?\s+\S", x or "") for x in texts]
    if len(texts) < 2 or not all(found):
        return False
    marks = [m[1] for m in found]
    if len({x.isdigit() for x in marks}) > 1:
        return False
    n = [int(x) if x.isdigit() else ord(x) for x in marks]
    return all(b == a + 1 for a, b in zip(n, n[1:], strict=False))


def only_items(btype: str, content: dict, key: dict, items: list[str]) -> tuple[dict, dict, dict] | None:
    """The task with only these questions left («Работа над ошибками»): content, key and what the page
    needs besides — the numbers the questions have in the whole task, the parts that belong in the
    passage's other gaps. In a text the other gaps are filled with the right words: the student had
    them right and has seen the answers. None — nothing to cut (the task was edited, another type)."""
    keep = set(items)
    if btype == "gap_fill":
        ids = GAP_RE.findall(content["text"])
        left = [g for g in ids if g in keep]
        if not left:
            return None

        def word(m: re.Match) -> str:
            if m[1] in keep:
                return m[0]
            return next((x for x in key.get("gaps", {}).get(m[1], []) if x.strip()), "…")

        bases = {g: w for g, w in (content.get("bases") or {}).items() if g in keep}
        cut = {**content, "text": GAP_RE.sub(word, content["text"]), "bases": bases}
        return cut, {**key, "gaps": {g: key["gaps"][g] for g in left}}, {}
    part, text, answers = {
        "choice": ("items", "prompt", "items"),
        "short_answer": ("items", "prompt", "items"),
        "matching": ("left", "text", "pairs"),
    }.get(btype, ("", "", ""))
    whole = content.get(part) or []
    left = [x for x in whole if x["id"] in keep]
    if not left:
        return None
    ids = {x["id"] for x in left}
    short = {}  # the answers, and the explanations and quotes kept beside them
    for name, value in key.items():
        short[name] = {i: x for i, x in value.items() if i in ids} if isinstance(value, dict) else value
    more: dict = {"numbers": {}}
    if not _carry_own_numbers([x.get(text, "") for x in whole]):
        more["numbers"] = {x["id"]: n for n, x in enumerate(whole, 1) if x["id"] in ids}
    if btype == "matching":
        more["placed"] = {i: r for i, r in key[answers].items() if i not in ids}
    return {**content, part: left}, short, more


def is_visible_to_student(btype: str, content: dict) -> bool:
    return not (btype == "text" and content.get("teacher_only"))


def student_view(btype: str, content: dict, *, opened: bool = False) -> dict:
    """Content as the student sees it. Keys are stored separately and never
    included; here we only drop teacher-only data. `opened`: the teacher has opened this card.
    A quiz says only how many questions it has; a played one is shown by `quiz_review`."""
    out = dict(content)
    if btype == "quiz":
        out = {**out, "questions": [], "count": len(content.get("questions") or []), "hidden": True}
    if btype == "speaking":
        out.pop("teacher_questions", None)
        out.pop("vocabulary", None)
        if out.get("open_by_teacher") and not opened:
            out = {**out, "prompt": "", "hidden": True}
    if btype == "writing" and out.get("clinic"):  # the sample draft is for the teacher's preview
        out["clinic"] = {k: v for k, v in out["clinic"].items() if k != "example"}
    return out


def cards_marks(content: dict, value: dict | None) -> dict[str, bool]:
    """card id → True «знаю» / False «ещё учу»; cards not touched yet are absent."""
    v = value or {}
    ids = {c.get("id") for c in content.get("cards", [])}
    known = {str(x) for x in v.get("known") or []} & ids
    learning = ({str(x) for x in v.get("learning") or []} & ids) - known
    return {**dict.fromkeys(learning, False), **dict.fromkeys(known, True)}


def grade(btype: str, content: dict, key: dict, value: dict | None) -> Grade:
    if btype == "cards":  # marks for the live lesson; never points
        return Grade(items=cards_marks(content, value))
    t = REGISTRY[btype]
    if not t.gradable:
        return Grade(auto=False)
    return _grade(btype, t.content.model_validate(content), t.key.model_validate(key), value or {})


def is_complete(btype: str, content: dict, value: dict | None) -> bool:
    """The student has answered every part of the task (a homework is handed in only when all
    its tasks are). Word cards are practice and never hold the hand-in back.
    The web app has the same rule (blocks/formats.ts `isComplete`)."""
    v = value or {}

    def filled(x) -> bool:
        return bool(x.strip()) if isinstance(x, str) else bool(x)

    if btype == "gap_fill":
        given = v.get("gaps") or {}
        return all(filled(given.get(g)) for g in GAP_RE.findall(content.get("text", "")))
    if btype in ("choice", "short_answer"):
        given = v.get("items") or {}
        if btype == "choice" and (limit := content.get("selections_per_item")):
            for item in content.get("items", []):
                choices = given.get(str(item["id"]))
                if not isinstance(choices, list) or len(choices) != limit:
                    return False
                option_count = len(item["options"])
                if any(type(choice) is not int or not 0 <= choice < option_count for choice in choices):
                    return False
                if len(set(choices)) != limit:
                    return False
            return True
        return all(filled(given.get(str(it.get("id")))) for it in content.get("items", []))
    if btype == "matching":
        given = v.get("pairs") or {}
        return all(filled(given.get(str(s.get("id")))) for s in content.get("left", []))
    if btype == "writing":
        if fields := content.get("draft_fields"):
            parts = v.get("parts")
            return (isinstance(parts, list) and len(parts) == len(fields)
                    and all(isinstance(p, str) and filled(p) for p in parts))
        if cfg := content.get("clinic"):
            marks, changes = v.get("ratings"), v.get("changes")
            return (
                isinstance(v.get("text"), str) and filled(v["text"])
                and (cfg.get("source_review") or v.get("target") in cfg["targets"])
                and isinstance(marks, list) and len(marks) == len(cfg["criteria"])
                and all(x in ("Yes", "Partly", "No") for x in marks)
                and (cfg.get("source_review") or (
                    isinstance(changes, list) and len(changes) == 2
                    and all(isinstance(x, str) and filled(x) for x in changes)
                ))
            )
        return filled(v.get("text"))
    if btype == "speaking":
        return filled(v.get("media"))
    return True


def json_schemas() -> dict[str, dict]:
    """For packages/block-schemas (shared contract with the web app)."""
    return {
        name: {"content": t.content.model_json_schema(), "answer_key": t.key.model_json_schema()}
        for name, t in REGISTRY.items()
    }

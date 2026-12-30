"""Build the examiner packet from this exercise, excluding private teaching notes."""
import base64
import json
import re
from pathlib import Path

from sqlalchemy import select

from app.content.blocks import GAP_RE
from app.core.media import media_root, private_root
from app.models import Block, Page

PICTURE_NAME = re.compile(r"[a-f0-9]{16,64}[.](png|jpg|jpeg|webp)")
MAX_PICTURE = 5_000_000  # bytes, as in `multimodal`


async def packet(db, block):
    page = await db.get(Page, block.page_id)
    ids = [page.id]
    if page.title.startswith("Revision log"):
        previous = await db.scalar(
            select(Page).where(Page.lesson_id == page.lesson_id, Page.position == page.position - 1)
        )
        if previous:
            ids.append(previous.id)
    blocks = list(await db.scalars(select(Block).where(Block.page_id.in_(ids)).order_by(Block.position)))
    parts, images, tables = [], [], []
    for item in blocks:
        c = item.content
        if c.get("teacher_only") or item.id == block.id:
            continue
        if item.type == "image":
            name = c["url"].removeprefix("/api/media/")
            if not PICTURE_NAME.fullmatch(name):
                raise ValueError("Invalid source image")
            original = private_root() / "task1" / name
            if original.is_file():
                path = original
            elif block.content.get("exam_task") == "ielts_t1a":
                raise ValueError("Missing original figure. Restore the private source before grading.")
            else:
                path = media_root() / name
            images.append(path)
            parts.append(c.get("caption", ""))
        elif item.type == "table":
            tables.append(c)
            parts.append(json.dumps(c, ensure_ascii=False))
        elif item.type == "text":
            parts.append(c["text"])
        elif item.type in ("matching", "choice", "gap_fill", "short_answer"):
            parts.append(json.dumps(c, ensure_ascii=False))
    if block.content.get("exam_task") == "ielts_t1a" and not (images or tables):
        raise ValueError("Task 1 requires its source figure or table.")
    return "\n".join(parts), images, tables


# What the student had on the page (28.12.2026, the owner: «у AI должен быть доступ к самому заданию»).
_SCRIPT = re.compile(r"[\s*_#]*(listening |audio ?|tape ?)*script\b", re.I)
MATERIAL_CHARS = 12_000
EXPLAIN_CHARS = 20_000  # texts of one page for «Почему ошибка?»: the longest pages are about as long
MATERIAL_PICTURES = 4
EXERCISES = ("matching", "choice", "gap_fill", "short_answer")


def _picture(block) -> Path | None:
    """The file of a picture block; None when it cannot be sent (a check must not fail because of it)."""
    name = str(block.content.get("url", "")).removeprefix("/api/media/")
    if not PICTURE_NAME.fullmatch(name):
        return None
    path = media_root() / name
    return path if path.is_file() and 0 < path.stat().st_size <= MAX_PICTURE else None


async def _around(db, block) -> tuple[list, int]:
    on_page = select(Block).where(Block.page_id == block.page_id).order_by(Block.position, Block.id)
    rows = list(await db.scalars(on_page))
    return rows, next((n for n, x in enumerate(rows) if x.id == block.id), 0)


async def task_photos(db, block) -> list[Path]:
    """EGE oral tasks 2 and 4: the advertisement or the photos of this very task. Pages hold up to 16
    such tasks, so take the pictures that stand together nearest before the answer, up to the previous
    spoken or written task."""
    rows, at = await _around(db, block)
    found = []
    for x in reversed(rows[:at]):
        if x.type in ("speaking", "writing") or (found and x.type != "image"):
            break
        if x.type == "image":
            found.append(x)
    return [p for p in map(_picture, reversed(found)) if p]


def _is_script(c: dict) -> bool:
    """An audioscript, also one kept for the teacher; not a teacher's note that holds keys as well."""
    first = c.get("text", "").strip().split("\n", 1)[0]
    return bool(c.get("script")) or (bool(_SCRIPT.match(first)) and "key" not in first.lower())


async def task_material(
    db, block, *, exercises: bool = True, limit: int = MATERIAL_CHARS
) -> tuple[str, list[Path]]:
    """Any other spoken or written answer: the texts, tables, exercises, audioscripts and pictures of the
    page. «Read the text above aloud» cannot be checked without them. No answer keys, no model answers."""
    rows, at = await _around(db, block)
    parts = []
    for x in rows:
        c = x.content
        if x.id == block.id:
            continue
        if x.type == "text" and c.get("text", "").strip():
            if _is_script(c):
                parts.append("[Audioscript: heard, perhaps not seen by the student]\n" + c["text"])
            elif not c.get("teacher_only"):
                parts.append(c["text"])
        elif x.type == "table" or (exercises and x.type in EXERCISES):
            parts.append(json.dumps(c, ensure_ascii=False))
        elif x.type == "video":
            parts.append("[Video, its content is not available here] " + c.get("caption", ""))
        elif x.type == "image" and c.get("caption"):
            parts.append("[Picture] " + c["caption"])
    near = [n for n, x in enumerate(rows) if x.type == "image" and _picture(x)]
    near = sorted(sorted(near, key=lambda n: (n > at, abs(n - at)))[:MATERIAL_PICTURES])
    return "\n\n".join(parts)[:limit], [_picture(rows[n]) for n in near]


async def page_texts(db, block) -> str:
    """The texts, tables and audioscripts a question is about, without the other exercises."""
    return (await task_material(db, block, exercises=False, limit=EXPLAIN_CHARS))[0]


# «Почему ошибка?» (30.12.2026): the AI used to get the whole text with every [[gap]] and not the number
# of the gap asked about, so it explained another one; of a matching task it saw only the label «Text F».
BLANK = "[___]"
_NO_WORD = {"-", "–", "—", "0"}  # «no article» in the keys
_STOP = re.compile(r"[.!?][\"'”’)]*\s+")


def one_gap(block, item: str) -> str:
    """The text of a gap exercise with the right words in all the gaps but this one."""

    def word(m: re.Match) -> str:
        if m[1] == item:
            return BLANK
        right = (block.answer_key["gaps"].get(m[1]) or [""])[0].strip()
        return "" if right in _NO_WORD else right

    return re.sub(r" {2,}", " ", GAP_RE.sub(word, block.content["text"])).strip()


def gap_line(block, item: str, limit: int = 300) -> str:
    """The line of the exercise with this gap; in a passage, only the sentence."""
    line = next(x for x in one_gap(block, item).split("\n") if BLANK in x).strip()
    if len(line) > limit:
        at = line.index(BLANK)
        start = max((m.end() for m in _STOP.finditer(line, 0, at)), default=0)
        stop = _STOP.search(line, at)
        line = line[start : stop.end() if stop else None].strip()
    if len(line) > limit:
        start = max(0, line.index(BLANK) - limit // 2)
        line = line[start : start + limit].strip()
    return line


async def exercise(db, block, item: str) -> str:
    """One place of an auto-checked exercise with all that is needed to explain it."""
    c = block.content
    parts = [f"Инструкция: {c['instruction']}"] if c.get("instruction") else []
    if block.type == "gap_fill":
        if c.get("bank"):
            parts.append("Слова на выбор: " + "; ".join(c["bank"]))
        if base := (c.get("bases") or {}).get(item):
            parts.append(f"Слово, форму которого нужно образовать: {base}")
        line, whole = gap_line(block, item), one_gap(block, item)
        parts.append(f"Место, о котором спрашивает ученик (его пропуск отмечен {BLANK}): {line}")
        if whole != line:
            parts.append(f"Всё упражнение, остальные пропуски заполнены верно:\n{whole}")
    elif block.type == "matching":
        left = next(x["text"] for x in c["left"] if x["id"] == item)
        parts.append("Варианты: " + "; ".join(x["text"] for x in c["right"]))
        parts.append(f"Место, о котором спрашивает ученик: {left}")
    else:
        it = next(x for x in c["items"] if x["id"] == item)
        parts.append(f"Вопрос, о котором спрашивает ученик: {it.get('prompt') or item}")
        if it.get("options"):
            parts.append("Варианты: " + "; ".join(it["options"]))
    if page := await page_texts(db, block):
        parts.append(f"Тексты на странице задания:\n{page}")
    elif block.type != "gap_fill":
        parts.append("Текста или записи к заданию здесь нет.")
    return "\n\n".join(parts)


_FIGURE = re.compile(r"\d+(?:[.,]\d+)?\s*%?")


def _survey_table(c: dict) -> str:
    """The table as «option: percent» lines. "" when it is not a survey: role cards and checklists
    stand between the survey and the answer in some lessons."""
    rows = [[" ".join(str(x).replace("*", "").split()) for x in row] for row in c.get("rows") or []]
    rows = [row for row in rows if any(row)]
    if not rows:
        return ""
    head = []
    if c.get("header") or not any(_FIGURE.fullmatch(x) for x in rows[0][1:]):
        head, rows = rows[0], rows[1:]
    caption = c.get("caption", "").strip()
    if len(rows) < 2 or not all(any(_FIGURE.fullmatch(x) for x in row[1:]) for row in rows):
        return ""
    if "%" not in caption + "".join(x for row in (head, *rows) for x in row):
        return ""
    lines = [caption] if caption else []
    if head:
        lines.append(f"{head[0]}: {', '.join(head[1:])}")
    for name, *values in rows:
        for n, x in enumerate(values, 1):  # «34» under «Number of respondents (%)»
            if n < len(head) and "%" in head[n] and "%" not in x and _FIGURE.fullmatch(x):
                values[n - 1] = f"{x}%"
        lines.append(f"{name}: {', '.join(values)}")
    return "\n".join(lines)


async def survey_data(db, block) -> str:
    """EGE task 38: the survey the student writes about, worded as in the calibration set
    (regression/anchors.json). It is the nearest survey table or picture before the answer, up to the
    previous written task; no other text of the page gets in. A picture without figures ends the search:
    a table above it may belong to another survey."""
    on_page = select(Block).where(Block.page_id == block.page_id).order_by(Block.position, Block.id)
    rows = list(await db.scalars(on_page))
    at = next((n for n, x in enumerate(rows) if x.id == block.id), 0)
    for x in reversed(rows[:at]):
        if x.type == "writing":
            break
        if x.type == "table" and (table := _survey_table(x.content)):
            return "Data (table):\n" + table
        if x.type == "image":
            data = ((x.answer_key or {}).get("data") or "").strip()
            caption = (x.content.get("caption") or "").strip()
            return "Data (chart):\n" + "\n".join(filter(None, (caption, data))) if data else ""
    return ""


def multimodal(text, paths):
    if not paths:
        return text
    parts = []
    for path in paths:
        data = path.read_bytes()
        if not data or len(data) > MAX_PICTURE:
            raise ValueError("Unable to load source figure")
        mime = "jpeg" if path.suffix in (".jpg", ".jpeg") else path.suffix[1:]
        parts.append({"type": "image", "source": {"type": "base64", "media_type": "image/" + mime,
                                                   "data": base64.b64encode(data).decode("ascii")}})
    return parts + [{"type": "text", "text": text}]

"""Stage 4.3 — AI proofreading of an imported course against the original PDFs.

  python -m app.importer.ai_fix --course 3 --pdf-root "<folder with unit folders>" --units 1 [--dry-run]

For every lesson (Lesson N / Homework N) of the selected units:
  1. take the teacher PDF ("<Topic> Lesson N.pdf" / "<Topic> Homework N with answers.pdf")
     as text (pdftotext -layout) and the lesson's current blocks;
  2. Claude returns the corrected lesson: pages, blocks (kept by id or new), page
     layout (reading → text left, tasks right), audio/video files to attach and
     doubts as issues;
  3. every new block is validated by the block registry; broken ones get one
     repair round, then fall back to a flagged text block;
  4. the lesson is rewritten in one transaction: kept blocks (images, good
     blocks) move to the new pages, the rest is replaced; the lesson stays
     "not reviewed" with flags for every doubt.

Costs go to ai_costs (kind="course_fix"). A JSON report per lesson is written
next to --report.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from app.ai import AiError, claude
from app.content.blocks import BlockError, json_schemas, validate_block
from app.core.config import get_settings
from app.core.db import get_db
from app.core.media import save_bytes
from app.models import AiCost, Block, Lesson, Page, Unit

MEDIA_EXT = {".mp3", ".mp4", ".m4a", ".wav", ".ogg"}
NOISE = re.compile(r"WWW\.SW\.BAND|SW\.BAND|DMC\.RIP|Качай редкие курсы|курсов ждут", re.I)

# ── inputs ───────────────────────────────────────────────────────────────


def unit_folder(root: Path, n: int) -> Path:
    for d in sorted(root.iterdir()):
        m = re.search(r"\]\s*(\d+)\.?\s", d.name)
        if d.is_dir() and m and int(m.group(1)) == n:
            return d
    raise FileNotFoundError(f"no folder for unit {n} in {root}")


def lesson_pdf(folder: Path, title: str) -> Path:
    m = re.match(r"(Lesson|Homework)\s+(\d+)", title)
    if not m:
        raise FileNotFoundError(title)
    kind, n = m.group(1), m.group(2)
    for f in sorted(folder.glob("*.pdf")):
        name = f.stem
        if kind == "Lesson" and re.search(rf"Lesson {n}$", name):
            return f
        if kind == "Homework" and re.search(rf"Homework {n} with answers$", name):
            return f
    raise FileNotFoundError(f"{kind} {n} PDF in {folder}")


def student_pdf(folder: Path, title: str) -> Path | None:
    m = re.match(r"(Lesson|Homework)\s+(\d+)", title)
    kind, n = m.group(1), m.group(2)
    for f in sorted(folder.glob("*.pdf")):
        name = f.stem
        if kind == "Lesson" and re.search(rf"Lesson {n} for students$", name, re.I):
            return f
        if kind == "Homework" and re.search(rf"Homework {n}$", name):
            return f
    return None


def teacher_docx(folder: Path, title: str) -> Path | None:
    m = re.match(r"(Lesson|Homework)\s+(\d+)", title)
    kind, n = m.group(1), m.group(2)
    # Word files sit in a "Файлы в формате Word" subfolder or right in the unit folder.
    for f in sorted(folder.rglob("*.docx")):
        if kind == "Lesson" and re.search(rf"Lesson {n}$", f.stem):
            return f
        if kind == "Homework" and re.search(rf"Homework {n} (with )?answers$", f.stem):
            return f
    return None


def bold_answers(docx: Path | None) -> str:
    """Paragraphs of the teacher .docx that contain bold runs, bold marked as **…**.

    The author marks correct options and filled-in answers in bold; pdftotext
    loses that. Headings (whole bold paragraphs starting with TASK) are skipped.
    """
    if docx is None:
        return "(no Word file)"
    from docx import Document

    doc = Document(str(docx))
    paras = list(doc.paragraphs)
    for t in doc.tables:
        for r in t.rows:
            for c in r.cells:
                paras += c.paragraphs
    out = []
    for p in paras:
        runs = [r for r in p.runs if r.text.strip()]
        if not runs or not any(r.bold for r in runs):
            continue
        if all(r.bold for r in runs) and re.match(r"\s*(TASK|TAKS|Task)\b", p.text):
            continue
        out.append(
            "".join(f"**{r.text}**" if r.bold and r.text.strip() else r.text for r in p.runs).replace(
                "****", ""
            )
        )
    return "\n".join(out) or "(no bold text)"


def pdftotext() -> str:
    exe = shutil.which("pdftotext") or r"C:\Program Files\Git\mingw64\bin\pdftotext.exe"
    return exe


def pdf_text(path: Path) -> str:
    out = subprocess.run([pdftotext(), "-layout", str(path), "-"], capture_output=True, check=True).stdout
    lines = [ln.rstrip() for ln in out.decode("utf-8", errors="replace").splitlines() if not NOISE.search(ln)]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def media_files(folder: Path, clean_root: Path | None = None) -> dict[str, Path]:
    """Display name (without the [SW.BAND] prefix) → path.

    Videos of this release carry an ad intro and a promo tail; they must be
    cleaned first (import_out/media_clean, same folder/file names). A video
    without a cleaned copy is not offered at all.
    """
    out = {}
    for f in sorted(folder.iterdir()):
        if f.suffix.lower() not in MEDIA_EXT:
            continue
        if f.suffix.lower() == ".mp4":
            clean = clean_root / folder.name / f.name if clean_root else None
            if clean is None or not clean.exists():
                continue
            f = clean
        out[re.sub(r"^\[[^\]]+\]\s*", "", f.name)] = f
    return out


async def current_blocks(db, lesson: Lesson) -> list[dict]:
    pages = (
        (await db.execute(select(Page).where(Page.lesson_id == lesson.id).order_by(Page.position, Page.id)))
        .scalars()
        .all()
    )
    flags = (lesson.source or {}).get("flags") or {}
    out = []
    for p in pages:
        blocks = (
            (await db.execute(select(Block).where(Block.page_id == p.id).order_by(Block.position, Block.id)))
            .scalars()
            .all()
        )
        out.append(
            {
                "page_title": p.title,
                "blocks": [
                    {
                        "id": b.id,
                        "type": b.type,
                        "content": b.content,
                        "answer_key": b.answer_key,
                        **({"import_flags": flags[str(b.id)]} if str(b.id) in flags else {}),
                    }
                    for b in blocks
                ],
            }
        )
    return out


# ── prompt ───────────────────────────────────────────────────────────────

GUIDE = """You convert lessons of an English course (Russian ЕГЭ exam preparation, author Alla Krylova) into interactive pages of a learning platform.

You get:
1. ORIGINAL — the teacher version of the lesson from the PDF (text extracted with layout; the teacher version contains answers, sample answers and notes for the teacher). This is the source of truth for wording, task order, options and answer keys.
2. CURRENT — what an automatic Word import produced: pages with blocks (id, type, content, answer_key, import_flags). The import often merged tasks, lost the letters of options (A/B/C), turned options into extra numbered items, left keys as teacher notes or failed to match keys to items.
3. MEDIA — audio/video files available for this unit.

Return the corrected lesson.

Pages
- One page = one task of the original (keep the original order). A short warm-up can share a page with the task it introduces. Page title: short, from the task (e.g. "Reading", "Listening: New Zealand", "Word formation"), or "" if none.
- layout "reading" for reading tasks: the text goes to the left column, the questions to the right. Use it whenever students answer questions about a text longer than ~8 lines. Otherwise "single".

Blocks — every block is either kept or new
- keep_id = id of a CURRENT block that is already correct and complete (images must always be kept: there is no other way to show a picture; put each image where it belongs). Kept blocks are used as they are; leave the other fields empty.
- new block: keep_id = 0, type and content_json / answer_key_json — JSON objects (as strings) valid for the formats below.
- column: "left" / "right" on reading pages (text, images, audio → left; tasks → right), otherwise "auto".
- media_file: for an audio or video block — exactly one of the MEDIA names; content_json then only needs {"caption": "..."} (the url is filled in by the system). Put the audio/video block right before the task that uses it. If no file fits, do not create the block; mention it in issue of the task.
- issue: "" when sure. Otherwise one short sentence in Russian for the teacher (what to check). Use it honestly: a key you could not find in ORIGINAL, an ambiguous answer, a missing file.

What becomes what
- Instructions to the student → the "instruction" field of the task block (keep the original English wording).
- Notes for the teacher (how to run the task, sample answers, "Watch the video with students…", answers to open questions) → text block with "teacher_only": true. Never show answers to students in a normal text block.
- Open discussion questions without one correct answer → text block (numbered list, markdown) + sample answers in a teacher_only text block.
- Multiple choice (A/B/C/D, 1/2/3) → choice, one item per question, options in the original order WITHOUT the letters, key = 0-based index of the correct option. True/False/Not stated → choice with variant "tfng" and options ["True","False","Not stated"]; True/False → options ["True","False"].
- Match headings/paragraphs/speakers/statements → matching. left = what the student goes through (paragraphs A–F, speakers 1–6, questions), right = options (headings, statements) incl. the extra ones; ids like "A","B" / "1","2". Key: pairs left id → right id.
- Gaps in a text, grammar forms, word formation (ЕГЭ tasks 19–30) → gap_fill; gaps as [[1]], [[2]]… in the text; for word formation put the base words into "bases" (gap id → BASE WORD) and do not repeat them in the text; several accepted answers allowed (e.g. contractions). A word bank shown to students → "bank" (+ mode "select" when they only pick from it).
- Questions with a short fixed answer (a word, number, phrase) → short_answer with all acceptable variants in the key.
- Essay / letter / written answer → writing (exam_task "ege_37" for e-mails, "ege_38" for the project essay; min_words/max_words from the task).
- Spoken answer the student records (interview, monologue, reading aloud, ЕГЭ speaking tasks 1–4) → speaking with exam_task "ege_oral_2"/"ege_oral_3"/"ege_oral_4" when it is that ЕГЭ task, else null; max_seconds from the task.
- Vocabulary lists, texts to read, tables → text / table.

Sources and keys
- STUDENT — the same lesson as the student sees it. Gap positions, what is given and what the student must fill in come from STUDENT (the teacher version shows gaps already filled in). If the teacher version has more filled-in words than STUDENT has gaps, follow STUDENT.
- BOLD — paragraphs of the teacher Word file with bold marked as **…**. The author marks the correct option / answer in bold. Use it for keys of choice tasks.
- If a key contradicts the text or the audio script, follow the text/script, and say so in issue (one sentence, for the teacher).

Lessons learned (follow them)
- gap_fill mode "select" only when every key is exactly one of the bank items; if students must change the form (exploring, experiences, broadens) use mode "input" with the bank shown.
- Accept natural variants in keys: contractions and full forms (I'm / I am, couldn't / could not), round / around, British / American spelling, a pronoun instead of a name when the hint does not give the name.
- A hint must contain what the student needs: if the answer has a name (saw Terry off), the hint must mention it.
- If the author's numbering skips a number or an item has no gap at all, renumber the items 1..n and drop the sentence without a gap.
- Links to wordstool / progressme / other practice sites, and payment / advertising text → teacher_only text (or drop advertising).
- Image credits ("Image by … on Freepik") → one short student-visible text with markdown links; never raw HTML.
- Lines that only label pictures ("Photo 1   Photo 2") → put the labels into the image captions (use a kept image block with caption is impossible — then a short text "Photo 1 (top), Photo 2 (bottom)").
- E-mail tasks (ЕГЭ 37): writing with exam_task "ege_37", min_words 100, max_words 140; the instruction must say to answer the questions and ask three questions about the given topic. Sample questions that ended up inside the friend's letter belong to the sample answer, not to the letter.
- Audio scripts and keys → teacher_only.
- A word box shown as a table or text above a task → put the words into that task's "bank" and drop the table/text block (never keep CURRENT tables that only list bank words).
- Every task block needs a non-empty "instruction" (take it from ORIGINAL/STUDENT; if the author gives none, write a short standard one).
- If a task refers to a picture, chart or table that is not in the materials (no image block for it), do not say "see below" — rephrase neutrally (e.g. "presented in a pie chart") and mention it in issue.
- Keys may be given as "KEYS: 1A 2C …", "KEYS 8524163" or "1F 2I 3K…" after a task, or as the filled-in text of the teacher version; options marked in bold in BOLD are keys too. If the author's key contradicts the text, check carefully: the author is usually right; an option text may contain a typo (contracts/contacts).

Keys come only from ORIGINAL / BOLD (the teacher versions). Never guess a key: if ORIGINAL has none for a closed task, still build the task but put the doubt into issue. Keep the author's wording, spelling and numbering; fix only obvious import damage (merged words, broken lines, lost letters). Do not drop tasks, texts or teacher notes."""


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_S = {"type": "string"}
BLOCK = _obj(
    {
        "keep_id": {"type": "integer"},
        "type": _S,
        "content_json": _S,
        "answer_key_json": _S,
        "column": {"type": "string", "enum": ["auto", "left", "right"]},
        "media_file": _S,
        "issue": _S,
    }
)
SCHEMA = _obj(
    {
        "pages": {
            "type": "array",
            "items": _obj(
                {
                    "title": _S,
                    "layout": {"type": "string", "enum": ["single", "reading"]},
                    "blocks": {"type": "array", "items": BLOCK},
                }
            ),
        },
        "summary": _S,
    }
)
REPAIR_SCHEMA = _obj({"blocks": {"type": "array", "items": _obj({"ref": _S, **BLOCK["properties"]})}})


def system_prompt() -> list[dict]:
    schemas = {
        k: v
        for k, v in json_schemas().items()
        if k
        in (
            "text",
            "table",
            "audio",
            "video",
            "gap_fill",
            "choice",
            "matching",
            "short_answer",
            "writing",
            "speaking",
        )
    }
    text = (
        GUIDE
        + "\n\nBlock formats (JSON Schema of content and answer_key per type):\n"
        + json.dumps(schemas, ensure_ascii=False)
    )
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


# ── one lesson ───────────────────────────────────────────────────────────


def _parse_new(b: dict) -> tuple[str, dict, dict]:
    content = json.loads(b["content_json"] or "{}")
    key = json.loads(b["answer_key_json"] or "{}")
    return b["type"], content, key


def check(result: dict, keep_ok: set[int], media: dict[str, Path]) -> list[tuple[str, dict, str]]:
    """Validate new blocks; returns [(ref, block, error)] for the broken ones."""
    bad = []
    used: set[int] = set()
    for pi, page in enumerate(result["pages"]):
        for bi, b in enumerate(page["blocks"]):
            ref = f"{pi}.{bi}"
            if b["keep_id"]:
                if b["keep_id"] not in keep_ok or b["keep_id"] in used:
                    bad.append(
                        (ref, b, f"keep_id {b['keep_id']} is not a block of this lesson or used twice")
                    )
                used.add(b["keep_id"])
                continue
            try:
                btype, content, key = _parse_new(b)
                if btype in ("audio", "video"):
                    if b["media_file"] not in media:
                        raise BlockError(f"media_file must be one of MEDIA, got {b['media_file']!r}")
                    content = {**content, "url": "/api/media/placeholder.mp3"}
                validate_block(btype, content, key)
            except (json.JSONDecodeError, BlockError) as e:
                bad.append((ref, b, str(e)))
    return bad


async def fix_lesson(
    db,
    lesson: Lesson,
    pdf: Path,
    media: dict[str, Path],
    dry: bool,
    student: Path | None = None,
    docx: Path | None = None,
) -> dict:
    s = get_settings()
    current = await current_blocks(db, lesson)
    keep_ok = {b["id"] for p in current for b in p["blocks"]}
    images = {b["id"] for p in current for b in p["blocks"] if b["type"] == "image"}
    user = (
        f"LESSON: {lesson.title}\n\nORIGINAL (teacher PDF {pdf.name}):\n<<<\n{pdf_text(pdf)}\n>>>\n\n"
        f"STUDENT ({student.name if student else 'not found'}):\n<<<\n{pdf_text(student) if student else ''}\n>>>\n\n"
        f"BOLD (teacher Word file {docx.name if docx else '-'}):\n<<<\n{bold_answers(docx)}\n>>>\n\n"
        f"CURRENT:\n{json.dumps(current, ensure_ascii=False)}\n\n"
        f"MEDIA: {json.dumps(sorted(media), ensure_ascii=False)}"
    )
    result = await claude(
        db,
        "course_fix",
        model=s.ai_model_main,
        system=system_prompt(),
        content=user,
        schema=SCHEMA,
        max_tokens=64000,
        effort="high",
    )

    bad = check(result, keep_ok, media)
    repaired = 0
    if bad:
        req = "These blocks of your answer are invalid. Return corrected versions (same ref).\n" + json.dumps(
            [{"ref": r, "block": b, "error": e} for r, b, e in bad], ensure_ascii=False
        )
        try:
            fix = await claude(
                db,
                "course_fix",
                model=s.ai_model_main,
                system=system_prompt(),
                content=user + "\n\n" + req,
                schema=REPAIR_SCHEMA,
                max_tokens=32000,
                effort="medium",
            )
            for nb in fix["blocks"]:
                pi, bi = (int(x) for x in nb.pop("ref").split("."))
                result["pages"][pi]["blocks"][bi] = nb
            repaired = len(fix["blocks"])
        except (AiError, ValueError, IndexError, KeyError):
            pass
        bad = check(result, keep_ok, media)
    # Still broken → keep the text as a flagged teacher-visible note instead of losing it.
    for ref, b, err in bad:
        pi, bi = (int(x) for x in ref.split("."))
        raw = b.get("content_json") or ""
        result["pages"][pi]["blocks"][bi] = {
            "keep_id": 0,
            "type": "text",
            "content_json": json.dumps({"text": raw[:4000], "teacher_only": True}),
            "answer_key_json": "{}",
            "column": "auto",
            "media_file": "",
            "issue": f"AI не смог оформить задание ({err[:120]}) — оформите вручную",
        }

    kept = {b["keep_id"] for p in result["pages"] for b in p["blocks"] if b["keep_id"]}
    lost_images = sorted(images - kept)
    report = {
        "lesson_id": lesson.id,
        "title": lesson.title,
        "pdf": pdf.name,
        "pages": len(result["pages"]),
        "blocks": sum(len(p["blocks"]) for p in result["pages"]),
        "kept": len(kept),
        "repaired": repaired,
        "fallback_text": len(bad),
        "lost_images": lost_images,
        # Pictures inside Word tables were not imported: more images in the .docx than in the lesson → check.
        "docx_images": docx_image_count(docx),
        "lesson_images": len(images),
        "issues": [
            {"page": p["title"], "issue": b["issue"]}
            for p in result["pages"]
            for b in p["blocks"]
            if b["issue"]
        ],
        "summary": result.get("summary", ""),
    }
    if not dry:
        await apply(db, lesson, result, media, lost_images, pdf)
    return report


def _clean(s: str) -> str:
    """The author replaced 'task' with 'TASK' everywhere, which also broke wordstool links."""
    s = s.replace("wordstool.com/TASKs/", "wordstool.com/tasks/")
    s = re.sub(r"\bTASKs\b", "tasks", s)
    s = re.sub(r"\bEGE TASK Bank\b", "EGE Task Bank", s)
    s = re.sub(r"(?<=[a-z,;:(] )TASK\b", "task", s)
    s = re.sub(r"^(This|The) TASK\b", r"\1 task", s, flags=re.M)
    return re.sub(r"\((this|This) TASK\b", r"(\1 task", s)


def clean_strings(v):
    if isinstance(v, str):
        return _clean(v)
    if isinstance(v, list):
        return [clean_strings(x) for x in v]
    if isinstance(v, dict):
        return {k: clean_strings(x) for k, x in v.items()}
    return v


def docx_image_count(docx: Path | None) -> int:
    if docx is None:
        return 0
    from docx import Document

    doc = Document(str(docx))
    return len(re.findall(r'r:embed="rId\d+"', doc.element.xml))


async def apply(db, lesson: Lesson, result: dict, media: dict[str, Path], lost_images: list[int], pdf: Path):
    old_pages = (await db.execute(select(Page).where(Page.lesson_id == lesson.id))).scalars().all()
    old_ids = {p.id for p in old_pages}
    for p in old_pages:  # free positions: new pages go first, old ones are removed at the end
        p.position += 1000
    await db.flush()
    flags: dict[str, list[str]] = {}
    media_urls: dict[str, str] = {}
    first_page = None
    for pi, pg in enumerate(result["pages"], start=1):
        page = Page(
            lesson_id=lesson.id, position=pi, title=pg["title"][:200], layout={"preset": pg["layout"]}
        )
        db.add(page)
        await db.flush()
        first_page = first_page or page
        columns: dict[str, str] = {}
        for bi, b in enumerate(pg["blocks"], start=1):
            if b["keep_id"]:
                blk = await db.get(Block, b["keep_id"])
                blk.page_id, blk.position = page.id, bi
                cleaned = clean_strings(blk.content)
                if cleaned != blk.content:
                    blk.content = cleaned
            else:
                btype, content, key = _parse_new(b)
                if btype in ("audio", "video"):
                    name = b["media_file"]
                    if name not in media_urls:
                        f = media[name]
                        media_urls[name] = save_bytes(f.read_bytes(), f.suffix)
                    content = {**content, "url": media_urls[name]}
                content, key = validate_block(btype, clean_strings(content), key)
                blk = Block(page_id=page.id, position=bi, type=btype, content=content, answer_key=key)
                db.add(blk)
            await db.flush()
            if b["column"] in ("left", "right") and pg["layout"] == "reading":
                columns[str(blk.id)] = b["column"]
            if b["issue"]:
                flags[str(blk.id)] = [f"AI: {b['issue']}"]
        if columns:
            page.layout = {"preset": "reading", "columns": columns}
    # Pictures the model did not place: keep them on the first page, flagged.
    for img in lost_images:
        blk = await db.get(Block, img)
        n = (
            await db.execute(select(func.max(Block.position)).where(Block.page_id == first_page.id))
        ).scalar() or 0
        blk.page_id, blk.position = first_page.id, n + 1
        flags[str(img)] = ["AI: картинку не удалось поставить на место — перенесите на нужную страницу"]
    await db.flush()
    for pid in old_ids:
        p = await db.get(Page, pid)
        await db.delete(p)
    src = dict(lesson.source or {})
    src.update(
        flags=flags,
        pages={},
        reviewed=False,
        ai_fix={"at": datetime.now(UTC).isoformat(), "pdf": pdf.name, "summary": result.get("summary", "")},
    )
    lesson.source = src
    await db.commit()


# ── batch ────────────────────────────────────────────────────────────────


async def run(
    course_id: int,
    root: Path,
    units: list[int],
    only: list[str],
    dry: bool,
    report_path: Path,
    clean_root: Path,
) -> int:
    reports = []
    async for db in get_db():
        start = datetime.now(UTC)
        q = select(Unit).where(Unit.course_id == course_id, Unit.position.in_(units)).order_by(Unit.position)
        for unit in (await db.execute(q)).scalars():
            folder = unit_folder(root, unit.position)
            media = media_files(folder, clean_root)
            lessons = (
                (await db.execute(select(Lesson).where(Lesson.unit_id == unit.id).order_by(Lesson.position)))
                .scalars()
                .all()
            )
            for le in lessons:
                if only and le.title not in only:
                    continue
                t0 = datetime.now(UTC)
                try:
                    pdf = lesson_pdf(folder, le.title)
                    rep = await fix_lesson(
                        db, le, pdf, media, dry, student_pdf(folder, le.title), teacher_docx(folder, le.title)
                    )
                except Exception as e:  # noqa: BLE001 — report and go on with the next lesson
                    await db.rollback()
                    rep = {"lesson_id": le.id, "title": le.title, "error": f"{type(e).__name__}: {e}"[:400]}
                cost = (
                    await db.execute(
                        select(func.coalesce(func.sum(AiCost.usd), 0)).where(
                            AiCost.kind == "course_fix", AiCost.at >= t0
                        )
                    )
                ).scalar()
                await db.commit()  # cost rows of a failed lesson too
                rep["unit"] = unit.title
                rep["usd"] = round(float(cost or 0), 3)
                reports.append(rep)
                status = rep.get("error") or (
                    f"{rep['pages']} pages, {rep['blocks']} blocks (kept {rep['kept']}), "
                    f"issues {len(rep['issues'])}, fallback {rep['fallback_text']}"
                    + (
                        f", ⚠ images: docx {rep['docx_images']} vs lesson {rep['lesson_images']}"
                        if rep.get("docx_images", 0) > rep.get("lesson_images", 0)
                        else ""
                    )
                )
                print(f"{unit.title} / {le.title}: ${rep['usd']:.2f} — {status}", flush=True)
        total = (
            await db.execute(
                select(func.coalesce(func.sum(AiCost.usd), 0)).where(
                    AiCost.kind == "course_fix", AiCost.at >= start
                )
            )
        ).scalar()
    report_path.write_text(json.dumps(reports, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nTotal: ${float(total or 0):.2f} for {len(reports)} lessons. Report: {report_path}")
    return 0 if all("error" not in r for r in reports) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="app.importer.ai_fix")
    ap.add_argument("--course", type=int, required=True)
    ap.add_argument("--pdf-root", type=Path, required=True)
    ap.add_argument("--units", required=True, help="e.g. 1 or 1-12 or 1,3")
    ap.add_argument("--only", default="", help='lesson titles, e.g. "Lesson 1,Homework 2"')
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", type=Path, default=Path("ai_fix_report.json"))
    ap.add_argument(
        "--media-clean",
        type=Path,
        default=Path("import_out/media_clean"),
        help="cleaned videos (ads cut), same folder/file names as the course",
    )
    a = ap.parse_args(argv)
    units: list[int] = []
    for part in a.units.split(","):
        lo, _, hi = part.partition("-")
        units += list(range(int(lo), int(hi or lo) + 1))
    only = [x.strip() for x in a.only.split(",") if x.strip()]
    return asyncio.run(run(a.course, a.pdf_root, units, only, a.dry_run, a.report, a.media_clean))


if __name__ == "__main__":
    sys.exit(main())

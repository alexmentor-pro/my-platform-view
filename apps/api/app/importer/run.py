"""Stage 4.6 — batch import of a folder of .docx into a course.

  python -m app.importer.run "<folder>" --course "ЕГЭ — полный курс" --owner master@example.com [--exam ege]
  python -m app.importer.run "<folder>" ... --dry-run     (only the report)

* every file is read with the rule-based extractor + converter (no AI);
* files are matched to units by name: U3.docx → Unit 3; "<…>/7/<file>" → Unit 7
  (homework folders); everything else goes to "Дополнительные материалы";
* each "Lesson N" / "Homework N" becomes a lesson, each TASK a page;
* a file already imported into this course (same SHA-256) is skipped;
* imported lessons are marked "not reviewed" and carry the source text and
  per-block flags for the review screen.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from app.content.homework import link_by_title
from app.content.layout import reading_layout
from app.core.db import get_db
from app.core.media import save_bytes
from app.importer.advanced import read_advanced
from app.importer.convert import convert_task, summarize
from app.importer.exam_lab import FILE as EXTRA_LESSON_FILE
from app.importer.exam_lab import read_exam_lab
from app.importer.extract import extract
from app.models import Block, Course, Lesson, Page, Unit, User

EXTRA_UNIT = "Дополнительные материалы"
RE_UNIT_FILE = re.compile(r"^U(\d+)$", re.I)
RE_UNIT_HEADING = re.compile(r"^Unit\s+(\d+)\.\s*(.+)$")
INTERACTIVE = {"gap_fill", "choice", "matching", "short_answer", "writing"}


def unit_number(path: Path) -> int | None:
    if m := RE_UNIT_FILE.match(path.stem):
        return int(m.group(1))
    if path.parent.name.isdigit():
        return int(path.parent.name)
    return None


def unit_titles(docs: dict[Path, dict]) -> dict[int, str]:
    """'Unit 3. Weather / Environment' headings found anywhere in the folder."""
    titles: dict[int, str] = {}
    for d in docs.values():
        for le in d["lessons"]:
            for t in le["tasks"]:
                for e in t["elements"]:
                    m = RE_UNIT_HEADING.match(e.get("text", ""))
                    if m and int(m.group(1)) not in titles:
                        titles[int(m.group(1))] = f"Unit {m.group(1)}. {m.group(2).strip()}"
    return titles


def lesson_title(path: Path, raw: str, index: int, all_titles: list[str]) -> str:
    if unit_number(path) is None:
        return path.stem
    if raw == "(preamble)":
        return "Lesson 1" if not any(re.match(r"(?i)lesson\s*1", t) for t in all_titles) else "Вступление"
    if m := re.match(r"(?i)^(lesson|homework)\s*(\d+)", raw):
        return f"{m.group(1).capitalize()} {m.group(2)}"  # "HOMEWORK 1 with answers" → "Homework 1"
    return raw.rstrip(".")


def choose_layout(blocks) -> dict:
    """«reading» for a long text with tasks; the columns are written once the blocks have ids."""
    long_text = any(
        b.type == "text"
        and not b.content.get("teacher_only")
        and not b.content.get("script")
        and len(b.content["text"]) > 900
        for b in blocks
    )
    tasks = any(b.type in INTERACTIVE for b in blocks)
    return {"preset": "reading" if long_text and tasks else "single"}


async def get_unit(db, course: Course, cache: dict[str, Unit], title: str, position: int) -> Unit:
    if title in cache:
        return cache[title]
    u = (
        await db.execute(select(Unit).where(Unit.course_id == course.id, Unit.title == title))
    ).scalar_one_or_none()
    if u is None:
        u = Unit(course_id=course.id, title=title, position=position)
        db.add(u)
        await db.flush()
    cache[title] = u
    return u


async def run(
    folder: Path,
    course_title: str,
    owner_email: str,
    exam: str | None,
    dry: bool,
    *,
    advanced: bool = False,
    exam_lab: bool = False,
) -> int:
    files = [folder] if folder.is_file() else sorted(folder.rglob("*.docx"))
    files = [p for p in files if not p.name.startswith("~$")]
    if advanced or exam_lab:  # extra lessons (Unit_5_Lesson_3_Exam_Lab.docx) sit next to the unit packs
        files = [p for p in files if bool(EXTRA_LESSON_FILE.fullmatch(p.stem)) == exam_lab]
    if not files:
        print("No .docx files found.")
        return 1
    print(f"Reading {len(files)} files…")
    saver = (lambda b, e: "img") if dry else save_bytes
    if exam_lab:
        # added to the end of an existing unit of an existing course
        labs = sorted(((f, read_exam_lab(f, saver)) for f in files), key=lambda pair: pair[1].unit)
        prepared = [
            (f, lab.sha256, lab.unit, lab.unit_title, [(lab.title, lab.title, lab.pages)]) for f, lab in labs
        ]
    elif advanced:
        units_by_file = {f: read_advanced(f, saver) for f in files}
        numbered = sorted(units_by_file.items(), key=lambda pair: pair[1].number)
        if len({u.number for u in units_by_file.values()}) != len(units_by_file):
            raise ValueError("Duplicate unit number in EGE Advanced folder")
        prepared = [
            (f, u.sha256, u.number, u.title, [(title, title, pages) for title, pages in u.lessons])
            for f, u in numbered
        ]
    else:
        docs = {f: extract(f, saver=saver) for f in files}
        titles = unit_titles(docs)

        def order(f: Path):
            n = unit_number(f)
            return (n if n is not None else 999, 1 if f.parent.name.isdigit() else 0, f.name)

        prepared = []
        for f in sorted(files, key=order):
            d = docs[f]
            n = unit_number(f)
            title = titles.get(n, f"Unit {n}") if n is not None else EXTRA_UNIT
            raw_titles = [le["title"] for le in d["lessons"]]
            lessons = [
                (
                    lesson_title(f, le["title"], i, raw_titles),
                    le["title"],
                    [convert_task(t) for t in le["tasks"]],
                )
                for i, le in enumerate(d["lessons"])
            ]
            prepared.append((f, d["sha256"], n, title, lessons))

    report = {"files": 0, "skipped": 0, "lessons": 0, "pages": 0, "results": []}
    async for db in get_db():
        owner = (
            await db.execute(select(User).where(func.lower(User.email) == owner_email.lower()))
        ).scalar_one_or_none()
        if owner is None:
            print(f"Owner {owner_email} not found.")
            return 1
        course = (
            await db.execute(select(Course).where(Course.title == course_title, Course.owner_id == owner.id))
        ).scalar_one_or_none()
        if exam_lab and course is None:
            print(f"Course «{course_title}» not found: extra lessons go into an existing course.")
            return 1
        if exam_lab:
            have = set((await db.execute(select(Unit.title).where(Unit.course_id == course.id))).scalars())
            missing = [p[3] for p in prepared if p[3] not in have]
            if missing:
                print(f"Units not found in the course: {missing}")
                return 1
        if course is None and not dry:
            course = Course(owner_id=owner.id, title=course_title, exam_code=exam, theme={})
            db.add(course)
            await db.flush()
        done_hashes: set[str] = set()
        if course is not None:
            rows = await db.execute(
                select(Lesson.source).join(Unit, Unit.id == Lesson.unit_id).where(Unit.course_id == course.id)
            )
            done_hashes = {(s or {}).get("sha256") for (s,) in rows}

        units: dict[str, Unit] = {}

        for f, sha256, n, utitle, lessons in prepared:
            report["files"] += 1
            if sha256 in done_hashes:
                report["skipped"] += 1
                print(f"skip (already imported): {f.name}")
                continue
            for title, raw_title, results in lessons:
                report["results"].extend(results)
                report["lessons"] += 1
                report["pages"] += len(results)
                if dry:
                    continue
                unit = await get_unit(db, course, units, utitle, n if n is not None else 999)
                pos = (
                    await db.execute(select(func.max(Lesson.position)).where(Lesson.unit_id == unit.id))
                ).scalar()
                lesson = Lesson(
                    unit_id=unit.id,
                    title=title[:200],
                    position=(pos or 0) + 1,
                    source={
                        "file": str(f),
                        "file_name": f.name,
                        "sha256": sha256,
                        "part": raw_title,
                        "imported_at": datetime.now(UTC).isoformat(),
                        "reviewed": False,
                        "flags": {},
                        "pages": {},
                    },
                )
                db.add(lesson)
                await db.flush()
                flags: dict[str, list[str]] = {}
                pages_src: dict[str, list[str]] = {}
                for pi, r in enumerate(results, start=1):
                    page = Page(
                        lesson_id=lesson.id, position=pi, title=r.title, layout=choose_layout(r.blocks)
                    )
                    db.add(page)
                    await db.flush()
                    pages_src[str(page.id)] = r.source[:600]
                    made: list[Block] = []
                    for bi, b in enumerate(r.blocks, start=1):
                        blk = Block(
                            page_id=page.id,
                            position=bi,
                            type=b.type,
                            content=b.content,
                            answer_key=b.answer_key,
                        )
                        db.add(blk)
                        await db.flush()
                        made.append(blk)
                        if b.flags:
                            flags[str(blk.id)] = b.flags
                    if page.layout.get("preset") == "reading":
                        page.layout = reading_layout(made)  # the text on the left, the tasks on the right
                lesson.source = {**lesson.source, "flags": flags, "pages": pages_src}
            print(f"ok   {f.name}: {len(lessons)} lesson(s)")
        if not dry:
            # «Lesson N» → «Homework N» of the same unit (app/content/homework.py)
            await link_by_title(db, [u.id for u in units.values()])
            await db.commit()

    s = summarize(report["results"])
    tasks = len(report["results"])
    inter = sum(1 for r in report["results"] if any(b.type in INTERACTIVE for b in r.blocks))
    print()
    print(f"Files: {report['files']} (skipped as already imported: {report['skipped']})")
    print(f"Lessons: {report['lessons']}, pages (tasks): {report['pages']}")
    print(f"Blocks: {s['blocks']} {s['by_type']}")
    print(
        f"Tasks with an interactive block: {inter}/{tasks}" + (f" ({inter * 100 // tasks}%)" if tasks else "")
    )
    print(f"Blocks flagged for review: {s['flagged']}")
    if dry:
        print("(dry run — nothing written)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="app.importer.run")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--course", required=True)
    ap.add_argument("--owner", required=True, help="e-mail of the course owner (master/teacher)")
    ap.add_argument("--exam", default=None)
    ap.add_argument("--format", choices=("standard", "ege-advanced", "ege-exam-lab"), default="standard")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    return asyncio.run(
        run(
            a.folder, a.course, a.owner, a.exam, a.dry_run,
            advanced=a.format == "ege-advanced", exam_lab=a.format == "ege-exam-lab",
        )
    )


if __name__ == "__main__":
    sys.exit(main())

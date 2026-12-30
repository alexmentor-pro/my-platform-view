"""Move a course between databases (local → server) as one .tar file.

    python -m app.cli export-course --id 3 --out ege.tar          (or --out - for stdout)
    python -m app.cli import-course ege.tar --owner you@example.com  (or - for stdin)

The archive holds course.json — the course with its units, lessons (including
`source`: import provenance and the "reviewed" mark), pages and blocks with answer
keys — followed by media/<name> for every /api/media/<name> the course refers to.
Student work, assignments and AI costs stay behind. Import creates new rows (new
ids) owned by the given staff user; media keep their content-hash names, so the
links inside blocks keep working. Files are streamed, never held in memory whole:
the course with recordings is >1 GB and the API container has 700 MB.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import inspect, select, text

from app.content.homework import link_by_title
from app.core.media import NAME_RE, media_root
from app.models import Block, Course, Lesson, Page, Role, Unit, User

FORMAT = 1
MEDIA_REF = re.compile(r"/api/media/([0-9a-f]{16,64}\.[a-z0-9]{2,5})")
CHUNK = 1024 * 1024


class TransferError(Exception):
    pass


async def _schema_revision(db) -> str | None:
    """Alembic revision of this database (None where tables were made without Alembic, e.g. tests)."""
    has = await db.run_sync(lambda s: inspect(s.connection()).has_table("alembic_version"))
    if not has:
        return None
    return (await db.execute(text("select version_num from alembic_version"))).scalar_one_or_none()


def remap_layout(layout: dict | None, blocks: dict[int, int]) -> dict:
    """Page layout with its block-id keys ("columns") moved to the new ids of copied blocks.
    Keys of blocks that were not copied are dropped: an old id could belong to another block here."""
    out = dict(layout or {})
    if cols := out.get("columns"):
        out["columns"] = {str(blocks[int(k)]): v for k, v in cols.items() if k.isdigit() and int(k) in blocks}
    return out


def remap_source(source: dict | None, pages: dict[int, int], blocks: dict[int, int]) -> dict:
    """Lesson import info keyed by block id ("flags") and page id ("pages"), moved to the copies' ids."""
    out = dict(source or {})
    for key, ids in (("flags", blocks), ("pages", pages)):
        if out.get(key):
            out[key] = {str(ids[int(k)]): v for k, v in out[key].items() if k.isdigit() and int(k) in ids}
    return out


# ── export ───────────────────────────────────────────────────────────────


async def _children(db, model, parent_column, parent_id) -> list:
    stmt = select(model).where(parent_column == parent_id).order_by(model.position, model.id)
    return list((await db.execute(stmt)).scalars())


async def course_tree(db, course: Course) -> dict:
    out_units = []
    for u in await _children(db, Unit, Unit.course_id, course.id):
        out_lessons = []
        for le in await _children(db, Lesson, Lesson.unit_id, u.id):
            out_pages = []
            for p in await _children(db, Page, Page.lesson_id, le.id):
                blocks = await _children(db, Block, Block.page_id, p.id)
                out_pages.append(
                    {
                        "ref": p.id,  # old ids: layout and lesson source refer to them
                        "title": p.title,
                        "position": p.position,
                        "layout": p.layout or {},
                        "blocks": [
                            {
                                "ref": b.id,
                                "position": b.position,
                                "type": b.type,
                                "version": b.version,
                                "content": b.content or {},
                                "answer_key": b.answer_key or {},
                                "scoring": b.scoring or {},
                            }
                            for b in blocks
                        ],
                    }
                )
            out_lessons.append(
                {"title": le.title, "position": le.position, "source": le.source or {}, "pages": out_pages}
            )
        out_units.append(
            {"title": u.title, "position": u.position, "section": u.section, "lessons": out_lessons}
        )
    return {
        "title": course.title,
        "exam_code": course.exam_code,
        "in_library": course.in_library,
        "theme": course.theme or {},
        "units": out_units,
    }


def media_refs(tree: dict) -> list[str]:
    return sorted(set(MEDIA_REF.findall(json.dumps(tree, ensure_ascii=False))))


def counts(tree: dict) -> dict:
    lessons = [le for u in tree["units"] for le in u["lessons"]]
    pages = [p for le in lessons for p in le["pages"]]
    return {
        "units": len(tree["units"]),
        "lessons": len(lessons),
        "pages": len(pages),
        "blocks": sum(len(p["blocks"]) for p in pages),
    }


async def export_course(db, course_id: int, out: BinaryIO) -> dict:
    """Write the archive to `out`; returns a summary (counts, media, missing)."""
    course = await db.get(Course, course_id)
    if course is None:
        raise TransferError(f"course {course_id} not found")
    tree = await course_tree(db, course)
    root = media_root()
    refs = media_refs(tree)
    present = [n for n in refs if (root / n).is_file()]
    missing = [n for n in refs if n not in present]
    rev = await _schema_revision(db)
    doc = {
        "format": FORMAT,
        "exported_at": datetime.now(UTC).isoformat(),
        "schema": rev,
        "counts": counts(tree),
        "media": present,
        "course": tree,
    }
    raw = json.dumps(doc, ensure_ascii=False).encode()
    with tarfile.open(fileobj=out, mode="w|") as tar:  # stream: no seeking, works on stdout
        info = tarfile.TarInfo("course.json")
        info.size = len(raw)
        tar.addfile(info, io.BytesIO(raw))
        for name in present:
            tar.add(str(root / name), arcname=f"media/{name}", recursive=False)
    return {**doc["counts"], "media": len(present), "missing_media": missing}


# ── import ───────────────────────────────────────────────────────────────


def _store_media(member: tarfile.TarInfo, f: BinaryIO, root: Path) -> bool:
    """Write one media file (content-hash name checked); False if it was already there."""
    name = member.name.removeprefix("media/")
    if not NAME_RE.match(name):
        raise TransferError(f"bad media name in archive: {member.name}")
    dest = root / name
    tmp = root / f".{name}.part"
    h = hashlib.sha256()
    with tmp.open("wb") as w:
        while chunk := f.read(CHUNK):
            h.update(chunk)
            w.write(chunk)
    stem = name.split(".", 1)[0]
    if not h.hexdigest().startswith(stem):
        tmp.unlink(missing_ok=True)
        raise TransferError(f"{name}: content does not match its name (damaged archive?)")
    if dest.exists():
        tmp.unlink()
        return False
    tmp.replace(dest)
    return True


async def import_course(db, src: BinaryIO, owner_email: str, title: str | None = None) -> dict:
    """Read an archive from `src` (a stream is fine) and create the course for `owner_email`."""
    owner = (await db.execute(select(User).where(User.email == owner_email.lower()))).scalar_one_or_none()
    if owner is None or owner.role not in (Role.master, Role.teacher):
        raise TransferError(f"no teacher or master with e-mail {owner_email}")

    root = media_root()
    doc: dict | None = None
    written = skipped = 0
    with tarfile.open(fileobj=src, mode="r|*") as tar:
        for member in tar:
            if not member.isfile():
                continue
            f = tar.extractfile(member)
            if member.name == "course.json":
                doc = json.loads(f.read().decode())
                if doc.get("format") != FORMAT:
                    raise TransferError(f"unsupported archive format {doc.get('format')}")
            elif member.name.startswith("media/"):
                if _store_media(member, f, root):
                    written += 1
                else:
                    skipped += 1
    if doc is None:
        raise TransferError("course.json not found in the archive")
    tree = doc["course"]
    if missing := [n for n in doc.get("media", []) if not (root / n).is_file()]:
        raise TransferError(f"{len(missing)} media files listed but not in the archive, e.g. {missing[0]}")

    name = title or tree["title"]
    exists = await db.execute(select(Course.id).where(Course.owner_id == owner.id, Course.title == name))
    if exists.first() is not None:
        raise TransferError(f"{owner.email} already has a course «{name}» (--title imports a second copy)")

    course = Course(
        owner_id=owner.id,
        title=name,
        exam_code=tree.get("exam_code"),
        in_library=bool(tree.get("in_library")),
        theme=tree.get("theme") or {},
    )
    db.add(course)
    await db.flush()
    for u in tree["units"]:
        unit = Unit(
            course_id=course.id, title=u["title"], position=u["position"], section=u.get("section") or ""
        )
        db.add(unit)
        await db.flush()
        for le in u["lessons"]:
            lesson = Lesson(unit_id=unit.id, title=le["title"], position=le["position"], source=le["source"])
            db.add(lesson)
            await db.flush()
            page_ids: dict[int, int] = {}
            block_ids: dict[int, int] = {}
            new_pages = []
            for p in le["pages"]:
                page = Page(lesson_id=lesson.id, title=p["title"], position=p["position"], layout=p["layout"])
                db.add(page)
                await db.flush()
                blocks = [
                    Block(
                        page_id=page.id,
                        position=b["position"],
                        type=b["type"],
                        version=b["version"],
                        content=b["content"],
                        answer_key=b["answer_key"],
                        scoring=b["scoring"],
                    )
                    for b in p["blocks"]
                ]
                db.add_all(blocks)
                await db.flush()
                if p.get("ref") is not None:
                    page_ids[p["ref"]] = page.id
                for b, nb in zip(p["blocks"], blocks, strict=True):
                    if b.get("ref") is not None:
                        block_ids[b["ref"]] = nb.id
                new_pages.append(page)
            # Archives older than the "ref" field have no old ids: their stale keys are dropped.
            for page in new_pages:
                page.layout = remap_layout(page.layout, block_ids)
            lesson.source = remap_source(lesson.source, page_ids, block_ids)
    # «Lesson N» → «Homework N» of the same unit, as migration 0013 did for the courses already there
    units = (await db.execute(select(Unit.id).where(Unit.course_id == course.id))).scalars().all()
    await link_by_title(db, list(units))
    await db.commit()
    rev = await _schema_revision(db)
    return {
        "course_id": course.id,
        "title": name,
        **counts(tree),
        "media_written": written,
        "media_already_there": skipped,
        "schema_archive": doc.get("schema"),
        "schema_here": rev,
    }

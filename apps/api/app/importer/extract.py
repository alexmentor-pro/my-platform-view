"""Stage 4.1 — docx extractor: docx -> neutral document tree (JSON).

Rule-based, no AI. Reads a .docx and produces:
  * a flat, ordered list of elements (paragraphs, tables, images) with the
    formatting that encodes answers in our materials (underline, bold,
    highlight, list numbering);
  * a split into lessons / tasks by the "Lesson N" / "TASK N" / "Homework N"
    markers used in the EGE course;
  * heuristic roles: key headers ("Keys:", "Suggested answers:"), key
    regions, teacher notes, inline answers (underlined runs).

Roles are guesses for the next stage (typing tasks into platform blocks),
not final decisions. Images are saved next to the JSON.

Usage:
  python -m app.importer.extract <out_dir> <file.docx | folder> [...]
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import docx
from docx.document import Document as _Doc
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

# ── markers ──────────────────────────────────────────────────────────────
# Course tasks are "TASK N" in caps (one known typo: "TAKS"); lowercase
# "Task 3. Imagine ..." inside a TASK is an exam item, not a new task.
RE_LESSON = re.compile(r"^Lesson\s*(\d+)\s*\.?\s*$", re.I)
RE_HOMEWORK = re.compile(r"^Homework\s*(\d+)\b\s*\.?\s*(.*)$", re.I)
RE_TASK = re.compile(r"^(?:TASK|TAKS)\s*(\d+(?:\.\d+)?)\s*(\*)?\s*[.:]?\s*(.*)$")
RE_LEADIN = re.compile(r"^LEAD[- ]?IN\b\.?\s*(.*)$", re.I)
RE_KEY = re.compile(r"^(keys?|answers?|suggested answers?)\s*[:.]?\s*$", re.I)
RE_TAPESCRIPT = re.compile(r"^tapescript\b", re.I)
RE_TEACHER = re.compile(
    r"^(ask|tell|show|let|make|introduce|brainstorm|revise|elicit|discuss with|"
    r"check whether|do not show|don.t show|if (?:your?|the) students|this task is|"
    r"tip\b|note\b|teacher)",
    re.I,
)
RE_URL = re.compile(r"https?://\S+")


def iter_block_items(doc: _Doc):
    for el in doc.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield Paragraph(el, doc)
        elif tag == "tbl":
            yield Table(el, doc)


def style_name(p: Paragraph) -> str:
    try:
        return p.style.name if p.style is not None else ""
    except Exception:  # broken style references (seen in real files)
        return ""


def list_info(p: Paragraph):
    ppr = p._p.pPr
    if ppr is None or ppr.numPr is None:
        return None
    num = ppr.numPr
    num_id = num.numId.val if num.numId is not None else None
    ilvl = num.ilvl.val if num.ilvl is not None else 0
    return {"num_id": num_id, "level": ilvl}


def runs_of(p: Paragraph):
    """Merge adjacent runs with identical marks into segments."""
    segs = []
    for r in p.runs:
        t = r.text
        if not t:
            continue
        marks = []
        if r.underline:
            marks.append("u")
        if r.bold:
            marks.append("b")
        if r.italic:
            marks.append("i")
        try:
            if r.font.highlight_color is not None:
                marks.append("hl")
        except Exception:
            pass
        if segs and segs[-1]["m"] == marks:
            segs[-1]["t"] += t
        else:
            segs.append({"t": t, "m": marks})
    return segs


def save_images(p: Paragraph, doc: _Doc, img_dir: Path, prefix: str, counter: list, saver=None):
    """Write images next to the JSON, or hand them to `saver(bytes, ext) -> url`."""
    names = []
    for blip in p._p.iter(qn("a:blip")):
        rid = blip.get(qn("r:embed"))
        if not rid or rid not in doc.part.related_parts:
            continue
        part = doc.part.related_parts[rid]
        ext = Path(part.partname).suffix or ".bin"
        counter[0] += 1
        if saver is not None:
            try:
                names.append(saver(part.blob, ext))
            except ValueError:  # unsupported format → skipped, counted in stats
                pass
            continue
        name = f"{prefix}_img{counter[0]:03d}{ext}"
        img_dir.mkdir(parents=True, exist_ok=True)
        (img_dir / name).write_bytes(part.blob)
        names.append(name)
    return names


def table_cells(t: Table):
    rows = []
    for r in t.rows:
        row = []
        for c in r.cells:
            row.append(c.text.strip())
        rows.append(row)
    return rows


def extract(path: Path, out_dir: Path | None = None, saver=None) -> dict:
    doc = docx.Document(str(path))
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    prefix = sha[:10]
    img_dir = (out_dir or Path(".")) / "images"
    img_counter = [0]

    elements = []
    for item in iter_block_items(doc):
        if isinstance(item, Paragraph):
            text = item.text.strip()
            imgs = save_images(item, doc, img_dir, prefix, img_counter, saver)
            if not text and not imgs:
                continue
            el = {"type": "p", "text": text, "style": style_name(item)}
            segs = runs_of(item)
            if any(s["m"] for s in segs):
                el["runs"] = segs
            li = list_info(item)
            if li:
                el["list"] = li
            if imgs:
                el["images"] = imgs
            elements.append(el)
        else:
            rows = table_cells(item)
            if any(any(c for c in r) for r in rows):
                elements.append({"type": "table", "rows": rows})

    # ── roles ────────────────────────────────────────────────────────────
    in_key = False
    for el in elements:
        if el["type"] != "p":
            if in_key:
                el["role"] = "key"
            continue
        t = el["text"]
        roles = []
        if RE_LESSON.match(t) or RE_HOMEWORK.match(t):
            roles.append("lesson_marker")
            in_key = False
        elif RE_TASK.match(t) or RE_LEADIN.match(t):
            roles.append("task_marker")
            in_key = False
        elif RE_KEY.match(t):
            roles.append("key_header")
            in_key = True
        elif RE_TAPESCRIPT.match(t):
            roles.append("tapescript_header")
            in_key = False
        else:
            if in_key:
                # a key region runs over list items / short lines / tables;
                # a long non-list paragraph usually starts the next instruction
                short = len(t) <= 160 or "list" in el
                if short:
                    roles.append("key")
                else:
                    in_key = False
            if RE_TEACHER.match(t):
                roles.append("teacher_note")
        u = [s["t"].strip() for s in el.get("runs", []) if "u" in s["m"] and s["t"].strip()]
        if u and "key" not in roles and "key_header" not in roles:
            el["underlined"] = u
            roles.append("inline_answers?")
        if RE_URL.search(t):
            el["urls"] = RE_URL.findall(t)
        if roles:
            el["roles"] = roles

    # ── split into lessons / tasks ───────────────────────────────────────
    lessons = []
    cur_lesson = {"title": "(preamble)", "num": None, "tasks": []}
    cur_task = {"num": None, "title": "(intro)", "optional": False, "elements": []}

    def close_task():
        if cur_task["elements"] or cur_task["num"] is not None:
            cur_lesson["tasks"].append(cur_task)

    def close_lesson():
        if cur_lesson["tasks"]:
            lessons.append(cur_lesson)

    for el in elements:
        t = el.get("text", "")
        roles = el.get("roles", [])
        if "lesson_marker" in roles:
            close_task()
            close_lesson()
            m = RE_LESSON.match(t) or RE_HOMEWORK.match(t)
            cur_lesson = {"title": t, "num": int(m.group(1)), "tasks": []}
            cur_task = {"num": None, "title": "(intro)", "optional": False, "elements": []}
            continue
        if "task_marker" in roles:
            close_task()
            m = RE_TASK.match(t)
            if m:
                cur_task = {
                    "num": m.group(1),
                    "title": (m.group(3) or "").strip(),
                    "optional": bool(m.group(2)),
                    "elements": [],
                }
            else:
                cur_task = {
                    "num": "0",
                    "title": "LEAD-IN " + RE_LEADIN.match(t).group(1),
                    "optional": False,
                    "elements": [],
                }
            continue
        cur_task["elements"].append(el)
    close_task()
    close_lesson()

    stats = {
        "elements": len(elements),
        "lessons": len(lessons),
        "tasks": sum(len(le["tasks"]) for le in lessons),
        "tables": sum(1 for e in elements if e["type"] == "table"),
        "images": img_counter[0],
        "key_headers": sum(1 for e in elements if "key_header" in e.get("roles", [])),
        "key_elements": sum(1 for e in elements if "key" in e.get("roles", []) or e.get("role") == "key"),
        "inline_answer_paras": sum(1 for e in elements if "underlined" in e),
        "teacher_notes": sum(1 for e in elements if "teacher_note" in e.get("roles", [])),
        "untasked_elements": sum(
            len(t["elements"]) for le in lessons for t in le["tasks"] if t["num"] is None
        ),
    }
    return {
        "source": str(path),
        "sha256": sha,
        "extractor": "extract_docx v0.1",
        "stats": stats,
        "lessons": lessons,
    }


def preview(doc_json: dict) -> str:
    out = [f"# {Path(doc_json['source']).name}", json.dumps(doc_json["stats"], ensure_ascii=False), ""]
    for le in doc_json["lessons"]:
        out.append(f"== {le['title']}")
        for t in le["tasks"]:
            opt = " (optional)" if t["optional"] else ""
            out.append(f"  -- TASK {t['num']}{opt}: {t['title']}")
            for e in t["elements"]:
                tag = ",".join(e.get("roles", [])) or e.get("role", "")
                if e["type"] == "table":
                    body = " ## ".join(" | ".join(c[:25] for c in r) for r in e["rows"][:3])
                    out.append(
                        f"     [TABLE {len(e['rows'])}r]{' {' + tag + '}' if tag else ''} {body[:150]}"
                    )
                else:
                    li = "•" if "list" in e else " "
                    img = f" [IMG×{len(e['images'])}]" if "images" in e else ""
                    ans = f"  ⟨{' | '.join(e['underlined'])[:80]}⟩" if "underlined" in e else ""
                    out.append(f"     {li}{' {' + tag + '}' if tag else ''} {e['text'][:120]}{img}{ans}")
    return "\n".join(out)


def kind_of(path: Path) -> str:
    n = path.name.lower()
    if re.match(r"u\d+\.docx$", n):
        return "unit"
    if "homework" in n:
        return "homework"
    return "other"


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    out_root = Path(argv[1])
    files = []
    for a in argv[2:]:
        p = Path(a)
        if p.is_dir():
            files += sorted(x for x in p.rglob("*.docx") if not x.name.startswith("~$"))
        else:
            files.append(p)
    summary = []
    for f in files:
        rel = f.stem
        if f.parent.name.isdigit():  # edvibe hw/<unit>/<file>
            rel = f"hw_u{int(f.parent.name):02d}_{re.sub(r'[^A-Za-z0-9]+', '_', f.stem).strip('_')}"
        out_dir = out_root / rel
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            data = extract(f, out_dir)
        except Exception as e:  # keep going on one bad file
            summary.append({"file": str(f), "error": repr(e)})
            print(f"ERROR {f.name}: {e!r}")
            continue
        data["kind"] = kind_of(f)
        (out_dir / "doc.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        (out_dir / "preview.txt").write_text(preview(data), encoding="utf-8")
        summary.append({"file": str(f), "out": rel, "kind": data["kind"], **data["stats"]})
        print(f"ok  {rel}: {data['stats']}")
    (out_root / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

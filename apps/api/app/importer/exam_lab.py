"""Import an extra EGE Advanced lesson «Exam Lab» (Unit_N_Lesson_M_Exam_Lab.docx) — 15.12.2026.

The lesson is added to the end of Unit N of the existing course (run.py --format ege-exam-lab).
Parts of the DOCX and the platform blocks they become:

* PART 0 re-test: options 1)–4) → choice, word in CAPITALS → gap_fill with bases; tables → tables;
* PART 1 fixed phrases → gap_fill (one word per gap);
* PART 2 A exam text 30–36 → text + choice, the teacher's «Why not the others?» notes are the
  explanations students see after the check; C odd one out → choice (the odd word is the key);
* PART 3 A key word transformations → short_answer (all accepted variants), B 19–24 → gap_fill;
* PART 4 reading 12–18 → text + choice in two columns; Distractor Autopsy → matching (every option
  of every question gets a trap code W/O/N/E/P or ✓);
* PART 5 homework error hunt → writing checked by the teacher (the key is the model answer).

Each answer key table in «TEACHER'S ANSWER KEY» starts with its part name ("Part 2A — …").
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.table import Table

from app.importer.advanced import _apply_text_fix, _page, _plain, _text, with_spelling_variants
from app.importer.advanced_fixes import Fix
from app.importer.convert import Draft, TaskResult
from app.importer.extract import iter_block_items, table_cells

FILE = re.compile(r"Unit_(\d+)_Lesson_\d+_(.+)", re.I)
PART = re.compile(r"PART (\d)\s+(.+?)\s+·\s+\d+ min")
SECTION = re.compile(r"([A-C])\.\s+(.+)")
BLANK = re.compile(r"_{4,}")
OPTIONS = re.compile(r"([1-4])\)\s*(.+?)(?=\s+[1-4]\)|$)")
# Proofreading fixes per lesson: Fix(unit, page title start, old, new, note).
EXAM_LAB_FIXES = [
    Fix(
        5,
        "Part 0",
        "highly",
        "boldly",
        "Re-test №1: «highly debated» тоже встречается; вариант заменён на boldly, как в Unit 5 Task 6.",
    ),
]

TRAPS = {
    "OK": "✓ — the correct answer",
    "W": "W — Word trap",
    "O": "O — Opposite",
    "N": "N — Not stated",
    "E": "E — Extreme / hedge removed",
    "P": "P — Partial",
}


@dataclass
class ExamLab:
    unit: int
    unit_title: str
    title: str
    sha256: str
    pages: list[TaskResult]


def _lines(items) -> list[str]:
    return [i.text.strip() for i in items if not isinstance(i, Table) and i.text.strip()]


def _key_tables(items) -> dict[str, list[str]]:
    keys = {}
    for item in items:
        if isinstance(item, Table):
            lines = item.cell(0, 0).text.strip().splitlines()
            name = re.match(r"(Part \d[A-C]?|Homework \d)", lines[0])
            if name is None:
                raise ValueError(f"Unrecognised answer key: {lines[0]}")
            keys.setdefault(name[1], [])
            keys[name[1]] += [line for line in lines[1:] if line.strip()]
            if "Autopsy" in lines[0]:
                keys["Autopsy"] = lines[1:]
    return keys


def _split(items, pattern: re.Pattern) -> tuple[list, dict[str, tuple[str, list]]]:
    """Items before the first heading, then {heading id: (heading text, items)}."""
    head, parts, current = [], {}, None
    for item in items:
        if not isinstance(item, Table) and (m := pattern.fullmatch(item.text.strip())):
            current = parts[m[1]] = (m[2], [])
            continue
        (current[1] if current else head).append(item)
    return head, parts


def _numbered_answers(lines: list[str], pattern: str) -> dict[str, str]:
    return {n: v.strip() for n, v in re.findall(pattern, "   ".join(lines))}


def _choice(instruction: str, items: list[dict], key: dict[str, int], explanations=None) -> Draft:
    answer = {"items": {n: [k - 1] for n, k in key.items()}}
    if explanations:
        answer["explanations"] = explanations
    return Draft("choice", {"instruction": instruction, "items": items}, answer)


def _gap_lines(lines: list[str], first_gap: int = 1) -> tuple[str, dict[str, str], list[str]]:
    """'4.  Rapid ____ has turned …   URBAN' → text with [[4]], bases, gap ids."""
    out, bases, ids = [], {}, []
    for line in lines:
        m = re.match(r"(\d+)\.\s+(.+)", line)
        if m is None or not BLANK.search(line):
            raise ValueError(f"Expected a numbered gap line: {line}")
        n, body = m[1], m[2]
        base = re.search(r"\s{2,}([A-Z]{2,})$", body)
        if base:
            bases[n] = base[1]
            body = body[: base.start()]
        out.append(f"{n}. " + BLANK.sub(f"[[{n}]]", body.strip(), count=1))
        ids.append(n)
    return "\n\n".join(out), bases, ids


def _part0(items, keys, doc, saver) -> TaskResult:
    head, sections = _split(items, SECTION)
    title_a, a_items = sections["A"]
    lines = _lines(a_items)
    intro = [line for line in lines if not re.match(r"\d+\.|1\)", line)]
    questions, gaps = [], []
    i = 0
    task_lines = [line for line in lines if line not in intro]
    while i < len(task_lines):
        line = task_lines[i]
        if i + 1 < len(task_lines) and task_lines[i + 1].startswith("1)"):
            n, prompt = re.match(r"(\d+)\.\s+(.+)", line).groups()
            options = [text.strip() for _, text in OPTIONS.findall(task_lines[i + 1])]
            questions.append({"id": n, "prompt": f"{n}. " + BLANK.sub("___", prompt), "options": options})
            i += 2
        else:
            gaps.append(line)
            i += 1
    key = keys["Part 0"]
    choice_key = {n: int(v) for n, v in re.findall(r"(\d+)\s+–\s+([1-4])\b", key[0])}
    text, bases, ids = _gap_lines(gaps)
    answers = _numbered_answers(key[1:], r"(\d+)\s+([A-Za-z]+)")
    blocks = [
        _text(f"**A. {title_a}**\n\n" + "\n\n".join(intro)),
        _choice("Choose the correct answer (1, 2, 3 or 4).", questions, choice_key),
        Draft(
            "gap_fill",
            {
                "instruction": "Use the word in CAPITALS to form a word that fits the gap.",
                "text": text,
                "bases": bases,
            },
            {"gaps": {n: with_spelling_variants([answers[n]]) for n in ids}},
        ),
        _text("\n".join(key), teacher_only=True),
    ]
    for letter in sorted(sections):
        if letter != "A":
            name, section_items = sections[letter]
            blocks += [_text(f"**{letter}. {name}**"), *_plain(section_items, doc, saver)]
    return _page("Part 0 · Cold re-test + error clinic", blocks)


def _part1(items, keys, doc, saver) -> TaskResult:
    lines = _lines(items)
    instruction = lines[0]
    gap_lines = [line for line in lines[1:] if re.match(r"\d+\.", line)]
    text, _, ids = _gap_lines(gap_lines)
    answers = _numbered_answers(keys["Part 1"], r"(\d+)\s+([a-z]+)")
    boxes = _plain([i for i in items if isinstance(i, Table)], doc, saver)
    return _page(
        "Part 1 · Warm-up: fixed phrases",
        [
            Draft(
                "gap_fill",
                {"instruction": instruction, "text": text},
                {"gaps": {n: with_spelling_variants([answers[n]]) for n in ids}},
            ),
            _text("\n".join(keys["Part 1"]), teacher_only=True),
            *boxes,
        ],
    )


def _part2(items, keys, doc, saver) -> list[TaskResult]:
    _, sections = _split(items, SECTION)
    # A: exam text 30–36
    name_a, a_items = sections["A"]
    lines = _lines(a_items)
    instruction, heading = lines[0], lines[1]
    option_lines = [line for line in lines if re.match(r"3\d\.\s+1\)", line)]
    passage = [line for line in lines[2:] if line not in option_lines]
    text = "\n\n".join(passage)
    text = re.sub(r"\((3\d)\)\s*_{4,}\s*", r"**[\1]** ", text)
    items_a = []
    for line in option_lines:
        n, rest = re.match(r"(\d+)\.\s+(.+)", line).groups()
        items_a.append(
            {"id": n, "prompt": f"Gap {n}", "options": [t.strip() for _, t in OPTIONS.findall(rest)]}
        )
    key_a = {n: int(v) for n, v in re.findall(r"(3\d)\s+–\s+([1-4])\b", " ".join(keys["Part 2A"]))}
    why = {m[1]: m[2].strip() for line in keys["Part 2B"] if (m := re.match(r"(3\d)\s+(.+)", line))}
    page_a = _page(
        f"Part 2A · {name_a}",
        [
            _text(f"**{heading}**\n\n{text}"),
            _choice(instruction, items_a, key_a, why),
        ],
    )
    # B and C: discussion table, odd one out, tip
    name_b, b_items = sections["B"]
    name_c, c_items = sections["C"]
    c_lines = _lines(c_items)
    rows = next(table_cells(t) for t in c_items if isinstance(t, Table))
    odd = {
        m[0]: (m[1], m[2])
        for m in re.findall(r"(\d+)\s+([a-z]+)(?:\s*\(([^)]*)\))?", " ".join(keys["Part 2C"]))
    }
    items_c, key_c, why_c = [], {}, {}
    for n, phrase, options in rows[1:]:
        opts = [o.strip() for o in options.split("/")]
        word, note = odd[n]
        items_c.append({"id": n, "prompt": f"{n}. {phrase}", "options": opts})
        key_c[n] = opts.index(word) + 1
        why_c[n] = f"«{word}» does not go with «{phrase.replace('______', '…').strip()}»" + (
            f" ({note})." if note else "."
        )
    tip = _plain([t for t in c_items if isinstance(t, Table) and len(table_cells(t)) == 1], doc, saver)
    page_bc = _page(
        f"Part 2B–C · {name_b} / {name_c}",
        [
            _text(f"**B. {name_b}**"),
            *_plain(b_items, doc, saver),
            _text("\n".join(keys["Part 2B"]), teacher_only=True),
            _text(f"**C. {name_c}**"),
            _choice(c_lines[0].replace("Cross out the one", "Choose the one"), items_c, key_c, why_c),
            *tip,
        ],
    )
    return [page_a, page_bc]


def _part3(items, keys, doc, saver) -> TaskResult:
    head, sections = _split(items, SECTION)
    name_a, a_items = sections["A"]
    name_b, b_items = sections["B"]
    key_a = {m[1]: m[2] for line in keys["Part 3A"] if (m := re.match(r"(\d)\s+(.+)", line))}
    short_items, short_key = [], {}
    for table in (t for t in a_items if isinstance(t, Table)):
        n, sentences, word = (cell.strip() for cell in table_cells(table)[0])
        n = n.rstrip(".")
        first, second = (s.strip() for s in sentences.split("\n", 1))
        short_items.append({"id": n, "prompt": f"{n}. {first} → {BLANK.sub('______', second)} **{word}**"})
        short_key[n] = _transformation_answers(key_a[n])
    gap_text, bases = [], {}
    for table in (t for t in b_items if isinstance(t, Table)):
        n, sentence, word = (cell.strip() for cell in table_cells(table)[0])
        gap_text.append(f"{n}. " + BLANK.sub(f"[[{n}]]", sentence, count=1))
        bases[n] = word
    answers_b = _numbered_answers(keys["Part 3B"][:1], r"(\d{2})\s+([a-z ]+?)(?=\s+\d{2}\s|$)")
    a_lines, b_lines = _lines(a_items), _lines(b_items)
    return _page(
        "Part 3 · Grammar precision",
        [
            *_plain(head, doc, saver),
            _text(f"**A. {name_a}**"),
            Draft("short_answer", {"instruction": a_lines[0], "items": short_items}, {"items": short_key}),
            _text("\n".join(keys["Part 3A"]), teacher_only=True),
            _text(f"**B. {name_b}**"),
            Draft(
                "gap_fill",
                {"instruction": b_lines[0], "text": "\n\n".join(gap_text), "bases": bases},
                {"gaps": {n: [answers_b[n]] for n in bases}},
            ),
            _text("\n".join(keys["Part 3B"]), teacher_only=True),
        ],
    )


def _transformation_answers(key: str) -> list[str]:
    """'would not / wouldn’t be living   (also accept: would not / wouldn’t live)   (Unit 3: …)'
    → every accepted wording; '(that)' is optional; '/' joins alternatives of one word group."""
    key = key.replace("’", "'")
    main, *extra = re.split(r"\s{2,}\(also accept:\s*", key)
    main = re.split(r"\s{2,}\(", main)[0]
    variants = [main] + [re.split(r"\)", e)[0] for e in extra]
    out: list[str] = []
    for v in variants:
        v = v.strip()
        m = re.match(r"(.*?)(\S+(?: \S+)?) / (\S+) (.*)", v)
        forms = [f"{m[1]}{m[2]} {m[4]}", f"{m[1]}{m[3]} {m[4]}"] if m else [v]
        for form in forms:
            for f in (re.sub(r"\s*\(that\)\s*", " ", form), form.replace("(that)", "that")):
                f = " ".join(f.split())
                short = re.sub(r"\b(I|you|he|she|we|they) had\b", r"\1'd", f)
                longer = f.replace(" most was", " the most was")
                for g in (f, short, longer):
                    if g not in out:
                        out.append(g)
    return out


def _part4(items, keys, doc, saver) -> list[TaskResult]:
    lines = _lines(items)
    instruction, heading = lines[0], lines[1]
    first_q = next(i for i, line in enumerate(lines) if re.match(r"1[2-8]\.\s", line))
    paragraphs = lines[2:first_q]
    questions, i = [], first_q
    while i < len(lines) and re.match(r"1[2-8]\.\s", lines[i]):
        n, prompt = re.match(r"(\d+)\.\s+(.+)", lines[i]).groups()
        opts = [re.sub(r"^[1-4]\)\s*", "", o) for o in lines[i + 1 : i + 5]]
        questions.append({"id": n, "prompt": f"{n}. {prompt}", "options": opts})
        i += 5
    key = {n: int(v) for n, v in re.findall(r"(1[2-8])\s+–\s+([1-4])\b", " ".join(keys["Part 4"]))}
    sprint = _page(
        "Part 4 · Reading sprint (12–18)",
        [
            _text(f"**{heading}**\n\n" + "\n\n".join(re.sub(r"^(\d)\s+", r"**\1** ", p) for p in paragraphs)),
            _choice(instruction, questions, key),
        ],
    )
    # Distractor Autopsy: every option of every question gets ✓ or a trap code
    tables = [t for t in items if isinstance(t, Table)]
    traps_box = next(t for t in tables if t.cell(0, 0).text.startswith("The five traps"))
    strategy = [t for t in tables if t.cell(0, 0).text.startswith("Strategy")]
    autopsy = {}
    for line in keys["Autopsy"]:
        if m := re.match(r"(1[2-8])\s+(.+)", line.strip()):
            for option, code in re.findall(r"\b([1-4])\s+(✓|[WONEP])(?!\w)", m[2]):
                autopsy[f"{m[1]}.{option}"] = "OK" if code == "✓" else code
    left = [
        {"id": f"{q['id']}.{k}", "text": f"{q['id']} · {k}) {opt}"}
        for q in questions
        for k, opt in enumerate(q["options"], 1)
    ]
    if set(autopsy) != {item["id"] for item in left}:
        raise ValueError("Distractor Autopsy key does not cover every option of 12–18")
    note = next(line for line in lines if line.startswith("Write the correct option"))
    autopsy_page = _page(
        "Part 4 · Distractor autopsy",
        [
            *_plain([traps_box], doc, saver),
            Draft(
                "matching",
                {
                    "instruction": note + " (Do it after the sprint.)",
                    "left": left,
                    "right": [{"id": code, "text": text} for code, text in TRAPS.items()],
                    "reuse": True,
                    "shuffle": False,
                },
                {"pairs": autopsy},
            ),
            _text("\n".join(keys["Autopsy"]), teacher_only=True),
            *_plain(strategy, doc, saver),
        ],
    )
    return [sprint, autopsy_page]


def _part5(items, keys, doc, saver) -> TaskResult:
    blocks, pending = [], []
    hw = None
    for item in items:
        if isinstance(item, Table) and hw == "1":
            text = item.cell(0, 0).text.strip()
            blocks.append(
                Draft(
                    "writing",
                    {"instruction": " ".join(pending), "prompt": text, "ai_feedback": False},
                    {"sample": "\n".join(keys["Homework 1"])},
                )
            )
            pending, hw = [], None
            continue
        if not isinstance(item, Table) and (m := re.match(r"Homework (\d)", item.text.strip())):
            if pending:
                blocks.append(_text("\n\n".join(pending)))
            blocks.append(_text(f"**{item.text.strip()}**"))
            pending, hw = [], m[1]
            continue
        if isinstance(item, Table):
            if pending:
                blocks.append(_text("\n\n".join(pending)))
                pending = []
            blocks += _plain([item], doc, saver)
        elif item.text.strip():
            pending.append(item.text.strip())
    if pending:
        blocks.append(_text("\n\n".join(pending)))
    # Homework 2 ("write one sentence for each") gets a place to write, checked by the teacher
    for i, block in enumerate(blocks):
        if block.type == "text" and block.content["text"].startswith("**Homework 2"):
            blocks.insert(
                i + 2,
                Draft(
                    "writing",
                    {
                        "instruction": "Write your sentences here.",
                        "prompt": blocks[i + 1].content["text"],
                        "ai_feedback": False,
                    },
                ),
            )
            break
    return _page("Part 5 · Exit ticket + homework", blocks)


def read_exam_lab(path: Path, saver: Callable[[bytes, str], str]) -> ExamLab:
    match = FILE.fullmatch(path.stem)
    if not match:
        raise ValueError(f"{path.name}: expected Unit_<n>_Lesson_<m>_<name>.docx")
    doc = Document(path)
    try:
        items = list(iter_block_items(doc))
        key_at = next(
            i for i, it in enumerate(items) if not isinstance(it, Table) and "ANSWER KEY" in it.text
        )
        keys = _key_tables(items[key_at + 1 :])
        head, parts = _split(items[:key_at], PART)
        cover = _lines(head)
        unit = int(match[1])
        if cover[0] != f"UNIT {unit}":
            raise ValueError("Cover and filename disagree on unit number")
        name = cover[2].split("·")[-1].strip().title()
        boxes = _plain([t for t in head if isinstance(t, Table)], doc, saver)
        for block in boxes[:1]:
            if block.type == "table":
                block.content["header"] = True
        plan = _page("Lesson plan", [_text(f"**{name}**\n\n{cover[3]}"), *boxes])
        pages = [
            plan,
            _part0(parts["0"][1], keys, doc, saver),
            _part1(parts["1"][1], keys, doc, saver),
            *_part2(parts["2"][1], keys, doc, saver),
            _part3(parts["3"][1], keys, doc, saver),
            *_part4(parts["4"][1], keys, doc, saver),
            _part5(parts["5"][1], keys, doc, saver),
        ]
        for page in pages:
            for block in page.blocks:  # "Lab tracker", "Exit ticket": short headings over tables
                text = block.content.get("text", "") if block.type == "text" else ""
                if (
                    text
                    and len(text) < 40
                    and "\n" not in text
                    and not text.startswith("**")
                    and text[-1] not in ".:?!"
                ):
                    block.content["text"] = f"**{text}**"
        for fix in EXAM_LAB_FIXES:
            if fix.unit == unit:
                page = next(p for p in pages if p.title.startswith(fix.page))
                if not _apply_text_fix(fix, page):
                    raise ValueError(f"Fix not found: {fix.old!r}")
        for page in pages:
            _page(page.title, page.blocks, page.source)  # validate again after the fixes
    except (ValueError, KeyError, AttributeError, IndexError, StopIteration) as error:
        raise ValueError(f"{path.name}: {error}") from error
    return ExamLab(
        unit, f"Unit {unit}. {cover[1]}", name, hashlib.sha256(path.read_bytes()).hexdigest(), pages
    )

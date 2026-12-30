"""Import the four sections and separate answer key in EGE Advanced unit packs."""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.table import Table

from app.content.blocks import validate_block
from app.importer.advanced_explanations import EXPLANATIONS
from app.importer.advanced_fixes import (
    FORMATION_EXTRA,
    FORMATION_FIXES,
    OPTION_FIXES,
    PHOTO_REPLACEMENTS,
    TEXT_FIXES,
    Fix,
)
from app.importer.convert import Draft, TaskResult
from app.importer.extract import iter_block_items, runs_of, save_images, table_cells

UNIT_FILE = re.compile(r"Unit_(\d+)_.+", re.I)
TASK = re.compile(r"TASK ([1-7])\s+(.+)")
SET = re.compile(r"SET ([AB])\b")
GAP = re.compile(r"(?:\((\d+)\)\s*|(\d+))_{2,}(?:[ \t]+_+)?")
BASE = re.compile(r"\((\d+)\)\s*_{2,}\s*\(([A-Z][A-Z -]*)\)")
READING_QUESTION = re.compile(r"((?:1[2-8]))\.\s+(.+)")
OPTION = re.compile(r"([1-4])\)\s*(.+)")
VOCAB_QUESTION = re.compile(r"([1-7])\.\s+(.+)")
SECTION_TITLES = (
    "Core Skills Practice",
    "Speaking Debate Cards",
    "Task 38 — Collaborative Writing",
    "Task 4 — Speaking Pairwork",
)


@dataclass
class AdvancedUnit:
    number: int
    title: str
    sha256: str
    lessons: list[tuple[str, list[TaskResult]]]
    # How correct answers were spread: (page title, positions before, positions after).
    balance: list[tuple[str, str, str]] = field(default_factory=list)


def _text(text: str, *, teacher_only: bool = False) -> Draft:
    return Draft("text", {"text": text, "teacher_only": teacher_only})


def _page(title: str, blocks: list[Draft], source: list[str] | None = None) -> TaskResult:
    for block in blocks:
        block.content, block.answer_key = validate_block(block.type, block.content, block.answer_key)
    return TaskResult(
        title,
        blocks,
        source if source is not None else [block.content["text"] for block in blocks if block.type == "text"],
    )


def _paragraphs(items) -> list[str]:
    return [item.text.strip() for item in items if not isinstance(item, Table) and item.text.strip()]


def _split_sections(items):
    sections = {}
    current = sections[0] = []
    for item in items:
        if not isinstance(item, Table):
            line = item.text.strip()
            if section := re.fullmatch(r"SECTION ([1-4])", line):
                current = sections[int(section[1])] = []
                continue
            if line == "ANSWER KEY":
                current = sections[5] = []
                continue
        current.append(item)
    return sections


def _split_tasks(items):
    tasks = {}
    current = []
    for item in items:
        if not isinstance(item, Table) and (heading := TASK.fullmatch(item.text.strip())):
            current = []
            number = int(heading[1])
            tasks[number] = (f"Task {number} · {heading[2]}", current)
        else:
            current.append(item)
    return tasks


def _split_sets(items):
    sets = {}
    current = []
    for item in items:
        if not isinstance(item, Table) and (heading := SET.match(item.text.strip())):
            sets[heading[1]] = current = []
        current.append(item)
    return sets


def _key_tables(items) -> dict[tuple[int, str], list[str]]:
    keys = {}
    for item in items:
        if not isinstance(item, Table):
            continue
        lines = item.cell(0, 0).text.strip().splitlines()
        task = re.match(r"Task ([2-6])\b", lines[0])
        if task is None:
            raise ValueError(f"Unrecognized answer key heading: {lines[0]}")
        version = re.search(r"\bSet ([AB])\b", lines[0])
        identifier = (int(task[1]), version[1] if version else "")
        if identifier in keys:
            raise ValueError(f"Duplicate answer key: {lines[0]}")
        keys[identifier] = lines
    expected = {(2, ""), (3, "")} | {(n, s) for n in (4, 5, 6) for s in "AB"}
    if keys.keys() != expected:
        raise ValueError("Expected separate answer tables for tasks 2–6 and both sets")
    return keys


def _expect_numbers(actual, expected, label: str):
    numbers = list(actual)
    if numbers != [str(n) for n in expected]:
        raise ValueError(f"{label}: unexpected numbering {numbers}")


def _reading_gap(title: str, lines: list[str], key: list[str]) -> TaskResult:
    instruction, heading, *body = lines
    fragments = {m[1]: m[2] for line in body if (m := re.fullmatch(r"([A-G])\.\s+(.+)", line))}
    if not fragments and len(body) > 7 and all(not GAP.search(line) for line in body[-7:]):
        fragments = dict(zip("ABCDEFG", body[-7:], strict=True))
        body = body[:-7]
    if set(fragments) != set("ABCDEFG"):
        raise ValueError("Expected reading fragments A–G")
    passage = "\n\n".join(line for line in body if not re.match(r"^[A-G]\.\s+", line))
    answers = dict(re.findall(r"(\d+)\s*[–—-]\s*([A-G])\b", " ".join(key[1:])))
    _expect_numbers(answers, range(1, 7), "Reading key")
    if len(set(answers.values())) != 6:
        raise ValueError("Reading key repeats a fragment")
    gaps = [m[1] or m[2] for m in GAP.finditer(passage)]
    corrections = []
    if heading == "The Loneliness Epidemic" and gaps == list("123567"):
        corrections.append("В DOCX после пропуска 3 шли 5, 6 и 7. Нумерация приведена к ключу 1–6.")
        if (
            answers["3"] == "F"
            and fragments["F"] == "as more destructive than obesity or physical inactivity"
        ):
            fragments["F"] = fragments["F"].removeprefix("as ")
            corrections.append(
                "В отрывке «more destructive than obesity…» убрано повторное as после "
                "described loneliness as a public health threat."
            )
    else:
        _expect_numbers(gaps, range(1, 7), "Reading passage")
    numbers = iter(range(1, 7))
    passage = GAP.sub(lambda _: f"**[{next(numbers)}]**", passage)
    block = Draft(
        "matching",
        {
            "instruction": instruction.split("Write your answers in the table.")[0].strip(),
            "left": [{"id": n, "text": f"Gap {n}"} for n in answers],
            "right": [{"id": letter, "text": f"{letter}. {fragments[letter]}"} for letter in "ABCDEFG"],
            "shuffle": False,
        },
        {"pairs": answers},
        corrections,
    )
    return _page(title, [_text(f"**{heading}**\n\n{passage}"), block], lines + key)


def _choice_item(number: str, prompt: str, options: list[tuple[str, str]]) -> dict:
    _expect_numbers((n for n, _ in options), range(1, 5), f"Options for {number}")
    clean_options = [re.sub(rf"^{index}\)\s*", "", text.strip()) for index, text in options]
    return {"id": number, "prompt": prompt, "options": clean_options}


def _choice(instruction, items, answers) -> Draft:
    return Draft(
        "choice",
        {"instruction": instruction, "items": items},
        {"items": {n: [int(value) - 1] for n, value in answers.items()}},
    )


def _reading_choice(title: str, lines: list[str], key: list[str]) -> TaskResult:
    instruction, heading, *body = lines
    first = next(i for i, line in enumerate(body) if READING_QUESTION.fullmatch(line))
    questions = body[first:]
    if len(questions) != 35:
        raise ValueError("Expected seven reading questions with four options each")
    items = []
    for i in range(0, len(questions), 5):
        number, prompt = READING_QUESTION.fullmatch(questions[i]).groups()
        options = [OPTION.fullmatch(line).groups() for line in questions[i + 1 : i + 5]]
        items.append(_choice_item(number, f"{number}. {prompt}", options))
    answers = dict(re.findall(r"(\d+)\s*[–—-]\s*([1-4])\b", " ".join(key[1:])))
    _expect_numbers((item["id"] for item in items), range(12, 19), "Reading questions")
    _expect_numbers(answers, range(12, 19), "Reading key")
    passage = "\n\n".join([f"**{heading}**", *body[:first]])
    return _page(title, [_text(passage), _choice(instruction, items, answers)], lines + key)


def _formation(title: str, instruction: str, lines: list[str], key: list[str]) -> TaskResult:
    text = " ".join(lines[1:])
    bases = dict(BASE.findall(text))
    _expect_numbers(bases, range(1, 8), "Word formation gaps")
    numbered = re.split(r"(?<!\S)([1-7])[.)–—-]\s+|(?<!\S)([1-7])\s+[–—-]\s+", " ".join(key[1:]))
    answers = {}
    for left, right, value in zip(numbered[1::3], numbered[2::3], numbered[3::3], strict=True):
        answer = value.strip()
        if alternative := re.fullmatch(r"([\w-]+)\s+\(([\w-]+)\)", answer):
            answers[left or right] = list(alternative.groups())
        else:
            answers[left or right] = re.split(r"\s*/\s*", answer)
    _expect_numbers(answers, range(1, 8), "Word formation key")
    corrections = []
    if bases["7"] == "CAUTION" and answers["7"] == ["cautious"] and "exercising greater" in text:
        bases["7"] = "CAUTIOUS"
        answers["7"] = ["caution"]
        corrections.append(
            "В №7 после exercising greater нужно caution. Слово для преобразования — CAUTIOUS."
        )
    answers = {n: with_spelling_variants(values) for n, values in answers.items()}
    block = Draft(
        "gap_fill",
        {
            "instruction": instruction,
            "text": BASE.sub(r"[[\1]]", text),
            "bases": bases,
        },
        {"gaps": answers},
        corrections,
    )
    notes = []
    if corrections:
        fixed_key = "   ".join(f"{n}. {values[0]}" for n, values in answers.items())
        note = f"{key[0]} (ключ исправлен)\n{fixed_key}\n" + "\n".join(corrections)
        notes.append(_text(note, teacher_only=True))
    return _page(title, [block, *notes], [instruction, *lines, *key])


def _vocabulary(title: str, instruction: str, lines: list[str], key: list[str]) -> TaskResult:
    passage, items = [], []
    for line in lines[1:]:
        question = VOCAB_QUESTION.fullmatch(line)
        if question is None:
            # Some DOCX split a sentence over paragraphs (Units 6–7): glue a line to the one
            # before it when that one does not end a sentence.
            if passage and not re.search(r"[.!?:\"”’)]\s*$", passage[-1]):
                passage[-1] = f"{passage[-1].rstrip()} {line}"
            else:
                passage.append(line)
            continue
        number, raw = question.groups()
        options = re.findall(r"([1-4])\)\s*(.*?)(?=\s+[1-4]\)|$)", raw)
        items.append(_choice_item(number, f"Gap {number}", options))
    answer_rows = re.findall(r"(\d+)\s*[–—-]\s*([1-4])\s*\(([^)]+)\)", " ".join(key[1:]))
    answers = {n: value for n, value, _ in answer_rows}
    _expect_numbers((item["id"] for item in items), range(1, 8), "Vocabulary questions")
    _expect_numbers(answers, range(1, 8), "Vocabulary key")
    passage = "\n\n".join(passage)
    _expect_numbers((m[1] or m[2] for m in GAP.finditer(passage)), range(1, 8), "Vocabulary passage")
    choice = _choice(instruction, items, answers)
    notes = []
    for item, (n, value, word) in zip(items, answer_rows, strict=True):
        option = item["options"][int(value) - 1]
        if option.casefold() != word.strip().casefold():
            notes.append(f"{n}: ключ «{word}», вариант {value} «{option}»")
    blocks = [_text(GAP.sub(lambda gap: f"**[{gap[1] or gap[2]}]**", passage))]
    if notes:
        flag = "Расхождение в ключе: " + "; ".join(notes)
        blocks.extend(
            _text(
                f"{item['prompt']}\n"
                + "\n".join(f"{i}. {option}" for i, option in enumerate(item["options"], 1))
            )
            for item in items
        )
        blocks.append(Draft("text", {"text": "\n".join(key), "teacher_only": True}, flags=[flag]))
    else:
        blocks.append(choice)
    return _page(title, blocks, [instruction, *lines, *key])


def _plain(items, doc, saver) -> list[Draft]:
    blocks, pending, image_count = [], [], [0]

    def flush():
        if pending:
            blocks.append(_text("\n\n".join(pending)))
            pending.clear()

    for item in items:
        if not isinstance(item, Table):
            if text := item.text.strip():
                pending.append(text)
            continue
        flush()
        pictures = []
        for row in item.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    urls = save_images(paragraph, doc, Path("."), "", image_count, saver)
                    pictures.extend(
                        Draft("image", {"url": url, "caption": cell.text.strip()}) for url in urls
                    )
        rows = table_cells(item)
        if pictures:
            blocks.extend(pictures)
        elif len(rows) == 1 and len(rows[0]) == 1:
            # One-cell boxes include the writing templates whose bold phrases are fixed.
            paragraphs = []
            for paragraph in item.cell(0, 0).paragraphs:
                parts = []
                for run in runs_of(paragraph):
                    text = run["t"]
                    if "b" in run["m"] and text.strip() and "*" not in text:
                        text = text.replace(text.strip(), f"**{text.strip()}**", 1)
                    parts.append(text)
                paragraphs.append("".join(parts).strip())
            blocks.append(_text("\n".join(paragraphs).strip()))
        else:
            blocks.append(Draft("table", {"rows": rows}))
    flush()
    return blocks


def _core_pages(tasks, keys, doc, saver) -> list[TaskResult]:
    pages = []
    for number in range(1, 8):
        title, items = tasks[number]
        lines = _paragraphs(items)
        if number in (1, 7):
            pages.append(_page(title, _plain(items, doc, saver)))
        elif number == 2:
            pages.append(_reading_gap(title, lines, keys[number, ""]))
        elif number == 3:
            pages.append(_reading_choice(title, lines, keys[number, ""]))
        else:
            sets = _split_sets(items)
            for letter in "AB":
                set_lines = _paragraphs(sets[letter])
                set_title = f"{title} · {set_lines[0]}"
                key = keys[number, letter]
                if number == 4:
                    note = _text(_tidy_grammar("\n".join(key)), teacher_only=True)
                    pages.append(_page(set_title, [_text(_tidy_grammar("\n\n".join(set_lines[1:]))), note]))
                elif number == 5:
                    pages.append(_formation(set_title, lines[0], set_lines, key))
                else:
                    pages.append(_vocabulary(set_title, lines[0], set_lines, key))
    return pages


def _pairwork_page(section: int, items, doc, saver) -> TaskResult:
    title = SECTION_TITLES[section - 1]
    # The first two paragraphs repeat the lesson title and its level.
    first_two = 0
    body = []
    for item in items:
        if first_two < 2 and not isinstance(item, Table) and item.text.strip():
            first_two += 1
        else:
            body.append(item)
    blocks = _plain(body, doc, saver)
    if section == 3:
        survey = next(block for block in blocks if block.type == "table" and len(block.content["rows"]) == 6)
        survey.content["header"] = True
        # Role cards and the checklist are a shared template that always says "Zetland teenagers";
        # some units survey other people (young adults, students aged 15–16).
        task = next(block.content["text"] for block in blocks if block.type == "text")
        audience = re.search(r"survey conducted among (.+?) \(see the table", task)
        if audience and audience[1] != "Zetland teenagers":
            for block in blocks:
                text = block.content.get("text", "")
                if block is not blocks[0] and "Zetland teenagers" in text:
                    block.content["text"] = text.replace("Zetland teenagers", audience[1])
                    block.flags.append(f"Шаблон: «Zetland teenagers» → «{audience[1]}», как в условии.")
        blocks.append(
            Draft(
                "writing",
                {
                    "instruction": "Enter your pair’s final report.",
                    "prompt": "Write one report together using the task and survey data above.",
                    "min_words": 200,
                    "max_words": 250,
                    "exam_task": "ege_38",
                    "ai_feedback": False,
                },
            )
        )
    return _page(title, blocks)


def _tidy_grammar(text: str) -> str:
    """Drop doubled numbering ("1. 1. She…", "1. 1a. …") and doubled arrows ("→ →")."""
    text = re.sub(r"(?m)^(\d+)\. (?=\1[a-z]?\. )", "", text)
    return text.replace("→ → ", "→ ")


# British spellings in word-formation keys that also count in American form (ЕГЭ accepts both).
_ISE = re.compile(r"^(\w*?)is(e|es|ed|ing|ation|ations|er|ers)$")
_ISE_KEEP = re.compile(
    r"(improv|advert|superv|telev|rev|comprom|exerc|surpr|expert|enterpr|prom|cru|dev|disgu|desp|^w|^r|^pr|^prec|^conc)$"
)
_SPELLING = [
    (_ISE, lambda m: m[0] if _ISE_KEEP.search(m[1]) else f"{m[1]}iz{m[2]}"),
    (re.compile(r"ys(e|es|ed|ing)$"), r"yz\1"),
    (re.compile(r"(behavi|neighb|col|fav|hon|lab|hum|harb|rum|vap|flav|endeav|sav|arm|od|vig|rig|val|clam)our"),
     r"\1or"),
    (re.compile(r"(travel|cancel|label|model|fuel|counsel|marvel|signal|channel|level|jewel|quarrel|dial)l"
                r"(ing|ed|er|ers|or|ors)$"), r"\1\2"),
    (re.compile(r"(cent|theat|fib|lit|met|calib|somb)re(s?)$"), r"\1er\2"),
    (re.compile(r"(def|off|lic|pret)ence$"), r"\1ense"),
    (re.compile(r"programme(s?)$"), r"program\1"),
]


def with_spelling_variants(answers: list[str]) -> list[str]:
    result = list(answers)
    for answer in answers:
        variant = answer
        for pattern, replacement in _SPELLING:
            variant = pattern.sub(replacement, variant)
        if variant != answer and variant not in result:
            result.append(variant)
    return result


def page_code(title: str) -> str:
    """Short name of a page used by the fixes table: "2", "4A", "6B", "38", "pair", "debate"."""
    if title.startswith("Task 38"):
        return "38"
    if title.startswith("Task 4 — Speaking"):
        return "pair"
    if title.startswith("Speaking Debate"):
        return "debate"
    number = re.match(r"Task (\d) · ", title)
    version = re.search(r"· SET ([AB])\b", title)
    return number[1] + (version[1] if version else "")


def _map_strings(value, fn):
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [_map_strings(item, fn) for item in value]
    if isinstance(value, dict):
        return {key: _map_strings(item, fn) for key, item in value.items()}
    return value


def _apply_text_fix(fix: Fix, page: TaskResult) -> int:
    hits = 0

    def substitute(text: str) -> str:
        nonlocal hits
        if fix.regex:
            text, count = re.subn(fix.old, fix.new, text)
        else:
            count = text.count(fix.old)
            text = text.replace(fix.old, fix.new)
        hits += count
        return text

    for block in page.blocks:
        if fix.block and not block.content.get("text", "").startswith(fix.block):
            continue
        before = block.content
        block.content = _map_strings(block.content, substitute)
        if block.content != before:
            block.flags.append(fix.note)
    return hits


def apply_fixes(unit: int, lessons: list[tuple[str, list[TaskResult]]]) -> None:
    """Apply the proofreading fixes from advanced_fixes.py; a fix that finds nothing is an error."""
    pages = {page_code(page.title): page for _, lesson_pages in lessons for page in lesson_pages}
    for fix in TEXT_FIXES:
        if fix.unit == unit and not _apply_text_fix(fix, pages[fix.page]):
            raise ValueError(f"Fix for Task {fix.page} not found: {fix.old[:60]!r}")
    for (fix_unit, version, gap), (old, new, base, answers, note) in FORMATION_FIXES.items():
        if fix_unit != unit:
            continue
        block = next(b for b in pages["5" + version].blocks if b.type == "gap_fill")
        if old is not None:
            if old not in block.content["text"]:
                raise ValueError(f"Fix for Task 5{version} not found: {old!r}")
            block.content["text"] = block.content["text"].replace(old, new)
        block.content["bases"][gap] = base
        block.answer_key["gaps"][gap] = with_spelling_variants(answers)
        block.flags.append(note)
    for (fix_unit, version, gap), extra in FORMATION_EXTRA.items():
        if fix_unit == unit:
            block = next(b for b in pages["5" + version].blocks if b.type == "gap_fill")
            block.answer_key["gaps"][gap] += extra
            block.flags.append(f"№{gap}: принимается также {', '.join(extra)}.")
    for (fix_unit, version, gap), replacements in OPTION_FIXES.items():
        if fix_unit != unit:
            continue
        block = next(b for b in pages["6" + version].blocks if b.type == "choice")
        item = next(i for i in block.content["items"] if i["id"] == gap)
        correct = block.answer_key["items"][gap]
        for old, new in replacements.items():
            if old not in item["options"]:
                raise ValueError(f"Option fix for Task 6{version} gap {gap} not found: {old!r}")
            index = item["options"].index(old)
            if index in correct:
                raise ValueError(f"Option fix for Task 6{version} gap {gap} would replace the answer")
            item["options"][index] = new
        block.flags.append(
            f"Gap {gap}: тоже подходили "
            + ", ".join(f"«{old}» (→ «{new}»)" for old, new in replacements.items())
            + ". Варианты заменены, чтобы правильный ответ был один."
        )


def replace_photos(
    unit: int, lessons: list[tuple[str, list[TaskResult]]], photos: Path, saver: Callable[[bytes, str], str]
) -> None:
    """Swap Speaking Task 4 pictures that did not fit the task for photos from <folder>/photos."""
    wanted = {n: caption for (fix_unit, n), caption in PHOTO_REPLACEMENTS.items() if fix_unit == unit}
    if not wanted:
        return
    page = next(page for _, pages in lessons for page in pages if page_code(page.title) == "pair")
    images = [block for block in page.blocks if block.type == "image"]
    for number, caption in wanted.items():
        path = photos / f"u{unit:02d}_{number}.jpg"
        if not path.is_file():
            raise ValueError(f"Replacement photo missing: {path}")
        block = images[number - 1]
        block.flags.append(f"Фото «{block.content['caption']}» не подходило к заданию; новое: «{caption}».")
        block.content = {**block.content, "url": saver(path.read_bytes(), ".jpg"), "caption": caption}


def explain_options(unit: int, lessons: list[tuple[str, list[TaskResult]]]) -> None:
    """Task 6 (ЕГЭ 30–36): why each option is right or wrong, in the order the options are shown.

    Goes into the choice key's explanations: students see it after the check, teachers in the editor.
    Every gap must have a note for exactly its four options (advanced_explanations.py).
    """
    for _, pages in lessons:
        for page in pages:
            code = page_code(page.title)
            if not code.startswith("6"):
                continue
            block = next(b for b in page.blocks if b.type == "choice")
            key = block.answer_key
            for item in block.content["items"]:
                gap = f"{unit}{code[1]}{item['id']}"
                notes = EXPLANATIONS.get(gap)
                if notes is None or set(notes) != set(item["options"]):
                    raise ValueError(f"Task 6 gap {gap}: explanations do not match the options")
                right = key["items"][item["id"]]
                key.setdefault("explanations", {})[item["id"]] = " ".join(
                    f"{'✓' if i in right else '✗'} **{option}**: {notes[option].rstrip('.')}."
                    for i, option in enumerate(item["options"])
                )


def _seeded(unit: int, title: str) -> random.Random:
    digest = hashlib.sha256(f"ege-advanced|{unit}|{title}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def balance_answers(unit: int, lessons: list[tuple[str, list[TaskResult]]]) -> list[tuple[str, str, str]]:
    """Spread correct answers over the option positions (the DOCX keys sit mostly on option 1).

    Rule for EGE Advanced: in every choice set the correct options get positions 1–4 in equal
    shares (7 questions → 2+2+2+1, the short position varies) in a seeded order; the other
    options keep their order around it. Reading gap-fill fragments are re-lettered A–G in a
    seeded order, so the keys do not run alphabetically and the extra fragment is not always G.
    The seed is the unit and page title, so a re-import gives the same course.
    """
    report = []
    for _, pages in lessons:
        for page in pages:
            rng = _seeded(unit, page.title)
            for block in page.blocks:
                if block.type == "choice":
                    items, key = block.content["items"], block.answer_key["items"]
                    size = len(items[0]["options"])
                    start = rng.randrange(size)  # which positions get the extra share varies by page
                    targets = [(start + i) % size for i in range(len(items))]
                    rng.shuffle(targets)
                    before = "".join(str(key[item["id"]][0] + 1) for item in items)
                    for item, target in zip(items, targets, strict=True):
                        (correct,) = key[item["id"]]
                        options = item["options"]
                        others = options[:correct] + options[correct + 1 :]
                        item["options"] = others[:target] + [options[correct]] + others[target:]
                        key[item["id"]] = [target]
                    after = "".join(str(key[item["id"]][0] + 1) for item in items)
                    report.append((page.title, before, after))
                elif block.type == "matching" and page_code(page.title) == "2":
                    letters = [option["id"] for option in block.content["right"]]
                    order = letters[:]
                    rng.shuffle(order)
                    relabel = {old: new for new, old in zip(letters, order, strict=True)}
                    texts = {option["id"]: option["text"][3:] for option in block.content["right"]}
                    pairs = block.answer_key["pairs"]
                    before = "".join(pairs.values())
                    block.content["right"] = [
                        {"id": letter, "text": f"{letter}. {texts[old]}"}
                        for letter, old in zip(letters, order, strict=True)
                    ]
                    block.answer_key["pairs"] = {gap: relabel[old] for gap, old in pairs.items()}
                    report.append((page.title, before, "".join(block.answer_key["pairs"].values())))
    return report


def read_advanced(path: Path, saver: Callable[[bytes, str], str]) -> AdvancedUnit:
    match = UNIT_FILE.fullmatch(path.stem)
    if not match:
        raise ValueError(f"{path.name}: expected a file named Unit_<number>_<topic>.docx")
    number = int(match[1])
    doc = Document(path)
    try:
        sections = _split_sections(iter_block_items(doc))
        if set(sections) != set(range(6)):
            raise ValueError("Expected cover, four sections and a final answer key")
        cover = _paragraphs(sections[0])
        if cover[0] != f"UNIT {number}":
            raise ValueError("Cover and filename disagree on unit number")
        keys = _key_tables(sections[5])
        tasks = _split_tasks(sections[1])
        core = _core_pages(tasks, keys, doc, saver)
        lessons = [(SECTION_TITLES[0], core)]
        for section in (2, 3, 4):
            page = _pairwork_page(section, sections[section], doc, saver)
            lessons.append((page.title, [page]))
        apply_fixes(number, lessons)
        replace_photos(number, lessons, path.parent / "photos", saver)
        balance = balance_answers(number, lessons)
        explain_options(number, lessons)
        for _, pages in lessons:
            for page in pages:
                _page(page.title, page.blocks, page.source)  # validate again after the fixes
    except (ValueError, KeyError, AttributeError, IndexError, StopIteration) as error:
        raise ValueError(f"{path.name}: {error}") from error
    return AdvancedUnit(
        number, f"Unit {number}. {cover[1]}", hashlib.sha256(path.read_bytes()).hexdigest(), lessons, balance
    )

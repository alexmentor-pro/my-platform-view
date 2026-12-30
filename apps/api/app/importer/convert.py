"""Stage 4.2 — one extracted TASK → platform blocks (rules, no AI).

Input: a task from `extract.py` ({num, title, elements: [...]}).
Output: blocks ready for `validate_block`, each with `flags` — reasons the
teacher should look at it on the review screen. Nothing from the source is
dropped: what the rules cannot turn into an interactive task stays as text
(keys and "Suggested answers" as teacher-only notes).

Patterns handled (from the EGE course "UNITS WITH KEYS"):
  * underlined words inside sentences → gap_fill (answers written in the text);
  * numbered items with a blank (tab / ____ / …) + a following "Keys:" list
    or line → gap_fill;
  * numbered question list with option lists in between + "Keys: 1b 2c …"
    → choice (A/B/C/D);
  * numbered statements + key "1. True 2. False …" → choice (TF/NG);
  * "Write 100–140 words" tasks → writing (sample = "Suggested answers");
  * teacher notes, tables, pictures, video links.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.content.blocks import BlockError, validate_block

RE_INLINE_KEY = re.compile(r"(?i)^(keys?|answers?)\s*[:.]\s*(\S.*)$")
RE_SUGGESTED = re.compile(r"(?i)^suggested answers?")
RE_BLANK = re.compile(r"\t+|_{2,}|…{1,}|\.{4,}")
RE_WORDS = re.compile(r"(?i)write\s+(\d+)\s*[-–—]\s*(\d+)\s+words")
RE_KEY_PAIR = re.compile(r"(\d+)\s*[.):\-]?\s*([^\d,;]+)")
RE_YT = re.compile(r"https?://(?:www\.)?(?:youtu\.be/|youtube\.com/)\S+")
TF_WORDS = {
    "true": 0,
    "t": 0,
    "false": 1,
    "f": 1,
    "not given": 2,
    "not stated": 2,
    "ng": 2,
    "ns": 2,
}
TFNG = ["True", "False", "Not Given"]


@dataclass
class Draft:
    type: str
    content: dict
    answer_key: dict = field(default_factory=dict)
    flags: list[str] = field(default_factory=list)


@dataclass
class TaskResult:
    title: str
    blocks: list[Draft]
    source: list[str]  # the task as plain lines, for the review screen


# ── helpers ──────────────────────────────────────────────────────────────


def _is_list(e: dict) -> bool:
    return e.get("type") == "p" and "list" in e


def _roles(e: dict) -> list[str]:
    return e.get("roles", []) + ([e["role"]] if e.get("role") else [])


def _underline_share(e: dict) -> float:
    runs = e.get("runs") or []
    total = sum(len(r["t"].strip()) for r in runs) or 1
    under = sum(len(r["t"].strip()) for r in runs if "u" in r["m"])
    return under / total


def gap_source_from_runs(e: dict) -> str | None:
    """Sentence with underlined words → "text {answer} text" (or None)."""
    runs = e.get("runs")
    if not runs or _underline_share(e) > 0.6 or e.get("urls"):
        return None
    out, buf, has = [], "", False
    for r in runs:
        if "u" in r["m"] and r["t"].strip():
            buf += r["t"]
            continue
        if buf:
            lead = buf[: len(buf) - len(buf.lstrip())]
            trail = buf[len(buf.rstrip()) :]
            out.append(f"{lead}{{{buf.strip()}}}{trail}")
            buf, has = "", True
        out.append(r["t"])
    if buf:
        out.append(f"{{{buf.strip()}}}")
        has = True
    text = "".join(out).strip()
    return text if has else None


def parse_key_line(text: str) -> list[tuple[int, str]]:
    return [(int(n), a.strip(" .")) for n, a in RE_KEY_PAIR.findall(text) if a.strip(" .")]


def looks_like_word_list(text: str) -> list[str] | None:
    """'Urban/suburban/rural' or 'sanctuaries\\tdense\\tissues' → words."""
    if len(text) > 200 or text.endswith((".", "?", ":")):
        return None
    parts = [p.strip() for p in re.split(r"\s*/\s*|\t+|\s*,\s*|\s{3,}", text) if p.strip()]
    if len(parts) >= 3 and all(len(p.split()) <= 3 for p in parts):
        return parts
    return None


def letter_index(a: str) -> int | None:
    a = a.strip().lower()
    if len(a) == 1 and "a" <= a <= "h":
        return ord(a) - ord("a")
    if a.isdigit() and 1 <= int(a) <= 8:
        return int(a) - 1
    return None


def _text(lines: list[str]) -> str:
    return "\n".join(lines).strip()


# ── main ─────────────────────────────────────────────────────────────────


def convert_task(task: dict, media_url=lambda name: name) -> TaskResult:
    els = task.get("elements", [])
    title = (f"TASK {task['num']}. " if task.get("num") not in (None, "0") else "") + (
        task.get("title") or ""
    )
    title = title.strip() or "Вступление"
    blocks: list[Draft] = []
    source: list[str] = []
    text_buf: list[str] = []
    note_buf: list[str] = []
    gap_buf: list[str] = []  # gap_fill sources from underlined sentences
    gap_bank: list[str] = []
    pending_list: list[dict] = []  # consecutive numbered items, waiting for a key
    pending_at: int | None = None  # where the pending list sits in `blocks`
    early_key: list[tuple[int, str]] = []  # "KEYS: 1C, 2D …" that came before the questions
    list_notes: list[str] = []  # explanations between numbered items → teacher note

    def flush_text():
        if text_buf:
            blocks.append(Draft("text", {"text": _text(text_buf)}))
            text_buf.clear()

    def flush_notes():
        if note_buf:
            blocks.append(Draft("text", {"text": _text(note_buf), "teacher_only": True}))
            note_buf.clear()

    def flush_gaps():
        nonlocal gap_bank
        if gap_buf:
            src = "\n".join(f"{i + 1}. {s}" if len(gap_buf) > 1 else s for i, s in enumerate(gap_buf))
            blocks.append(_gap_block(src, gap_bank, flags=[]))
            gap_buf.clear()
            gap_bank = []

    def park_list():
        """Numbered items seen; keep them as a placeholder until we know
        whether a key follows."""
        nonlocal pending_at
        if pending_list and pending_at is None:
            blocks.append(Draft("_pending", {}))
            pending_at = len(blocks) - 1

    def resolve_list(key: list[tuple[int, str]] | list[str] | None):
        nonlocal pending_at, early_key
        if pending_at is None:
            return False
        if key is None and early_key:
            key, early_key = early_key, []
        items = list(pending_list)
        made = _from_list(items, key) if key else None
        blocks[pending_at] = made or Draft(
            "text",
            {"text": _text([f"{i + 1}. {e['text']}" for i, e in enumerate(items)])},
            flags=["Список без ключа — оставлен текстом"]
            if key is None
            else ["Ключ не удалось сопоставить с пунктами"],
        )
        pending_list.clear()
        pending_at = None
        if list_notes:
            notes = _text([f"- {n}" for n in list_notes])
            blocks.append(Draft("text", {"text": f"Пояснения к ответам:\n{notes}", "teacher_only": True}))
            list_notes.clear()
        return made is not None

    i = 0
    while i < len(els):
        e = els[i]
        roles = _roles(e)
        t = e.get("text", "")
        if e.get("type") == "table":
            source.append(
                " | ".join(" / ".join(r) for r in e["rows"][:2]) + (" …" if len(e["rows"]) > 2 else "")
            )
        elif t:
            source.append(("• " if _is_list(e) else "") + t)

        # ── keys ───────────────────────────────────────────────────────
        if "key_header" in roles:
            header = t
            key_items: list[str] = []
            j = i + 1
            while j < len(els) and ("key" in _roles(els[j])):
                ke = els[j]
                if ke.get("type") == "table":
                    key_items.extend(c for row in ke["rows"] for c in row if c)
                else:
                    key_items.append(ke["text"])
                    source.append("  " + ke["text"])
                j += 1
            flush_text()
            flush_gaps()
            if RE_SUGGESTED.match(header):
                if not _attach_sample(blocks, key_items):
                    note_buf.append("Suggested answers:\n" + _text([f"- {k}" for k in key_items]))
                    flush_notes()
                resolve_list(None) if pending_at is not None else None
            else:
                numbered = [p for k in key_items for p in parse_key_line(k)] if len(key_items) == 1 else None
                ok = resolve_list(numbered or key_items) if pending_at is not None else False
                if not ok:
                    note_buf.append("Ключи:\n" + _text([f"- {k}" for k in key_items]))
                    flush_notes()
                    if not ok and key_items:
                        blocks[-1].flags.append(
                            "Ключ оставлен заметкой для учителя — задание не интерактивное"
                        )
            i = j
            continue

        m = RE_INLINE_KEY.match(t) if e.get("type") == "p" else None
        if m:
            flush_text()
            flush_gaps()
            pairs = parse_key_line(m.group(2))
            nxt = next((x for x in els[i + 1 :] if x.get("text") or x.get("type") == "table"), None)
            if pending_at is None and pairs and nxt is not None and (_is_list(nxt) or nxt.get("type") == "p"):
                early_key = pairs  # questions follow
                note_buf.append(f"Ключи: {m.group(2)}")
                flush_notes()
                i += 1
                continue
            ok = resolve_list(pairs) if pending_at is not None and pairs else False
            if not ok:
                note_buf.append(f"Ключи: {m.group(2)}")
                flush_notes()
                blocks[-1].flags.append("Ключ оставлен заметкой для учителя — задание не интерактивное")
            i += 1
            continue

        # ── teacher notes ──────────────────────────────────────────────
        if "teacher_note" in roles and e.get("type") == "p":
            flush_text()
            flush_gaps()
            note_buf.append(t)
            i += 1
            continue
        flush_notes()

        # ── pictures / tables ──────────────────────────────────────────
        if e.get("images"):
            flush_text()
            flush_gaps()
            if t:
                text_buf.append(t)
                flush_text()
            for name in e["images"]:
                blocks.append(Draft("image", {"url": media_url(name), "caption": ""}))
            i += 1
            continue
        if e.get("type") == "table":
            flush_text()
            flush_gaps()
            rows = [[c for c in r] for r in e["rows"]]
            width = max(len(r) for r in rows)
            rows = [r + [""] * (width - len(r)) for r in rows]
            d = Draft("table", {"rows": rows, "header": False, "caption": ""})
            if pending_at is None and _looks_like_answer_grid(rows):
                d.flags.append("Похоже на таблицу ответов — проверьте, не ключ ли это")
            blocks.append(d)
            i += 1
            continue

        # ── underlined answers inside sentences → gaps ─────────────────
        gsrc = gap_source_from_runs(e)
        if gsrc:
            if not gap_buf and text_buf:
                bank = looks_like_word_list(text_buf[-1])
                if bank:
                    text_buf.pop()
                    gap_bank = bank
            flush_text()
            gap_buf.append(gsrc)
            i += 1
            continue
        flush_gaps()

        # ── numbered items (questions / options / statements) ──────────
        if _is_list(e):
            flush_text()
            pending_list.append(e)
            park_list()
            i += 1
            continue
        if pending_at is not None:
            if t and _list_resumes(els, i) and (early_key or len(pending_list) >= 2):
                list_notes.append(t)  # e.g. "Option A - ..." between questions
                i += 1
                continue
            if t and len(t) < 40 and not t.endswith(":"):
                # the last item wrapped onto a new paragraph ("damaged.")
                pending_list[-1] = {**pending_list[-1], "text": pending_list[-1]["text"] + " " + t}
                i += 1
                continue
            # a plain paragraph after the list: no key came → leave as text
            resolve_list(None)

        # ── plain text, links ──────────────────────────────────────────
        yt = RE_YT.search(t)
        if yt and len(t) < len(yt.group(0)) + 40:
            flush_text()
            blocks.append(Draft("video", {"url": yt.group(0), "caption": t.replace(yt.group(0), "").strip()}))
        elif t:
            text_buf.append(t)
        i += 1

    flush_text()
    flush_gaps()
    flush_notes()
    if pending_at is not None:
        resolve_list(None)

    blocks = _maybe_writing(task, blocks)
    return TaskResult(
        title=title[:200], blocks=[_validated(b) for b in blocks if b.type != "_pending"], source=source
    )


def _list_resumes(els: list[dict], i: int, max_gap: int = 3) -> bool:
    """True if numbered items continue after at most `max_gap` plain paragraphs."""
    gap = 0
    for x in els[i + 1 :]:
        if not x.get("text") and x.get("type") != "table":
            continue
        if _is_list(x):
            return True
        if x.get("type") == "table" or x.get("roles") or RE_INLINE_KEY.match(x.get("text", "")):
            return False
        gap += 1
        if gap > max_gap:
            return False
    return False


# ── builders ─────────────────────────────────────────────────────────────


def _gap_block(src: str, bank: list[str], flags: list[str]) -> Draft:
    from app.content.blocks import GAP_RE  # noqa: F401  (documented format)

    n = 0
    gaps: dict[str, list[str]] = {}

    def sub(m):
        nonlocal n
        n += 1
        gaps[str(n)] = [a.strip() for a in m.group(1).split("|") if a.strip()]
        return f"[[{n}]]"

    text = re.sub(r"\{([^{}]+)\}", sub, src)
    return Draft(
        "gap_fill",
        {"instruction": "", "text": text, "mode": "input", "bank": bank, "bases": {}},
        {"gaps": gaps},
        flags=list(flags),
    )


def _from_list(items: list[dict], key) -> Draft | None:
    """Numbered items + key → choice / TF / gap_fill, or None."""
    texts = [e["text"] for e in items]
    if key and isinstance(key[0], tuple):
        by_num = dict(key)
        answers = [a for _, a in sorted(key)]
    else:
        answers = [str(a).strip() for a in key]
        by_num = {n: a for n, a in enumerate(answers, start=1)}

    # 1) questions with option lists between them
    num_ids = [e["list"].get("num_id") for e in items]
    qid = num_ids[0]
    if num_ids.count(qid) >= 2 and len(set(num_ids)) >= 2 and num_ids.count(qid) < len(num_ids):
        qs: list[dict] = []
        for e, nid in zip(items, num_ids, strict=True):
            if nid == qid:
                qs.append({"prompt": e["text"], "options": []})
            elif qs:
                qs[-1]["options"].append(e["text"])
        if all(n in by_num for n in range(1, len(qs) + 1)) and all(len(q["options"]) >= 2 for q in qs):
            ch_items, k = [], {}
            for n, q in enumerate(qs, start=1):
                a = by_num[n]
                idx = letter_index(a.split()[0] if a else "")
                if idx is None or idx >= len(q["options"]):
                    return None
                ch_items.append({"id": f"q{n}", "prompt": q["prompt"], "options": q["options"]})
                k[f"q{n}"] = [idx]
            return Draft(
                "choice",
                {"instruction": "", "variant": "mc", "multiple": False, "items": ch_items},
                {"items": k},
            )

    # 2) statements + True/False/Not Given key
    if len(texts) == len(answers) and all(a.lower().split(".")[0].strip() in TF_WORDS for a in answers):
        ch_items = [{"id": f"q{n}", "prompt": tx, "options": TFNG} for n, tx in enumerate(texts, start=1)]
        k = {f"q{n}": [TF_WORDS[a.lower().split(".")[0].strip()]] for n, a in enumerate(answers, start=1)}
        return Draft(
            "choice",
            {"instruction": "", "variant": "tfng", "multiple": False, "items": ch_items},
            {"items": k},
        )

    # 3) sentences with a blank + one answer each
    if len(texts) == len(answers) and all(RE_BLANK.search(tx) for tx in texts):
        src = "\n".join(
            f"{n}. " + RE_BLANK.sub(lambda _m, a=a: f" {{{a}}} ", tx, count=1).strip()
            for n, (tx, a) in enumerate(zip(texts, answers, strict=True), start=1)
        )
        return _gap_block(re.sub(r" {2,}", " ", src), [], flags=[])
    return None


def _looks_like_answer_grid(rows: list[list[str]]) -> bool:
    if len(rows) != 2:
        return False
    top, bottom = rows
    return all(len(c) <= 2 for c in top + bottom) and any(c.isdigit() for c in bottom)


def _attach_sample(blocks: list[Draft], lines: list[str]) -> bool:
    for b in reversed(blocks):
        if b.type == "writing":
            b.answer_key["sample"] = _text(lines)
            return True
    return False


def _maybe_writing(task: dict, blocks: list[Draft]) -> list[Draft]:
    """'Write 100–140 words' → a writing block (prompt = the task text)."""
    whole = " ".join(e.get("text", "") for e in task.get("elements", []))
    m = RE_WORDS.search(whole) or RE_WORDS.search(task.get("title") or "")
    if not m or any(b.type in ("gap_fill", "choice", "writing") for b in blocks):
        return blocks
    prompt_parts = [
        b.content["text"] for b in blocks if b.type == "text" and not b.content.get("teacher_only")
    ]
    rest = [b for b in blocks if not (b.type == "text" and not b.content.get("teacher_only"))]
    sample = ""
    for b in rest:
        if b.type == "text" and b.content.get("teacher_only") and b.content["text"].startswith("Suggested"):
            sample = b.content["text"].split("\n", 1)[-1]
    title = (task.get("title") or "").lower()
    exam = (
        "ege_38"
        if ("essay" in title or "38" in title)
        else "ege_37"
        if ("email" in title or "37" in title)
        else None
    )
    w = Draft(
        "writing",
        {
            "instruction": "",
            "prompt": "\n\n".join(prompt_parts) or task.get("title", ""),
            "min_words": int(m.group(1)),
            "max_words": int(m.group(2)),
            "exam_task": exam,
        },
        {"sample": sample},
    )
    return [w] + rest


def _validated(d: Draft) -> Draft:
    """Run the platform validation; if it fails, keep the content as text
    with a flag instead of losing it."""
    try:
        d.content, d.answer_key = validate_block(d.type, d.content, d.answer_key)
        return d
    except BlockError as err:
        dump = d.content.get("text") or d.content.get("prompt") or str(d.content)[:2000]
        return Draft(
            "text",
            {"text": str(dump)[:20000], "teacher_only": False},
            flags=d.flags + [f"Не удалось сделать задание ({d.type}): {err}"],
        )


def summarize(results: list[TaskResult]) -> dict[str, Any]:
    from collections import Counter

    c = Counter(b.type for r in results for b in r.blocks)
    flagged = sum(1 for r in results for b in r.blocks if b.flags)
    return {"blocks": sum(c.values()), "by_type": dict(c), "flagged": flagged}

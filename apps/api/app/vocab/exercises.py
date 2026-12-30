"""Practice rounds over a student's words: exercises, checking, schedule updates.

Every exercise is stored in a lesson-block shape (app/content/blocks.py) so the
web app shows it with the usual block views and closed answers are graded by
`blocks.grade`. An item:
  {id, kind, tier, type, content, answer_key, words: {sub-item id: StudentWord id}, open?, model?}

Quick round (no AI): cards for new words, «слово — перевод», choosing the
meaning, a gap in the word's example sentence, typing the English word.
AI round: the same easy part for stage 0–1 words plus exercises Claude writes for
this student's words at stage 2+ (gap / choice / collocation / text with gaps for
recall; word formation / translation / own sentence / paraphrase to produce).
Open answers are checked by AI in one request when the round is finished.
"""

from __future__ import annotations

import random
import re
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.ai import AiError, claude
from app.content.blocks import BlockError, grade, norm, validate_block
from app.core.config import get_settings
from app.feedback.address import address_line
from app.models import StudentWord, VocabSession, VocabWord
from app.vocab import srs
from app.vocab.service import introduce_new, student_exam

MAX_WORDS = 12
MIN_AI_WORDS = 4
MAX_OPEN = 5  # own sentences / translations per round: enough writing for one sitting
MATCH_SIZE = 6

LABELS = {
    "cards": "Карточки",
    "match": "Слово — перевод",
    "meaning": "Выберите перевод",
    "gap_hint": "Вставьте слово",
    "type_en": "Как это по-английски?",
    "gap": "Вставьте слово",
    "choice": "Выберите слово",
    "collocation": "Сочетания слов",
    "cloze": "Текст с пропусками",
    "word_formation": "Образуйте слово",
    "translate": "Переведите на английский",
    "sentence": "Своё предложение",
    "paraphrase": "Перефразируйте",
}
TIER = {
    "match": "recognize",
    "meaning": "recognize",
    "gap_hint": "recall",
    "type_en": "recall",
    "gap": "recall",
    "choice": "recall",
    "collocation": "recall",
    "cloze": "recall",
    "word_formation": "produce",
    "translate": "produce",
    "sentence": "produce",
    "paraphrase": "produce",
}
OPEN_KINDS = ("translate", "sentence", "paraphrase")
_PLACEHOLDER = re.compile(r"\b(sb|sth|smb|smth|someone|something|one's|somebody)\b", re.I)


# ── choosing the words ───────────────────────────────────────────────────


async def pick_words(db, student_id: int, now: datetime, *, with_extra: bool):
    """Due words (oldest first), then — for an AI round with too few — the weakest others."""
    await introduce_new(db, student_id, now)
    rows = await db.execute(
        select(StudentWord, VocabWord)
        .join(VocabWord, VocabWord.id == StudentWord.word_id)
        .where(
            StudentWord.student_id == student_id,
            StudentWord.status.in_(("learning", "check", "learned")),
            VocabWord.state == "ready",
        )
    )
    alive = [(sw, w) for sw, w in rows]
    due = [x for x in alive if srs.is_due(x[0], now)]
    due.sort(key=lambda x: (x[0].status != "check", srs.aware(x[0].due_at), x[0].stage, x[0].id))
    scheduled = due[:MAX_WORDS]
    extra: list = []
    if with_extra and len(scheduled) < MIN_AI_WORDS + 2:
        rest = [x for x in alive if x not in scheduled and x[0].status != "learned"]
        rest.sort(key=lambda x: (-(x[0].lapses or 0), x[0].stage, srs.aware(x[0].reviewed_at) or now))
        extra = rest[: MIN_AI_WORDS + 2 - len(scheduled)]
    return scheduled, extra


async def distractor_pool(db, exclude: set[int], n: int = 40) -> list[VocabWord]:
    rows = await db.execute(
        select(VocabWord)
        .where(VocabWord.state == "ready", VocabWord.translation != "", VocabWord.id.not_in(exclude or {0}))
        .order_by(func.random())
        .limit(n)
    )
    return list(rows.scalars())


# ── building blocks by code ──────────────────────────────────────────────


def _item(kind: str, btype: str, content: dict, key: dict | None, words: dict, **extra) -> dict | None:
    try:
        content, key = validate_block(btype, content, key)
    except BlockError:
        return None
    return {
        "kind": kind,
        "tier": TIER.get(kind, "recognize"),
        "type": btype,
        "content": content,
        "answer_key": key,
        "words": words,
        **extra,
    }


def _bare(term: str) -> str:
    t = term.strip()
    return t[3:] if t.lower().startswith("to ") and len(t) > 4 else t


def gap_in_example(term: str, example: str) -> tuple[str, str] | None:
    """The example with the word (or a simple inflected form) cut out: (text with [[g]], form)."""
    t = _bare(term)
    if not example or _PLACEHOLDER.search(t) or len(t) < 2:
        return None
    parts = t.split()
    first = re.escape(parts[0])
    if len(parts[0]) > 3 and parts[0].endswith("e"):
        first = re.escape(parts[0][:-1]) + r"e?"
    if len(parts[0]) > 3 and parts[0].endswith("y"):
        first = re.escape(parts[0][:-1]) + r"(?:y|ie|i)"
    pat = first + r"(?:s|es|d|ed|ing|n|en)?" + "".join(r"\s+" + re.escape(p) for p in parts[1:])
    m = re.search(r"(?<![\w'])(" + pat + r")(?![\w'])", example, re.I)
    if not m:
        return None
    return example[: m.start()] + "[[g]]" + example[m.end() :], m.group(1)


def warmup(words: list[tuple[StudentWord, VocabWord]]) -> dict | None:
    if not words:
        return None
    cards = [
        {
            "id": f"w{sw.id}",
            "front": w.term,
            "back": " — ".join(x for x in (w.translation, w.definition) if x),
            "example": w.example,
        }
        for sw, w in words
    ]
    return _item(
        "cards",
        "cards",
        {"instruction": "Переверните карточки и вспомните слова.", "cards": cards, "shuffle": False},
        None,
        {},
    )


def easy_items(words, pool: list[VocabWord], rng: random.Random, quick: bool) -> list[dict]:
    """Recognition for stage 0–1; for a quick round also recall (gap / typing) for the rest."""
    recog = [x for x in words if srs.tier_for(x[0].status, x[0].stage) == "recognize"]
    recall = [x for x in words if x not in recog] if quick else []
    out: list[dict] = []

    # «слово — перевод» for groups of several new words, choosing the meaning for the others
    rng.shuffle(recog)
    groups, singles = [], recog
    if len(recog) >= 4:
        groups = [recog[i : i + MATCH_SIZE] for i in range(0, len(recog), MATCH_SIZE)]
        if len(groups[-1]) < 3:
            singles = groups.pop()
        else:
            singles = []
    for g in groups:
        # right-side ids say nothing about the answer: numbered in a shuffled order
        order = list(range(len(g)))
        rng.shuffle(order)
        rid = {i: f"r{n + 1}" for n, i in enumerate(order)}
        it = _item(
            "match",
            "matching",
            {
                "instruction": "Соедините слово и перевод.",
                "left": [{"id": f"w{sw.id}", "text": w.term} for sw, w in g],
                "right": [{"id": rid[i], "text": g[i][1].translation} for i in order],
            },
            {"pairs": {f"w{sw.id}": rid[i] for i, (sw, _) in enumerate(g)}},
            {f"w{sw.id}": sw.id for sw, _ in g},
        )
        if it:
            out.append(it)
    if singles:
        qs, key, words_map = [], {}, {}
        others = [w for _, w in words] + pool
        for sw, w in singles:
            to_ru = sw.stage == 0
            correct = w.translation if to_ru else w.term
            cand = list(
                dict.fromkeys(
                    (o.translation if to_ru else o.term)
                    for o in others
                    if o.id != w.id and (o.translation if to_ru else o.term)
                )
            )
            cand = [c for c in cand if norm(c) != norm(correct)]
            if len(cand) < 2:
                continue
            opts = rng.sample(cand, min(3, len(cand))) + [correct]
            rng.shuffle(opts)
            qid = f"w{sw.id}"
            prompt = f"«{w.term}» — это…" if to_ru else f"Как по-английски «{w.translation}»?"
            qs.append({"id": qid, "prompt": prompt, "options": opts})
            key[qid] = [opts.index(correct)]
            words_map[qid] = sw.id
        if qs:
            it = _item(
                "meaning",
                "choice",
                {"instruction": "Выберите правильный вариант.", "items": qs},
                {"items": key},
                words_map,
            )
            if it:
                out.append(it)

    # recall without AI: the word's own example with a gap, or type the English word
    gaps, typed = [], []
    for sw, w in recall:
        g = gap_in_example(w.term, w.example)
        (gaps if g else typed).append((sw, w, g))
    rng.shuffle(gaps)
    for sw, w, g in gaps:
        text, form = g
        it = _item(
            "gap_hint",
            "gap_fill",
            {
                "instruction": "Вставьте слово. В скобках — подсказка-перевод.",
                "text": text,
                "bases": {"g": w.translation[:60]},
            },
            {"gaps": {"g": list(dict.fromkeys([form, w.term]))}},
            {"g": sw.id},
        )
        if it:
            out.append(it)
    if typed:
        it = _item(
            "type_en",
            "short_answer",
            {
                "instruction": "Напишите слово или выражение по-английски.",
                "items": [{"id": f"w{sw.id}", "prompt": w.translation} for sw, w, _ in typed],
            },
            {"items": {f"w{sw.id}": list(dict.fromkeys([w.term, _bare(w.term)])) for sw, w, _ in typed}},
            {f"w{sw.id}": sw.id for sw, _, _ in typed},
        )
        if it:
            out.append(it)
    return out


def number(items: list[dict]) -> list[dict]:
    for i, it in enumerate(items, 1):
        it["id"] = f"i{i}"
    return items


async def build_quick(db, student_id: int, now: datetime, rng: random.Random) -> tuple[list, list[dict]]:
    scheduled, _ = await pick_words(db, student_id, now, with_extra=False)
    if not scheduled:
        return [], []
    fresh = [
        x for x in scheduled if x[0].stage == 0 and x[0].reviewed_at is None and x[0].status == "learning"
    ]
    pool = await distractor_pool(db, {w.id for _, w in scheduled})
    items = [warmup(fresh)] + easy_items(scheduled, pool, rng, quick=True)
    return scheduled, number([x for x in items if x])


# ── AI exercises ─────────────────────────────────────────────────────────

_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


GEN_SCHEMA = _obj(
    {
        "exercises": {
            "type": "array",
            "items": _obj(
                {
                    "task": {"type": "integer"},
                    "prompt": _STR,
                    "options": _STRS,
                    "answers": _STRS,
                    "accepted": _STRS,
                    "base": _STR,
                    "model_answer": _STR,
                }
            ),
        }
    }
)

GEN_SYSTEM = """You write short personal vocabulary exercises for one Russian teenager (14–17) who is learning English for {exam}. Every task practises the student's own words (from their personal dictionary) in the meaning given.

General rules:
- Write exactly one exercise per task, in the same order; `task` = the task number.
- Natural modern English at B1–B2 level, sentences of 8–20 words, about things teenagers care about (school, friends, hobbies, sport, travel, technology, the environment, future plans){topics}.
- The most important rule: a gap must have ONE correct answer. Make the context rule out synonyms and the student's other words. Never write a sentence where two options would both be acceptable.
- Use the target word in the meaning given (translation / definition). A gap may need an inflected form (past tense, plural, -ing); put that exact form in `answers`.
- Mark every gap with three underscores: ___
- Fill every field; use "" or [] for fields the kind does not use.

Kinds:
- gap: one sentence with one ___ for the target word. answers = [the exact form that fits]; accepted = other fully correct forms or spellings (usually []).
- choice: ЕГЭ tasks 30–36 style: one sentence with one ___ and options = 4 words or phrases of the same part of speech that are close in meaning or form (say/tell/speak/talk, affect/effect, rise/raise, lie/lay), only the target fits. answers = [the correct option, written exactly as in options].
- collocation: tests what the word goes with: one sentence with one ___ and 4 options where only one makes a correct collocation or pattern with the target word (e.g. ___ a decision: make / do / take / get). The target word itself stays in the sentence or is the answer. answers = [the correct option].
- cloze: one short coherent text (50–110 words) with one ___ for each target word of the task, gaps in the same order as the words are listed. answers = the exact forms, in gap order.
- word_formation: ЕГЭ tasks 25–29 style: one sentence with one ___; base = a different word of the same family written in CAPITALS (e.g. base APPEAR → answer disappearance). answers = [the derived form]. Use only real forms of the word family.
- translate: prompt = a Russian sentence (8–16 words) whose natural translation needs the target word; model_answer = a natural English translation that uses it.
- sentence: prompt = a short personal task in Russian, e.g. «Напишите 1–2 предложения о своих выходных, используя слово „destination“»; model_answer = a sample answer.
- paraphrase: IELTS style: prompt = "Rewrite the sentence using “WORD”: <a sentence with the same meaning that does not contain the word>"; model_answer = the rewritten sentence."""


def plan_tasks(words, exam: str, rng: random.Random) -> list[dict]:
    """Which kind of exercise each word gets (code decides: variety and cost stay predictable)."""
    recall = [x for x in words if srs.tier_for(x[0].status, x[0].stage) == "recall"]
    produce = [x for x in words if srs.tier_for(x[0].status, x[0].stage) == "produce"]
    rng.shuffle(recall)
    rng.shuffle(produce)
    tasks: list[dict] = []
    if len(recall) >= 3:
        tasks.append({"kind": "cloze", "words": recall[:5]})
        recall = recall[5:]
    cycle = ["choice", "gap", "collocation"] if exam == "ege" else ["gap", "collocation", "choice"]
    for i, x in enumerate(recall):
        tasks.append({"kind": cycle[i % len(cycle)], "words": [x]})
    open_cycle = ["translate", "sentence"] if exam == "ege" else ["paraphrase", "sentence", "translate"]
    n_open = 0
    for x in produce:
        w = x[1]
        family = [f for f in w.forms or [] if norm(f) != norm(w.term)]
        if exam == "ege" and family and " " not in w.term.strip() and (n_open >= 2 or rng.random() < 0.4):
            tasks.append({"kind": "word_formation", "words": [x]})
        elif n_open < MAX_OPEN:
            tasks.append({"kind": open_cycle[n_open % len(open_cycle)], "words": [x]})
            n_open += 1
        else:
            tasks.append({"kind": "gap", "words": [x]})
    return tasks


def _word_line(sw: StudentWord, w: VocabWord) -> str:
    bits = [f"«{w.term}»"]
    if w.pos:
        bits.append(f"({w.pos})")
    if w.translation:
        bits.append(f"— {w.translation}")
    if w.definition:
        bits.append(f"; definition: {w.definition}")
    if w.forms:
        bits.append(f"; word family: {', '.join(w.forms)}")
    if w.collocations:
        bits.append(f"; collocations/patterns: {'; '.join(w.collocations)}")
    if sw.note:
        bits.append(f"; student's note: {sw.note}")
    return " ".join(bits)


def task_text(tasks: list[dict], exam: str) -> str:
    lines = [f"Exam: {'ЕГЭ (Russian state exam)' if exam == 'ege' else 'IELTS'}.", "Tasks:"]
    for n, t in enumerate(tasks, 1):
        if len(t["words"]) == 1:
            lines.append(f"{n}. kind={t['kind']}; word: {_word_line(*t['words'][0])}")
        else:
            lines.append(f"{n}. kind={t['kind']}; words (in gap order):")
            lines += [f"   {chr(97 + i)}) {_word_line(*x)}" for i, x in enumerate(t["words"])]
    return "\n".join(lines)


def _demo_exercises(tasks: list[dict]) -> dict:
    out = []
    for n, t in enumerate(tasks, 1):
        w = t["words"][0][1]
        ex = {
            "task": n,
            "prompt": "",
            "options": [],
            "answers": [],
            "accepted": [],
            "base": "",
            "model_answer": "",
        }
        if t["kind"] == "cloze":
            ex["prompt"] = " ".join(f"Demo sentence {i + 1}: ___ ." for i in range(len(t["words"])))
            ex["answers"] = [x[1].term for x in t["words"]]
        elif t["kind"] in ("choice", "collocation"):
            ex["prompt"] = "Demo: choose ___ here."
            ex["options"] = [w.term, "demo one", "demo two", "demo three"]
            ex["answers"] = [w.term]
        elif t["kind"] in ("gap", "word_formation"):
            ex["prompt"] = "Demo: the word is ___ here."
            ex["answers"] = [w.term]
            ex["base"] = w.term.upper() if t["kind"] == "word_formation" else ""
        else:
            ex["prompt"] = f"Демо: напишите предложение со словом «{w.term}»."
            ex["model_answer"] = f"This is a demo sentence with {w.term}."
        out.append(ex)
    return {"exercises": out}


def _gapify(prompt: str, ids: list[str]) -> str | None:
    parts = re.split(r"_{3,}", prompt)
    if len(parts) != len(ids) + 1:
        return None
    text = parts[0]
    for gid, rest in zip(ids, parts[1:], strict=True):
        text += f"[[{gid}]]" + rest
    return text


def _same_root(x: str, y: str) -> bool:
    if x == y:
        return True
    k = max(3, min(len(y), 5) - 1)  # check → checked, layover → layovers, apply → applied
    return len(x) >= 3 and x[:k] == y[:k]


def _close_enough(answer: str, w: VocabWord) -> bool:
    """A cloze answer belongs to the word: same number of words, each with the same root
    as the term (or as a form of its word family)."""
    a = norm(answer).split()
    for cand in [_bare(w.term), *(w.forms or [])]:
        c = norm(cand).split()
        if c and len(a) == len(c) and all(_same_root(x, y) for x, y in zip(a, c, strict=True)):
            return True
    return False


def to_item(t: dict, ex: dict, rng: random.Random, all_words: list) -> dict | None:
    """Model output → a validated block item, or None (dropped)."""
    kind = t["kind"]
    words = t["words"]
    sw, w = words[0]
    prompt = str(ex.get("prompt") or "").strip()
    answers = [str(a).strip() for a in ex.get("answers") or [] if str(a).strip()]
    accepted = [str(a).strip() for a in ex.get("accepted") or [] if str(a).strip()]
    if not prompt:
        return None
    if kind in OPEN_KINDS:
        model = str(ex.get("model_answer") or "").strip()
        if not model:
            return None
        hint = {
            "translate": f"Переведите на английский, используя «{w.term}».",
            "sentence": "Напишите ответ по-английски.",
            "paraphrase": "Напишите новое предложение по-английски.",
        }[kind]
        return _item(
            kind,
            "short_answer",
            {"instruction": hint, "items": [{"id": "a", "prompt": prompt}]},
            {"items": {"a": [model]}},
            {"a": sw.id},
            open=True,
            model=model,
            targets=[w.term],
        )
    if kind == "cloze":
        ids = [f"g{i + 1}" for i in range(len(answers))]
        text = _gapify(prompt, ids)
        if text is None or len(answers) != len(words):
            return None
        # the model may put the words in any order: match every answer to its word
        left, order = list(words), []
        for a in answers:
            hit = next((x for x in left if _close_enough(a, x[1])), None)
            if hit is None:
                return None
            order.append(hit)
            left.remove(hit)
        bank = list(answers)
        spare = [x[1].term for x in all_words if x not in words]
        bank += rng.sample(spare, min(2, len(spare)))
        rng.shuffle(bank)
        return _item(
            kind,
            "gap_fill",
            {"instruction": "Вставьте слова из списка.", "text": text, "mode": "select", "bank": bank},
            {"gaps": {gid: [a] for gid, a in zip(ids, answers, strict=True)}},
            {gid: x[0].id for gid, x in zip(ids, order, strict=True)},
        )
    if not answers:
        return None
    if kind in ("choice", "collocation"):
        opts = list(dict.fromkeys(str(o).strip() for o in ex.get("options") or [] if str(o).strip()))
        if len(opts) != 4 or len({norm(o) for o in opts}) != 4:
            return None
        hit = [i for i, o in enumerate(opts) if norm(o) == norm(answers[0])]
        if len(hit) != 1:
            return None
        correct = opts[hit[0]]
        rng.shuffle(opts)
        q = prompt if prompt.count("___") == 1 else None
        if q is None:
            return None
        return _item(
            kind,
            "choice",
            {
                "instruction": "Выберите вариант, который подходит.",
                "items": [{"id": "q", "prompt": q, "options": opts}],
            },
            {"items": {"q": [opts.index(correct)]}},
            {"q": sw.id},
        )
    # gap / word_formation
    text = _gapify(prompt, ["g"])
    if text is None:
        return None
    content = {"instruction": "Вставьте слово.", "text": text}
    if kind == "word_formation":
        base = str(ex.get("base") or "").strip().upper()
        if not base:
            return None
        content = {
            "instruction": "Образуйте от слова в скобках форму, которая подходит по смыслу.",
            "text": text,
            "bases": {"g": base},
        }
    else:
        content["bases"] = {"g": w.translation[:60]} if w.translation else {}
        content["instruction"] = "Вставьте слово. В скобках — подсказка-перевод."
    return _item(
        kind, "gap_fill", content, {"gaps": {"g": list(dict.fromkeys(answers[:1] + accepted))}}, {"g": sw.id}
    )


async def generate(db, s: VocabSession) -> None:
    """Worker: write the AI part of a round (status queued → ready)."""
    ids = list(s.words) + list((s.results or {}).get("extra", []))
    rows = await db.execute(
        select(StudentWord, VocabWord)
        .join(VocabWord, VocabWord.id == StudentWord.word_id)
        .where(StudentWord.id.in_(ids))
    )
    by_id = {sw.id: (sw, w) for sw, w in rows}
    words = [by_id[i] for i in ids if i in by_id]
    exam = await student_exam(db, s.student_id)
    rng = random.Random(s.id)
    tasks = plan_tasks(words, exam, rng)
    if not tasks:
        return
    st = get_settings()
    topics = (
        "; ЕГЭ-style topics"
        if exam == "ege"
        else "; IELTS topics (education, work, cities, environment, media)"
    )
    data = await claude(
        db,
        "vocab_gen",
        model=st.ai_model_vocab,
        system=GEN_SYSTEM.format(
            exam="the Russian state exam (ЕГЭ)" if exam == "ege" else "IELTS", topics=topics
        ),
        content=task_text(tasks, exam),
        schema=GEN_SCHEMA,
        max_tokens=16000,
        effort="low",
        demo=lambda: _demo_exercises(tasks),
        student_id=s.student_id,
    )
    by_task = {int(e.get("task", 0)): e for e in data.get("exercises", [])}
    made, dropped = [], []
    for n, t in enumerate(tasks, 1):
        ex = by_task.get(n)
        it = to_item(t, ex, rng, words) if ex else None
        if it:
            made.append(it)
        else:
            dropped.append({"kind": t["kind"], "words": [w.term for _, w in t["words"]], "raw": ex})
    # a word whose exercise did not pass the checks still gets one, built by code
    covered = {swid for it in list(s.items) + made for swid in (it.get("words") or {}).values()}
    rest = [x for x in words if x[0].id not in covered]
    if rest:
        pool = await distractor_pool(db, {w.id for _, w in words})
        made += easy_items(rest, pool, rng, quick=True)
    if not made:
        await db.commit()  # keep the cost record: the worker rolls back a failed job
        raise AiError("no_exercises")
    s.items = number(list(s.items) + made)
    if dropped:  # kept for the teacher / debugging, never shown to the student
        s.results = {**(s.results or {}), "dropped": dropped}


# ── checking ─────────────────────────────────────────────────────────────

CHECK_SCHEMA = _obj(
    {
        "results": {
            "type": "array",
            "items": _obj({"id": _STR, "ok": {"type": "boolean"}, "better": _STR, "comment": _STR}),
        }
    }
)
CHECK_SYSTEM = """You check short answers of a Russian teenager practising English vocabulary. Each item has the task, the target word, a model answer and the student's answer.

ok = true when the student used the target word (any correct form) in the right meaning in an acceptable English sentence and — for a translation — conveyed the meaning of the Russian sentence. Small slips elsewhere (a missing article, a typo in another word) do not make it false, but mention them. ok = false if the target word is missing, misused or in the wrong meaning, or the sentence does not make sense.
better: the student's answer with minimal corrections ("" if it is already good).
comment: one short, friendly sentence in Russian — what is good or what exactly to fix."""


def _demo_check(open_items: list[dict]) -> dict:
    return {
        "results": [
            {
                "id": x["id"],
                "ok": any(norm(_bare(t)).split(" ")[0] in norm(x["answer"]) for t in x["targets"]),
                "better": "",
                "comment": "Демо-режим: проверено только, есть ли слово в ответе.",
            }
            for x in open_items
        ]
    }


async def check_open(db, student_id: int, open_items: list[dict]) -> dict[str, dict]:
    if not open_items:
        return {}
    lines = []
    for x in open_items:
        lines.append(
            f"[{x['id']}] task: {x['task']}\n  target word: {', '.join(x['targets'])}\n"
            f"  model answer: {x['model']}\n  student's answer: {x['answer']}"
        )
    data = await claude(
        db,
        "vocab_check",
        model=get_settings().ai_model_fast,
        system=CHECK_SYSTEM,
        content="\n\n".join(lines) + await address_line(db, student_id),
        schema=CHECK_SCHEMA,
        max_tokens=8000,
        demo=lambda: _demo_check(open_items),
        student_id=student_id,
    )
    return {str(r.get("id")): r for r in data.get("results", [])}


def _answered(btype: str, value: dict, sub: str) -> bool:
    v = value or {}
    if btype == "gap_fill":
        return bool(str((v.get("gaps") or {}).get(sub, "")).strip())
    if btype == "choice":
        return bool((v.get("items") or {}).get(sub))
    if btype == "matching":
        return bool((v.get("pairs") or {}).get(sub))
    if btype == "short_answer":
        return bool(str((v.get("items") or {}).get(sub, "")).strip())
    return False


def _solution(item: dict) -> dict:
    return item.get("answer_key") or {}


async def finish(db, s: VocabSession, now: datetime | None = None) -> dict:
    """Grade the round, check open answers, move every word on the schedule."""
    now = now or datetime.now(UTC)
    per_item: dict[str, dict] = {}
    outcome: dict[int, dict] = {}  # StudentWord id -> {ok, tier}
    open_items = []

    def note(swid: int, ok: bool, tier: str):
        o = outcome.setdefault(swid, {"ok": True, "tier": "recognize"})
        o["ok"] = o["ok"] and ok
        if ok and srs.tier_rank(tier) > srs.tier_rank(o["tier"]):
            o["tier"] = tier

    for it in s.items:
        value = (s.answers or {}).get(it["id"]) or {}
        if it["type"] == "cards":
            continue
        if it.get("open"):
            ans = str((value.get("items") or {}).get("a", "")).strip()
            if ans:
                open_items.append(
                    {
                        "id": it["id"],
                        "task": "\n".join(
                            x
                            for x in (
                                it["content"].get("instruction", ""),
                                it["content"]["items"][0]["prompt"],
                            )
                            if x
                        ),
                        "targets": it.get("targets", []),
                        "model": it.get("model", ""),
                        "answer": ans[:600],
                    }
                )
            continue
        g = grade(it["type"], it["content"], it["answer_key"], value)
        items = {k: ok for k, ok in g.items.items() if _answered(it["type"], value, k)}
        per_item[it["id"]] = {"items": items, "solution": _solution(it)}
        for sub, ok in items.items():
            swid = (it.get("words") or {}).get(sub)
            if swid:
                note(int(swid), ok, it["tier"])

    check_failed = False
    try:
        checked = await check_open(db, s.student_id, open_items)
    except AiError:
        checked, check_failed = {}, True
    for x in open_items:
        it = next(i for i in s.items if i["id"] == x["id"])
        r = checked.get(x["id"])
        if r is None:
            per_item[x["id"]] = {"items": {}, "solution": None, "feedback": {"pending": True}}
            continue
        ok = bool(r.get("ok"))
        better = str(r.get("better") or "").strip()
        per_item[x["id"]] = {
            "items": {"a": ok},
            "solution": {"items": {"a": [better or it.get("model", "")]}},
            "feedback": {
                "ok": ok,
                "better": better,
                "comment": str(r.get("comment") or ""),
                "model": it.get("model"),
            },
        }
        swid = (it.get("words") or {}).get("a")
        if swid:
            note(int(swid), ok, it["tier"])

    scheduled = set(s.words or [])
    rows = await db.execute(
        select(StudentWord, VocabWord)
        .join(VocabWord, VocabWord.id == StudentWord.word_id)
        .where(StudentWord.id.in_(list(outcome) or [0]))
    )
    changes = []
    for sw, w in rows:
        o = outcome[sw.id]
        before = (sw.status, sw.stage)
        if sw.id in scheduled:
            srs.apply(sw, o["ok"], o["tier"], now)
        elif not o["ok"]:  # extra practice: only a mistake changes the schedule
            srs.apply(sw, False, o["tier"], now)
        else:
            sw.reviewed_at = now
            sw.correct_count = (sw.correct_count or 0) + 1
        changes.append(
            {
                "id": sw.id,
                "term": w.term,
                "ok": o["ok"],
                "from": before[1],
                "to": sw.stage,
                "status": sw.status,
                "was": before[0],
            }
        )
    changes.sort(key=lambda c: (c["ok"], c["term"].lower()))
    total = sum(len(r["items"]) for r in per_item.values())
    right = sum(sum(1 for v in r["items"].values() if v) for r in per_item.values())
    s.results = {**(s.results or {}), "items": per_item, "changes": changes, "check_failed": check_failed}
    s.score, s.max_score = float(right), float(total)
    s.status, s.finished_at = "done", now
    return s.results

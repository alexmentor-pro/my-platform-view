import { useEffect, useState } from "react";
import type { BlockType } from "../lib/api";
import {
  cardsToSource,
  choiceToSource,
  gapsToSource,
  matchingToSource,
  parseCards,
  parseChoice,
  parseGaps,
  parseMatching,
  parseQuiz,
  parseShort,
  quizToSource,
  shortToSource,
  TFNG,
  YNNG,
} from "./formats";
import { trTable, useT } from "../lib/i18n";
import type { QuizQuestion } from "../lib/quiz";
import type { TeamPart } from "../lib/team";
import { actBtn } from "../lib/ui";

export const BLOCK_LABELS = trTable<BlockType>({
  text: ["Text", "Текст"],
  table: ["Table", "Таблица"],
  image: ["Picture", "Картинка"],
  audio: ["Audio", "Аудио"],
  video: ["Video", "Видео"],
  gap_fill: ["Gaps / word formation", "Пропуски / словообразование"],
  choice: ["Multiple choice / True-False-NG", "Выбор ответа / True-False-NG"],
  matching: ["Matching / headings", "Соответствие / заголовки"],
  short_answer: ["Short answer", "Краткий ответ"],
  writing: ["Writing", "Письменная работа"],
  speaking: ["Speaking (recording)", "Устный ответ (запись)"],
  cards: ["Word cards", "Карточки слов"],
  quiz: ["Timed quiz", "Квиз на время"],
  team_writing: ["Team essay", "Командное эссе"],
});

export interface Draft {
  content: any;
  answer_key: any;
}

export const EMPTY: Record<BlockType, Draft> = {
  text: { content: { text: "", teacher_only: false }, answer_key: {} },
  table: { content: { rows: [["", ""]], header: false, caption: "" }, answer_key: {} },
  image: { content: { url: "", caption: "" }, answer_key: {} },
  audio: { content: { url: "", caption: "", max_plays: null }, answer_key: {} },
  video: { content: { url: "", caption: "" }, answer_key: {} },
  gap_fill: {
    content: { instruction: "Fill in the gaps.", text: "", mode: "input", bank: [], bases: {} },
    answer_key: { gaps: {} },
  },
  choice: { content: { instruction: "Choose the correct answer.", variant: "mc", multiple: false, items: [] }, answer_key: { items: {} } },
  matching: { content: { instruction: "Match the items.", left: [], right: [], reuse: false }, answer_key: { pairs: {} } },
  short_answer: { content: { instruction: "Answer the questions.", items: [] }, answer_key: { items: {} } },
  writing: {
    content: { instruction: "", prompt: "", min_words: null, max_words: null, exam_task: null, ai_feedback: true },
    answer_key: { sample: "" },
  },
  speaking: {
    content: { instruction: "", prompt: "", max_seconds: 120, exam_task: null, ai_feedback: true },
    answer_key: {},
  },
  cards: {
    content: { instruction: "Learn the words: flip each card and mark the ones you know.", cards: [], shuffle: true },
    answer_key: {},
  },
  quiz: { content: { instruction: "", speed: true, questions: [] }, answer_key: { options: {}, texts: {}, explanations: {} } },
  team_writing: {
    content: { instruction: "", parts: [{ id: "p1", title: "§1 · Introduction", hint: "" }, { id: "p2", title: "§2", hint: "" }, { id: "p3", title: "§3 · Conclusion", hint: "" }] },
    answer_key: { sample: "" },
  },
};

const inputCls = "w-full rounded-lg border border-slate-300 px-3 py-2 text-sm";
const areaCls = `${inputCls} min-h-32 font-mono`;

function L({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-slate-600">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

type EP = { draft: Draft; set: (d: Draft) => void };

function Instr({ draft, set }: EP) {
  const t = useT();
  return (
    <L label={t("Instruction for the student", "Инструкция для ученика")}>
      <textarea className={inputCls} rows={Math.min(8, String(draft.content.instruction ?? "").split("\n").length)} value={draft.content.instruction ?? ""}
        onChange={(e) => set({ ...draft, content: { ...draft.content, instruction: e.target.value } })} />
    </L>
  );
}

function TextEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  return (
    <div className="space-y-3">
      <L label={t("Text", "Текст")} hint={t("An empty line starts a new paragraph; “- ” at the start of a line makes a list; **bold**, _italic_. A language box: “expression :: example”, one per line; “:: example” adds one more.", "Пустая строка — новый абзац; «- » в начале строки — список; **жирный**, _курсив_. Таблица выражений: «выражение :: пример», по одному в строке; «:: пример» — ещё один пример.")}>
        <textarea className={`${areaCls} min-h-48 font-sans`} value={c.text}
          onChange={(e) => set({ ...draft, content: { ...c, text: e.target.value } })} />
      </L>
      <L label={t("Look", "Вид")}>
        <select className={inputCls} value={c.look ?? ""} onChange={(e) => set({ ...draft, content: { ...c, look: e.target.value } })}>
          <option value="">{t("Text to read", "Текст для чтения")}</option>
          <option value="note">{t("Instructions", "Пояснение к заданию")}</option>
          <option value="task">{t("Exam question", "Экзаменационный вопрос")}</option>
          <option value="vocab">{t("Language box", "Слова и выражения")}</option>
          <option value="rule">{t("Rule", "Правило")}</option>
          <option value="tip">{t("Tip", "Подсказка")}</option>
          <option value="goal">{t("Lesson goal", "Цель урока")}</option>
          <option value="talk">{t("Discussion", "Обсуждение")}</option>
          <option value="section">{t("Section title", "Заголовок части")}</option>
        </select>
      </L>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={!!c.teacher_only}
          onChange={(e) => set({ ...draft, content: { ...c, teacher_only: e.target.checked } })} />
        {t("Note for the teacher (the student doesn't see it)", "Заметка для учителя (ученик не видит)")}
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={!!c.script}
          onChange={(e) => set({ ...draft, content: { ...c, script: e.target.checked } })} />
        {t("Audioscript (the teacher can hide it from students)", "Аудиоскрипт (учитель может скрыть его от учеников)")}
      </label>
      <HighlightsEd draft={draft} set={set} />
    </div>
  );
}

/** "цитата | пояснение" per line; "| пояснение" — a note without a mark in the text. */
function HighlightsEd({ draft, set }: EP) {
  const t = useT();
  const toSrc = (hs: { quote: string; note: string }[] = []) =>
    hs.map((h) => (h.quote ? `${h.quote} | ${h.note}` : `| ${h.note}`)).join("\n");
  const [src, setSrc] = useState(() => toSrc(draft.answer_key?.highlights));
  const apply = (s: string) => {
    setSrc(s);
    const highlights = s
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean)
      .map((l) => {
        const i = l.lastIndexOf("|");
        return i < 0 ? { quote: "", note: l } : { quote: l.slice(0, i).trim(), note: l.slice(i + 1).trim() };
      })
      .filter((h) => h.note);
    set({ ...draft, answer_key: { ...(draft.answer_key ?? {}), highlights } });
  };
  return (
    <L label={t("Answer highlights (the student sees them with the results)", "Подсветка ответов (ученик видит вместе с результатами)")}
      hint={t("A line: “exact quote from the text | note”, e.g. I was here last term | Task 1, 2 — TRUE. Without a quote: “| note”.",
        "Строка: «точная цитата из текста | пояснение», например: I was here last term | Task 1, 2 — TRUE. Без цитаты: «| пояснение».")}>
      <textarea className={`${areaCls} min-h-24 font-sans`} value={src} onChange={(e) => apply(e.target.value)} />
    </L>
  );
}

function TableEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const [src, setSrc] = useState(() => (c.rows as string[][]).map((r) => r.join(" | ")).join("\n"));
  return (
    <div className="space-y-3">
      <L label={t("Table rows", "Строки таблицы")} hint={t("Each row on a new line; separate cells with “ | ”.", "Каждая строка — с новой строки, ячейки разделяйте « | ».")}>
        <textarea className={areaCls} value={src}
          onChange={(e) => {
            setSrc(e.target.value);
            const rows = e.target.value.split("\n").filter((l) => l.trim()).map((l) => l.split("|").map((x) => x.trim()));
            const w = Math.max(1, ...rows.map((r) => r.length));
            set({ ...draft, content: { ...c, rows: rows.length ? rows.map((r) => [...r, ...Array(w - r.length).fill("")]) : [[""]] } });
          }} />
      </L>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={c.header} onChange={(e) => set({ ...draft, content: { ...c, header: e.target.checked } })} />
        {t("The first row is a header", "Первая строка — заголовок")}
      </label>
    </div>
  );
}

function MediaEd({ draft, set, audio }: EP & { audio?: boolean }) {
  const t = useT();
  const c = draft.content;
  return (
    <div className="space-y-3">
      <L label={t("Link (URL)", "Ссылка (URL)")} hint={t("File upload will come with server storage; for now, a link.", "Загрузка файлов появится вместе с хранилищем на сервере; пока — ссылка.")}>
        <input className={inputCls} value={c.url} onChange={(e) => set({ ...draft, content: { ...c, url: e.target.value } })} />
      </L>
      <L label={t("Caption", "Подпись")}>
        <input className={inputCls} value={c.caption} onChange={(e) => set({ ...draft, content: { ...c, caption: e.target.value } })} />
      </L>
      {audio && (
        <L label={t("How many times it can be played (empty — no limit)", "Сколько раз можно прослушать (пусто — без ограничений)")}>
          <input className={inputCls} type="number" min={1} value={c.max_plays ?? ""}
            onChange={(e) => set({ ...draft, content: { ...c, max_plays: e.target.value ? Number(e.target.value) : null } })} />
        </L>
      )}
    </div>
  );
}

function ImageEd({ draft, set }: EP) {
  const t = useT();
  return (
    <div className="space-y-3">
      <MediaEd draft={draft} set={set} />
      <L label={t("Figures of the chart (students never see them)", "Цифры диаграммы (ученики их не видят)")}
        hint={t("For EGE task 38: the AI check can't read the picture. One option per line: “Cinema: 2%”.", "Для задания 38 ЕГЭ: AI-проверка не видит картинку. По одному варианту в строке: «Cinema: 2%».")}>
        <textarea className={`${areaCls} font-sans`} value={draft.answer_key?.data ?? ""}
          onChange={(e) => set({ ...draft, answer_key: { data: e.target.value } })} />
      </L>
    </div>
  );
}

function GapEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const [src, setSrc] = useState(() => (c.text ? gapsToSource(c.text, draft.answer_key.gaps, c.bases) : ""));
  const [bank, setBank] = useState((c.bank ?? []).join(", "));
  const apply = (s: string, b: string, mode = c.mode) => {
    const p = parseGaps(s);
    let words = b.split(",").map((w) => w.trim()).filter(Boolean);
    if (mode === "select" && !words.length) words = Object.values(p.gaps).map((a) => a[0]);
    set({ content: { ...c, text: p.text, bases: p.bases, mode, bank: words }, answer_key: { gaps: p.gaps } });
  };
  return (
    <div className="space-y-3">
      <Instr draft={draft} set={set} />
      <L label={t("Text with the answers in curly brackets", "Текст с ответами в фигурных скобках")}
        hint={t("Yesterday I {went} home. It was {wonderful|wondrous::WONDER}. After | — other accepted answers, ::WORD — the base word for word formation.",
          "Yesterday I {went} home. Было {wonderful|wondrous::WONDER}. Через | — допустимые варианты, ::СЛОВО — исходное слово для словообразования.")}>
        <textarea className={areaCls} value={src} onChange={(e) => { setSrc(e.target.value); apply(e.target.value, bank); }} />
      </L>
      <div className="flex flex-wrap gap-4 text-sm">
        {(["input", "select"] as const).map((m) => (
          <label key={m} className="flex items-center gap-2">
            <input type="radio" checked={c.mode === m} onChange={() => apply(src, bank, m)} />
            {m === "input" ? t("The student types", "Ученик вписывает") : t("Choice from a list", "Выбор из списка")}
          </label>
        ))}
      </div>
      <L label={c.mode === "select" ? t("Words to choose from (comma-separated; empty — the right answers)", "Слова для выбора (через запятую; пусто — правильные ответы)")
        : t("Word box above the text (optional, comma-separated)", "Word box над текстом (необязательно, через запятую)")}>
        <input className={inputCls} value={bank} onChange={(e) => { setBank(e.target.value); apply(src, e.target.value); }} />
      </L>
      <p className="text-xs text-slate-500">{t("Gaps", "Пропусков")}: {Object.keys(draft.answer_key.gaps).length}</p>
    </div>
  );
}

function ChoiceEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const [src, setSrc] = useState(() =>
    choiceToSource(c.items, draft.answer_key.items, draft.answer_key.explanations, draft.answer_key.evidence));
  const apply = (s: string, patch: any = {}) => {
    const p = parseChoice(s);
    set({ content: { ...c, ...patch, items: p.items }, answer_key: { items: p.key, explanations: p.explanations, evidence: p.evidence } });
  };
  const preset = (opts: string[], variant: string) => {
    const s = src
      .split(/\n\s*\n/)
      .map((chunk) => {
        const lines = chunk.split("\n");
        const q = lines.filter((l) => !/^[+\-*?>]/.test(l.trim())).join(" ").trim();
        const why = lines.filter((l) => /^[?>]/.test(l.trim())); // explanation and evidence lines stay
        return [q, ...opts.map((o, i) => `${i === 0 ? "+" : "-"} ${o}`), ...why].join("\n");
      })
      .join("\n\n");
    setSrc(s);
    apply(s, { variant });
  };
  return (
    <div className="space-y-3">
      <Instr draft={draft} set={set} />
      <L label={t("Questions and options", "Вопросы и варианты")} hint={t("The first line is the question, then the options: “+” right, “-” wrong. Optionally a line “? …” — why the answer is right (students see it after the check; without it AI writes one), and lines “> …” — the words of the text that prove it (reading: a student’s evidence quote is checked against them). Separate questions with an empty line.", "Первая строка — вопрос, далее варианты: «+» правильный, «-» неправильный. По желанию строка «? …» — почему ответ такой (ученик видит после проверки; без неё объяснение напишет AI) и строки «> …» — слова текста, которые это доказывают (чтение: с ними сверяется цитата-доказательство ученика). Вопросы разделяйте пустой строкой.")}>
        <textarea className={`${areaCls} min-h-48`} value={src} onChange={(e) => { setSrc(e.target.value); apply(e.target.value); }} />
      </L>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <button type="button" className="rounded-md border px-2 py-1 text-xs" onClick={() => preset(TFNG, "tfng")}>
          {t("Options True / False / Not Given", "Варианты True / False / Not Given")}
        </button>
        <button type="button" className="rounded-md border px-2 py-1 text-xs" onClick={() => preset(YNNG, "yng")}>
          Yes / No / Not Given
        </button>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={c.multiple} onChange={(e) => set({ ...draft, content: { ...c, multiple: e.target.checked } })} />
          {t("Several right answers", "Несколько правильных")}
        </label>
      </div>
      <p className="text-xs text-slate-500">
        {t(`Questions: ${c.items.length}. After “True/False/NG”, mark the right option with “+” in each question.`, `Вопросов: ${c.items.length}. После «True/False/NG» отметьте «+» у верного варианта в каждом вопросе.`)}
      </p>
    </div>
  );
}

function MatchEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const ordered = c.shuffle === false;
  const [src, setSrc] = useState(() => matchingToSource(c.left, c.right, draft.answer_key.pairs, ordered));
  return (
    <div className="space-y-3">
      <Instr draft={draft} set={set} />
      <L label={t("Pairs", "Пары")} hint={t("“paragraph or word = its right match” on each line; “= extra option” — a distractor on the right.", "«абзац или слово = правильная пара» на каждой строке; «= лишний вариант» — отвлекающий пункт справа.")
        + (ordered ? t(" Without shuffling, options go in the order they first appear — “= …” lines at the top set this order.", " Без перемешивания варианты идут в порядке первого упоминания — строки «= …» сверху задают этот порядок.") : "")}>
        <textarea className={`${areaCls} min-h-40`} value={src}
          onChange={(e) => {
            setSrc(e.target.value);
            const p = parseMatching(e.target.value);
            set({ content: { ...c, left: p.left, right: p.right }, answer_key: { pairs: p.pairs } });
          }} />
      </L>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={c.reuse} onChange={(e) => set({ ...draft, content: { ...c, reuse: e.target.checked } })} />
        {t("One option on the right can be used more than once", "Один вариант справа можно использовать несколько раз")}
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={ordered} onChange={(e) => {
          const keep = e.target.checked;
          setSrc(matchingToSource(c.left, c.right, draft.answer_key.pairs, keep));
          set({ ...draft, content: { ...c, shuffle: !keep } });
        }} />
        {t("Don't shuffle the options or add letters (for “Text A / Paragraph 1 / speaker”)", "Не перемешивать варианты и не ставить буквы (для «Text A / Paragraph 1 / говорящий»)")}
      </label>
    </div>
  );
}

function ShortEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const [src, setSrc] = useState(() => shortToSource(c.items, draft.answer_key.items));
  return (
    <div className="space-y-3">
      <Instr draft={draft} set={set} />
      <L label={t("Questions", "Вопросы")} hint={t("“question = answer | another accepted answer” on each line. Case, spaces and quotes don't matter.", "«вопрос = ответ | другой допустимый ответ» на каждой строке. Регистр, пробелы и кавычки не важны.")}>
        <textarea className={`${areaCls} min-h-40`} value={src}
          onChange={(e) => {
            setSrc(e.target.value);
            const p = parseShort(e.target.value);
            set({ content: { ...c, items: p.items }, answer_key: { items: p.key } });
          }} />
      </L>
    </div>
  );
}

function QuizEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const [src, setSrc] = useState(() => quizToSource(c.questions ?? [], draft.answer_key));
  const [all, setAll] = useState("20");
  const questions: QuizQuestion[] = c.questions ?? [];
  const apply = (s: string) => {
    setSrc(s);
    const p = parseQuiz(s);
    set({ content: { ...c, questions: p.questions }, answer_key: p.key });
  };
  // the time is set in the list below and written into the text, so the two never disagree
  const time = (fit: (q: QuizQuestion) => number) =>
    apply(quizToSource(questions.map((q) => ({ ...q, seconds: Math.max(5, Math.min(600, fit(q) || 20)) })), draft.answer_key));
  return (
    <div className="space-y-3">
      <L label={t("Questions", "Вопросы")}
        hint={t("An empty line between questions. “+” — a right option, “-” — a wrong one. Without options write “= answer | another accepted answer”: students type it in. “? …” — a comment shown with the answer, “# …” — the title of a round.",
          "Между вопросами — пустая строка. «+» — верный вариант, «-» — неверный. Без вариантов напишите «= ответ | другой допустимый»: ученик впишет его сам. «? …» — пояснение к ответу, «# …» — название раунда.")}>
        <textarea className={`${areaCls} min-h-64`} value={src} onChange={(e) => apply(e.target.value)}
          placeholder={"# Round 1 · Traditions\nWhen is Boxing Day?\n- 24 December\n+ 26 December\n- 1 January\n@ 20\n\nMany people feel a bit ___ when the holidays are over. (HAPPY)\n= unhappy\n@ 30"} />
      </L>
      {!!questions.length && (
        <div className="space-y-1.5 rounded-lg border border-slate-200 p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2 pb-1">
            <b>{t("Time for each question, seconds", "Время на каждый вопрос, секунд")}</b>
            <span className="ml-auto flex items-center gap-1.5">{t("all", "всем")}
              <input type="number" min={5} max={600} value={all} onChange={(e) => setAll(e.target.value)} aria-label={t("Seconds for all questions", "Секунд на все вопросы")}
                className="w-20 rounded-lg border border-slate-300 px-2 py-1" />
              <button type="button" className={actBtn("brand", "sm")} onClick={() => time(() => Number(all))}>{t("set", "задать")}</button></span>
          </div>
          {questions.map((q, i) => (
            <label key={q.id} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate">{i + 1}. {q.prompt || "—"}</span>
              <SecondsField value={q.seconds} label={t(`Seconds for question ${i + 1}`, `Секунд на вопрос ${i + 1}`)}
                onSet={(n) => time((x) => (x.id === q.id ? n : x.seconds))} />
            </label>
          ))}
        </div>
      )}
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={c.speed !== false} onChange={(e) => set({ ...draft, content: { ...c, speed: e.target.checked } })} />
        {t("A quicker right answer brings more points (1000 down to 500)", "За скорость больше очков: от 1000 до 500 за верный ответ")}
      </label>
    </div>
  );
}

/** Applied when the field is left: «1» on the way to «15» must not turn into 5. */
function SecondsField({ value, label, onSet }: { value: number; label: string; onSet: (n: number) => void }) {
  const [v, setV] = useState(String(value));
  useEffect(() => setV(String(value)), [value]);
  return <input type="number" min={5} max={600} value={v} aria-label={label} className="w-20 rounded-lg border border-slate-300 px-2 py-1"
    onChange={(e) => setV(e.target.value)} onBlur={() => { if (Number(v) !== value) onSet(Number(v)); }} />;
}

function CardsEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const [src, setSrc] = useState(() => cardsToSource(c.cards ?? []));
  return (
    <div className="space-y-3">
      <Instr draft={draft} set={set} />
      <L label={t("Cards", "Карточки")}
        hint={t("One card per line: “word = translation | example”. The translation and example are optional. Students' marks are kept while the word on the card stays the same.",
          "Одна карточка на строке: «слово = перевод | пример». Перевод и пример можно не писать. Отметки учеников сохраняются, пока слово на карточке не меняется.")}>
        <textarea className={`${areaCls} min-h-48`} value={src}
          placeholder={"commute = ездить на работу | I commute to work by train.\nmake redundant = уволить по сокращению"}
          onChange={(e) => {
            setSrc(e.target.value);
            set({ ...draft, content: { ...c, cards: parseCards(e.target.value, c.cards ?? []) } });
          }} />
      </L>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={c.shuffle !== false}
          onChange={(e) => set({ ...draft, content: { ...c, shuffle: e.target.checked } })} />
        {t("Shuffle the cards", "Перемешивать карточки")}
      </label>
      <p className="text-xs text-slate-500">{t(`Cards: ${(c.cards ?? []).length}. No points — it's practice; on a live lesson you can see how many words each student knows.`, `Карточек: ${(c.cards ?? []).length}. Баллов не даёт — это тренировка; на живом уроке видно, кто сколько слов знает.`)}</p>
    </div>
  );
}

function WritingEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const num = (v: string) => (v ? Number(v) : null);
  return (
    <div className="space-y-3">
      <Instr draft={draft} set={set} />
      <L label={t("Task", "Задание")}>
        <textarea className={`${areaCls} font-sans`} value={c.prompt} onChange={(e) => set({ ...draft, content: { ...c, prompt: e.target.value } })} />
      </L>
      <div className="grid grid-cols-3 gap-3">
        <L label={t("Min. words", "Мин. слов")}><input className={inputCls} type="number" value={c.min_words ?? ""} onChange={(e) => set({ ...draft, content: { ...c, min_words: num(e.target.value) } })} /></L>
        <L label={t("Max. words", "Макс. слов")}><input className={inputCls} type="number" value={c.max_words ?? ""} onChange={(e) => set({ ...draft, content: { ...c, max_words: num(e.target.value) } })} /></L>
        <L label={t("Task type", "Тип задания")}>
          <select className={inputCls} value={c.exam_task ?? ""} onChange={(e) => set({ ...draft, content: { ...c, exam_task: e.target.value || null } })}>
            <option value="">—</option>
            <option value="ege_37">{t("EGE 37 (letter)", "ЕГЭ 37 (письмо)")}</option>
            <option value="ege_38">{t("EGE 38 (essay)", "ЕГЭ 38 (эссе)")}</option>
            <option value="ielts_t1a">IELTS Task 1 Academic</option>
            <option value="ielts_t1g">{t("IELTS Task 1 General (letter)", "IELTS Task 1 General (письмо)")}</option>
            <option value="ielts_t2">IELTS Task 2</option>
          </select>
        </L>
      </div>
      <AiToggle draft={draft} set={set} />
      <L label={t("Model answer (only the teacher sees it; useful for the AI check)", "Образец ответа (видит только учитель; пригодится для AI-проверки)")}>
        <textarea className={`${areaCls} font-sans`} value={draft.answer_key.sample}
          onChange={(e) => set({ ...draft, answer_key: { sample: e.target.value } })} />
      </L>
    </div>
  );
}

function AiToggle({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={c.ai_feedback !== false}
        onChange={(e) => set({ ...draft, content: { ...c, ai_feedback: e.target.checked } })} />
      {t("AI check after handing in (EGE — by the bot's criteria, IELTS — by band descriptors, otherwise general feedback)", "AI-проверка после сдачи (ЕГЭ — по критериям бота, IELTS — по band descriptors, иначе — общий разбор)")}
    </label>
  );
}

function SpeakingEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  return (
    <div className="space-y-3">
      <Instr draft={draft} set={set} />
      <L label={t("Task (question, answer plan)", "Задание (вопрос, план ответа)")}>
        <textarea className={`${areaCls} font-sans`} value={c.prompt} onChange={(e) => set({ ...draft, content: { ...c, prompt: e.target.value } })} />
      </L>
      <div className="grid grid-cols-2 gap-3">
        <L label={t("Max. seconds", "Максимум секунд")}>
          <input className={inputCls} type="number" min={10} max={600} value={c.max_seconds}
            onChange={(e) => set({ ...draft, content: { ...c, max_seconds: Number(e.target.value) || 120 } })} />
        </L>
        <L label={t("Task type", "Тип задания")}>
          <select className={inputCls} value={c.exam_task ?? ""} onChange={(e) => set({ ...draft, content: { ...c, exam_task: e.target.value || null } })}>
            <option value="">—</option>
            <option value="ege_oral_2">{t("EGE speaking, task 2 (questions)", "ЕГЭ устная, задание 2 (вопросы)")}</option>
            <option value="ege_oral_3">{t("EGE speaking, task 3 (interview)", "ЕГЭ устная, задание 3 (интервью)")}</option>
            <option value="ege_oral_4">{t("EGE speaking, task 4 (monologue)", "ЕГЭ устная, задание 4 (монолог)")}</option>
            <option value="ielts_speaking">IELTS Speaking</option>
          </select>
        </L>
      </div>
      <L label={t("Your questions: students never see them", "Ваши вопросы: ученики их не видят")}>
        <textarea className={`${areaCls} font-sans`} value={c.teacher_questions ?? ""}
          onChange={(e) => set({ ...draft, content: { ...c, teacher_questions: e.target.value } })} />
      </L>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={!!c.open_by_teacher}
          onChange={(e) => set({ ...draft, content: { ...c, open_by_teacher: e.target.checked } })} />
        {t("In a live lesson students see the task only after I open it", "На живом уроке ученики видят задание, только когда я его открою")}
      </label>
      <AiToggle draft={draft} set={set} />
    </div>
  );
}

/** An essay for a team on a live lesson: one line — one part. The ids stay with the lines, so what
 *  students have already written is not lost when a title is corrected. */
function TeamWritingEd({ draft, set }: EP) {
  const t = useT();
  const c = draft.content;
  const [src, setSrc] = useState(() => (c.parts as TeamPart[]).map((p) => (p.hint ? `${p.title} :: ${p.hint}` : p.title)).join("\n"));
  return (
    <div className="space-y-3">
      <L label={t("Instruction", "Инструкция")}>
        <textarea className={`${areaCls} min-h-20 font-sans`} value={c.instruction} onChange={(e) => set({ ...draft, content: { ...c, instruction: e.target.value } })} />
      </L>
      <L label={t("Parts of the essay", "Части эссе")}
        hint={t("One part per line: “title :: hint”. On a live lesson the team sees the whole essay, and each student writes the parts they have taken.",
          "Одна часть в строке: «название :: подсказка». На живом уроке команда видит всё эссе, а каждый пишет те части, которые взял.")}>
        <textarea className={`${areaCls} font-sans`} value={src} onChange={(e) => {
          setSrc(e.target.value);
          const old = c.parts as TeamPart[];
          let last = Math.max(0, ...old.map((p) => Number(p.id.replace(/\D/g, "")) || 0));
          const parts = e.target.value.split("\n").filter((l) => l.trim()).map((l, i) => {
            const [title, hint = ""] = l.split("::").map((x) => x.trim());
            return { id: old[i]?.id ?? `p${++last}`, title, hint };
          });
          set({ ...draft, content: { ...c, parts } });
        }} />
      </L>
      <L label={t("Sample answer (for the teacher)", "Образец ответа (для учителя)")}>
        <textarea className={`${areaCls} font-sans`} value={draft.answer_key.sample ?? ""} onChange={(e) => set({ ...draft, answer_key: { ...draft.answer_key, sample: e.target.value } })} />
      </L>
    </div>
  );
}

export function BlockEditor(p: { type: BlockType; draft: Draft; set: (d: Draft) => void }) {
  const t = useT();
  if (!["text", "table", "image"].includes(p.type)) return <TypeEditor {...p} />;
  const c = p.draft.content;
  return (
    <div className="space-y-3">
      <TypeEditor {...p} />
      <L label={t("Who sees it on a live lesson with teams", "Кто видит это на живом уроке с командами")}>
        <select className={inputCls} value={c.role ?? ""} onChange={(e) => p.set({ ...p.draft, content: { ...c, role: e.target.value } })}>
          <option value="">{t("Everyone", "Все")}</option>
          {["A", "B", "C"].map((r) => <option key={r} value={r}>{t(`Only student ${r} of each team`, `Только ученик ${r} в каждой команде`)}</option>)}
        </select>
      </L>
    </div>
  );
}

function TypeEditor({ type, draft, set }: { type: BlockType; draft: Draft; set: (d: Draft) => void }) {
  switch (type) {
    case "text": return <TextEd draft={draft} set={set} />;
    case "table": return <TableEd draft={draft} set={set} />;
    case "image": return <ImageEd draft={draft} set={set} />;
    case "audio": return <MediaEd draft={draft} set={set} audio />;
    case "video": return <MediaEd draft={draft} set={set} />;
    case "gap_fill": return <GapEd draft={draft} set={set} />;
    case "choice": return <ChoiceEd draft={draft} set={set} />;
    case "matching": return <MatchEd draft={draft} set={set} />;
    case "short_answer": return <ShortEd draft={draft} set={set} />;
    case "writing": return <WritingEd draft={draft} set={set} />;
    case "speaking": return <SpeakingEd draft={draft} set={set} />;
    case "quiz": return <QuizEd draft={draft} set={set} />;
    case "team_writing": return <TeamWritingEd draft={draft} set={set} />;
    case "cards": return <CardsEd draft={draft} set={set} />;
  }
}

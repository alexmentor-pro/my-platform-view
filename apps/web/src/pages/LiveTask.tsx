import { useEffect, useMemo, useRef, useState } from "react";
import { cardClass, PageGrid } from "../blocks/layout";
import { BlockView } from "../blocks/Views";
import { api, errorText, type BlockResult, type PageLayout } from "../lib/api";
import type { LiveBlock, LiveState, LiveStudent } from "../lib/live";
import { serverText, useT } from "../lib/i18n";
import { plainText, RichText } from "../lib/text";
import { MarkButton } from "./MarkButton";
import { quizRuns } from "../lib/quiz";
import { TeamEssays } from "./Teams";

/** The task itself on the live lesson (06.12.2026): the page as students see it — texts,
 *  pictures, audio and the questions — above the answers. From here the teacher moves the
 *  whole class or one student to this page. */

interface Props {
  aid: string;
  pages: string[];
  blocks: LiveBlock[]; // tasks with answers
  extra: LiveBlock[]; // the rest of each page
  layouts: Record<string, any>[];
  homeworkFrom: number | null;
  state: LiveState;
  students: LiveStudent[];
  online: Set<number>;
  pageOf: Record<number, number>;
  control: (body: any) => unknown;
  pin: number | null; // the page the teacher looks at; null — follow the class page
  setPin: (page: number | null) => void;
}

/** The answer key as an answer: the task shown filled in correctly. */
function keyAsValue(b: LiveBlock): any {
  const k = b.answer_key ?? {};
  if (b.type === "gap_fill") return { gaps: Object.fromEntries(Object.entries(k.gaps ?? {}).map(([id, v]: any) => [id, v?.[0] ?? ""])) };
  if (b.type === "choice") return { items: k.items ?? {} };
  if (b.type === "short_answer") return { items: Object.fromEntries(Object.entries(k.items ?? {}).map(([id, v]: any) => [id, v?.[0] ?? ""])) };
  if (b.type === "matching") return { pairs: k.pairs ?? {} };
  return undefined;
}

function keyResult(b: LiveBlock): BlockResult {
  return { points: null, max_points: null, items: Object.fromEntries(b.items.map((it) => [it, true])), solution: b.answer_key };
}

function stored<T>(key: string, fallback: T): T {
  try {
    const v = localStorage.getItem(key);
    return v === null ? fallback : (JSON.parse(v) as T);
  } catch {
    return fallback;
  }
}
function store(key: string, v: unknown) {
  try {
    localStorage.setItem(key, JSON.stringify(v));
  } catch {
    /* private mode */
  }
}

export default function LiveTask(p: Props) {
  const t = useT();
  const [open, setOpen] = useState(() => stored("live.task.open", true));
  const panel = useRef<HTMLDivElement>(null);
  const drag = useRef<{ y: number; height: number } | null>(null);
  const [height, setHeight] = useState<number | null>(() => stored("live.task.height", null));
  const resize = (px: number) => Math.round(Math.max(100, Math.min(window.innerHeight * 0.85, px)));
  const [showKey, setShowKey] = useState(() => stored("live.task.key", false));
  const { pin, setPin } = p; // flipping pages here never moves students: only «Все сюда» does
  const [note, setNote] = useState<string | null>(null);
  const page = pin ?? p.state.page;
  useEffect(() => setNote(null), [page]);
  const marks = p.state.marks ?? {};
  const mark = (body: { block_id: number; quote?: string } | null) => {
    p.control({ action: "mark", mark: body });
    window.getSelection()?.removeAllRanges();
  };

  const shown = useMemo(
    () =>
      [...p.blocks, ...p.extra]
        .filter((b) => b.page_index === page)
        .sort((a, b) => (a.position ?? 0) - (b.position ?? 0) || a.id - b.id),
    [p.blocks, p.extra, page],
  );
  const where = (s: LiveStudent) => p.pageOf[s.id] ?? p.state.page;
  const here = p.students.filter((s) => where(s) === page);
  const elsewhere = p.students.filter((s) => where(s) !== page);

  const moveOne = async (s: LiveStudent) => {
    setNote(null);
    try {
      const r = await api<{ online: boolean }>(`/live/${p.aid}/goto`, { method: "POST", json: { student_id: s.id, page } });
      setNote(r.online ? t(`${s.full_name}: opened ✓`, `${s.full_name}: открыто ✓`) : t(`${s.full_name} isn't in the lesson now`, `${s.full_name} сейчас не на уроке`));
    } catch (e) {
      setNote(errorText(e));
    }
  };
  // to the top of the page, or right to a task on it (30.12.2026)
  const moveAll = (block_id?: number, line?: number) => {
    setPin(null);
    p.control({ action: "page", page, block_id, line });
  };
  const at = page === p.state.page ? p.state.task : null; // where the class was brought last
  const hereButton = (b: LiveBlock, line?: number, quiet = false) => (
    <TaskHere active={at?.block_id === b.id && (at.line ?? undefined) === line} quiet={quiet} onClick={() => moveAll(b.id, line)} />
  );
  const toggle = (v: boolean) => {
    setOpen(v);
    store("live.task.open", v);
  };
  const isHomework = p.homeworkFrom !== null && page >= p.homeworkFrom;

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-sm">
        <button className="flex items-center gap-1.5 font-semibold text-ink" onClick={() => toggle(!open)} aria-expanded={open}>
          <span className="text-slate-400">{open ? "▾" : "▸"}</span> {t("Task", "Задание")}
        </button>
        <button type="button" disabled={page <= 0} onClick={() => setPin(page - 1)} aria-label={t("Previous page", "Предыдущая страница")}
          className="rounded-md border border-slate-300 px-2 py-1 text-slate-600 hover:bg-slate-50 disabled:opacity-30">◀</button>
        <select className="max-w-72 rounded-md border border-slate-300 px-2 py-1" value={pin ?? "class"} aria-label={t("Task page", "Страница задания")}
          onChange={(e) => setPin(e.target.value === "class" ? null : Number(e.target.value))}>
          <option value="class">{t("Class page", "Страница класса")}: {p.state.page + 1}. {serverText(p.pages[p.state.page] ?? "")}</option>
          {p.pages.map((title, i) => (
            <option key={i} value={i}>
              {i + 1}. {serverText(title)}
            </option>
          ))}
        </select>
        <button type="button" disabled={page >= p.pages.length - 1} onClick={() => setPin(page + 1)} aria-label={t("Next page", "Следующая страница")}
          className="rounded-md border border-slate-300 px-2 py-1 text-slate-600 hover:bg-slate-50 disabled:opacity-30">▶</button>
        {isHomework && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">{t("homework", "домашка")}</span>}
        <button className={`rounded-lg px-3 py-1 font-medium ${page !== p.state.page || elsewhere.length ? "bg-brand text-white hover:opacity-90" : "border border-slate-300 text-slate-600"}`}
          onClick={() => moveAll()} title={t("This page opens for every student. The same button by a task brings them right to it", "У всех учеников откроется эта страница. Такая же кнопка у задания приводит прямо к нему")}>
          {t("Everyone here", "Все сюда")}
        </button>
        <label className="ml-auto flex items-center gap-1.5 text-slate-600">
          <input type="checkbox" checked={showKey} onChange={(e) => { setShowKey(e.target.checked); store("live.task.key", e.target.checked); }} />
          {t("with answers", "с ответами")}
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-100 px-4 py-2 text-xs text-slate-600">
        <span>{t("Here", "Здесь")}: {here.length ? here.map((s) => s.full_name).join(", ") : t("nobody", "никого")}</span>
        {!!elsewhere.length && (
          <>
            <span className="ml-2 text-slate-400">{t("move here", "перевести сюда")}:</span>
            {elsewhere.map((s) => (
              <button key={s.id} onClick={() => moveOne(s)} title={t(`Open this page for ${s.full_name}`, `Открыть ${s.full_name} эту страницу`)}
                className={`rounded-full border px-2 py-0.5 hover:border-brand hover:text-brand ${p.online.has(s.id) ? "border-slate-300" : "border-dashed border-slate-300 text-slate-400"}`}>
                {s.full_name} · {t("p.", "стр.")} {where(s) + 1}
              </button>
            ))}
          </>
        )}
        {note && <span className="ml-2 text-slate-500">{note}</span>}
      </div>
      {open && (
        <><div ref={panel} style={height === null ? { maxHeight: "55vh" } : { height, maxHeight: "85vh" }}
          className="overflow-y-auto border-t border-slate-100 bg-slate-50/60 p-4">
          {!shown.length ? (
            <p className="py-4 text-center text-sm text-slate-400">{t("This page is empty.", "На этой странице пусто.")}</p>
          ) : (
            <PageGrid layout={(p.layouts[page] ?? {}) as PageLayout} blocks={shown}
              render={(b) => b.type === "text" && b.content?.teacher_only ? (
                // notes for the teacher stay folded: the panel is often on a shared screen, and the page starts with the task
                <details key={b.id} className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2 text-sm">
                  <summary className="cursor-pointer font-medium text-amber-900">
                    {t("Note for the teacher", "Заметка для учителя")}: {plainText(String(b.content.text ?? "").split("\n")[0]).slice(0, 70)}
                  </summary>
                  <div className="mt-2"><RichText text={b.content.text ?? ""} /></div>
                </details>
              ) : (
                <div key={b.id} className={`border-slate-200 ${cardClass(b)}`}
                  data-mark-block={b.type === "text" ? b.id : undefined}>
                  {b.type !== "text" && <div className="-mt-1 mb-1 flow-root font-sans">{hereButton(b)}</div>}
                  {b.type === "speaking" && <SpeakingControl block={b} open={(p.state.cards_open ?? []).includes(b.id)} control={p.control} />}
                  {b.type === "quiz" && (
                    <div className="mb-3 flex flex-wrap items-center gap-3 font-sans text-sm">
                      <a href={`/live/${p.aid}/quiz/${b.id}`} target="_blank" rel="noopener"
                        className="rounded-lg bg-accent px-4 py-2 font-medium text-white hover:opacity-90">
                        {quizRuns(p.state.quiz) && p.state.quiz?.block_id === b.id ? t("Back to the quiz screen", "Вернуться на экран квиза") : t("Open the quiz screen", "Открыть экран квиза")} ↗
                      </a>
                      <span className="text-slate-600">{t("Opens in a new tab: share that tab in the call. Right answers appear there only after each question.",
                        "Откроется в новой вкладке: её и показывайте в звонке. Верные ответы там видны только после каждого вопроса.")}</span>
                    </div>
                  )}
                  <form onSubmit={(e) => e.preventDefault()}>
                    <BlockView id={b.id} type={b.type} content={b.content} readOnly
                      value={showKey && b.items.length ? keyAsValue(b) : undefined}
                      result={showKey && (b.items.length || b.type === "quiz") ? keyResult(b) : undefined}
                      teacherMarks={b.type === "text" ? marks[String(b.id)] : undefined}
                      spot={(line, task) => hereButton(b, line, !task)} />
                  </form>
                  {b.type === "team_writing" && <TeamEssays aid={p.aid} block={b} state={p.state} control={p.control} />}
                  {b.type === "text" && !!marks[String(b.id)]?.length && (
                    <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2 font-sans text-xs">
                      {(marks[String(b.id)] ?? []).map((q) => (
                        <button key={q} className="rounded-full border border-yellow-400 bg-yellow-50 px-2 py-0.5 hover:bg-yellow-100"
                          title={t("Remove this mark", "Снять это выделение")} onClick={() => mark({ block_id: b.id, quote: q })}>
                          {q.length > 30 ? `${q.slice(0, 30)}…` : q} ×
                        </button>
                      ))}
                      {!!marks[String(b.id)]?.length && (
                        <button className="text-slate-500 underline" onClick={() => mark({ block_id: b.id })}>
                          {t("clear", "снять все")}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )} />
          )}
        </div>
        <MarkButton key={page} panel={panel} onMark={mark} />
        <button type="button" aria-label={t("Resize task panel", "Изменить высоту панели заданий")}
          className="flex h-4 w-full touch-none cursor-row-resize items-center justify-center border-t border-slate-200 hover:bg-slate-100"
          onPointerDown={(e) => {
            if (!panel.current) return;
            drag.current = { y: e.clientY, height: panel.current.clientHeight };
            e.currentTarget.setPointerCapture(e.pointerId);
          }}
          onPointerMove={(e) => {
            if (drag.current) setHeight(resize(drag.current.height + e.clientY - drag.current.y));
          }}
          onLostPointerCapture={() => {
            drag.current = null;
            if (panel.current) store("live.task.height", panel.current.clientHeight);
          }}
          onKeyDown={(e) => {
            if (!panel.current || !["ArrowUp", "ArrowDown"].includes(e.key)) return;
            e.preventDefault();
            const next = resize(panel.current.clientHeight + (e.key === "ArrowUp" ? -24 : 24));
            setHeight(next);
            store("live.task.height", next);
          }}>
          <span className="h-1 w-12 rounded bg-slate-400" />
        </button></>
      )}
    </section>
  );
}

/** «Все сюда» by a task: the students' page scrolls to it. `quiet` — by any other line of a text: shown
 *  when the mouse is on that line. */
function TaskHere({ active, quiet, onClick }: { active: boolean; quiet: boolean; onClick: () => void }) {
  const t = useT();
  return (
    <button type="button" onClick={onClick} title={t("Bring every student to this task", "Привести всех учеников к этому заданию")}
      className={`float-right ml-2 select-none rounded-full border px-2 py-0.5 font-sans text-xs font-medium leading-4 ${
        active ? "border-brand bg-brand text-white" : "border-slate-300 bg-white text-slate-500 hover:border-brand hover:text-brand"} ${
        quiet && !active ? "opacity-0 focus-visible:opacity-100 group-hover/line:opacity-100" : ""}`}>
      {t("Everyone here", "Все сюда")}
    </button>
  );
}

/** IELTS Speaking in a live lesson: the teacher opens the Part 2 card for the students, and reads the
 *  questions of Parts 1 and 3, which only this panel has. They start folded: the screen may be shared. */
function SpeakingControl({ block: b, open, control }: { block: { id: number; content: any }; open: boolean; control: (body: object) => unknown }) {
  const t = useT();
  const { teacher_questions: questions, open_by_teacher: card } = b.content ?? {};
  if (!questions && !card) return null;
  const btn = "rounded-lg px-3 py-1.5 text-sm font-medium";
  return (
    <div className="mb-3 space-y-2 font-sans">
      {card && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <button type="button" className={`${btn} ${open ? "border border-slate-300 text-slate-700" : "bg-brand text-white"}`}
            onClick={() => control({ action: "card", block_id: b.id, on: !open })}>
            {open ? t("Hide the card", "Скрыть карточку") : t("Open the card for students", "Открыть карточку ученикам")}
          </button>
          <button type="button" className={`${btn} border border-slate-300 text-slate-700`} onClick={() => control({ action: "timer", minutes: 1 })}>
            {t("Start 1 minute", "Запустить 1 минуту")}
          </button>
          <span className={open ? "text-emerald-700" : "text-slate-500"}>
            {open ? t("Students see the card", "Ученики видят карточку") : t("Students don't see it yet", "Ученики её пока не видят")}
          </span>
        </div>
      )}
      {questions && (
        <details className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2 text-sm">
          <summary className="cursor-pointer font-medium text-amber-900">
            {t("Your questions: students don't see them", "Ваши вопросы: ученики их не видят")}
          </summary>
          <div className="mt-2 text-base"><RichText text={questions} /></div>
        </details>
      )}
    </div>
  );
}

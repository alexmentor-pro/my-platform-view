import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { BLOCK_LABELS } from "../blocks/Editors";
import { BlockView } from "../blocks/Views";
import { api, errorText, type BlockResult } from "../lib/api";
import { answered, handState, markEvidence, recordingUrl, TYPING_MS, type Ans, type LiveBlock, type LiveState, type LiveStudent } from "../lib/live";
import { actBtn, Empty } from "../lib/ui";
import { serverText, useT } from "../lib/i18n";
import { isShared } from "../lib/shared";
import { HandBadge } from "./HandBadge";
import { TeacherAnswer } from "./TeacherAnswer";

/** Gallery of the live lesson: one live tile per student showing the page that
 *  student has open; click a tile to see that student large (Esc — back).
 *  Every rendered block sits in its own <form>: choice blocks name their radios
 *  by block id, and a form keeps each student's radio group separate. */

interface Props {
  aid: string;
  blocks: LiveBlock[];
  pages: string[];
  students: LiveStudent[];
  state: LiveState;
  online: Set<number>;
  lastSeen: Record<number, number>;
  lastBlock: Record<number, number>;
  pageOf: Record<number, number>;
  control: (body: any) => unknown;
  teacherPage?: number; // the page the teacher looks at (may differ from the class page)
}

type Cell = "ok" | "bad" | "done" | "empty";

/** One cell per gradable item (writing / speaking: one cell per task). */
function cellsOf(blocks: LiveBlock[], s: LiveStudent): Cell[] {
  const out: Cell[] = [];
  for (const b of blocks) {
    const a = s.answers[b.id];
    if (b.items.length) {
      for (const it of b.items) out.push(!a || !answered(b, a.value, it) ? "empty" : a.items[it] ? "ok" : "bad");
    } else if (b.type === "writing") {
      out.push(String(a?.value?.text ?? "").trim() ? "done" : "empty");
    } else if (b.type === "speaking") {
      out.push(a?.value?.media ? "done" : "empty");
    }
  }
  return out;
}

/** Colour only what the student actually answered: empty items stay neutral. */
function resultOf(b: LiveBlock, a: Ans | undefined, solution: boolean): BlockResult | undefined {
  if (!a) return undefined;
  const items = Object.fromEntries(Object.entries(a.items).filter(([it]) => answered(b, a.value, it)));
  return { points: a.points, max_points: a.max_points, items, solution: solution ? b.answer_key : null };
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.getBoundingClientRect().width);
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

const BAR: Record<Cell, string> = { ok: "bg-emerald-400", bad: "bg-red-400", done: "bg-sky-400", empty: "bg-slate-200" };

function Progress({ cells, className = "" }: { cells: Cell[]; className?: string }) {
  const t = useT();
  if (!cells.length) return <div className={`px-2.5 py-1 text-[11px] text-slate-400 ${className}`}>{t("no tasks on this page", "нет заданий на странице")}</div>;
  const n = (c: Cell) => cells.filter((x) => x === c).length;
  const parts = (["ok", "bad", "done"] as const).map((c) => ({ c, n: n(c) })).filter((x) => x.n);
  const filled = cells.length - n("empty");
  return (
    <div className={`flex items-center gap-2 px-2.5 py-1 ${className}`}
      title={t(`right ${n("ok")} · wrong ${n("bad")}${n("done") ? ` · writing/speaking ${n("done")}` : ""} · no answer ${n("empty")}`,
        `верно ${n("ok")} · ошибок ${n("bad")}${n("done") ? ` · письмо/устно ${n("done")}` : ""} · без ответа ${n("empty")}`)}>
      <div className="flex h-2 flex-1 overflow-hidden rounded-full bg-slate-200">
        {parts.map((x) => <span key={x.c} className={BAR[x.c]} style={{ width: `${(x.n * 100) / cells.length}%` }} />)}
      </div>
      <span className="text-[11px] tabular-nums text-slate-500">{filled}/{cells.length}</span>
    </div>
  );
}

function Dot({ on }: { on: boolean }) {
  const t = useT();
  return <span className={`inline-block h-2 w-2 shrink-0 rounded-full ${on ? "bg-emerald-500" : "bg-slate-300"}`} title={on ? t("in the lesson", "на уроке") : t("offline", "не в сети")} />;
}

interface Where {
  page: number; // the page shown for this student
  known: boolean; // did the student report it (otherwise: the teacher's page)
}

function whereIs(s: LiveStudent, pageOf: Record<number, number>, state: LiveState, nPages: number): Where {
  const p = pageOf[s.id];
  const known = p !== undefined && p < nPages;
  return { page: known ? p : state.page, known };
}

function OtherPage({ page, known, teacherPage, pages }: Where & { teacherPage: number; pages: string[] }) {
  const t = useT();
  if (!known || page === teacherPage) return null;
  return (
    <span className="shrink-0 rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-800"
      title={`${t("The student is on another page", "Ученик на другой странице")}: ${page + 1}. ${serverText(pages[page] ?? "")}`}>
      {t("p.", "стр.")} {page + 1}
    </span>
  );
}

// ── tile ────────────────────────────────────────────────────────────────

interface TileProps {
  s: LiveStudent;
  blocks: LiveBlock[];
  pages: string[];
  page: number;
  known: boolean;
  teacherPage: number;
  online: boolean;
  typing: boolean;
  lastBlockId: number | undefined;
  active: boolean;
  height: string;
  onOpen: (id: number) => void;
}

const Tile = memo(function Tile({ s, blocks, pages, page, known, teacherPage, online, typing, lastBlockId, active, height, onOpen }: TileProps) {
  const t = useT(); // memo: the tile follows the language switch through the context
  const [body, width] = useWidth<HTMLDivElement>();
  const hovered = useRef(false);
  const shown = useMemo(() => blocks.filter((b) => b.page_index === page), [blocks, page]);
  const cells = useMemo(() => cellsOf(shown, s), [shown, s]);
  const handed = shown.filter((b) => handState(b, s.answers[b.id]) === "handed").length;
  // BlockView is laid out for ~640px; tiles show it scaled down.
  const zoom = Math.max(0.3, Math.min(1, (width || 640) / 640));

  // Follow the student: bring the task being answered into view (unless the teacher is looking at this tile).
  useEffect(() => {
    const box = body.current;
    if (!typing || lastBlockId === undefined || hovered.current || !box) return;
    const el = box.querySelector(`[data-block="${lastBlockId}"]`);
    if (!el) return;
    const top = el.getBoundingClientRect().top - box.getBoundingClientRect().top;
    if (top < 0 || top > box.clientHeight * 0.6) box.scrollTo({ top: box.scrollTop + top - 6, behavior: "smooth" });
  }, [typing, lastBlockId, s.answers, body]);

  return (
    <div role="button" tabIndex={0} aria-label={`${t("Open", "Открыть")}: ${s.full_name}`}
      onClick={() => onOpen(s.id)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onOpen(s.id);
        }
      }}
      className={`flex cursor-pointer flex-col overflow-hidden rounded-xl border bg-white shadow-sm outline-none transition focus-visible:ring-2 focus-visible:ring-brand/40 ${
        active ? "border-brand ring-2 ring-brand/30" : "border-slate-200 hover:border-brand/50"} ${!online && !s.submitted ? "opacity-60" : ""}`}
      style={{ height }}>
      <div className="flex items-center gap-1.5 border-b border-slate-100 px-2.5 pt-1.5 pb-1 text-sm">
        <Dot on={online} />
        <span className="truncate font-medium" title={s.full_name}>{s.full_name}</span>
        {typing && <span className="shrink-0 animate-pulse text-[11px] text-brand">{t("typing…", "печатает…")}</span>}
        <span className="ml-auto flex shrink-0 items-center gap-1">
          {s.submitted && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">{t("handed in", "сдал")}</span>}
          {shown.length > 0 && (
            // tasks of this page the student has handed in: solid blue when all of them are
            <span className={`rounded-full border px-1.5 py-0.5 text-[11px] font-semibold tabular-nums ${handed === shown.length ? "border-brand bg-brand text-white" : handed ? "border-brand text-brand" : "border-slate-200 text-slate-400"}`}
              title={t(`Handed in on this page: ${handed} of ${shown.length}`, `Сдано на этой странице: ${handed} из ${shown.length}`)}>
              ✓ {handed}/{shown.length}
            </span>
          )}
          <OtherPage page={page} known={known} teacherPage={teacherPage} pages={pages} />
        </span>
      </div>
      <Progress cells={cells} />
      <div ref={body} className="min-h-0 flex-1 overflow-y-auto border-t border-slate-100"
        onMouseEnter={() => (hovered.current = true)} onMouseLeave={() => (hovered.current = false)}>
        <form className="relative space-y-2 p-3" style={{ zoom }} onSubmit={(e) => e.preventDefault()}>
          {shown.length ? (
            shown.map((b) => {
              const a = s.answers[b.id];
              return (
                <div key={b.id} data-block={b.id}
                  className={`rounded-lg p-1.5 ${a?.submitted ? "border-2 border-brand" : typing && lastBlockId === b.id ? "bg-brand/5 ring-2 ring-brand/40" : ""}`}>
                  {handState(b, a) !== "none" && <div className="mb-1 flex justify-end [&>span]:text-base"><HandBadge state={handState(b, a)} /></div>}
                  <BlockView id={b.id} type={b.type} content={b.content} value={a?.value} notes={a?.notes} readOnly result={resultOf(b, a, false)} />
                </div>
              );
            })
          ) : (
            <p className="py-6 text-center text-slate-400">{t("No tasks on this page.", "На этой странице нет заданий.")}</p>
          )}
          {/* the tile is a picture: clicks open the student, nothing inside is interactive */}
          <div className="absolute inset-0" aria-hidden />
        </form>
      </div>
    </div>
  );
});

// ── focus ───────────────────────────────────────────────────────────────

// quick hints the teacher sends to a student, in the interface language
const HINTS: [string, string][] = [
  ["Check again", "Проверь ещё раз"], ["Read the task again", "Перечитай задание"],
  ["Almost right — find the mistake", "Почти верно — найди ошибку"], ["Look at the context", "Посмотри на контекст"],
];

function HintBox({ aid, studentId, blockId, online, onClose }: {
  aid: string; studentId: number; blockId: number | null; online: boolean; onClose: () => void;
}) {
  const t = useT();
  const [text, setText] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  const send = async () => {
    if (!text.trim()) return;
    setStatus("sending");
    try {
      const r = await api<{ online: boolean }>(`/live/${aid}/hint`, {
        method: "POST",
        json: { student_id: studentId, text, block_id: blockId },
      });
      setStatus(r.online ? "sent" : "offline");
      if (r.online) {
        setText("");
        timer.current = setTimeout(onClose, 1500);
      }
    } catch (e) {
      setStatus(errorText(e));
    }
  };
  return (
    <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
      <div className="mb-2 flex flex-wrap gap-1.5">
        {HINTS.map(([en, ru]) => (
          <button key={en} className="rounded-full border border-amber-300 bg-white px-2 py-0.5 text-xs text-amber-900 hover:bg-amber-100"
            onClick={() => setText(t(en, ru))}>
            {t(en, ru)}
          </button>
        ))}
      </div>
      <textarea autoFocus rows={2} maxLength={500} value={text} placeholder={t("Only this student will see the hint", "Подсказку увидит только этот ученик")}
        className="w-full rounded-md border border-amber-300 bg-white px-2 py-1.5 outline-none focus:ring-2 focus:ring-amber-200"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send();
          if (e.key === "Escape") onClose();
        }} />
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <button className="rounded-lg bg-amber-500 px-3 py-1 font-medium text-white disabled:opacity-50"
          disabled={!text.trim() || status === "sending"} onClick={send}>
          {t("Send", "Отправить")}
        </button>
        <button className={actBtn("muted")} onClick={onClose}>{t("Cancel", "Отмена")}</button>
        <span className="text-xs">
          {status === "sent" ? <span className="text-emerald-700">{t("Sent ✓", "Отправлено ✓")}</span>
            : status === "offline" ? <span className="text-amber-800">{t("The student is offline — the hint didn't get through", "Ученик не в сети — подсказка не дошла")}</span>
            : status && status !== "sending" ? <span className="text-red-600">{status}</span>
            : !online ? <span className="text-amber-800">{t("the student isn't in the lesson now", "ученик сейчас не на уроке")}</span>
            : <span className="text-slate-400">{t("Ctrl+Enter — send", "Ctrl+Enter — отправить")}</span>}
        </span>
      </div>
    </div>
  );
}

function Focus({ p, s, where, typing, lastBlockId, onClose }: {
  p: Props; s: LiveStudent; where: Where; typing: boolean; lastBlockId: number | undefined; onClose: () => void;
}) {
  const t = useT();
  const [pin, setPin] = useState<number | null>(null); // a page the teacher picked; null — follow the student
  const [hintFor, setHintFor] = useState<number | "all" | null>(null);
  const [moved, setMoved] = useState<string | null>(null);
  useEffect(() => {
    setPin(null);
    setHintFor(null);
    setMoved(null);
  }, [s.id]);
  // finished early → open the next task (or the homework) for this student only
  const moveHere = async (pageIndex: number) => {
    try {
      const r = await api<{ online: boolean }>(`/live/${p.aid}/goto`, {
        method: "POST",
        json: { student_id: s.id, page: pageIndex },
      });
      setMoved(r.online ? t("opened ✓", "открыто ✓") : t("the student isn't in the lesson", "ученик не на уроке"));
      if (r.online) setPin(null);
    } catch (e) {
      setMoved(errorText(e));
    }
  };
  const page = pin ?? where.page;
  const shown = p.blocks.filter((b) => b.page_index === page);
  const online = p.online.has(s.id);
  const spot = p.state.spotlight;
  const hintBox = (blockId: number | null) => (
    <HintBox aid={p.aid} studentId={s.id} blockId={blockId} online={online} onClose={() => setHintFor(null)} />
  );

  return (
    <section className="min-w-0 rounded-xl border border-brand/40 bg-white shadow-sm">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 py-3">
        <Dot on={online} />
        <h2 className="text-lg font-semibold">{s.full_name}</h2>
        {typing && <span className="animate-pulse text-xs text-brand">{t("typing…", "печатает…")}</span>}
        {s.submitted && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600">{t("handed in", "сдал")}</span>}
        <OtherPage {...where} teacherPage={p.teacherPage ?? p.state.page} pages={p.pages} />
        <span className="ml-auto flex flex-wrap items-center gap-2 text-sm">
          <select className="max-w-60 rounded-md border border-slate-300 px-2 py-1" value={pin ?? "auto"}
            onChange={(e) => setPin(e.target.value === "auto" ? null : Number(e.target.value))}>
            <option value="auto">{t("Where the student is: p.", "Где ученик: стр.")} {where.page + 1}</option>
            {p.pages.map((title, i) => <option key={i} value={i}>{i + 1}. {serverText(title)}</option>)}
          </select>
          {pin !== null && pin !== where.page && (
            <button className="rounded-lg bg-brand px-3 py-1 font-medium text-white hover:opacity-90" onClick={() => moveHere(pin)}
              title={t("The chosen page opens for this student", "У этого ученика откроется выбранная страница")}>
              {t("Move here", "Перевести сюда")}
            </button>
          )}
          {moved && <span className="text-xs text-slate-500">{moved}</span>}
          <button className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1 text-amber-900 hover:bg-amber-100"
            onClick={() => setHintFor(hintFor === "all" ? null : "all")}>
            💡 {t("Hint for the student", "Подсказка ученику")}
          </button>
          <button className="rounded-lg px-2 py-1 text-slate-500 hover:bg-slate-100" title={t("Back to the gallery (Esc)", "Вернуться к галерее (Esc)")} onClick={onClose}>
            ✕
          </button>
        </span>
      </div>
      <Progress cells={cellsOf(shown, s)} className="px-4" />
      <div className="space-y-4 p-4 pt-2">
        {hintFor === "all" && hintBox(null)}
        {!shown.length && <Empty>{t("No tasks on this page.", "На этой странице нет заданий.")}</Empty>}
        {shown.map((b) => {
          const a = s.answers[b.id];
          const spotted = spot?.block_id === b.id;
          return (
            <div key={b.id} className={`rounded-lg border p-3 ${typing && lastBlockId === b.id ? "border-brand/50 ring-2 ring-brand/20" : "border-slate-200"}`}>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <span className="flex flex-wrap items-center gap-2">
                  {BLOCK_LABELS[b.type]}
                  {a && a.max_points ? ` · ${a.points}/${a.max_points}` : ""}
                  <HandBadge state={handState(b, a)} />
                </span>
                <span className="flex flex-wrap gap-3">
                  {spotted && (
                    <button className="rounded bg-indigo-50 px-1.5 text-indigo-700" onClick={() => p.control({ action: "spotlight", spotlight: null })}>
                      {t("shown to everyone · remove", "показано всем · убрать")}
                    </button>
                  )}
                  {a && (
                    <>
                      <button className={actBtn()}
                        onClick={() => p.control({ action: "spotlight", spotlight: { block_id: b.id, value: a.value, label: "", students: [s.id] } })}>
                        {t("show to everyone", "показать всем")}
                      </button>
                      <button className={actBtn()}
                        onClick={() => p.control({ action: "spotlight", spotlight: { block_id: b.id, value: a.value, label: s.full_name, students: [s.id] } })}>
                        {t("with the name", "с именем")}
                      </button>
                    </>
                  )}
                  <button className={actBtn("hint")} onClick={() => setHintFor(hintFor === b.id ? null : b.id)}>
                    {t("hint", "подсказка")}
                  </button>
                </span>
              </div>
              {hintFor === b.id && hintBox(b.id)}
              <form onSubmit={(e) => e.preventDefault()}>
                {a && isShared(b.type) ? (
                  <TeacherAnswer key={s.id} aid={p.aid} studentId={s.id} b={b} a={a} result={resultOf(b, a, true)} />
                ) : <BlockView id={b.id} type={b.type} content={b.content} value={a?.value} readOnly result={resultOf(b, a, true)}
                  audioUrl={recordingUrl(p.aid, s.id, b, a)}
                  evidenceMarks={a?.marks} evidenceAuto={a?.auto}
                  onMarkEvidence={a ? (item, ok) => markEvidence(p.aid, s.id, b.id, item, ok).catch(() => {}) : undefined} />}
              </form>
            </div>
          );
        })}
      </div>
    </section>
  );
}

// ── gallery ─────────────────────────────────────────────────────────────

const COLS = [3, 4, 5, 6];
function savedCols(): number {
  try {
    const n = Number(localStorage.getItem("live.gallery.cols"));
    return COLS.includes(n) ? n : 5;
  } catch {
    return 5;
  }
}

export default function LiveGallery(p: Props) {
  const t = useT();
  const [focus, setFocus] = useState<number | null>(null);
  const [cols, setCols] = useState(savedCols);
  const [box, width] = useWidth<HTMLDivElement>();
  const focused = p.students.find((s) => s.id === focus);

  useEffect(() => {
    if (focus === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if ((e.target as HTMLElement | null)?.closest?.("input, textarea, select")) return;
      setFocus(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [focus]);

  const pickCols = (n: number) => {
    setCols(n);
    try {
      localStorage.setItem("live.gallery.cols", String(n));
    } catch {
      /* private mode */
    }
  };

  if (!p.students.length) return <Empty>{t("No students in the group.", "В группе нет учеников.")}</Empty>;

  const now = Date.now();
  const info = (s: LiveStudent) => ({
    where: whereIs(s, p.pageOf, p.state, p.pages.length),
    typing: now - (p.lastSeen[s.id] ?? 0) < TYPING_MS,
  });
  const tile = (s: LiveStudent, height: string) => {
    const { where, typing } = info(s);
    return (
      <Tile key={s.id} s={s} blocks={p.blocks} pages={p.pages} page={where.page} known={where.known} teacherPage={p.teacherPage ?? p.state.page}
        online={p.online.has(s.id)} typing={typing} lastBlockId={p.lastBlock[s.id]} active={s.id === focus}
        height={height} onOpen={setFocus} />
    );
  };

  // Columns: the teacher's choice, fewer when the window is too narrow for it.
  const fit = Math.max(1, Math.min(cols, Math.floor((width || 1600) / 230)));
  const rows = Math.ceil(p.students.length / fit);
  const height = rows > 1 ? "max(300px, calc((100vh - 300px) / 2))" : "max(340px, calc(100vh - 300px))";

  return (
    <div ref={box} className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-slate-500">
        {focused ? (
          <button className="rounded-lg border border-slate-300 bg-white px-3 py-1 text-sm text-slate-700 hover:bg-slate-50" onClick={() => setFocus(null)}>
            ← {t("All students", "Все ученики")} <span className="text-slate-400">(Esc)</span>
          </button>
        ) : (
          <span>{t("Click a student to see them large.", "Нажмите на ученика, чтобы открыть его крупно.")}</span>
        )}
        <span className="flex items-center gap-3">
          <span className="flex items-center gap-1"><span className="inline-block h-2 w-3 rounded-sm bg-emerald-400" />{t("right", "верно")}</span>
          <span className="flex items-center gap-1"><span className="inline-block h-2 w-3 rounded-sm bg-red-400" />{t("wrong", "ошибка")}</span>
          <span className="flex items-center gap-1"><span className="inline-block h-2 w-3 rounded-sm bg-sky-400" />{t("writing/speaking", "письмо/устно")}</span>
          <span className="flex items-center gap-1"><span className="inline-block h-2 w-3 rounded-sm bg-slate-200" />{t("no answer", "нет ответа")}</span>
          <span className="flex items-center gap-1"><span className="rounded bg-amber-100 px-1 text-amber-800">{t("p. N", "стр. N")}</span>{t("not on your page", "не на вашей странице")}</span>
        </span>
        {!focused && (
          <span className="ml-auto flex items-center gap-1">
            {t("Per row", "В ряд")}:
            {COLS.map((n) => (
              <button key={n} onClick={() => pickCols(n)}
                className={`rounded px-2 py-0.5 ${n === cols ? "bg-brand text-white" : "border border-slate-300 bg-white text-slate-600 hover:bg-slate-50"}`}>
                {n}
              </button>
            ))}
          </span>
        )}
      </div>

      {focused ? (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Focus p={p} s={focused} {...info(focused)} lastBlockId={p.lastBlock[focused.id]} onClose={() => setFocus(null)} />
          <div className="lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto">
            {p.students.length > 1 ? (
              <div className="grid grid-cols-2 gap-2">
                {p.students.filter((s) => s.id !== focused.id).map((s) => tile(s, "220px"))}
              </div>
            ) : (
              <Empty>{t("No other students.", "Других учеников нет.")}</Empty>
            )}
          </div>
        </div>
      ) : (
        <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(${fit}, minmax(0, 1fr))` }}>
          {p.students.map((s) => tile(s, height))}
        </div>
      )}
    </div>
  );
}

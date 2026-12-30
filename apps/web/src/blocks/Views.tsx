import type { QuizQuestion } from "../lib/quiz";
import { TeamEssay } from "./TeamWriting";
import { Lock, ClipboardList, Lightbulb, MessagesSquare, Ruler, Target, type LucideIcon } from "lucide-react";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { BlockResult, BlockType, FeedbackError } from "../lib/api";
import { Inline, RichText, Said, plainText, TaskInstruction, type Spot } from "../lib/text";
import { seededShuffle, wordCount, type Card } from "./formats";
import { useT } from "../lib/i18n";

import { DraftFields, WritingClinic } from "./WritingClinic";
import { pieces, SharedText, type Note } from "./SharedText";
import type { Mark, Notes } from "../lib/shared";

/** A writing task beside its answer (21.12.2026): only the task, only the answer, or both side by side. */
export type WritingPart = "prompt" | "answer" | "split";

export interface ViewProps {
  part?: WritingPart; // writing only
  original?: string;
  originalParts?: string[];
  previewClinic?: boolean;
  id: number;
  type: BlockType;
  content: any;
  value?: any;
  onChange?: (v: any) => void;
  result?: BlockResult;
  readOnly?: boolean;
  highlight?: FeedbackError[]; // writing: errors from the AI review, marked in the text
  audioUrl?: string | null; // speaking: the saved recording
  upload?: (blob: Blob) => Promise<void>; // speaking: send a new recording
  onRecordingBusy?: (busy: boolean) => void;
  // Evidence in reading tasks (10.12.2026): quotes are in value.evidence {question: quote}
  evidenceMarks?: Record<string, boolean>; // the teacher's verdicts
  evidenceAuto?: Record<string, boolean>; // the platform's check against the key's quotes
  onPickEvidence?: (question: string) => void; // student: start picking a quote in the text
  pickingEvidence?: string | null; // the question a quote is being picked for
  onMarkEvidence?: (question: string, ok: boolean | null) => void; // teacher: right place or not
  // matching «Gap A … Gap F» with its text on the same page (12.12.2026): the parts go right into the text
  passage?: string;
  // reading / listening on a live lesson (16.12.2026): the student may mark «?» the options they hesitate
  // between; stored as value.doubts {question: options}, shown to the teacher
  doubtful?: boolean;
  // teacher-controlled listening on a live lesson (16.12.2026): the record follows the teacher
  audioSync?: { playing: boolean; position: number; at: string } | null;
  // places the teacher marks in a shown audioscript / text on a live lesson (18.12.2026)
  teacherMarks?: string[];
  spot?: Spot; // live panel: «Все сюда» at the lines of a text
  // an answer in words on a live lesson (30.12.2026): the student and the teacher both write in it
  shared?: boolean;
  notes?: Notes; // what the teacher marked and wrote in it
  onNote?: (note: Note) => void; // teacher: with it the texts of an answer can be edited although it is readOnly
}

const hasQuestionNumber = (text: string | undefined) => /^\s*(?:\*\*)?\d{1,3}(?:[–-]\d{1,3})?[.)](?:\*\*)?\s/.test(text ?? "");

/** A student's evidence quote under a question, with the teacher's verdict. */
function Evidence({ quote, mark, auto, onRemove, onMark }: {
  quote: string; mark: boolean | undefined; auto?: boolean; onRemove?: () => void; onMark?: (ok: boolean | null) => void;
}) {
  const t = useT();
  const shown = mark ?? auto; // the teacher's word wins over the platform's check
  const tone = shown === true ? "border-emerald-500 bg-emerald-50" : shown === false ? "border-red-500 bg-red-50" : "border-sky-300 bg-sky-50";
  return (
    <div className={`mt-2 rounded-md border-l-4 px-3 py-1.5 text-sm ${tone}`}>
      <div className="flex items-start gap-2">
        <span className="min-w-0 flex-1 italic text-slate-800">📎 «{quote}»</span>
        {onRemove && (
          <button type="button" onClick={onRemove} className="shrink-0 text-slate-400 hover:text-red-600" aria-label={t("Remove the quote", "Убрать цитату")}>✕</button>
        )}
      </div>
      {mark !== undefined ? (
        <p className={`mt-0.5 text-xs font-semibold ${mark ? "text-emerald-700" : "text-red-700"}`}>
          {mark ? t("✓ The teacher confirmed this evidence", "✓ Учитель подтвердил доказательство") : t("✗ Not the right place — look again", "✗ Не то место — поищите ещё")}
        </p>
      ) : auto !== undefined && (
        <p className={`mt-0.5 text-xs font-semibold ${auto ? "text-emerald-700" : "text-red-700"}`}>
          {onMark
            ? (auto ? t("auto-check: matches the key", "автопроверка: совпадает с ключом") : t("auto-check: not the key's place", "автопроверка: не то место по ключу"))
            : (auto ? t("✓ Right place in the text", "✓ Доказательство найдено верно") : t("✗ This place doesn't prove the answer", "✗ Это место не доказывает ответ"))}
        </p>
      )}
      {onMark && (
        <span className="mt-1 flex gap-1.5">
          <button type="button" onClick={() => onMark(mark === true ? null : true)}
            className={`rounded border px-2 py-0.5 text-xs ${mark === true ? "border-emerald-600 bg-emerald-600 text-white" : "border-emerald-400 text-emerald-700"}`}>
            ✓ {t("right place", "верно")}
          </button>
          <button type="button" onClick={() => onMark(mark === false ? null : false)}
            className={`rounded border px-2 py-0.5 text-xs ${mark === false ? "border-red-600 bg-red-600 text-white" : "border-red-400 text-red-700"}`}>
            ✗ {t("not it", "не то")}
          </button>
        </span>
      )}
    </div>
  );
}

/** Student text with AI-found errors underlined (hover shows the correction) and the teacher's notes. */
export function Highlighted({ text, errors, marks }: { text: string; errors: FeedbackError[]; marks?: Mark[] }) {
  return <div className="whitespace-pre-wrap break-words rounded-lg border border-slate-200 bg-white p-3 leading-relaxed">{pieces(text, marks, errors)}</div>;
}

/** Word cards (3.8): flip, mark «знаю» / «ещё учу», repeat the ones still being learnt.
 *  Practice only: the marks are saved like answers, never scored. */
function Cards({ id, content: c, value, onChange, readOnly }: ViewProps) {
  const t = useT();
  const all: Card[] = c.cards ?? [];
  const order = useMemo(() => (c.shuffle !== false ? seededShuffle(all, id) : all), [all, id, c.shuffle]);
  const known = new Set<string>(value?.known ?? []);
  const learning = new Set<string>((value?.learning ?? []).filter((x: string) => !known.has(x)));
  const [view, setView] = useState<"cards" | "list">("cards");
  const [onlyLearning, setOnlyLearning] = useState(false);
  const [i, setI] = useState(0);
  const [flipped, setFlipped] = useState(false);
  const deck = onlyLearning ? order.filter((x) => !known.has(x.id)) : order;
  const cur = deck[i];
  const status = (cid: string) => (known.has(cid) ? "known" : learning.has(cid) ? "learning" : "");
  const chip = (cid: string) =>
    status(cid) === "known" ? (
      <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs text-emerald-800">{t("know it", "знаю")}</span>
    ) : status(cid) === "learning" ? (
      <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800">{t("learning", "учу")}</span>
    ) : null;

  function mark(cid: string, kind: "known" | "learning") {
    const k = new Set(known);
    const l = new Set(learning);
    if (kind === "known") {
      k.add(cid);
      l.delete(cid);
    } else {
      l.add(cid);
      k.delete(cid);
    }
    onChange?.({ known: [...k], learning: [...l] });
    setFlipped(false);
    // A card marked known is removed from this filtered deck.
    if (!onlyLearning || kind !== "known") setI((n) => n + 1);
  }
  function restart(learningOnly: boolean) {
    setOnlyLearning(learningOnly);
    setI(0);
    setFlipped(false);
  }

  const summary = (
    <span className="text-sm text-slate-600">
      {t("I know", "Знаю")} <b className="text-emerald-700">{known.size}</b> {t("of", "из")} {all.length}
      {learning.size > 0 && <> · {t("learning", "учу")} <b className="text-amber-700">{learning.size}</b></>}
    </span>
  );

  const list = (
    <ul className="divide-y divide-slate-100 text-sm">
      {order.map((x) => (
        <li key={x.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-1.5">
          <b className="font-medium">{x.front}</b>
          {x.back && <span className="text-slate-600">— {x.back}</span>}
          <span className="ml-auto">{chip(x.id)}</span>
          {x.example && <i className="basis-full text-slate-500">{x.example}</i>}
          {x.image && <img src={x.image} alt="" loading="lazy" className="max-h-20 max-w-36 rounded object-contain" />}
        </li>
      ))}
    </ul>
  );

  if (readOnly)
    return (
      <div className="space-y-2">
        {summary}
        <details>
          <summary className="cursor-pointer text-sm text-brand">{t("all words", "все слова")}</summary>
          {list}
        </details>
      </div>
    );

  return (
    <div className="space-y-3">
      {c.instruction && <p className="text-sm font-medium">{c.instruction}</p>}
      <div className="flex flex-wrap items-center gap-3">
        {summary}
        <div className="ml-auto flex gap-1 rounded-lg bg-slate-100 p-0.5 text-xs">
          {(["cards", "list"] as const).map((v) => (
            <button key={v} type="button" onClick={() => setView(v)}
              className={`rounded-md px-2 py-1 ${view === v ? "bg-white shadow-sm" : "text-slate-600"}`}>
              {v === "cards" ? t("Cards", "Карточки") : t("List", "Списком")}
            </button>
          ))}
        </div>
      </div>

      {view === "list" ? (
        list
      ) : cur ? (
        <div className="space-y-3">
          <button type="button" onClick={() => setFlipped((f) => !f)}
            className="flex min-h-40 w-full flex-col items-center justify-center gap-2 rounded-xl border-2 border-slate-200 bg-white p-5 text-center shadow-sm hover:border-brand/50">
            <span className="text-2xl font-semibold">{cur.front}</span>
            {flipped ? (
              <>
                {cur.back && <span className="text-lg text-slate-700">{cur.back}</span>}
                {cur.example && <i className="text-sm text-slate-500">{cur.example}</i>}
                {cur.image && <img src={cur.image} alt="" className="max-h-48 max-w-full rounded object-contain" />}
              </>
            ) : (
              <span className="text-xs text-slate-400">{t("tap to flip", "нажмите, чтобы перевернуть")}</span>
            )}
          </button>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => mark(cur.id, "learning")}
              className="flex-1 rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-sm font-medium text-amber-800 hover:bg-amber-100">
              {t("Still learning", "Ещё учу")}
            </button>
            <button type="button" onClick={() => mark(cur.id, "known")}
              className="flex-1 rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-2 text-sm font-medium text-emerald-800 hover:bg-emerald-100">
              {t("I know it", "Знаю")}
            </button>
          </div>
          <div className="flex items-center justify-between text-xs text-slate-500">
            <button type="button" disabled={i === 0} onClick={() => { setI((n) => n - 1); setFlipped(false); }}
              className="disabled:opacity-40">← {t("back", "назад")}</button>
            <span>{i + 1} / {deck.length}{onlyLearning && t(" (only the ones I'm learning)", " (только те, что учу)")} {chip(cur.id)}</span>
          </div>
        </div>
      ) : (
        <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-5 text-center">
          <p className="font-medium">
            {deck.length === 0 && onlyLearning ? t("All words are marked as known!", "Все слова отмечены как известные!") : t("Deck done!", "Колода пройдена!")}
          </p>
          <div className="flex flex-wrap justify-center gap-2">
            {all.length - known.size > 0 && (
              <button type="button" onClick={() => restart(true)}
                className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white">
                {t("Review the ones I'm still learning", "Повторить те, что ещё учу")} ({all.length - known.size})
              </button>
            )}
            <button type="button" onClick={() => restart(false)}
              className="rounded-lg border border-slate-300 px-4 py-2 text-sm">{t("All cards from the start", "Все карточки сначала")}</button>
          </div>
        </div>
      )}
    </div>
  );
}

function fmtSec(s: number) {
  return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}

/** Spoken answer: record in the browser (MediaRecorder), listen, re-record, upload. */
function Speaking({ content: c, readOnly, audioUrl, upload, onRecordingBusy }: ViewProps) {
  const t = useT();
  const [rec, setRec] = useState<MediaRecorder | null>(null);
  const [sec, setSec] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [local, setLocal] = useState<string | null>(null);
  const max = c.max_seconds ?? 120;
  // the teacher may open another page while the student is still recording: stop and save what was said,
  // so that the microphone does not go on recording out of sight
  useEffect(() => () => { if (rec?.state === "recording") rec.stop(); }, [rec]);

  async function start() {
    setErr(null);
    onRecordingBusy?.(true);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      let secs = 0;
      const timer = setInterval(() => {
        secs += 1;
        setSec(secs);
        if (secs >= max) mr.stop();
      }, 1000);
      mr.ondataavailable = (e) => chunks.push(e.data);
      mr.onstop = async () => {
        clearInterval(timer);
        stream.getTracks().forEach((x) => x.stop());
        setRec(null);
        const blob = new Blob(chunks, { type: mr.mimeType || "audio/webm" });
        setLocal(URL.createObjectURL(blob));
        if (upload) {
          setBusy(true);
          try {
            await upload(blob);
          } catch {
            setErr(t("The recording couldn't be saved. Try again.", "Не удалось сохранить запись. Попробуйте ещё раз."));
          } finally {
            setBusy(false);
          }
        }
        onRecordingBusy?.(false);
      };
      setSec(0);
      mr.start();
      setRec(mr);
    } catch {
      onRecordingBusy?.(false);
      setErr(t("No access to the microphone. Allow it in your browser settings.", "Нет доступа к микрофону. Разрешите его в настройках браузера."));
    }
  }

  const src = local ?? audioUrl ?? null;
  // a Part 2 card the teacher has not opened yet: no text comes from the server, nothing to record
  if (c.hidden && !rec)
    return (
      <div className="rounded-xl border-2 border-dashed border-slate-300 bg-slate-50 px-4 py-6 text-center font-sans text-slate-600">
        <Lock size={20} aria-hidden className="mx-auto mb-2 text-slate-400" />
        {t("Your teacher will open this card.", "Эту карточку откроет учитель.")}
      </div>
    );
  return (
    <div>
      <TaskInstruction text={c.instruction} />
      <div className={c.part === "2" ? "mb-4 rounded-xl border-2 border-brand/40 bg-white px-5 py-4 font-sans shadow-sm" : "mb-3 rounded-lg bg-slate-50 p-3"}><RichText text={c.prompt} /></div>
      {src && <audio controls src={src} className="mb-2 w-full" />}
      {!readOnly && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          {rec ? (
            <button className="rounded-lg bg-red-600 px-4 py-2 text-white" onClick={() => rec.stop()}>
              ■ {t("Stop", "Остановить")} ({fmtSec(sec)} / {fmtSec(max)})
            </button>
          ) : (
            <button className="rounded-lg bg-brand px-4 py-2 text-white disabled:opacity-50" disabled={busy || !upload} onClick={start}>
              ● {src ? t("Record again", "Перезаписать") : t("Record your answer", "Записать ответ")}
            </button>
          )}
          <span className="text-slate-500">{busy ? t("Saving…", "Сохраняем…") : src && !rec ? t("Recording saved", "Запись сохранена") : `${t("up to", "до")} ${fmtSec(max)}`}</span>
        </div>
      )}
      {err && <p className="mt-1 text-sm text-red-600">{err}</p>}
    </div>
  );
}

// Results in clear colours (10.12.2026): students saw the old pale tints as black and white, and
// disabled fields are greyed by the browser — so the colour and text are set explicitly, with ✓ / ✗.
const ok = "border-2 border-emerald-500 bg-emerald-100 text-emerald-950 disabled:opacity-100";
const bad = "border-2 border-red-500 bg-red-100 text-red-950 disabled:opacity-100";

function mark(result: BlockResult | undefined, item: string): string {
  if (!result || !(item in result.items)) return "border-slate-300";
  return result.items[item] ? ok : bad;
}

/** A one-line answer whose field grows with the text and wraps at the edge, so a long answer is never
 *  cut (28.12.2026). The size comes from a copy in CSS (`data-text`), which stays out of the page's text.
 *  No spelling underline: a plain text field had none, and it would give hints. */
function GrowField({ value, onChange, className, disabled, label }: {
  value: string; onChange: (v: string) => void; className: string; disabled?: boolean; label?: string;
}) {
  return (
    <span className={`grow-field ${className}`} data-text={value}>
      <textarea rows={1} spellCheck={false} disabled={disabled} value={value} aria-label={label}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) e.preventDefault(); }}
        onChange={(e) => onChange(e.target.value.replace(/\s*[\r\n]+\s*/g, " "))} />
    </span>
  );
}

/** ✓ or ✗ next to a checked answer; nothing before the check. */
function Verdict({ result, item }: { result: BlockResult | undefined; item: string }) {
  const t = useT();
  if (!result || !(item in result.items)) return null;
  return result.items[item] ? (
    <span className="ml-1 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-xs font-bold text-white" title={t("Right", "Верно")}>✓</span>
  ) : (
    <span className="ml-1 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-red-600 text-xs font-bold text-white" title={t("Mistake", "Ошибка")}>✗</span>
  );
}

/** Why the answer is right (10.12.2026): open under a mistake, one click away under a right answer.
 *  `undefined` while an AI explanation is being written; "" — none. */
function Why({ text, open }: { text: string | undefined; open: boolean }) {
  const t = useT();
  const [shown, setShown] = useState(open);
  if (text === "") return null;
  if (!shown)
    return (
      <button type="button" onClick={() => setShown(true)} className="mt-2 text-xs font-medium text-slate-600 underline decoration-dotted hover:text-brand">
        {t("Why?", "Почему так?")}
      </button>
    );
  return (
    <p className="mt-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-sm leading-relaxed text-slate-800">
      <span className="mr-1">💡</span>
      {text === undefined ? <span className="text-slate-500">{t("Writing an explanation…", "Готовлю объяснение…")}</span> : <Said text={text} />}
    </p>
  );
}

/** «Верно 3 из 5» under a checked task. */
export function ResultLine({ result }: { result: BlockResult | undefined }) {
  const t = useT();
  const all = Object.values(result?.items ?? {});
  if (!all.length) return null;
  const right = all.filter(Boolean).length;
  const full = right === all.length;
  return (
    <p className={`inline-flex items-center gap-2 rounded-lg px-3 py-1 text-sm font-semibold ${full ? "bg-emerald-600 text-white" : right ? "bg-amber-100 text-amber-900" : "bg-red-600 text-white"}`}>
      {full ? "✓ " : ""}{t(`Right: ${right} of ${all.length}`, `Верно ${right} из ${all.length}`)}
    </p>
  );
}

/** What a text block is for (24.12.2026). A passage to read keeps the book font; everything else is set in
 *  the interface font with its own mark, so a rule or the exam question does not look like the passage. */
export type Look = "goal" | "rule" | "tip" | "talk" | "vocab" | "task" | "note" | "section";
const LOOKS: Partial<Record<Look, { icon: LucideIcon; box: string; mark: string }>> = {
  goal: { icon: Target, box: "border-brand bg-brand/5", mark: "text-brand" },
  rule: { icon: Ruler, box: "border-amber-700 bg-amber-50", mark: "text-amber-800" },
  tip: { icon: Lightbulb, box: "border-slate-400 bg-slate-50", mark: "text-slate-600" },
  talk: { icon: MessagesSquare, box: "border-teal-700 bg-teal-50", mark: "text-teal-900" },
  task: { icon: ClipboardList, box: "border-slate-700 bg-slate-50 font-medium", mark: "text-ink" },
};

function TextLook({ look, children }: { look?: Look; children: ReactNode }) {
  if (!look) return <>{children}</>;
  if (look === "section") return <div className="font-sans text-sm font-semibold text-slate-600 [&_b]:font-semibold">{children}</div>;
  const s = LOOKS[look];
  if (!s) return <div className="font-sans text-[0.9375rem] [&_.rt-h]:pt-3 [&_.rt-h]:text-base [&_.rt-h:first-child]:pt-0">{children}</div>; // vocab, note
  return (
    <div className={`flex gap-3 rounded-xl border-l-4 px-4 py-3.5 font-sans text-[0.9375rem] ${s.box}`}>
      <s.icon size={18} aria-hidden className={`mt-0.5 shrink-0 ${s.mark}`} />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

/** Numbers or letters the questions already carry («14 …», «A …»): shown instead of ours, never both. */
function ownNumbers(texts: (string | undefined)[], cut = false): { n: string; text: string }[] | null {
  if (texts.length < 2 || cut) return null; // some of the questions only: the server has sent their numbers
  const parts = texts.map((x) => /^\s*(?:\*\*)?(\d{1,3}|[A-Z])[.)]?(?:\*\*)?\s+(\S[\s\S]*)$/.exec(x ?? ""));
  if (parts.some((m) => !m)) return null;
  const ok = parts.every((m, i) => i === 0 || (/\d/.test(m![1])
    ? Number(m![1]) === Number(parts[i - 1]![1]) + 1
    : m![1].charCodeAt(0) === parts[i - 1]![1].charCodeAt(0) + 1));
  return ok ? parts.map((m) => ({ n: m![1], text: m![2] })) : null;
}

function youtubeId(url: string): string | null {
  const m = /(?:youtu\.be\/|v=|embed\/|shorts\/)([\w-]{11})/.exec(url);
  return m ? m[1] : null;
}

/** Player address for video sites that can be embedded; null → a plain <video> file. */
export function videoEmbed(url: string): string | null {
  const u = String(url || "").trim();
  if (/youtu\.?be/.test(u)) {
    const yt = youtubeId(u);
    return yt ? `https://www.youtube-nocookie.com/embed/${yt}` : null;
  }
  let m = /vimeo\.com\/(?:video\/)?(\d+)(?:\/([0-9a-f]+))?/.exec(u);
  if (m) {
    const h = m[2] ?? new URL(u, "https://x").searchParams.get("h");
    return `https://player.vimeo.com/video/${m[1]}${h ? `?h=${h}` : ""}`;
  }
  // rutube.ru/video/<id>/, /video/private/<id>/?p=<key>, /play/embed/<id>
  m = /rutube\.ru\/(?:video\/(?:private\/)?|play\/embed\/)([0-9a-f]{32})/.exec(u);
  if (m) {
    const p = new URL(u, "https://x").searchParams.get("p");
    return `https://rutube.ru/play/embed/${m[1]}${p ? `/?p=${encodeURIComponent(p)}` : ""}`;
  }
  if (/^https:\/\/vk\.com\/video_ext\.php\?/.test(u) || /^https:\/\/vkvideo\.ru\/video_ext\.php\?/.test(u)) return u;
  m = /(?:vk\.com|vkvideo\.ru)\/video(-?\d+)_(\d+)/.exec(u);
  if (m) return `https://vk.com/video_ext.php?oid=${m[1]}&id=${m[2]}`;
  return null;
}

function Audio({ c }: { c: any }) {
  const t = useT();
  const [plays, setPlays] = useState(0);
  const left = c.max_plays ? c.max_plays - plays : null;
  return (
    <div>
      {left === 0 ? (
        <p className="text-sm text-slate-500">{t("No plays left.", "Прослушивания закончились.")}</p>
      ) : (
        <audio controls src={c.url} className="w-full" onPlay={() => setPlays((p) => p + 1)} />
      )}
      {c.caption && <p className="mt-1 text-sm text-slate-500">{c.caption}</p>}
      {left !== null && left > 0 && <p className="mt-1 text-xs text-slate-500">{t("Plays left", "Осталось прослушиваний")}: {left}</p>}
    </div>
  );
}

/** Teacher-controlled listening (16.12.2026): no controls; the record plays, stops and jumps when
 *  the teacher's does. A browser that blocks sound until a tap gets a «Join the audio» button. */
function SyncedAudio({ c, sync }: { c: any; sync: { playing: boolean; position: number; at: string } }) {
  const t = useT();
  const el = useRef<HTMLAudioElement>(null);
  const [blocked, setBlocked] = useState(false);
  const apply = useCallback(() => {
    const a = el.current;
    if (!a) return;
    const elapsed = sync.playing ? Math.max(0, (Date.now() - new Date(sync.at).getTime()) / 1000) : 0;
    const target = sync.position + Math.min(elapsed, 30); // a wrong clock cannot throw it far off
    if (Math.abs(a.currentTime - target) > 0.8) a.currentTime = target;
    if (sync.playing) a.play().then(() => setBlocked(false)).catch(() => setBlocked(true));
    else a.pause();
  }, [sync.playing, sync.position, sync.at]);
  useEffect(() => apply(), [apply]);
  return (
    <div className="rounded-lg border border-brand/30 bg-brand/5 p-3">
      <audio ref={el} src={c.url} preload="auto" onLoadedMetadata={apply} />
      <p className="flex flex-wrap items-center gap-2 text-sm text-slate-700">
        <span className={`h-2 w-2 rounded-full ${sync.playing ? "animate-pulse bg-accent" : "bg-slate-400"}`} />
        {sync.playing ? t("Your teacher is playing the audio", "Учитель включил аудио") : t("Your teacher controls the audio", "Аудио включает учитель")}
        {blocked && sync.playing && (
          <button type="button" onClick={apply} className="rounded-lg bg-accent px-3 py-1 text-sm font-medium text-white">
            ▶ {t("Join the audio", "Подключиться к аудио")}
          </button>
        )}
      </p>
      {c.caption && <p className="mt-1 text-sm text-slate-500">{c.caption}</p>}
    </div>
  );
}

/** Which bank words are used: called once per bank entry in order, so a word that appears twice in
 *  the bank is crossed out once per use. Comparison ignores case and extra spaces. */
function usedCounter(answers: string[]) {
  const left = new Map<string, number>();
  for (const a of answers) {
    const k = a.trim().toLowerCase().replace(/\s+/g, " ");
    if (k) left.set(k, (left.get(k) ?? 0) + 1);
  }
  return (word: string) => {
    const k = word.trim().toLowerCase().replace(/\s+/g, " ");
    const n = left.get(k) ?? 0;
    if (!n) return false;
    left.set(k, n - 1);
    return true;
  };
}

function GapFill({ content: c, value, onChange, result, readOnly }: ViewProps) {
  const t = useT();
  const gaps: Record<string, string> = value?.gaps ?? {};
  const set = (id: string, v: string) => onChange?.({ gaps: { ...gaps, [id]: v } });
  const parts = String(c.text).split(/(\[\[\w+\]\])/g);
  // used words of the bank are crossed out (11.12.2026); a word given twice in the bank can be used twice
  const used = usedCounter(Object.values(gaps));
  const bankUsed = (c.bank ?? []).map((w: string) => used(plainText(w)));
  return (
    <div>
      <TaskInstruction text={c.instruction} />
      {c.mode !== "select" && c.bank?.length > 0 && (
        <p className="mb-3 flex flex-wrap gap-x-1 rounded-lg bg-slate-100 px-3 py-2 text-sm">
          {c.bank.map((w: string, i: number) => (
            <span key={i} className={bankUsed[i] ? "text-slate-400 line-through" : ""}>
              {plainText(w)}{i < c.bank.length - 1 ? " ·" : ""}
            </span>
          ))}
        </p>
      )}
      <div className="whitespace-pre-wrap leading-9">
        {parts.map((p, i) => {
          const m = /^\[\[(\w+)\]\]$/.exec(p);
          if (!m) return <RichInline key={i} text={p} />;
          const id = m[1];
          const sol = result?.solution?.gaps?.[id]?.[0];
          const wrong = result && result.items[id] === false;
          const common = `mx-1 rounded-md border px-2 py-0.5 text-sm ${mark(result, id)}`;
          return (
            <span key={i} className="inline-flex max-w-full items-baseline">
              {c.mode === "select" ? (
                <select className={`${common} max-w-full truncate`} disabled={readOnly} value={gaps[id] ?? ""}
                  onChange={(e) => set(id, e.target.value)}>
                  <option value="">…</option>
                  {c.bank.map((w: string) => {
                    // a word already put in another gap is marked ✓ in the list
                    const elsewhere = Object.entries(gaps).some(([g, v]) => g !== id && v === w);
                    return <option key={w} value={w}>{elsewhere ? "✓ " : ""}{plainText(w)}</option>;
                  })}
                </select>
              ) : (
                <GrowField className={`${common} min-w-32`} disabled={readOnly} value={gaps[id] ?? ""}
                  label={`${t("Gap", "Пропуск")} ${id}`} onChange={(v) => set(id, v)} />
              )}
              {c.bases?.[id] && <span className="text-xs font-semibold text-slate-500">({c.bases[id]})</span>}
              <Verdict result={result} item={id} />
              {wrong && sol && <span className="ml-1 rounded bg-emerald-100 px-1.5 text-sm font-semibold text-emerald-800">→ {sol}</span>}
            </span>
          );
        })}
      </div>
    </div>
  );
}

/** Text between gaps. An empty line is a small space, not one more tall line (the lines are tall for the fields). */
function RichInline({ text }: { text: string }) {
  return <>{text.split(/\n{2,}/).map((x, i) => <Fragment key={i}>{i > 0 && <span className="block h-2.5" />}<Inline text={x} /></Fragment>)}</>;
}

function Choice({ id, content: c, value, onChange, result, readOnly, evidenceMarks, evidenceAuto, onPickEvidence, pickingEvidence, onMarkEvidence, doubtful }: ViewProps) {
  const t = useT();
  const items: Record<string, number[]> = value?.items ?? {};
  const evidence: Record<string, string> = value?.evidence ?? {};
  const doubts: Record<string, number[]> = value?.doubts ?? {};
  const toggleDoubt = (qid: string, i: number) => {
    const cur = doubts[qid] ?? [];
    const next = cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i].sort((a, b) => a - b);
    onChange?.({ ...(value ?? {}), items, doubts: { ...doubts, [qid]: next } });
  };
  const optLabel = (i: number) => (c.variant === "mc" || (c.items[0]?.options?.length ?? 0) > 3 ? String(i + 1) : "");
  const toggle = (qid: string, i: number) => {
    const cur = items[qid] ?? [];
    if (c.selections_per_item && cur.length >= c.selections_per_item && !cur.includes(i)) return;
    const next = c.multiple ? (cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i]) : [i];
    onChange?.({ ...(value ?? {}), items: { ...items, [qid]: next } });
  };
  const dropQuote = (qid: string) => {
    const rest = { ...evidence };
    delete rest[qid];
    onChange?.({ ...(value ?? {}), items, evidence: rest });
  };
  const own = ownNumbers(c.items.map((x: any) => x.prompt), !!c.numbers);
  return (
    <div>
      <TaskInstruction text={c.instruction} />
      <ol className="space-y-4">
        {c.items.map((it: any, n: number) => {
          const sol: number[] = result?.solution?.items?.[it.id] ?? [];
          const checked = !!result && it.id in result.items;
          const chosen = items[it.id] ?? [];
          return (
            <li key={it.id} className={`rounded-lg border p-3 ${mark(result, it.id)}`}>
              {(it.prompt || checked) && (
                <p className="mb-2 flex items-start gap-1 whitespace-pre-line">
                  <span className="min-w-0 flex-1">{own ? <b>{own[n].n}. </b> : c.numbers ? c.numbers[it.id] && <b>{c.numbers[it.id]}. </b> : c.items.length > 1 && !hasQuestionNumber(it.prompt) && <b>{n + 1}. </b>}{it.prompt && <Inline text={own ? own[n].text : it.prompt} />}</span>
                  <DoubtBadge labels={(doubts[it.id] ?? []).map((i) => optLabel(i) || plainText(it.options[i] ?? "")).filter(Boolean)} />
                  <Verdict result={result} item={it.id} />
                </p>
              )}
              <div className={c.variant === "mc" ? "space-y-1" : "flex flex-wrap gap-3"}>
                {it.options.map((o: string, i: number) => {
                  // 16.12.2026: the block's colour and the ✓/✗ in its corner tell right or wrong; the
                  // student's choice is just bold and underlined. When the answer is wrong, the right
                  // option is shown in green so the student sees what it was.
                  const picked = chosen.includes(i);
                  const showRight = checked && result!.items[it.id] === false && sol.includes(i);
                  return (
                    // taller rows on touch screens: easier to hit with a thumb
                    <label key={i} className={`flex gap-2 rounded-md pointer-coarse:min-h-10 pointer-coarse:pr-2 ${o.length > 70 ? "items-start py-1" : "items-center"} ${showRight ? "text-emerald-800" : ""}`}>
                      <input type={c.multiple ? "checkbox" : "radio"} name={`b${id}-${it.id}`}
                        disabled={readOnly || Boolean(c.selections_per_item && chosen.length >= c.selections_per_item && !picked)}
                        className={`shrink-0 pointer-coarse:h-5 pointer-coarse:w-5 disabled:opacity-100 ${o.length > 70 ? "mt-1.5" : ""}`}
                        checked={picked} onChange={() => toggle(it.id, i)} />
                      <span className={picked ? "font-semibold underline decoration-2 underline-offset-4" : showRight ? "font-semibold" : ""}>
                        <Inline text={o} />
                      </span>
                      {showRight && <span className="text-xs font-semibold text-emerald-700">✓ {t("right answer", "верный ответ")}</span>}
                      {doubtful && !readOnly && onChange && (
                        <button type="button" data-no-vocab onClick={(e) => { e.preventDefault(); toggleDoubt(it.id, i); }}
                          aria-pressed={(doubts[it.id] ?? []).includes(i)}
                          title={t("Not sure — mark the options you hesitate between", "Сомневаюсь — отметьте варианты, между которыми выбираете")}
                          className={`ml-auto shrink-0 rounded-full border px-1.5 text-xs font-bold ${(doubts[it.id] ?? []).includes(i) ? "border-amber-400 bg-amber-100 text-amber-900" : "border-slate-300 text-slate-400 hover:border-amber-400 hover:text-amber-700"}`}>?</button>
                      )}
                    </label>
                  );
                })}
              </div>
              {evidence[it.id] && (
                <Evidence quote={evidence[it.id]} mark={evidenceMarks?.[it.id]} auto={evidenceAuto?.[it.id]}
                  onRemove={!readOnly && onChange ? () => dropQuote(it.id) : undefined}
                  onMark={onMarkEvidence ? (ok) => onMarkEvidence(it.id, ok) : undefined} />
              )}
              {checked && (result?.solution?.evidence?.[it.id] ?? []).length > 0 && (
                // after the check: where the text proves the answer
                <p className="mt-2 text-sm text-slate-700">
                  <span className="font-semibold">📍 {t("In the text", "В тексте")}:</span>{" "}
                  {(result!.solution.evidence[it.id] as string[]).map((q, i) => <span key={i} className="italic">«{q}» </span>)}
                </p>
              )}
              {!readOnly && onPickEvidence && (
                <button type="button" onClick={() => onPickEvidence(it.id)} data-no-vocab
                  className={`mt-2 rounded-md border px-2 py-1 text-xs ${pickingEvidence === it.id ? "border-brand bg-brand text-white" : "border-slate-300 bg-white text-slate-600 hover:border-brand hover:text-brand"}`}>
                  {pickingEvidence === it.id
                    ? t("Select the words in the text… (click again to cancel)", "Выделите слова в тексте… (ещё раз — отмена)")
                    : evidence[it.id] ? t("📎 Change the evidence", "📎 Другое доказательство") : t("📎 Evidence from the text", "📎 Доказательство из текста")}
                </button>
              )}
              {/* only where the student's lesson asked for explanations (LessonPlayer), not in teachers' views */}
              {checked && result?.solution?.explanations && it.id in result.solution.explanations && (
                <Why text={result.solution.explanations[it.id]} open={!result.items[it.id]} />
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function Matching({ id, content: c, value, onChange, result, readOnly, doubtful }: ViewProps) {
  const t = useT();
  const pairs: Record<string, string> = value?.pairs ?? {};
  const doubts: Record<string, string[]> = value?.doubts ?? {};
  const setDoubt = (lid: string, alts: string[] | null) => {
    const next = { ...doubts };
    if (alts === null) delete next[lid];
    else next[lid] = alts;
    onChange?.({ ...(value ?? {}), pairs, doubts: next });
  };
  // fixed categories (Text A / Paragraph 1 / a speaker) keep their order and their own names
  const ordered = c.shuffle === false;
  const right = ordered ? (c.right as { id: string; text: string }[]) : seededShuffle(c.right as { id: string; text: string }[], id);
  const letter = (i: number) => String.fromCharCode(65 + i);
  // dropdown options can only hold plain text
  const name = (r: { text: string }, i: number) => (ordered ? plainText(r.text) : `${letter(i)}. ${plainText(r.text)}`);
  const label = new Map(right.map((r, i) => [r.id, name(r, i)]));
  const own = ownNumbers(c.left.map((x: any) => x.text), !!c.numbers);
  return (
    <div>
      <TaskInstruction text={c.instruction} />
      <div className={ordered ? "" : "grid gap-4 md:grid-cols-2"}>
        <ol className="space-y-2">
          {c.left.map((l: any, n: number) => {
            const sol = result?.solution?.pairs?.[l.id];
            return (
              <li key={l.id} className={`rounded-lg border p-2 ${mark(result, l.id)}`}>
                <p className="mb-1 flex items-start gap-1 text-sm"><span className="min-w-0 flex-1">{own ? <b>{own[n].n}. </b> : !hasQuestionNumber(l.text) && (!c.numbers || c.numbers[l.id]) && <b>{c.numbers?.[l.id] ?? n + 1}. </b>}<Inline text={own ? own[n].text : l.text} /></span>
                  <DoubtBadge labels={doubts[l.id] ? [pairs[l.id], ...doubts[l.id]].filter(Boolean).map((r) => (label.get(r) ?? r).split(".")[0]) : []} />
                  <Verdict result={result} item={l.id} /></p>
                <select className="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900 disabled:opacity-100" disabled={readOnly}
                  value={pairs[l.id] ?? ""} onChange={(e) => onChange?.({ ...(value ?? {}), pairs: { ...pairs, [l.id]: e.target.value } })}>
                  <option value="">{t("— choose —", "— выберите —")}</option>
                  {right.map((r, i) => (
                    <option key={r.id} value={r.id}>
                      {!ordered && Object.entries(pairs).some(([lid, v]) => lid !== l.id && v === r.id) ? "✓ " : ""}{name(r, i)}
                    </option>
                  ))}
                </select>
                {doubtful && !readOnly && onChange && (
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs" data-no-vocab>
                    <button type="button" aria-pressed={!!doubts[l.id]}
                      onClick={() => setDoubt(l.id, doubts[l.id] ? null : [])}
                      className={`rounded-full border px-2 py-0.5 font-bold ${doubts[l.id] ? "border-amber-400 bg-amber-100 text-amber-900" : "border-slate-300 text-slate-500 hover:border-amber-400"}`}>
                      ? {t("not sure", "сомневаюсь")}
                    </button>
                    {doubts[l.id] && (
                      <select className="rounded-md border border-amber-300 bg-white px-1 py-0.5" aria-label={t("or", "или")}
                        value={doubts[l.id][0] ?? ""} onChange={(e) => setDoubt(l.id, e.target.value ? [e.target.value] : [])}>
                        <option value="">{t("or…", "или…")}</option>
                        {right.filter((r) => r.id !== pairs[l.id]).map((r) => <option key={r.id} value={r.id}>{label.get(r.id)}</option>)}
                      </select>
                    )}
                  </div>
                )}
                {result && result.items[l.id] === false && sol && (
                  <p className="mt-1 rounded bg-emerald-100 px-1.5 py-0.5 text-sm font-semibold text-emerald-800">{t("Right", "Верно")}: {label.get(sol)}</p>
                )}
              </li>
            );
          })}
        </ol>
        {!ordered && (
          <ul className="space-y-1 rounded-lg bg-slate-50 p-3 text-sm">
            {right.map((r, i) => (
              // an option already matched is crossed out (11.12.2026)
              <li key={r.id} className={taken(c, pairs).includes(r.id) ? "text-slate-400 line-through" : ""}>
                <b>{letter(i)}.</b> <Inline text={r.text} />
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

/** «? 2 / 3» — the options a student hesitates between (live lesson, 16.12.2026). */
function DoubtBadge({ labels }: { labels: string[] }) {
  const t = useT();
  if (!labels.length) return null;
  return (
    <span className="ml-1 inline-flex shrink-0 items-center rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900"
      title={t("The student is not sure: hesitates between these", "Ученик сомневается: колеблется между этими вариантами")}>
      ? {labels.join(" / ")}
    </span>
  );
}

/** The parts already put somewhere. When only some of the questions are asked again («Работа над ошибками»),
 *  the parts of the others are taken too. */
const taken = (c: any, pairs: Record<string, string>): string[] => [...Object.values(pairs), ...(c.reuse ? [] : Object.values<string>(c.placed ?? {}))];

/** The gap markers of a text for sentence parts: «**A ____**». */
export const GAP_MARK = /\*\*\s*([A-Z])\s*_{2,}\s*\*\*/g;

/** A matching task «Gap A … Gap F» whose text (with «**A ____**» markers) is on the same page:
 *  the student picks the numbered part right in the gap and sees the chosen words there
 *  (12.12.2026, the approved live-lesson mock-up). Answers stay matching pairs {gap: part}. */
function PassageMatching({ content: c, value, onChange, result, readOnly, passage }: ViewProps & { passage: string }) {
  const t = useT();
  const pairs: Record<string, string> = value?.pairs ?? {};
  const right = c.right as { id: string; text: string }[];
  const num = new Map(right.map((r, i) => [r.id, i + 1]));
  const text = new Map(right.map((r) => [r.id, plainText(r.text)]));
  const leftIds = new Set((c.left as { id: string }[]).map((l) => l.id));
  const parts = passage.split(GAP_MARK); // text, letter, text, letter, …
  return (
    <div>
      <TaskInstruction text={c.instruction} />
      <details open className="mb-3 rounded-lg bg-slate-100 px-3 py-2 text-sm">
        <summary className="cursor-pointer font-semibold">{t("Sentence parts", "Части предложений")}</summary>
        <ol className="mt-1 space-y-0.5">
          {right.map((r, i) => (
            // a part already put in a gap is crossed out
            <li key={r.id} className={taken(c, pairs).includes(r.id) ? "text-slate-400 line-through" : ""}>
              <b>{i + 1}.</b> <Inline text={r.text} />
            </li>
          ))}
        </ol>
      </details>
      <div className="whitespace-pre-wrap font-serif text-[1.0625rem] leading-9">
        {parts.map((p, i) => {
          if (i % 2 === 0) return <Inline key={i} text={p} />;
          const gap = p;
          // «Работа над ошибками» asks only some of the gaps: the others hold their parts already
          if (!leftIds.has(gap)) return c.placed?.[gap] ? <Inline key={i} text={text.get(c.placed[gap]) ?? ""} /> : <b key={i}>{gap} ____</b>;
          const chosen = pairs[gap];
          const sol = result?.solution?.pairs?.[gap];
          const wrong = result && result.items[gap] === false;
          return (
            <span key={i} className="inline items-baseline">
              <select aria-label={`${t("Part for gap", "Часть для пропуска")} ${gap}`} disabled={readOnly}
                className={`mx-0.5 rounded-md border bg-white px-1 py-0.5 font-sans text-sm text-slate-900 ${mark(result, gap)}`}
                value={chosen ?? ""} onChange={(e) => onChange?.({ pairs: { ...pairs, [gap]: e.target.value } })}>
                <option value="">{gap} ▾</option>
                {right.map((r, n) => (
                  <option key={r.id} value={r.id}>{gap}: {n + 1}{Object.entries(pairs).some(([g, v]) => g !== gap && v === r.id) ? " ✓" : ""}</option>
                ))}
              </select>
              {chosen && <span className="rounded bg-brand/10 px-1 font-medium text-brand">{text.get(chosen)}</span>}
              <Verdict result={result} item={gap} />
              {wrong && sol && <span className="ml-1 rounded bg-emerald-100 px-1.5 font-sans text-sm font-semibold text-emerald-800">→ {num.get(sol)}. {text.get(sol)}</span>}
            </span>
          );
        })}
      </div>
    </div>
  );
}

function Short({ content: c, value, onChange, result, readOnly, shared, notes, onNote }: ViewProps) {
  const t = useT();
  const items: Record<string, string> = value?.items ?? {};
  const own = ownNumbers(c.items.map((x: any) => x.prompt), !!c.numbers);
  return (
    <div>
      <TaskInstruction text={c.instruction} />
      <ol className="space-y-3">
        {c.items.map((it: any, n: number) => (
          <li key={it.id} data-box={it.id}>
            <p className="mb-1 flex items-start gap-1"><span className="min-w-0 flex-1">{own ? <b>{own[n].n}. </b> : !hasQuestionNumber(it.prompt) && (!c.numbers || c.numbers[it.id]) && <b>{c.numbers?.[it.id] ?? n + 1}. </b>}<Inline text={own ? own[n].text : it.prompt} /></span><Verdict result={result} item={it.id} /></p>
            {shared || notes?.[it.id] ? (
              <SharedText line className={mark(result, it.id)} text={items[it.id] ?? ""} marks={notes?.[it.id]} label={plainText(it.prompt)}
                onChange={(!readOnly || onNote) && onChange ? (v) => onChange({ items: { ...items, [it.id]: v } }) : undefined}
                onMark={onNote && ((start, end, on) => onNote({ field: it.id, start, end, on }))} />
            ) : <GrowField className={`w-full rounded-md border px-3 py-1.5 ${mark(result, it.id)}`} disabled={readOnly}
              value={items[it.id] ?? ""} onChange={(v) => onChange?.({ items: { ...items, [it.id]: v } })} />}
            {result && result.items[it.id] === false && (() => {
              // a sentence to rewrite may have a dozen accepted wordings: the first, the rest on a click
              const [first, ...more]: string[] = result.solution?.items?.[it.id] ?? [];
              return (
                <div className="mt-1 rounded bg-emerald-100 px-1.5 py-0.5 text-sm text-emerald-800">
                  <p className="font-semibold">{t("Right", "Верно")}: {more.length > 2 ? first : [first, ...more].join(" / ")}</p>
                  {more.length > 2 && (
                    <details>
                      <summary className="cursor-pointer">{t(`Also accepted: ${more.length} more`, `Принимается и так: ещё ${more.length}`)}</summary>
                      <ul className="list-disc pl-5">{more.map((s) => <li key={s}>{s}</li>)}</ul>
                    </details>
                  )}
                </div>
              );
            })()}
          </li>
        ))}
      </ol>
    </div>
  );
}

function Writing(props: ViewProps) {
  const { content: c, value, onChange, readOnly, highlight, original, part, shared, notes, onNote } = props;
  const t = useT();
  const text: string = value?.text ?? "";
  const n = wordCount(c.draft_fields?.[0]?.startsWith("Question number") ? value?.parts?.[1] ?? "" : text);
  const outside = (c.min_words && n < c.min_words) || (c.max_words && n > c.max_words);
  const prompt = (
    <>
      <TaskInstruction text={c.instruction} />
      {c.prompt && <div className="mb-3 rounded-lg bg-slate-50 p-3"><RichText text={c.prompt} /></div>}
      {c.read_ref && <div className="mb-4 rounded-lg border border-teal-200 bg-teal-50 p-4">
        <h4 className="font-semibold">{c.read_label} · read only</h4>
        <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-relaxed">{original || "Complete the previous step to see your work here."}</p>
      </div>}
    </>
  );
  if (part === "prompt") return <div>{prompt}</div>;
  const answer = (
    <div>
      {c.draft_fields?.length ? <DraftFields {...props} /> : readOnly && !onNote && (highlight?.length || notes?.text) ? (
        <Highlighted text={text} errors={highlight ?? []} marks={notes?.text} />
      ) : shared ? (
        <SharedText className={`min-h-56 border-slate-300 ${part === "answer" ? "lg:min-h-[55vh]" : part ? "lg:min-h-[40vh]" : ""}`}
          text={text} marks={notes?.text} placeholder={t("Your answer…", "Ваш ответ…")} label={t("Your answer", "Ваш ответ")}
          onChange={(!readOnly || onNote) && onChange ? (v) => onChange({ text: v }) : undefined}
          onMark={onNote && ((start, end, on) => onNote({ field: "text", start, end, on }))} />
      ) : (
        <textarea className={`min-h-56 w-full rounded-lg border border-slate-300 p-3 leading-relaxed ${part === "answer" ? "lg:min-h-[55vh]" : part ? "lg:min-h-[40vh]" : ""}`} disabled={readOnly}
          value={text} onChange={(e) => onChange?.({ text: e.target.value })} placeholder={t("Your answer…", "Ваш ответ…")}
          aria-label={t("Your answer", "Ваш ответ")} />
      )}
      <p className={`mt-1 text-xs ${n && outside ? "text-amber-700" : "text-slate-500"}`}>
        {t("Words", "Слов")}: {n}
        {c.min_words || c.max_words ? ` (${t("needed", "нужно")} ${c.min_words ?? 0}–${c.max_words ?? "…"})` : ""}
      </p>
    </div>
  );
  if (part === "answer") return answer;
  if (part === "split")
    return (
      <div className="lg:grid lg:grid-cols-2 lg:gap-5">
        <div className="min-w-0 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:self-start lg:overflow-y-auto">{prompt}</div>
        <div className="min-w-0">{answer}</div>
      </div>
    );
  return <div>{prompt}{answer}</div>;
}

function WordDeck({content:c,value,onChange,readOnly}:ViewProps) {
  const yellow=c.cards[0].id.startsWith("link")
  const [open,setOpen]=useState<string[]>([])
  const known:string[]=value?.known??[]
  const learning:string[]=value?.learning??[]
  return <div>
    <TaskInstruction text={c.instruction}/>
    <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(min(100%,205px),1fr))",gap:10}}>
      {c.cards.map((card:Card)=>{
        const show=open.includes(card.id)
        const rest=(a:string[])=>a.filter(x=>x!==card.id)
        return <div key={card.id} style={{display:"flex",flexDirection:"column",borderRadius:14,background:yellow?"#fff4c4":"#e6f6f4",border:yellow?"1px solid #ebcd69":"1px solid #a6d9d4",color:yellow?"#633e0f":"#104e50"}}>
          <button type="button" aria-expanded={show} className="flex-1 rounded-xl p-4 text-left" onClick={()=>setOpen(show?rest(open):[...open,card.id])}>
            <strong className="block text-lg">{card.front}</strong>
            {show&&<><span className="mt-1 block text-sm font-medium">{card.back}</span><span className="mt-3 block border-t border-current pt-2 text-sm">{card.example}</span></>}
            <span className="mt-3 block text-xs">{show?"− Hide example":"+ Reveal example"}</span>
          </button>
          {(show||known.includes(card.id)||learning.includes(card.id))&&<div className="flex gap-2 px-4 pb-3 text-xs">
            {["Review","I know this"].map((s,i)=><button type="button" className="rounded-full border border-current px-2 py-1" key={s} disabled={readOnly||!onChange} aria-pressed={(i?known:learning).includes(card.id)} onClick={()=>onChange?.({known:i?[...rest(known),card.id]:rest(known),learning:i?rest(learning):[...rest(learning),card.id]})}>{(i?known:learning).includes(card.id)?"✓ ":""}{s}</button>)}
          </div>}
        </div>
      })}
    </div>
  </div>
}

function Rebuild({content:c,value,onChange,readOnly,result}:ViewProps) {
  const rows:{id:string,text:string}[]=c.right
  const slots:{id:string}[]=c.left
  const ids:string[]=slots.map(l=>value?.pairs?.[l.id]).filter(Boolean)
  const update=(a:string[])=>onChange?.({pairs:Object.fromEntries(a.map((x,i)=>[slots[i].id,x]))})
  const move=(i:number,j:number)=>{const a=ids.slice();a.splice(j,0,...a.splice(i,1));update(a)}
  const piece=(x:string)=>rows.find(r=>r.id===x)?.text
  const tag=(x:string)=>String.fromCharCode(65+rows.findIndex(r=>r.id===x))
  const locked=readOnly||!onChange
  return <div>
    <TaskInstruction text={c.instruction}/>
    <div className="mb-3 space-y-2">
      {rows.filter(r=>!ids.includes(r.id)).map(r=><button type="button" disabled={locked} key={r.id} onClick={()=>update([...ids,r.id])} className="block w-full rounded-xl border border-slate-300 bg-white p-3 text-left hover:border-teal-600 hover:bg-teal-50"><strong className="mr-3 text-teal-800">{tag(r.id)} +</strong>{r.text}</button>)}
    </div>
    <div className="space-y-2 rounded-xl bg-slate-100 p-3">
      <strong aria-live="polite">Your order · {ids.length} / {rows.length}</strong>
      {ids.map((x,i)=>{
        const slot=slots[i].id
        const sol=result?.solution?.pairs?.[slot]
        return <div key={x} className={"rounded-lg border bg-white p-3 "+mark(result,slot)}>
          <div className="mb-2 flex items-center gap-2 text-sm">
            <b className="mr-auto">{i+1} · {tag(x)} <Verdict result={result} item={slot}/></b>
            {!locked&&["↑","↓","Remove"].map((s,k)=><button type="button" key={s} aria-label={(["Move up","Move down","Remove"][k])+" "+tag(x)} className="rounded border px-3 py-1 disabled:opacity-30" disabled={k===0?i===0:k===1&&i===ids.length-1} onClick={()=>k===2?update(ids.filter(a=>a!==x)):move(i,k?i+1:i-1)}>{s}</button>)}
          </div>
          {piece(x)}
          {sol&&sol!==x&&<p className="mt-2 text-sm text-emerald-800">Correct piece · {tag(sol)}</p>}
        </div>
      })}
    </div>
  </div>
}


/** Materials of one role in a team carry its letter: only that student sees them (lib/team.ts). */
export function BlockView(p: ViewProps) {
  const t = useT();
  const role = p.content?.role;
  if (!role) return <BlockBody {...p} />;
  return (
    <>
      <span className="mb-2 inline-block rounded-full bg-accent px-2.5 py-0.5 font-sans text-xs font-semibold text-white">{t("Student", "Ученик")} {role}</span>
      <BlockBody {...p} />
    </>
  );
}

function BlockBody(p: ViewProps) {
  const t = useT();
  const c = p.content;
  switch (p.type) {
    case "text":
      if (c.hidden)
        return (
          <p className="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-3 py-4 text-center text-sm text-slate-500">
            {t("The audioscript is hidden — your teacher will open it (or it appears after the check).", "Аудиоскрипт скрыт — его откроет учитель (или он появится после проверки).")}
          </p>
        );
      return <TextLook look={c.look}><RichText text={c.text} marks={p.result?.solution?.highlights} teacherMarks={p.teacherMarks} spot={p.spot} /></TextLook>;
    case "table":
      return (
        <figure className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <tbody>
              {(c.rows as string[][]).map((r, i) => (
                <tr key={i} className={c.header && i === 0 ? "bg-slate-100 font-semibold" : ""}>
                  {r.map((cell, j) => <td key={j} className="border border-slate-300 px-2 py-1.5 align-top whitespace-pre-wrap"><Inline text={cell} /></td>)}
                </tr>
              ))}
            </tbody>
          </table>
          {c.caption && <figcaption className="mt-1 text-sm text-slate-500">{c.caption}</figcaption>}
        </figure>
      );
    case "image":
      return (
        <figure>
          <img src={c.url} alt={c.caption || ""} className="max-h-[480px] rounded-lg" />
          {c.zoomable && (
            <a className="mt-2 inline-block text-sm text-brand underline"
              href={c.url} target="_blank" rel="noopener noreferrer">
              {t("Open full-size figure", "Открыть рисунок в полном размере")}
            </a>
          )}
          {c.caption && <figcaption className="mt-1 text-sm text-slate-500">{c.caption}</figcaption>}
        </figure>
      );
    case "audio":
      return p.audioSync ? <SyncedAudio c={c} sync={p.audioSync} /> : <Audio c={c} />;
    case "video": {
      const embed = videoEmbed(c.url);
      return (
        <figure>
          {embed ? (
            <iframe className="aspect-video w-full rounded-lg" src={embed} title={c.caption || "video"}
              allow="fullscreen; picture-in-picture; encrypted-media" allowFullScreen />
          ) : (
            <video controls src={c.url} className="w-full rounded-lg" />
          )}
          {c.caption && <figcaption className="mt-1 text-sm text-slate-500">{c.caption}</figcaption>}
        </figure>
      );
    }
    case "gap_fill":
      return <GapFill {...p} />;
    case "choice":
      return <Choice {...p} />;
    case "matching":
      if (/^Rebuild the (paragraph|report|essay)\./.test(c.instruction)) return <Rebuild {...p}/>; return p.passage ? <PassageMatching {...p} passage={p.passage} /> : <Matching {...p} />;
    case "short_answer":
      return <Short {...p} />;
    case "quiz":
      return <QuizView {...p} />;
    case "team_writing":
      return <TeamEssay content={c} value={p.value} notes={p.notes} />;
    case "writing":
      return c.clinic ? <WritingClinic {...p} /> : <Writing {...p} />;
    case "speaking":
      return <Speaking {...p} />;
    case "cards":
      return /^(lex|link)\d+_/.test(c.cards?.[0]?.id) ? <WordDeck key={p.id} {...p}/> : <Cards {...p} />;
  }
}

/** A quiz outside its run: the teacher sees the questions; a student — how it goes, and after the
 *  quiz every question with the right answer and their own. */
function QuizView({ content: c, value, result }: ViewProps) {
  const t = useT();
  if (c.hidden)
    return (
      <p className="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-3 py-4 text-center text-sm text-slate-600">
        {t(`Quiz, ${c.count} questions. Your teacher starts it in the lesson.`, `Квиз, вопросов: ${c.count}. Его запускает учитель на уроке.`)}
      </p>
    );
  const key = result?.solution;
  return (
    <div className="space-y-3">
      {c.instruction && <p className="text-sm font-medium text-slate-700"><Inline text={c.instruction} /></p>}
      <ol className="space-y-3">
        {(c.questions as QuizQuestion[]).map((q, i, all) => {
          const given = value?.items?.[q.id];
          const right: number[] = key?.options?.[q.id] ?? [];
          return (
            <li key={q.id} className="text-sm">
              {q.round && q.round !== all[i - 1]?.round && <p className="mb-2 mt-1 font-semibold text-ink">{q.round}</p>}
              <p className="flex gap-2 text-base"><span className="text-slate-500">{i + 1}.</span> <span className="flex-1"><Inline text={q.prompt} /></span>
                <span className="shrink-0 text-xs text-slate-500">{q.seconds} {t("s", "с")}</span></p>
              {q.options.length ? (
                <ul className="mt-1 flex flex-wrap gap-1.5 pl-6">
                  {q.options.map((o, j) => (
                    <li key={j} className={`rounded-lg border px-2.5 py-1 ${key && right.includes(j) ? "border-emerald-400 bg-emerald-50 text-emerald-800"
                      : given?.includes?.(j) ? "border-red-300 bg-red-50 text-red-700" : "border-slate-200"}`}>
                      <Inline text={o} />{given?.includes?.(j) ? ` · ${t("your answer", "ваш ответ")}` : ""}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 pl-6 text-slate-600">
                  {given ? `${t("Your answer", "Ваш ответ")}: ${given}` : key ? "" : t("The answer is typed in", "Ответ вписывают")}
                  {key && <span className="ml-1 font-medium text-emerald-700">✓ {(key.texts?.[q.id] ?? []).join(" / ")}</span>}
                </p>
              )}
              {key?.explanations?.[q.id] && <p className="mt-1 pl-6 text-slate-600"><Inline text={key.explanations[q.id]} /></p>}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export const MATERIAL: BlockType[] = ["text", "table", "image", "audio", "video"];

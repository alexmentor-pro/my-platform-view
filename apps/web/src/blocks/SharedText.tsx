import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { FeedbackError } from "../lib/api";
import { useT } from "../lib/i18n";
import { PopButton } from "../lib/PopButton";
import { movedTo, splices, whole, type Mark, type Notes } from "../lib/shared";

/** A place in one box of an answer the teacher marks (`on`) or takes the mark away from; or all of the box's notes off. */
export type Note = { field: string; start: number; end: number; on: boolean } | { clear: string };

/** The text with the teacher's marks (yellow), the teacher's words (green) and the mistakes the AI
 *  check has found (red wave; the correction on hover). */
export function pieces(text: string, notes: Mark[] = [], errors: FeedbackError[] = []): ReactNode[] {
  const marks = notes.map((m) => (m[2] === "edit" ? whole(text, m) : m));
  const wrong: { from: number; to: number; e: FeedbackError }[] = [];
  for (const e of errors) {
    const from = text.indexOf(e.quote);
    if (from >= 0 && !wrong.some((m) => from < m.to && from + e.quote.length > m.from)) wrong.push({ from, to: from + e.quote.length, e });
  }
  const cuts = [...new Set([0, text.length, ...marks.flatMap((m) => [m[0], m[1]]), ...wrong.flatMap((m) => [m.from, m.to])])]
    .filter((x) => x >= 0 && x <= text.length).sort((a, b) => a - b);
  return cuts.slice(0, -1).map((from, i) => {
    const part = text.slice(from, cuts[i + 1]);
    const on = (kind: Mark[2]) => marks.some((m) => m[2] === kind && m[0] <= from && from < m[1]);
    const yellow = on("mark"), green = on("edit");
    const e = wrong.find((m) => m.from <= from && from < m.to)?.e;
    if (!yellow && !green && !e) return part;
    return (
      // no padding: the same words must take the same place in the field over them
      <mark key={from} data-note={yellow || undefined} title={e && `→ ${e.correction}\n${e.explanation}`}
        className={`rounded-[3px] text-inherit ${yellow ? "bg-yellow-300 shadow-[0_0_0_2px_var(--color-yellow-300)]" : green ? "bg-emerald-200" : "bg-red-100"} ${
          green ? "border-b-2 border-emerald-600" : ""} ${e ? "cursor-help underline decoration-red-500 decoration-wavy" : ""}`}>
        {part}
      </mark>
    );
  });
}

/** What the colours mean, under an answer that has them. */
export function NotesKey({ notes }: { notes?: Notes }) {
  const t = useT();
  const all = Object.values(notes ?? {}).flat();
  if (!all.length) return null;
  return (
    <p className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 font-sans text-xs text-slate-600">
      {all.some((m) => m[2] === "mark") && <span><mark className="rounded-[3px] bg-yellow-300 px-1 text-inherit">{t("yellow", "жёлтое")}</mark> {t("your teacher marked it", "выделил учитель")}</span>}
      {all.some((m) => m[2] === "edit") && <span><mark className="rounded-[3px] border-b-2 border-emerald-600 bg-emerald-200 px-1 text-inherit">{t("green", "зелёное")}</mark> {t("your teacher corrected it", "исправил учитель")}</span>}
    </p>
  );
}

/** A field that grows with its text and shows the teacher's notes in it while one types. The marks are
 *  painted on a copy of the text right behind the field. The other person's changes come in without
 *  moving the cursor off its word. */
export function SharedText({ id, text, marks, onChange, onMark, line, placeholder, label, className = "" }: {
  id?: string; text: string; marks?: Mark[];
  onChange?: (text: string) => void; // absent: the text cannot be edited
  onMark?: (start: number, end: number, on: boolean) => void; // the teacher selects words to mark them
  line?: boolean; // an answer in one line: Enter does nothing
  placeholder?: string; label?: string; className?: string;
}) {
  const t = useT();
  const [first] = useState(text);
  const area = useRef<HTMLTextAreaElement>(null);
  const behind = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const [pick, setPick] = useState<{ start: number; end: number; range: Range } | null>(null);
  const marking = !!onMark;

  const read = useCallback(() => {
    const el = area.current;
    let { selectionStart: start, selectionEnd: end } = el ?? { selectionStart: 0, selectionEnd: 0 };
    if (!el || document.activeElement !== el || !behind.current) return setPick(null);
    while (start < end && /\s/.test(el.value[start])) start++; // a double click takes the space too
    while (end > start && /\s/.test(el.value[end - 1])) end--;
    if (start === end) return setPick(null);
    // the same words in the copy behind the field: that is where they are on the screen
    const range = document.createRange();
    const walk = document.createTreeWalker(behind.current, NodeFilter.SHOW_TEXT);
    let at = 0, open = false;
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const len = n.nodeValue!.length;
      if (!open && start < at + len) { range.setStart(n, start - at); open = true; }
      if (open && end <= at + len) { range.setEnd(n, end - at); return setPick({ start, end, range }); }
      at += len;
    }
    setPick(null);
  }, []);

  useLayoutEffect(() => {
    const el = area.current;
    if (!el || el.value === text) return;
    const { selectionStart: s, selectionEnd: e, selectionDirection: d } = el;
    const changes = splices(el.value, text);
    el.value = text;
    if (document.activeElement === el) el.setSelectionRange(movedTo(s, changes, s === e), movedTo(e, changes, true), d);
  }, [text]);

  useEffect(() => { if (marking) read(); }, [text, marks, marking, read]); // the copy was drawn anew: find the selected words again

  useEffect(() => {
    if (!marking) return;
    let dragging = false; // while the mouse is down the selection still grows: wait for its end
    const change = () => { if (!dragging && document.activeElement === area.current) read(); };
    const down = (e: PointerEvent) => {
      if (button.current?.contains(e.target as Node)) return;
      dragging = true;
      setPick(null);
    };
    const up = () => { dragging = false; setTimeout(read, 0); };
    const key = (e: KeyboardEvent) => e.key === "Escape" && setPick(null);
    document.addEventListener("selectionchange", change);
    document.addEventListener("pointerdown", down);
    document.addEventListener("pointerup", up);
    document.addEventListener("pointercancel", up);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("selectionchange", change);
      document.removeEventListener("pointerdown", down);
      document.removeEventListener("pointerup", up);
      document.removeEventListener("pointercancel", up);
      document.removeEventListener("keydown", key);
    };
  }, [marking, read]);

  const marked = pick && (marks ?? []).some((m) => m[2] === "mark" && m[0] < pick.end && m[1] > pick.start);
  return (
    <div className={`shared-field w-full rounded-lg border bg-white focus-within:border-brand ${className}`}>
      <div ref={behind} aria-hidden className="shared-behind">{pieces(text, marks)}{"\u200b"}</div>
      <textarea ref={area} id={id} defaultValue={first} placeholder={placeholder} aria-label={label} rows={1} spellCheck={line ? false : undefined}
        disabled={!onChange && !onMark} readOnly={!onChange}
        onBlur={() => setPick(null)}
        onKeyDown={line ? (e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) e.preventDefault(); } : undefined}
        onChange={(e) => onChange?.(line ? e.target.value.replace(/\s*[\r\n]+\s*/g, " ") : e.target.value)} />
      {pick && onMark && (
        <PopButton range={pick.range} buttonRef={button} onClick={() => {
          onMark(pick.start, pick.end, !marked);
          area.current?.setSelectionRange(pick.end, pick.end); // the selection would hide the new colour, the button the next line
          setPick(null);
        }}>
          {marked ? t("Remove the mark", "Снять выделение") : t("Mark for the student", "Выделить у ученика")}
        </PopButton>
      )}
    </div>
  );
}

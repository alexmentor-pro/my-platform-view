import { useRef, useState, type CSSProperties, type ReactNode } from "react";
import type { BlockType, PageLayout } from "../lib/api";
import { useT } from "../lib/i18n";
import { MATERIAL, type WritingPart } from "./Views";

export const PRESETS: { id: NonNullable<PageLayout["preset"]>; label: string; hint: string }[] = [
  { id: "single", label: "Одна колонка", hint: "Всё друг под другом — удобно на телефоне" },
  { id: "reading", label: "Чтение", hint: "Текст и медиа слева (закреплены), задания справа" },
];

type Placed = { id: number; type: BlockType; content?: any };

/** An audioscript: a text block with content.script (a hidden one keeps the mark, its text is blanked). */
export function isScript(b: Placed): boolean {
  return b.type === "text" && !!b.content?.script;
}

/** The card around a block. A section title is a line between tasks, not a card of its own. */
export function cardClass(b: Placed, pad = "p-4"): string {
  if (b.type === "text" && b.content?.look === "section") return "border-b border-slate-200 bg-transparent px-1 pb-1.5 pt-3";
  if (b.type === "text" && ["goal", "rule", "tip", "talk", "task"].includes(b.content?.look)) return "rounded-xl"; // its own coloured card
  const passage = b.type === "text" && !b.content?.look;
  return `rounded-xl border bg-white ${pad} ${passage ? "font-serif leading-relaxed" : ""}`;
}

/** Language boxes, rules and tips help with the task: they come after it, not between the picture and the question. */
const isHelp = (b: Placed) => b.type === "text" && ["vocab", "rule", "tip", "talk"].includes(b.content?.look);

/** A text this long is a passage to read; shorter texts are instructions and stay with their tasks. */
export const PASSAGE_CHARS = 400;
/** Next to other tasks, a writing task this long goes beside its answer; a shorter one stays above it. */
const SPLIT_PROMPT_CHARS = 200;

/** The block's column on a «reading» page: as the teacher set it; otherwise passages and media on the
 *  left, tasks and their instructions on the right (the importer uses the same rule: app/content/layout.py). */
export function columnOf(layout: PageLayout, b: Placed): "left" | "right" {
  const set = layout.columns?.[String(b.id)];
  if (set) return set;
  if (b.type === "text")
    return !isScript(b) && !b.content?.teacher_only && (b.content?.text ?? "").length >= PASSAGE_CHARS ? "left" : "right";
  return MATERIAL.includes(b.type) ? "left" : "right";
}

/** Renders blocks according to the page preset. On narrow screens it is always one column.
 *  Audioscripts, shown or hidden, go under everything else at full width, whatever the page's columns
 *  say (06.12.2026): a hidden one in the left column left it blank next to a long list of tasks.
 *  Two columns only when both have blocks.
 *  Writing (21.12.2026), for the student: one writing task on the page — everything before the answer on
 *  the left, the answer on the right, as in the computer-based IELTS; next to other tasks each writing
 *  block is split inside its own card. */
export function PageGrid<T extends Placed>({
  layout,
  blocks,
  render,
  adjustable = false,
}: {
  layout: PageLayout;
  blocks: T[];
  /** `part`: a writing task shown beside its answer (only when `adjustable`) */
  render: (b: T, part?: WritingPart) => ReactNode;
  /** The student chooses «text on the left» or «text on top» and drags the split (10.12.2026). */
  adjustable?: boolean;
}) {
  const t = useT();
  const [mode, setMode] = useState<ReadingMode>(() => (stored(MODE_KEY, "side") === "top" ? "top" : "side"));
  const [split, setSplit] = useState<number>(() => clampSplit(Number(stored(SPLIT_KEY, 50))));
  const side = !adjustable || mode === "side";
  const grid = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const rest = blocks.filter((b) => !isScript(b));
  const scripts = blocks.filter(isScript);
  const left = layout.preset === "reading" ? rest.filter((b) => columnOf(layout, b) === "left") : [];
  const right = rest.filter((b) => !left.includes(b));
  const writings = adjustable ? rest.filter((b) => b.type === "writing" && !b.content?.clinic) : []; // a Writing Clinic has columns of its own
  const tasks = rest.filter((b) => !MATERIAL.includes(b.type));
  const solo = writings.length === 1 && tasks.length === 1 ? writings[0] : null;
  const at = solo ? rest.indexOf(solo) : -1;
  const hasPrompt = (b: T) => !!(b.content?.prompt || b.content?.instruction || b.content?.read_ref);
  // notes that follow the answer (a checklist, tips) stay under it, unless the teacher put them on the left
  const before = solo ? rest.filter((b, i) => b !== solo && (i < at || left.includes(b))) : [];
  const after = solo ? rest.filter((b) => b !== solo && !before.includes(b)) : [];
  const soloCols = !!solo && (before.length > 0 || hasPrompt(solo));
  const twoCols = soloCols || (left.length > 0 && right.length > 0);
  // a one-line task beside a tall empty field would waste half of the card
  const longPrompt = (b: T) => !!b.content?.read_ref || `${b.content?.instruction ?? ""}${b.content?.prompt ?? ""}`.length >= SPLIT_PROMPT_CHARS;
  const splitInside = !twoCols && writings.some(longPrompt);
  const inCard = (b: T) => render(b, splitInside && side && writings.includes(b) && longPrompt(b) ? "split" : undefined);
  const pick = (m: ReadingMode) => {
    setMode(m);
    save(MODE_KEY, m);
  };
  const dragTo = (clientX: number) => {
    const box = grid.current?.getBoundingClientRect();
    if (box && box.width) setSplit(clampSplit(((clientX - box.left) / box.width) * 100));
  };
  return (
    <div className="space-y-4">
      {adjustable && (twoCols || splitInside) && (
        // a phone always shows one column, so the switch is for computers and tablets
        <div className="hidden items-center justify-end gap-1 text-xs text-slate-500 lg:flex">
          <span className="mr-1">{writings.length ? t("Task", "Задание") : t("Text", "Текст")}:</span>
          {(["side", "top"] as const).map((m) => (
            <button key={m} type="button" onClick={() => pick(m)} aria-pressed={mode === m}
              className={`rounded-md border px-2 py-1 ${mode === m ? "border-brand bg-brand text-white" : "border-slate-300 bg-white text-slate-600 hover:border-brand"}`}>
              {m === "side" ? t("on the left", "слева") : t("on top", "сверху")}
            </button>
          ))}
        </div>
      )}
      {twoCols && side ? (
        <div ref={grid} className="grid gap-4 lg:gap-0 lg:[grid-template-columns:var(--split)_14px_minmax(0,1fr)]"
          style={{ "--split": `minmax(0,${adjustable ? split : 50}%)` } as CSSProperties}>
          <div className="min-w-0 space-y-4 lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:self-start lg:overflow-y-auto lg:pr-2">
            {soloCols && solo ? <>{before.filter((b) => !isHelp(b)).map((b) => render(b))}{hasPrompt(solo) && render(solo, "prompt")}{before.filter(isHelp).map((b) => render(b))}</> : left.map((b) => render(b))}
          </div>
          {adjustable ? (
            <div role="separator" aria-orientation="vertical" tabIndex={0}
              aria-label={t("Column width: drag, or use ← →", "Ширина колонок: потяните или нажмите ← →")}
              aria-valuenow={Math.round(split)} aria-valuemin={MIN_SPLIT} aria-valuemax={MAX_SPLIT}
              className="group hidden cursor-col-resize touch-none justify-center self-stretch lg:flex"
              onPointerDown={(e) => {
                dragging.current = true;
                e.currentTarget.setPointerCapture(e.pointerId);
              }}
              onPointerMove={(e) => dragging.current && dragTo(e.clientX)}
              onLostPointerCapture={() => {
                dragging.current = false;
                setSplit((s) => {
                  save(SPLIT_KEY, Math.round(s));
                  return s;
                });
              }}
              onDoubleClick={() => {
                setSplit(50);
                save(SPLIT_KEY, 50);
              }}
              onKeyDown={(e) => {
                if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
                e.preventDefault();
                const next = clampSplit(split + (e.key === "ArrowLeft" ? -5 : 5));
                setSplit(next);
                save(SPLIT_KEY, next);
              }}>
              <span className="my-2 w-1 rounded-full bg-slate-200 transition-colors group-hover:bg-brand group-focus:bg-brand" />
            </div>
          ) : (
            <div className="hidden lg:block" />
          )}
          <div className="min-w-0 space-y-4 lg:pl-2">
            {soloCols && solo ? <>{render(solo, "answer")}{after.map((b) => render(b))}</> : right.map((b) => render(b))}
          </div>
        </div>
      ) : twoCols ? (
        <>
          {left.map((b) => render(b))}
          {right.map((b) => render(b))}
        </>
      ) : (
        rest.map(inCard)
      )}
      {scripts.map((b) => render(b))}
    </div>
  );
}

type ReadingMode = "side" | "top";
const MODE_KEY = "reading.mode";
const SPLIT_KEY = "reading.split";
const MIN_SPLIT = 25;
const MAX_SPLIT = 75;
const clampSplit = (v: number) => (Number.isFinite(v) ? Math.max(MIN_SPLIT, Math.min(MAX_SPLIT, v)) : 50);

function stored(key: string, fallback: string | number): string | number {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}
function save(key: string, v: string | number) {
  try {
    localStorage.setItem(key, String(v));
  } catch {
    /* private mode */
  }
}

export function themeStyle(theme: { accent?: string } | undefined): CSSProperties {
  return theme?.accent ? ({ "--color-brand": theme.accent } as CSSProperties) : {};
}

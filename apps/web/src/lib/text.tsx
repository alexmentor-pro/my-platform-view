import { Fragment, type ReactNode } from "react";

/** Minimal, safe markdown: paragraphs, "- " lists, **bold**, _italic_, [links](https://…), line breaks.
 *  No HTML is ever injected — everything is rendered as React text nodes. */
/** A highlighted quote with the explanation of an answer (text block key, shown with results). */
export interface Mark {
  quote: string;
  note: string;
}

// Marked quotes travel through the line splitting as \u0001<n>\u0002quote\u0003.
// A place the teacher marks on a live lesson has "!" for <n> (no number, no note).
const MARK_RE = /\u0001([\d,]+|!)\u0002([\s\S]*?)\u0003/g;

function inline(s: string, key: string): ReactNode[] {
  if (s.includes("\u0001")) {
    const out: ReactNode[] = [];
    let last = 0;
    let m: RegExpExecArray | null;
    MARK_RE.lastIndex = 0;
    while ((m = MARK_RE.exec(s))) {
      if (m.index > last) out.push(...plainInline(s.slice(last, m.index), `${key}p${m.index}`));
      if (m[1] === "!") {
        out.push(
          <mark key={`${key}t${m.index}`} data-teacher-mark className="rounded bg-yellow-300 px-0.5 text-inherit ring-2 ring-yellow-400">
            {plainInline(m[2], `${key}ti${m.index}`)}
          </mark>,
        );
        last = MARK_RE.lastIndex;
        continue;
      }
      out.push(
        <mark key={`${key}m${m.index}`} className="rounded bg-amber-100 px-0.5 text-inherit">
          {plainInline(m[2], `${key}mi${m.index}`)}
          <sup className="ml-0.5 font-semibold text-amber-700">{m[1]}</sup>
        </mark>,
      );
      last = MARK_RE.lastIndex;
    }
    if (last < s.length) out.push(...plainInline(s.slice(last), `${key}e`));
    return out;
  }
  return plainInline(s, key);
}

// **bold**, _italic_ (not the "_____" of a blank line), [label](link) and bare web addresses.
// Links open in a new tab; only http(s) and the site's own paths are made into links.
const INLINE_RE =
  /\*\*(.+?)\*\*|(?<![_\p{L}\p{N}])_(?=[^\s_])([^_\n]+?)(?<=[^\s_])_(?![_\p{L}\p{N}])|\[([^\]\n]+)\]\(((?:https?:\/\/|\/)[^\s)]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"»])/gu;

function link(href: string, label: ReactNode, key: string) {
  return (
    <a key={key} href={href} target="_blank" rel="noopener noreferrer" className="break-words text-brand underline">
      {label}
    </a>
  );
}

function plainInline(s: string, key: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  const re = new RegExp(INLINE_RE.source, "gu"); // own lastIndex: bold / italic recurse into this function
  while ((m = re.exec(s))) {
    if (m.index > last) out.push(s.slice(last, m.index));
    const k = `${key}x${i++}`;
    if (m[1]) out.push(<b key={k}>{plainInline(m[1], k)}</b>);
    else if (m[2]) out.push(<i key={k}>{plainInline(m[2], k)}</i>);
    else if (m[3]) out.push(link(m[4], m[3], k));
    else out.push(link(m[5], m[5], k));
    last = re.lastIndex;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}

/** One line of task text (a gap text piece, a question, an option, a matching side) with the same
 *  bold / italic / links as text blocks. Line breaks are kept by the caller's whitespace style. */
export function Inline({ text }: { text?: string | null }) {
  return <>{text ? plainInline(String(text), "in") : null}</>;
}

/** AI texts quote English in *asterisks*: shown in italics. */
export function Said({ text }: { text?: string | null }) {
  return <Inline text={String(text ?? "").replace(/(?<!\*)\*(?![\s*])([^*\n]+?)(?<!\s)\*(?!\*)/g, "_$1_")} />;
}

/** The same text without markers, for places that can only show plain text (a <select> option). */
export function plainText(s: string): string {
  return String(s ?? "")
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/(?<![_\p{L}\p{N}])_(?=[^\s_])([^_\n]+?)(?<=[^\s_])_(?![_\p{L}\p{N}])/gu, "$1")
    .replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, "$1");
}

/** Wraps the first occurrence of each quote; the same quote for several answers gets one mark
 *  with all its numbers. Returns the marked text and the numbered notes. */
/** Where a quote picked from the shown text sits in the source (the shown text has no ** / _ markers). */
export function findQuote(text: string, quote: string): { from: number; to: number } | null {
  const q = quote.trim();
  if (!q) return null;
  const at = text.indexOf(q);
  if (at >= 0) return { from: at, to: at + q.length };
  const esc = [...q].map((ch) => (/\s/.test(ch) ? "\\s+" : ch.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  const m = new RegExp(esc.join("(?:\\*\\*|_)?"), "u").exec(text);
  return m ? { from: m.index, to: m.index + m[0].length } : null;
}

function applyMarks(text: string, marks: Mark[], teacher: string[] = []): { text: string; notes: { n: string; mark: Mark }[] } {
  const notes: { n: string; mark: Mark }[] = [];
  const spans: { from: number; to: number; nums: string[] }[] = [];
  // the teacher's marks first: they are what the class is looking at right now
  for (const quote of teacher.flatMap((q) => q.split("\n"))) {
    const at = findQuote(text, quote);
    if (!at || text.slice(at.from, at.to).includes("\n")) continue;
    if (spans.some((sp) => at.from < sp.to && at.to > sp.from)) continue;
    spans.push({ ...at, nums: ["!"] });
  }
  marks.forEach((mark, i) => {
    const n = String(i + 1);
    notes.push({ n, mark });
    if (!mark.quote) return;
    const same = spans.find((sp) => text.slice(sp.from, sp.to) === mark.quote);
    if (same) return void same.nums.push(n);
    const from = text.indexOf(mark.quote);
    if (from < 0 || spans.some((sp) => from < sp.to && from + mark.quote.length > sp.from)) return;
    if (mark.quote.includes("\n")) return; // marks stay inside one line
    spans.push({ from, to: from + mark.quote.length, nums: [n] });
  });
  spans.sort((a, b) => b.from - a.from);
  let out = text;
  for (const sp of spans)
    out = `${out.slice(0, sp.from)}\u0001${sp.nums.join(",")}\u0002${out.slice(sp.from, sp.to)}\u0003${out.slice(sp.to)}`;
  return { text: out, notes };
}

// ── what a text is made of ────────────────────────────────────────────────
const BULLET = /^\s*[-•]\s+/;
/** «1 …», «1. …», «a) …»: a list only when the numbers or letters go one after another. */
const NUMBERED = /^\s*(\d{1,2}|[A-Za-z])([.)]?)\s+(\S.*)$/;
/** «expression :: example»: a language box. A line that starts with :: is one more example of the line above. */
const TERM = /(?:^|\s)::(?:\s|$)/;
/** «◇ one · two · three»: a word box under a question. */
const CHIPS = /^◇\s+/;
/** «★ expression :: …»: one of the most useful expressions of the box, set off in colour. */
const STAR = /^★\s+/;
const HEADING = /^\*\*[^*]+\*\*$/;

type Seg = { kind: "text" | "bullets" | "numbers" | "terms" | "chips"; lines: string[]; head?: string };

/** Draws something beside a line of the text: the live panel puts «Все сюда» there (30.12.2026). Lines are
 *  counted through the whole text and carry their number (data-line), the same for the teacher and the
 *  students. `task`: the line starts a task or a section — a page often keeps several tasks in one text. */
export type Spot = (line: number, task: boolean) => ReactNode;

const TASK_NUMBER = /^\s*(\*\*)?\d{1,2}[.)]?(\*\*)?\s+\S/;
const HOW = /^\s*(\*\*)?\d{1,2}[.)]?(\*\*)?\s+\(/; // «2 (In pairs) …»: a task even in the middle of a list

/** The lines that start a task: a number at the beginning of a paragraph (but not a list of questions, line
 *  after line), or a heading with its text right below. A text without any is one task: its first line. */
function taskLines(text: string, segs: Seg[]): Set<number> {
  const opens = new Set(text.split(/\n{2,}/).map((p) => p.split("\n")).filter((p) => !TASK_NUMBER.test(p[1] ?? "")).map((p) => p[0]));
  const lines = segs.flatMap((g) => [...(g.head ? [`**${g.head}**`] : []), ...g.lines]);
  const numbered = lines.map((l) => HOW.test(l) || (TASK_NUMBER.test(l) && opens.has(l)));
  const heading = lines.map((l) => HEADING.test(l.trim()) || HEAD.test(l));
  const out = new Set<number>();
  lines.forEach((_, i) => {
    if (numbered[i] || (heading[i] && i + 1 < lines.length && !heading[i + 1] && !numbered[i + 1])) out.add(i);
  });
  return out.size ? out : new Set([0]);
}

const follows = (a: string, b: string): boolean =>
  /^\d+$/.test(a) ? Number(b) === Number(a) + 1 : /^[A-Za-z]$/.test(b) && b.charCodeAt(0) === a.charCodeAt(0) + 1;

/** Paragraphs, with lists found inside and across them: books print «1 … 2 … 3 …» as separate paragraphs. */
function segments(text: string): Seg[] {
  const out: Seg[] = [];
  text.split(/\n{2,}/).forEach((para) => {
    const lines = para.split("\n");
    lines.forEach((l, i) => {
      const last = out[out.length - 1];
      const kind = BULLET.test(l) ? "bullets" : TERM.test(l) ? "terms" : CHIPS.test(l) ? "chips" : "text";
      if (kind !== "text") {
        if (last?.kind === kind) return void last.lines.push(l);
        // a bold line right above a language box is the name of the group
        if (kind === "terms" && last?.kind === "text" && last.lines.length === 1 && HEADING.test(last.lines[0].trim())) {
          out.pop();
          return void out.push({ kind, lines: [l], head: last.lines[0].trim().slice(2, -2) });
        }
        return void out.push({ kind, lines: [l] });
      }
      const m = NUMBERED.exec(l);
      if (m && last) {
        const prev = NUMBERED.exec(last.lines[last.lines.length - 1]);
        if (prev && last.kind !== "bullets" && last.kind !== "terms" && last.kind !== "chips" && prev[2] === m[2] && follows(prev[1], m[1])) {
          if (last.kind === "numbers") return void last.lines.push(l);
          const first = last.lines.pop()!; // the line above turns out to be the first item
          if (!last.lines.length) out.pop();
          return void out.push({ kind: "numbers", lines: [first, l] });
        }
      }
      if (i > 0 && last?.kind === "text") last.lines.push(l);
      else if (l.trim() || lines.length === 1) out.push({ kind: "text", lines: [l] });
    });
  });
  return out;
}

/** A language box: the expression stands apart from its examples — beside them, or above them in a narrow
 *  column. Bold words in an example are the expression at work. */
function Terms({ head, lines, id }: { head?: string; lines: string[]; id: string }) {
  const rows: { term: string; examples: string[] }[] = [];
  for (const l of lines) {
    const at = l.search(TERM);
    const term = l.slice(0, at).trim();
    const example = l.slice(at).replace(TERM, "").trim();
    if (!term && rows.length) rows[rows.length - 1].examples.push(example);
    else rows.push({ term, examples: example ? [example] : [] });
  }
  const starred = rows.some((r) => STAR.test(r.term)); // then the other rows step back
  return (
    <div className="@container font-sans text-[0.9375rem]">
      <div className="overflow-hidden rounded-lg border border-slate-200">
        {head && <p className="border-b border-slate-200 bg-slate-100 px-3 py-1.5 text-sm font-semibold text-ink">{inline(head, `${id}h`)}</p>}
        <dl className="divide-y divide-slate-200">
          {rows.map((r, i) => (
            <div key={i} className="@md:grid @md:grid-cols-[minmax(8rem,34%)_1fr]">
              <dt className={`px-3 py-1.5 font-semibold @md:py-2 [&_i]:text-sm [&_i]:font-normal [&_i]:not-italic [&_i]:text-slate-500 ${
                !starred ? "bg-brand/10 text-brand" : STAR.test(r.term) ? "bg-amber-100 text-amber-950" : "bg-slate-50 text-slate-700"}`}>
                {STAR.test(r.term) && <span className="mr-1 text-amber-600" aria-hidden>★</span>}
                {inline(r.term.replace(STAR, ""), `${id}t${i}`)}
              </dt>
              <dd className="space-y-1.5 px-3 py-2 [&_b]:font-semibold [&_b]:text-brand">
                {/* in a list with ★ the first line is the meaning, the rest are examples */}
                {r.examples.map((e, j) => <p key={j} className={starred && j === 0 ? "text-sm text-slate-500" : undefined}>{inline(e, `${id}e${i}-${j}`)}</p>)}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}

/* What to do and the task itself must not run together (24.12.2026): the instruction has a coloured line
   on the left, «Part A.» is a small heading. One rule for every task, no need to edit the pages. */
const PART = /^(Part|SET) [A-Z\d]+\.?$/i;
const LEAD = /^(Discuss the following|Work in pairs|Instructions:)/;
const HEAD = /^(TOPIC:|Step \d+\s|◆ Question \d|К\d(–К\d)? — |How It Works|(Role Cards|Report Template|Self-Check Checklist|Voice Message Template|Peer Assessment Card|Student [AB] — Pictures)$)/;
const TASK = "border-l-4 border-brand/50 pl-3 font-medium text-slate-800";

/** The instruction of a task: «Part A.» on top, then what to do; line breaks are kept. */
export function TaskInstruction({ text }: { text?: string }) {
  const paras = (text || "").replace(/\r/g, "").split(/\n{2,}/).filter((p) => p.trim());
  if (!paras.length) return null;
  return (
    <div className="mb-4 space-y-1.5">
      {paras.map((p, i) => PART.test(p.trim())
        ? <p key={i} className="text-lg font-bold text-ink">{p.trim().replace(/\.$/, "")}</p>
        : <InstructionLines key={i} text={p} id={`t${i}`} />)}
    </div>
  );
}

const LEGEND = /^(TRUE|FALSE|NOT GIVEN|YES|NO)\s+(if\s.*)$/;
const QUESTIONS = /^(\*\*)?Questions? [\d–\- and,]+\.?(\*\*)?$/;

/** An exam instruction line by line: «Questions 1–6», what to do, and what each answer means as a small legend. */
function InstructionLines({ text, id }: { text: string; id: string }) {
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const legend = lines.map((l) => LEGEND.exec(l)).filter((m) => m !== null);
  return (
    <div className={`space-y-1 ${TASK}`}>
      {lines.filter((l) => !LEGEND.test(l)).map((l, i) => (
        <p key={i} className={QUESTIONS.test(l) ? "font-semibold" : undefined}>{inline(l, `${id}-${i}`)}</p>
      ))}
      {legend.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 rounded-lg bg-slate-50 px-3 py-2 text-sm font-normal">
          {legend.map((m) => (
            <Fragment key={m[1]}><dt className="font-semibold">{m[1]}</dt><dd>{m[2]}</dd></Fragment>
          ))}
        </dl>
      )}
    </div>
  );
}

export function RichText({ text, className = "", marks, teacherMarks, spot }: {
  text: string; className?: string; marks?: Mark[]; teacherMarks?: string[]; spot?: Spot;
}) {
  const marked = marks?.length || teacherMarks?.length ? applyMarks(text || "", marks ?? [], teacherMarks) : null;
  const source = (marked ? marked.text : text || "").replace(/\r/g, "");
  const segs = segments(source);
  const tasks = spot ? taskLines(source, segs) : null;
  const beside = (n: number) => spot?.(n, !!tasks?.has(n));
  const hover = spot ? " group/line" : "";
  const size = (g: Seg) => g.lines.length + (g.head ? 1 : 0);
  const from = segs.map((_, i) => segs.slice(0, i).reduce((n, g) => n + size(g), 0)); // the number of its first line
  return (
    <div className={`space-y-3 leading-relaxed ${className}`}>
      {segs.map((g, gi) => {
        if (g.kind === "bullets")
          return (
            <ul key={gi} className="list-disc space-y-1 pl-5">
              {g.lines.map((l, li) => (
                <li key={li} data-line={from[gi] + li} className={hover || undefined}>{beside(from[gi] + li)}{inline(l.replace(BULLET, ""), `${gi}-${li}`)}</li>
              ))}
            </ul>
          );
        if (g.kind === "numbers")
          return (
            <ol key={gi} className="space-y-1.5">
              {g.lines.map((l, li) => {
                const m = NUMBERED.exec(l)!;
                return (
                  <li key={li} data-line={from[gi] + li} className={`flex gap-2${hover}`}>
                    <b className="min-w-[1.25em] shrink-0 tabular-nums">{m[1]}{m[2]}</b>
                    <span className={spot ? "min-w-0 flex-1" : "min-w-0"}>{beside(from[gi] + li)}{inline(m[3], `${gi}-${li}`)}</span>
                  </li>
                );
              })}
            </ol>
          );
        if (g.kind === "terms")
          return <div key={gi} data-line={from[gi]} className={hover || undefined}>{beside(from[gi])}<Terms head={g.head} lines={g.lines} id={String(gi)} /></div>;
        if (g.kind === "chips")
          return (
            <div key={gi} data-line={from[gi]} className="flex flex-wrap gap-1.5 pb-2 font-sans text-[0.9375rem]">
              {g.lines.flatMap((l) => l.replace(CHIPS, "").split(" · ")).map((w, i) => (
                <span key={i} className="rounded-full border border-teal-700/30 bg-teal-50 px-3 py-1 text-teal-950">{inline(w.trim(), `${gi}c${i}`)}</span>
              ))}
            </div>
          );
        const role = segs.length > 1 && LEAD.test(g.lines[0]) ? TASK
          : g.lines.length > 1 ? undefined
          : HEAD.test(g.lines[0]) ? "pt-1 font-semibold text-ink"
          : HEADING.test(g.lines[0].trim()) ? "rt-h" : undefined;
        return (
          <p key={gi} className={role}>
            {g.lines.map((l, li) => (
              <Fragment key={li}>
                {li > 0 && <br />}
                <span data-line={from[gi] + li} className={hover || undefined}>{beside(from[gi] + li)}{inline(l, `${gi}-${li}`)}</span>
              </Fragment>
            ))}
          </p>
        );
      })}
      {marked && marked.notes.length > 0 && (
        <ol className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm">
          {marked.notes.map(({ n, mark }) => (
            <li key={n} className="flex gap-2">
              <b className="w-5 shrink-0 text-right text-amber-700">{n}</b>
              <span>{mark.quote ? <i>«{mark.quote}»</i> : null}{mark.quote ? " — " : ""}{mark.note}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/** A Markdown document (materials, 12.12.2026): headings, rules, bulleted and numbered lists,
 *  tables ("a | b | c" rows, the first one is the header) and paragraphs. Text only — any HTML
 *  in the file is shown as text, never run. */
export function MarkdownDoc({ text, className = "" }: { text: string; className?: string }) {
  const lines = (text || "").replace(/\r/g, "").split("\n");
  const out: ReactNode[] = [];
  const isRow = (l: string) => /\S\s*\|\s*\S/.test(l) || /^\s*\|.*\|\s*$/.test(l);
  const cells = (l: string) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
  const ul = /^\s*[-*•]\s+/;
  const ol = /^\s*\d+[.)]\s+/;
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    const k = `m${i}`;
    if (!l.trim()) { i++; continue; }
    const h = /^(#{1,6})\s+(.*)$/.exec(l);
    if (h) {
      const level = h[1].length;
      out.push(level <= 2
        ? <h2 key={k} className="pt-2 text-xl font-semibold text-ink">{inline(h[2], k)}</h2>
        : <h3 key={k} className="pt-1 text-lg font-semibold text-ink">{inline(h[2], k)}</h3>);
      i++;
      continue;
    }
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(l)) { out.push(<hr key={k} className="border-slate-200" />); i++; continue; }
    if (isRow(l) && i + 1 < lines.length && isRow(lines[i + 1])) {
      const rows: string[][] = [];
      while (i < lines.length && isRow(lines[i])) {
        if (!/^\s*\|?\s*:?-{3,}/.test(lines[i])) rows.push(cells(lines[i]));
        i++;
      }
      const [head, ...body] = rows;
      out.push(
        <div key={k} className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead><tr>{head.map((c, j) => <th key={j} className="border border-slate-300 bg-slate-100 px-2 py-1 text-left align-top">{inline(c, `${k}h${j}`)}</th>)}</tr></thead>
            <tbody>{body.map((r, ri) => <tr key={ri}>{r.map((c, j) => <td key={j} className="border border-slate-300 px-2 py-1 align-top">{inline(c, `${k}-${ri}-${j}`)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (ul.test(l) || ol.test(l)) {
      const numbered = ol.test(l);
      const re = numbered ? ol : ul;
      const items: string[] = [];
      while (i < lines.length && re.test(lines[i])) items.push(lines[i++].replace(re, ""));
      const cls = `${numbered ? "list-decimal" : "list-disc"} space-y-1 pl-5`;
      const lis = items.map((it, j) => <li key={j}>{inline(it, `${k}-${j}`)}</li>);
      out.push(numbered ? <ol key={k} className={cls}>{lis}</ol> : <ul key={k} className={cls}>{lis}</ul>);
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^#{1,6}\s/.test(lines[i]) && !ul.test(lines[i]) && !ol.test(lines[i])
      && !/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(lines[i]) && !(isRow(lines[i]) && isRow(lines[i + 1] ?? ""))) para.push(lines[i++]);
    out.push(<p key={k}>{para.map((p, j) => <Fragment key={j}>{j > 0 && <br />}{inline(p, `${k}-${j}`)}</Fragment>)}</p>);
  }
  return <div className={`space-y-3 leading-relaxed ${className}`}>{out}</div>;
}

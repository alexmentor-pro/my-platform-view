import type { QuizQuestion } from "../lib/quiz";

/**
 * Teacher-friendly text formats for editing blocks, and back.
 *
 * gap_fill:     "Yesterday I {went} home. It was {wonderful|wondrous::WONDER}."
 *               {a|b} — accepted answers, ::BASE — word-formation base word.
 * choice:       question line, then options; "+" marks a correct option.
 *               Questions are separated by an empty line.
 * matching:     "left = right" per line; "= distractor" adds an extra right item.
 * short_answer: "question = answer | other accepted answer"
 */

export interface GapFill {
  content: { instruction: string; text: string; mode: "input" | "select"; bank: string[]; bases: Record<string, string> };
  key: { gaps: Record<string, string[]> };
}

export function parseGaps(src: string): { text: string; gaps: Record<string, string[]>; bases: Record<string, string> } {
  let n = 0;
  const gaps: Record<string, string[]> = {};
  const bases: Record<string, string> = {};
  const text = src.replace(/\{([^{}]+)\}/g, (_, inner: string) => {
    n += 1;
    const id = String(n);
    const [answers, base] = inner.split("::");
    gaps[id] = answers.split("|").map((s) => s.trim()).filter(Boolean);
    if (base?.trim()) bases[id] = base.trim();
    return `[[${id}]]`;
  });
  return { text, gaps, bases };
}

export function gapsToSource(text: string, gaps: Record<string, string[]>, bases: Record<string, string> = {}): string {
  return text.replace(/\[\[(\w+)\]\]/g, (_, id: string) => {
    const a = (gaps[id] ?? []).join("|");
    return `{${a}${bases[id] ? `::${bases[id]}` : ""}}`;
  });
}

export interface ChoiceItem {
  id: string;
  prompt: string;
  options: string[];
}

export function parseChoice(src: string): {
  items: ChoiceItem[];
  key: Record<string, number[]>;
  explanations: Record<string, string>;
  evidence: Record<string, string[]>;
} {
  const items: ChoiceItem[] = [];
  const key: Record<string, number[]> = {};
  const explanations: Record<string, string> = {};
  const evidence: Record<string, string[]> = {};
  const chunks = src.replace(/\r/g, "").split(/\n\s*\n/).map((c) => c.trim()).filter(Boolean);
  chunks.forEach((chunk, i) => {
    const id = `q${i + 1}`;
    const lines = chunk.split("\n").map((l) => l.trim()).filter(Boolean);
    let prompt = "";
    const options: string[] = [];
    const correct: number[] = [];
    for (const l of lines) {
      const m = /^([+\-*])\s*(.*)$/.exec(l);
      const why = /^\?\s*(.*)$/.exec(l); // «? …» — why the right answer is right (10.12.2026)
      const proof = /^>\s*(.*)$/.exec(l); // «> …» — the words of the text that prove it (reading)
      if (proof) {
        if (proof[1]) (evidence[id] ??= []).push(proof[1]);
      } else if (why) {
        if (why[1]) explanations[id] = explanations[id] ? `${explanations[id]} ${why[1]}` : why[1];
      } else if (m) {
        if (m[1] === "+" || m[1] === "*") correct.push(options.length);
        options.push(m[2]);
      } else if (!options.length) {
        prompt = prompt ? `${prompt} ${l}` : l;
      } else {
        options[options.length - 1] += ` ${l}`;
      }
    }
    items.push({ id, prompt, options });
    key[id] = correct;
  });
  return { items, key, explanations, evidence };
}

export function choiceToSource(
  items: ChoiceItem[],
  key: Record<string, number[]>,
  explanations: Record<string, string> = {},
  evidence: Record<string, string[]> = {},
): string {
  return items
    .map((it) =>
      [
        it.prompt,
        ...it.options.map((o, i) => `${(key[it.id] ?? []).includes(i) ? "+" : "-"} ${o}`),
        explanations[it.id] ? `? ${explanations[it.id]}` : "",
        ...(evidence[it.id] ?? []).map((q) => `> ${q}`),
      ]
        .filter(Boolean)
        .join("\n"),
    )
    .join("\n\n");
}

/** quiz (26.12.2026): questions separated by an empty line, each with
 *  "+ / -" options or "= answer | another"; "@ 20" — its seconds, "? …" — why, "# …" — a round's title. */
export function parseQuiz(src: string): { questions: QuizQuestion[]; key: { options: Record<string, number[]>; texts: Record<string, string[]>; explanations: Record<string, string> } } {
  const questions: QuizQuestion[] = [];
  const key = { options: {} as Record<string, number[]>, texts: {} as Record<string, string[]>, explanations: {} as Record<string, string> };
  let round = "";
  for (const chunk of src.replace(/\r/g, "").split(/\n\s*\n/)) {
    const id = `q${questions.length + 1}`;
    const prompt: string[] = [];
    const options: string[] = [];
    const right: number[] = [];
    const texts: string[] = [];
    const why: string[] = [];
    let seconds = 0;
    for (const l of chunk.split("\n").map((x) => x.trim()).filter(Boolean)) {
      const rest = l.slice(1).trim();
      if (l[0] === "#") round = rest;
      else if (/^@\s*\d+/.test(l)) seconds = Math.max(5, Math.min(600, parseInt(rest, 10)));
      else if (l[0] === "?" && prompt.length) why.push(rest);
      else if (l[0] === "=") texts.push(...rest.split("|").map((x) => x.trim()).filter(Boolean));
      else if (/^[+-]\s/.test(l)) {
        if (l[0] === "+") right.push(options.length);
        options.push(rest);
      } else prompt.push(l);
    }
    if (!prompt.length && !options.length && !texts.length) continue;
    questions.push({ id, prompt: prompt.join(" "), options, seconds: seconds || (options.length ? 20 : 30), round });
    if (options.length) key.options[id] = right;
    else key.texts[id] = texts;
    if (why.length) key.explanations[id] = why.join(" ");
  }
  return { questions, key };
}

export function quizToSource(questions: QuizQuestion[], key: any): string {
  let round = "";
  return questions.map((q) => {
    const head = (q.round ?? "") !== round ? [`# ${q.round ?? ""}`.trim()] : [];
    round = q.round ?? "";
    return [
      ...head, q.prompt,
      ...(q.options.length ? q.options.map((o, i) => `${(key?.options?.[q.id] ?? []).includes(i) ? "+" : "-"} ${o}`) : [`= ${(key?.texts?.[q.id] ?? []).join(" | ")}`]),
      `@ ${q.seconds}`,
      ...(key?.explanations?.[q.id] ? [`? ${key.explanations[q.id]}`] : []),
    ].join("\n");
  }).join("\n\n");
}

export const TFNG = ["True", "False", "Not Given"];
export const YNNG = ["Yes", "No", "Not Given"];

export function parseMatching(src: string) {
  const left: { id: string; text: string }[] = [];
  const right: { id: string; text: string }[] = [];
  const pairs: Record<string, string> = {};
  const rightId = new Map<string, string>();
  const rid = (t: string) => {
    if (!rightId.has(t)) {
      const id = `r${right.length + 1}`;
      rightId.set(t, id);
      right.push({ id, text: t });
    }
    return rightId.get(t)!;
  };
  for (const raw of src.replace(/\r/g, "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const i = line.indexOf("=");
    if (i < 0) continue;
    const l = line.slice(0, i).trim();
    const r = line.slice(i + 1).trim();
    if (!r) continue;
    if (!l) {
      rid(r);
      continue;
    }
    const id = `l${left.length + 1}`;
    left.push({ id, text: l });
    pairs[id] = rid(r);
  }
  return { left, right, pairs };
}

export function matchingToSource(
  left: { id: string; text: string }[],
  right: { id: string; text: string }[],
  pairs: Record<string, string>,
  keepOrder = false,
): string {
  const used = new Set(Object.values(pairs));
  const rt = new Map(right.map((r) => [r.id, r.text]));
  const lines = left.map((l) => `${l.text} = ${rt.get(pairs[l.id]) ?? ""}`);
  // options in a fixed order: list them all first ("= Text A only"), so parseMatching keeps that order
  if (keepOrder) return [...right.map((r) => `= ${r.text}`), ...lines].join("\n");
  return [...lines, ...right.filter((r) => !used.has(r.id)).map((r) => `= ${r.text}`)].join("\n");
}

export function parseShort(src: string) {
  const items: { id: string; prompt: string }[] = [];
  const key: Record<string, string[]> = {};
  for (const raw of src.replace(/\r/g, "").split("\n")) {
    const line = raw.trim();
    const i = line.lastIndexOf("=");
    if (!line || i < 0) continue;
    const id = `q${items.length + 1}`;
    items.push({ id, prompt: line.slice(0, i).trim() });
    key[id] = line.slice(i + 1).split("|").map((s) => s.trim()).filter(Boolean);
  }
  return { items, key };
}

export function shortToSource(items: { id: string; prompt: string }[], key: Record<string, string[]>): string {
  return items.map((it) => `${it.prompt} = ${(key[it.id] ?? []).join(" | ")}`).join("\n");
}

export interface Card {
  id: string;
  front: string;
  back: string;
  example: string;
  image?: string;
}

/** Word cards: "word = translation | example sentence" on each line. Escape an equals sign in the word with \=. */
export function parseCards(src: string, old: Card[] = []): Card[] {
  const cards: Card[] = [];
  const used = new Set<string>();
  // keep the ids of cards whose word did not change, so students' marks stay attached
  const byFront = new Map<string, Card[]>();
  for (const card of old) {
    const front = card.front.trim().toLowerCase();
    const matches = byFront.get(front);
    if (matches) matches.push(card);
    else byFront.set(front, [card]);
  }
  let n = Math.max(0, ...old.map((c) => Number(c.id.replace(/\D/g, "")) || 0));
  for (const raw of src.replace(/\r/g, "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const eq = line.search(/(?<!\\)=/);
    const front = (eq < 0 ? line : line.slice(0, eq)).trim().replaceAll("\\=", "=");
    if (!front) continue;
    const rest = eq < 0 ? "" : line.slice(eq + 1);
    const bar = rest.indexOf("|");
    const back = (bar < 0 ? rest : rest.slice(0, bar)).trim();
    const example = bar < 0 ? "" : rest.slice(bar + 1).trim();
    const candidates = byFront.get(front.toLowerCase()) ?? [];
    const previous = candidates.find((c) => !used.has(c.id) && c.back === back && c.example === example)
      ?? candidates.find((c) => !used.has(c.id));
    const id = previous?.id ?? `c${++n}`;
    used.add(id);
    cards.push({ id, front, back, example, ...(previous?.image ? { image: previous.image } : {}) });
  }
  return cards;
}

export function cardsToSource(cards: Card[]): string {
  return cards
    .map((c) => [c.front.replaceAll("=", "\\="), c.back || c.example ? ` = ${c.back}` : "", c.example ? ` | ${c.example}` : ""].join(""))
    .join("\n");
}

/** Stable shuffle so every student sees the same order on reload. */
export function seededShuffle<T>(arr: T[], seed: number): T[] {
  const a = [...arr];
  let s = seed || 1;
  for (let i = a.length - 1; i > 0; i--) {
    s = (s * 9301 + 49297) % 233280;
    const j = Math.floor((s / 233280) * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

export function wordCount(t: string): number {
  return (t.match(/\d+(?:[.,]\d+)+|[A-Za-zА-Яа-яЁё0-9'’-]+/g) ?? []).length; // «100,000» is one word
}

/** How many parts of the task are still empty: the same rule as the server's `is_complete`
 *  (app/content/blocks.py). */
export function missing(type: string, content: any, value: any): { left: number; total: number } {
  const v = value ?? {};
  const filled = (x: unknown) => (typeof x === "string" ? x.trim() !== "" : Array.isArray(x) ? x.length > 0 : !!x);
  const count = (parts: unknown[]) => ({ left: parts.filter((x) => !filled(x)).length, total: parts.length });
  switch (type) {
    case "gap_fill":
      return count([...String(content?.text ?? "").matchAll(/\[\[(\w+)\]\]/g)].map((m) => v.gaps?.[m[1]]));
    case "choice":
      if (content?.selections_per_item) {
        // «choose two»: an item is done only with exactly that many different options
        return count((content.items ?? []).map((item: any) => {
          const chosen = v.items?.[String(item.id)];
          return Array.isArray(chosen) && chosen.length === content.selections_per_item
            && new Set(chosen).size === chosen.length
            && chosen.every((i) => Number.isInteger(i) && i >= 0 && i < item.options.length);
        }));
      }
      return count((content?.items ?? []).map((it: any) => v.items?.[String(it.id)]));
    case "short_answer":
      return count((content?.items ?? []).map((it: any) => v.items?.[String(it.id)]));
    case "matching":
      return count((content?.left ?? []).map((x: any) => v.pairs?.[String(x.id)]));
    case "writing":
      if (content?.draft_fields?.length) return count(content.draft_fields.map((_: string, i: number) => v.parts?.[i]));
      if (content?.clinic) {
        const { criteria, targets, source_review: book } = content.clinic;
        return count([
          v.text,
          ...criteria.map((_: string, i: number) => ["Yes", "Partly", "No"].includes(v.ratings?.[i])),
          ...(book ? [] : [targets.includes(v.target), v.changes?.[0], v.changes?.[1]]),
        ]);
      }
      return count([v.text]);
    case "speaking":
      return count([v.media]);
    default:
      return { left: 0, total: 0 };
  }
}

export const isComplete = (type: string, content: any, value: any): boolean => missing(type, content, value).left === 0;

/** Tasks a student answers (not texts, pictures, audio, video; word cards are practice). */
export const HOMEWORK_TASKS = ["gap_fill", "choice", "matching", "short_answer", "writing", "speaking"];

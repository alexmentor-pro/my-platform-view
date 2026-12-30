/** One answer written by two people at once: the student and the teacher on a live lesson (README 5.60).
 *  Each screen edits its own copy and saves «my text, made from change No. N». If the server has a newer
 *  one it refuses, and the screen puts the two together here and saves again. */

/** The teacher's notes in a text: [from, to, kind]. "mark" — yellow, marked; "edit" — green, written by them
 *  (from === to where they took words out). */
export type Mark = [from: number, to: number, kind: "mark" | "edit"];
export type Notes = Record<string, Mark[]>; // by the box of the answer

/** An answer as the server has it. */
export interface Word {
  rev: number;
  value: any;
  notes?: Notes;
}

/** Answers written in words: only these are shared. */
export const isShared = (type: string) => type === "writing" || type === "short_answer";

type Splice = [at: number, gone: number, put: string]; // places of the old text, left to right

const tokens = (s: string) => s.match(/\s+|[\p{L}\p{N}_]+|[^\s\p{L}\p{N}_]/gu) ?? [];

/** What has changed between two texts, word by word. */
export function splices(old: string, now: string): Splice[] {
  if (old === now) return [];
  const a = tokens(old), b = tokens(now);
  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head++;
  let tail = 0;
  while (tail < a.length - head && tail < b.length - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  const x = a.slice(head, a.length - tail), y = b.slice(head, b.length - tail);
  const out: Splice[] = [];
  let at = a.slice(0, head).join("").length;
  let gone = "", put = "";
  const end = () => {
    if (gone || put) {
      // only the letters that differ: «go» → «goes» puts «es» in
      let l = 0;
      while (l < gone.length && l < put.length && gone[l] === put[l]) l++;
      let r = 0;
      while (r < gone.length - l && r < put.length - l && gone[gone.length - 1 - r] === put[put.length - 1 - r]) r++;
      out.push([at + l, gone.length - l - r, put.slice(l, put.length - r)]);
      at += gone.length;
      gone = put = "";
    }
  };
  if (x.length * y.length > 4_000_000) { // two different texts: no use looking for common words
    gone = x.join(""); put = y.join(""); end();
    return out;
  }
  const w = y.length + 1; // the longest common words from here to the end
  const best = new Uint16Array((x.length + 1) * w);
  for (let i = x.length - 1; i >= 0; i--)
    for (let j = y.length - 1; j >= 0; j--)
      best[i * w + j] = x[i] === y[j] ? best[(i + 1) * w + j + 1] + 1 : Math.max(best[(i + 1) * w + j], best[i * w + j + 1]);
  let i = 0, j = 0;
  while (i < x.length || j < y.length) {
    if (i < x.length && j < y.length && x[i] === y[j]) { end(); at += x[i].length; i++; j++; }
    else if (j >= y.length || (i < x.length && best[(i + 1) * w + j] >= best[i * w + j + 1])) gone += x[i++];
    else put += y[j++];
  }
  end();
  return out;
}

/** Where a place of the old text is in the new one; `end` — the end of a mark or a selection. */
export function movedTo(place: number, changes: Splice[], end = false): number {
  let by = 0;
  for (const [at, gone, put] of changes) {
    if (place < at || (place === at && (end || gone > 0))) break;
    if (place < at + gone) return at + by + (end ? 0 : put.length);
    by += put.length - gone;
  }
  return place + by;
}

export function shiftMarks(marks: Mark[] | undefined, old: string, now: string): Mark[] {
  if (!marks?.length || old === now) return marks ?? [];
  const changes = splices(old, now);
  return marks.flatMap(([f, t, k]): Mark[] => {
    if (f === t) return changes.some(([at, gone]) => at <= f && f <= at + gone) ? [] : [[movedTo(f, changes, true), movedTo(f, changes, true), k]];
    const m: Mark = [movedTo(f, changes), movedTo(t, changes, true), k];
    return m[0] < m[1] ? [m] : [];
  });
}

/** What of a green mark is painted: the whole words, and the words on both sides of a place where
 *  something was only taken out. */
export function whole(text: string, [f, t, kind]: Mark): Mark {
  const space = (i: number) => /\s/.test(text[i]);
  let [from, to] = [f, t];
  while (from < to && space(from)) from++;
  while (to > from && space(to - 1)) to--;
  if (from === to) { // nothing but a gap
    from = f; to = t;
    while (from > 0 && space(from - 1)) from--;
    while (to < text.length && space(to)) to++;
  }
  while (from > 0 && !space(from - 1)) from--;
  while (to < text.length && !space(to)) to++;
  while (from < to && space(from)) from++; // at the edge of the text
  while (to > from && space(to - 1)) to--;
  return [from, to, kind];
}

/** Two texts made from the same one put together: both changes stay. Where both changed the very same
 *  words, `strong` decides whose are kept (the teacher's correction). */
export function merge(base: string, mine: string, theirs: string, strong: "mine" | "theirs"): string {
  if (mine === theirs || theirs === base) return mine;
  if (mine === base) return theirs;
  const all = [
    ...splices(base, mine).map((s) => ({ s, who: "mine" as const })),
    ...splices(base, theirs).map((s) => ({ s, who: "theirs" as const })),
  ].sort((p, q) => p.s[0] - q.s[0] || p.s[1] - q.s[1]);
  let out = "", at = 0;
  for (let i = 0; i < all.length;) {
    // changes that touch the same letters go together
    let [from, gone] = all[i].s;
    let to = from + gone, k = i + 1;
    while (k < all.length && (all[k].s[0] < to || (all[k].s[0] === from && !gone && !all[k].s[1]))) {
      to = Math.max(to, all[k].s[0] + all[k].s[1]);
      gone = to - from;
      k++;
    }
    const group = all.slice(i, k);
    const side = (who: "mine" | "theirs") => {
      let text = "", p = from;
      for (const { s, who: w } of group) if (w === who) { text += base.slice(p, s[0]) + s[2]; p = s[0] + s[1]; }
      return text + base.slice(p, to);
    };
    const m = side("mine"), t = side("theirs");
    out += base.slice(at, from);
    if (!group.some((x) => x.who !== group[0].who)) out += group[0].who === "mine" ? m : t;
    else if (m === t) out += m;
    else if (from === to) out += m.startsWith(t) ? m : t.startsWith(m) ? t : strong === "mine" ? m + t : t + m; // both wrote here
    else out += strong === "mine" ? m : t;
    at = to;
    i = k;
  }
  return out + base.slice(at);
}

// ── the boxes of an answer ──────────────────────────────────────────────

/** The texts of an answer by its boxes (as texts_of in app/live/notes.py). */
export function textsOf(type: string, content: any, value: any): Record<string, string> {
  if (type === "writing") {
    if (content.draft_fields?.length)
      return Object.fromEntries(content.draft_fields.map((_: string, i: number) => [String(i), String(value?.parts?.[i] ?? "")]));
    return { text: String(value?.text ?? "") };
  }
  if (type === "team_writing") return { ...value?.parts };
  return Object.fromEntries((content.items ?? []).map((it: any) => [it.id, String(value?.items?.[it.id] ?? "")]));
}

function withTexts(type: string, content: any, value: any, texts: Record<string, string>): any {
  if (type === "writing") {
    if (!content.draft_fields?.length) return { ...value, ...texts };
    const parts = Object.values({ ...textsOf(type, content, value), ...texts });
    return { ...value, parts, text: parts.join("\n\n") };
  }
  const key = type === "team_writing" ? "parts" : "items";
  return { ...value, [key]: { ...value?.[key], ...texts } };
}

const mapTexts = <T,>(texts: Record<string, string>, f: (box: string, text: string) => T) =>
  Object.fromEntries(Object.entries(texts).map(([box, text]) => [box, f(box, text)])) as Record<string, T>;

const some = (notes: Record<string, Mark[]>): Notes => Object.fromEntries(Object.entries(notes).filter(([, m]) => m.length));

/** The notes after the student's or the teacher's own typing. */
export function typed(type: string, content: any, notes: Notes | undefined, old: any, now: any): Notes {
  if (!notes || !Object.keys(notes).length) return {};
  const was = textsOf(type, content, old);
  return some(mapTexts(textsOf(type, content, now), (box, text) => shiftMarks(notes[box], was[box] ?? "", text)));
}

/** The server has a newer answer: what this screen shows now. `known` — the last one it knew. */
export function heard(type: string, content: any, known: any, mine: any, word: Word, strong: "mine" | "theirs"): { value: any; notes: Notes } {
  const base = textsOf(type, content, known), local = textsOf(type, content, mine), theirs = textsOf(type, content, word.value);
  const texts = mapTexts(theirs, (box, text) => merge(base[box] ?? "", local[box] ?? "", text, strong));
  const same = Object.entries(texts).every(([box, text]) => text === theirs[box]);
  return {
    value: same ? { ...mine, ...word.value } : withTexts(type, content, { ...mine, ...word.value }, texts),
    notes: some(mapTexts(texts, (box, text) => shiftMarks(word.notes?.[box], theirs[box], text))),
  };
}

/** The answer has changed since this screen last saw it: the save was refused, here is the new one. */
export function newerWord(e: unknown): Word | null {
  const d = (e as { status?: number; detail?: any } | null)?.detail;
  return d && typeof d === "object" && d.code === "answer_changed" ? { rev: d.rev, value: d.value, notes: d.notes } : null;
}

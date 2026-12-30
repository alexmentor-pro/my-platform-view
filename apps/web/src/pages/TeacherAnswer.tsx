import { useCallback, useEffect, useRef, useState } from "react";
import { BlockView, type ViewProps } from "../blocks/Views";
import type { Note } from "../blocks/SharedText";
import { api, ApiError, errorText } from "../lib/api";
import { useT } from "../lib/i18n";
import type { Ans, LiveBlock } from "../lib/live";
import { heard, movedTo, newerWord, splices, textsOf, typed, type Notes, type Word } from "../lib/shared";

const DELAY = 300; // ms: while the teacher types on, the student gets the text this often

/** The teacher's copy of a student's answer: what they type goes to the student right away, what the
 *  student types comes in, and neither loses a word (lib/shared.ts). */
export function useTeacherText({ aid, studentId, blockId, type, content, word }: {
  aid: string; studentId: number; blockId: number; type: string; content: any; word: Word;
}) {
  const [view, setView] = useState<{ value: any; notes: Notes }>({ value: word.value, notes: word.notes ?? {} });
  const [error, setError] = useState<string | null>(null);
  const known = useRef(word); // the last answer of the server this copy was made from
  const mine = useRef<any>(word.value);
  const notes = useRef<Notes>(word.notes ?? {});
  const latest = useRef(word);
  const busy = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const todo = useRef<{ note: Note; texts: Record<string, string> }[]>([]); // marks to make, with the texts they were made in

  const take = useCallback((base: any, w: Word) => {
    const r = heard(type, content, base, mine.current, w, "mine");
    known.current = w;
    mine.current = r.value;
    notes.current = r.notes;
    setView(r);
  }, [type, content]);

  const changed = useCallback(() => {
    const was = textsOf(type, content, known.current.value);
    return Object.fromEntries(Object.entries(textsOf(type, content, mine.current)).filter(([box, text]) => text !== (was[box] ?? "")));
  }, [type, content]);

  const flush = useCallback(async () => {
    clearTimeout(timer.current);
    timer.current = undefined;
    if (busy.current) return; // it goes on by itself
    busy.current = true;
    let sentAny = false;
    try {
      for (let tries = 0; tries < 30; tries++) {
        const texts = changed();
        const next = todo.current[0];
        if (!next && !Object.keys(texts).length) break;
        if (sentAny && !next) { timer.current ??= setTimeout(() => void flush(), DELAY); break; } // typed meanwhile
        const sent = mine.current;
        let note = {};
        if (next && "clear" in next.note) note = { clear: next.note.clear };
        else if (next && "field" in next.note) {
          const { field, start, end, on } = next.note;
          const changes = splices(next.texts[field] ?? "", textsOf(type, content, sent)[field] ?? "");
          const [from, to] = [movedTo(start, changes), movedTo(end, changes, true)];
          if (from >= to) { todo.current.shift(); continue; } // those words are gone already
          note = { mark: { field, start: from, end: to, on } };
        }
        try {
          const w = await api<Word>(`/live/${aid}/text`, { method: "PUT", json: { student_id: studentId, block_id: blockId, rev: known.current.rev, texts, ...note } });
          if (next) todo.current.shift();
          sentAny = true;
          take(sent, w); // letters typed while it was on its way stay
          setError(null);
        } catch (e) {
          const w = newerWord(e);
          if (!w) throw e;
          take(known.current.value, w); // the student was faster: put the two together and send again
        }
      }
    } catch (e) {
      setError(errorText(e));
      if (e instanceof ApiError) todo.current = [];
      else timer.current = setTimeout(() => void flush(), 3000); // no connection: once more
    } finally {
      busy.current = false;
      if (latest.current.rev > known.current.rev) take(known.current.value, latest.current);
    }
  }, [aid, studentId, blockId, type, content, changed, take]);

  useEffect(() => {
    latest.current = word;
    // while my own change is on its way, wait: the answer to it says what the student's change was made from
    if (!busy.current && word.rev > known.current.rev) take(known.current.value, word);
  }, [word, take]);
  useEffect(() => () => void flush(), [flush]);

  const change = (value: any) => {
    notes.current = typed(type, content, notes.current, mine.current, value);
    mine.current = value;
    setView({ value, notes: notes.current });
    timer.current ??= setTimeout(() => void flush(), DELAY);
  };
  const note = (n: Note) => {
    todo.current.push({ note: n, texts: textsOf(type, content, mine.current) });
    void flush();
  };
  return { ...view, change, note, error };
}

/** What the teacher can do with the text, and the marks in it: a click takes one away. */
export function NotesLine({ texts, notes, onNote, error, canWrite = true, short }: {
  texts: Record<string, string>; notes: Notes; onNote: (n: Note) => void; error: string | null; canWrite?: boolean;
  short?: boolean; // without the hint: it is said once above
}) {
  const t = useT();
  const boxes = Object.keys(notes).filter((box) => notes[box].length);
  if (short && !boxes.length && !error) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5 font-sans text-xs text-slate-500">
      <span hidden={short}>{canWrite
        ? t("Type right in the answer or select words to mark them: the student sees it at once.", "Правьте прямо в ответе или выделите слова мышкой: ученик видит это сразу.")
        : t("Handed in and checked: you can only mark words in it.", "Задание сдано и проверено: здесь можно только выделять слова.")}</span>
      {boxes.flatMap((box) => notes[box].filter((m) => m[2] === "mark").map(([start, end]) => {
        const words = (texts[box] ?? "").slice(start, end);
        return (
          <button key={`${box}-${start}`} type="button" title={t("Remove this mark", "Снять это выделение")}
            className="rounded-full border border-yellow-400 bg-yellow-50 px-2 py-0.5 text-slate-800 hover:bg-yellow-100"
            onClick={() => onNote({ field: box, start, end, on: false })}>
            {words.length > 30 ? `${words.slice(0, 30)}…` : words} ×
          </button>
        );
      }))}
      {boxes.length > 0 && (
        <button type="button" className="underline hover:text-slate-800" title={t("The yellow marks and the green of your corrections. The text stays", "И жёлтое, и зелёный цвет правок. Сам текст останется")}
          onClick={() => boxes.forEach((box) => onNote({ clear: box }))}>
          {t("clear the colours", "убрать цвет")}
        </button>
      )}
      {error && <span className="text-red-600">{t("Not saved", "Не сохранено")}: {error}</span>}
    </div>
  );
}

/** A student's answer in words in the live panel: the teacher corrects it and marks words in it. */
export function TeacherAnswer({ aid, studentId, b, a, ...view }: { aid: string; studentId: number; b: LiveBlock; a: Ans } & Partial<ViewProps>) {
  const s = useTeacherText({ aid, studentId, blockId: b.id, type: b.type, content: b.content, word: { rev: a.rev ?? 0, value: a.value, notes: a.notes } });
  const canWrite = !(b.type === "short_answer" && a.submitted); // it has its points already
  return (
    <>
      <BlockView {...view} id={b.id} type={b.type} content={b.content} readOnly shared value={s.value} notes={s.notes}
        onChange={canWrite ? s.change : undefined} onNote={s.note} />
      <NotesLine texts={textsOf(b.type, b.content, s.value)} notes={s.notes} onNote={s.note} error={s.error} canWrite={canWrite} />
    </>
  );
}

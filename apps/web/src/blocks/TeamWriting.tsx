import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, errorText } from "../lib/api";
import { useT } from "../lib/i18n";
import { shortName } from "../lib/quiz";
import type { MyTeam, TeamPart } from "../lib/team";
import { TaskInstruction } from "../lib/text";
import { actBtn, ErrorLine } from "../lib/ui";
import { merge, newerWord, shiftMarks, type Mark, type Notes, type Word } from "../lib/shared";
import { wordCount } from "./formats";
import { NotesKey, pieces, SharedText } from "./SharedText";

/** The essay as a text: the lesson's preview, and an essay shown to the whole class. */
export function TeamEssay({ content: c, value, notes }: { content: any; value?: any; notes?: Notes }) {
  const parts = c.parts as TeamPart[];
  return (
    <div className="space-y-3">
      {!value && <TaskInstruction text={c.instruction} />}
      {parts.map((p) => (
        <div key={p.id}>
          <h4 className="text-sm font-semibold text-slate-600">{p.title}</h4>
          {!value && p.hint && <p className="text-sm text-slate-500">{p.hint}</p>}
          {value && <p className="whitespace-pre-wrap break-words leading-relaxed">{value.parts?.[p.id]?.trim() ? pieces(value.parts[p.id], notes?.[p.id]) : "—"}</p>}
        </div>
      ))}
    </div>
  );
}

/** An essay written by a team: everyone sees all the paragraphs as they are being written and edits
 *  their own. A free paragraph becomes mine with the first letter. */
export default function TeamWriting({ aid, id, content: c, readOnly }: { aid: string; id: number; content: any; readOnly: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const key = ["my-team", aid, String(id)];
  const url = `/my/live/${aid}/team/${id}`;
  const q = useQuery({
    queryKey: key,
    queryFn: () => api<MyTeam>(url),
    placeholderData: keepPreviousData,
    refetchInterval: readOnly ? false : 10_000, // catches up after a missed message
  });
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const pending = useRef<Record<string, string>>({});
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const chain = useRef<Promise<void>>(Promise.resolve());
  // my parts the teacher may be correcting (lib/shared.ts): the text each draft was made from
  const known = useRef<Record<string, { rev: number; text: string }>>({});
  const busy = useRef<string | null>(null); // the part whose save is on its way
  const [save, setSave] = useState<"" | "saving" | "saved">("");
  const [error, setError] = useState<string | null>(null);
  const d = q.data;

  const drop = (part: string) => {
    delete pending.current[part];
    delete known.current[part];
    delete draftsNow.current[part];
    setDrafts(({ [part]: _, ...rest }) => rest);
  };
  const draftsNow = useRef<Record<string, string>>({});
  const keep = (part: string, text: string) => {
    draftsNow.current = { ...draftsNow.current, [part]: text };
    setDrafts(draftsNow.current);
  };
  /** The teacher has changed my part: my unsaved letters are put into it. */
  const hear = (part: string, w: { rev: number; text: string }) => {
    const was = known.current[part];
    const mine = draftsNow.current[part];
    if (was && w.rev <= was.rev) return;
    known.current[part] = w;
    if (!was || mine === undefined) return;
    const text = merge(was.text, mine, w.text, "theirs");
    keep(part, text);
    if (part in pending.current || text !== w.text) {
      pending.current[part] = text;
      clearTimeout(timer.current);
      timer.current = setTimeout(() => flush(), 300);
    }
  };
  const put = async (part: string, body: object) => {
    const r = await api<MyTeam>(`${url}/${part}`, { method: "PUT", json: body });
    // one number for all my parts: it has grown for the others too
    for (const [p, x] of Object.entries(r.parts))
      if (x.by === r.me && (p === part || known.current[p]?.text === x.text)) known.current[p] = { rev: x.rev ?? 0, text: x.text };
    await qc.cancelQueries({ queryKey: key }); // an older answer must not come after this one
    qc.setQueryData<MyTeam>(key, (now) => ({
      ...r, // but the teacher's change that came while this save was on its way is newer
      parts: Object.fromEntries(Object.entries(r.parts).map(([p, x]) => {
        const y = now?.parts[p];
        return [p, y && y.by === x.by && (y.rev ?? 0) > (x.rev ?? 0) ? y : x];
      })),
    }));
  };
  const flush = useCallback(() => {
    clearTimeout(timer.current);
    chain.current = chain.current.then(async () => {
      for (const [part, text] of Object.entries(pending.current)) {
        delete pending.current[part];
        busy.current = part;
        try {
          await put(part, { text, rev: known.current[part]?.rev });
          setError(null);
          setSave(Object.keys(pending.current).length ? "saving" : "saved");
        } catch (e) {
          setError(errorText(e));
          setSave("");
          const w: Word | null = newerWord(e);
          if (e instanceof ApiError && e.detail === "part_taken") drop(part);
          else if (w) {
            pending.current[part] ??= text;
            hear(part, { rev: w.rev, text: w.value.parts?.[part] ?? "" });
            timer.current = setTimeout(flush, 0); // put together with the teacher's correction: save it
            setError(null);
          } else {
            pending.current[part] ??= text;
            if (!(e instanceof ApiError)) timer.current = setTimeout(flush, 3000); // no connection: once more
          }
          void qc.invalidateQueries({ queryKey: key });
        } finally {
          busy.current = null;
        }
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);
  useEffect(() => () => flush(), [flush]);
  // a teammate has taken my paragraph over: my unsaved letters no longer count
  useEffect(() => {
    if (!d) return;
    for (const [part, x] of Object.entries(d.parts)) {
      if (x.by !== d.me) { if (part in drafts) drop(part); }
      else if (busy.current !== part) hear(part, { rev: x.rev ?? 0, text: x.text });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [d]);

  if (!d) return <p className="text-sm text-slate-500">{q.isError ? errorText(q.error) : t("Loading…", "Загрузка…")}</p>;
  const name = (uid: number) => shortName(d.members.find((m) => m.id === uid)?.name ?? "");
  const alone = d.members.length < 2;
  const parts = c.parts as TeamPart[];
  const textOf = (p: TeamPart) => drafts[p.id] ?? d.parts[p.id]?.text ?? "";
  const total = wordCount(parts.map(textOf).join(" "));

  const type = (part: string, text: string) => {
    keep(part, text);
    pending.current[part] = text;
    setSave("saving");
    clearTimeout(timer.current);
    // the first letter takes the paragraph, so it is sent at once
    if (d.parts[part]?.by === d.me) timer.current = setTimeout(flush, 500);
    else flush();
  };
  const take = async (p: TeamPart) => {
    const who = name(d.parts[p.id]!.by);
    if (!confirm(t(`Take “${p.title}” over from ${who}? The text stays, but only you will be able to edit it.`,
      `Забрать «${p.title}»? Сейчас пишет ${who}. Текст останется, но править его сможете только вы.`))) return;
    try {
      await put(p.id, { take: true });
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <div className="space-y-4">
      <TaskInstruction text={c.instruction} />
      {!alone && (
        <p className="text-sm text-slate-600">
          <b>{d.n ? t(`Team ${d.n}`, `Команда ${d.n}`) : t("Your team", "Ваша команда")}:</b>{" "}
          {d.members.map((m) => (m.id === d.me ? `${name(m.id)} (${t("you", "вы")})` : name(m.id))).join(", ")}
        </p>
      )}
      {parts.map((p) => {
        const by = d.parts[p.id]?.by;
        const mine = by === d.me || (by === undefined && p.id in drafts);
        const theirs = by !== undefined && by !== d.me;
        const text = textOf(p);
        const marks: Mark[] = shiftMarks(d.parts[p.id]?.notes, d.parts[p.id]?.text ?? "", text);
        return (
          <section key={p.id} aria-label={p.title}>
            <div className="mb-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h4 className="font-semibold text-ink">{p.title}</h4>
              {!alone && (
                <span className={`text-xs ${mine ? "font-medium text-brand" : theirs ? "text-slate-500" : "text-emerald-700"}`}>
                  {mine ? t("you are writing this", "пишете вы") : theirs ? t(`${name(by)} is writing`, `пишет ${name(by)}`) : t("free: start typing to take it", "свободно: начните писать")}
                </span>
              )}
              {theirs && !readOnly && (
                <button type="button" className={`ml-auto ${actBtn("muted", "sm")}`} onClick={() => take(p)}>{t("Take over", "Забрать себе")}</button>
              )}
            </div>
            {p.hint && <p className="mb-1.5 text-sm text-slate-500">{p.hint}</p>}
            {theirs || readOnly ? (
              <p className="min-h-12 whitespace-pre-wrap break-words rounded-lg border border-slate-200 bg-slate-50 p-3 leading-relaxed" aria-live="off">
                {text ? pieces(text, marks) : <span className="text-slate-400">…</span>}
              </p>
            ) : (
              <SharedText text={text} marks={marks} label={p.title} onChange={(v) => type(p.id, v.slice(0, 5000))}
                className={`min-h-28 ${mine && !alone ? "border-brand" : "border-slate-300"}`} />
            )}
            <NotesKey notes={{ [p.id]: marks }} />
          </section>
        );
      })}
      <p className="flex justify-between text-xs text-slate-500">
        <span>{t("Words in the essay", "Слов в эссе")}: {total}</span>
        {!readOnly && <span role="status">{save === "saving" ? t("Saving…", "Сохраняем…") : save === "saved" ? t("Saved", "Сохранено") : ""}</span>}
      </p>
      <ErrorLine text={error} />
    </div>
  );
}

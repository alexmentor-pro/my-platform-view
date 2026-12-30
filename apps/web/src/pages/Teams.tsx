import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { SharedText } from "../blocks/SharedText";
import { wordCount } from "../blocks/formats";
import { api, errorText } from "../lib/api";
import { useT } from "../lib/i18n";
import type { LiveBlock, LiveState, LiveStudent } from "../lib/live";
import { shortName } from "../lib/quiz";
import { roleOf, splitTeams, type Team, type TeamPart } from "../lib/team";
import { actBtn, ErrorLine } from "../lib/ui";
import { NotesLine, useTeacherText } from "./TeacherAnswer";

/** The live panel: the class is split into teams once, for the whole lesson. The place in a team is the
 *  student's role: each sees only the A, B or C materials. */
export function TeamSplit({ aid, state, students, online, onState }: {
  aid: string; state: LiveState; students: LiveStudent[]; online: Set<number>; onState: (s: LiveState) => void;
}) {
  const t = useT();
  const teams = state.teams ?? [];
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const name = (id: number) => shortName(students.find((s) => s.id === id)?.full_name ?? "—");
  const placed = new Set(teams.flat());
  const free = students.filter((s) => !placed.has(s.id));
  const waiting = free.filter((s) => online.has(s.id));

  const put = (next: number[][]) => {
    setPicked(null);
    setError(null);
    api<LiveState>(`/live/${aid}/teams`, { method: "PUT", json: { teams: next } }).then(onState).catch((e) => setError(errorText(e)));
  };
  const split = (size: 2 | 3) => {
    if (teams.length && !confirm(t("Split again? The teams and the A / B / C roles will change. What has been written is kept.",
      "Разделить заново? Команды и роли A / B / C изменятся. Написанное сохранится."))) return;
    const here = students.filter((s) => online.has(s.id));
    put(splitTeams((here.length ? here : students).map((s) => s.id), size));
  };
  /** The picked student and this one change places (one of them may be without a team). */
  const press = (id: number) => {
    if (picked === null) return setPicked(id);
    if (picked === id) return setPicked(null);
    if (!placed.has(picked) && !placed.has(id)) return setPicked(id);
    put(teams.map((x) => x.map((s) => (s === picked ? id : s === id ? picked : s))));
  };
  const moveTo = (n: number) => {
    const next = teams.map((x) => x.filter((s) => s !== picked));
    (next[n] ??= []).push(picked!);
    put(next);
  };
  const chip = (id: number, role?: string) => (
    <button key={id} type="button" onClick={() => press(id)} aria-pressed={picked === id}
      className={`rounded-full border px-2.5 py-0.5 ${picked === id ? "border-brand bg-brand text-white" : online.has(id) ? "border-slate-300 bg-white hover:border-brand" : "border-dashed border-slate-300 text-slate-400 hover:border-brand"}`}>
      {role && <b>{role} </b>}{name(id)}
    </button>
  );

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <button className="flex items-center gap-1.5 font-semibold text-ink" onClick={() => setOpen(!open)} aria-expanded={open}>
          <span className="text-slate-400">{open ? "▾" : "▸"}</span> {t("Teams", "Команды")}
        </button>
        <button type="button" className={actBtn("brand", "sm")} onClick={() => { setOpen(true); split(3); }}>{t("Split into threes", "Разделить на тройки")}</button>
        <button type="button" className={actBtn("brand", "sm")} onClick={() => { setOpen(true); split(2); }}>{t("Into pairs", "На пары")}</button>
        {!open && <span className="min-w-0 text-slate-500">{teams.map((x, i) => `${i + 1}: ${x.map(name).join(", ")}`).join(" · ")}</span>}
        {!!teams.length && !!waiting.length && (
          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-amber-900">{t("Without a team", "Без команды")}: {waiting.map((s) => name(s.id)).join(", ")}</span>
        )}
        {open && !!teams.length && (
          <button type="button" className={`ml-auto ${actBtn("muted", "sm")}`}
            onClick={() => confirm(t("Remove the teams? Everyone will work alone.", "Убрать команды? Каждый будет работать один.")) && put([])}>
            {t("Remove the teams", "Убрать команды")}
          </button>
        )}
      </div>
      {open && (
        <div className="mt-2 space-y-2 border-t border-slate-100 pt-2">
          <p className="text-xs text-slate-500">
            {teams.length
              ? t("The letter is the role: students see only the materials of their letter. Press a student, then another one to swap them, or “here” to move.",
                "Буква — роль: ученик видит только материалы со своей буквой. Нажмите на ученика, потом на другого, чтобы поменять их местами, или «сюда», чтобы перевести.")
              : t("Students who are in the lesson now will be split. Without teams everyone works alone and sees all the materials.",
                "Делятся те, кто сейчас на уроке. Без команд каждый работает один и видит все материалы.")}
          </p>
          {teams.map((x, i) => (
            <div key={i} className="flex flex-wrap items-center gap-1.5">
              <b className="w-20">{t("Team", "Команда")} {i + 1}</b>
              {x.map((id, j) => chip(id, roleOf(j)))}
              {picked !== null && x.length < 6 && <button type="button" className={actBtn("hint", "sm")} onClick={() => moveTo(i)}>{t("here", "сюда")}</button>}
            </div>
          ))}
          {!!teams.length && !!free.length && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-slate-500">{t("Without a team", "Без команды")}:</span> {free.map((s) => chip(s.id))}
            </div>
          )}
          {picked !== null && !!teams.length && (
            <button type="button" className={actBtn("hint", "sm")} onClick={() => moveTo(teams.length)}>{t("to a new team", "в новую команду")}</button>
          )}
        </div>
      )}
      <ErrorLine text={error} />
    </section>
  );
}

/** Under a team essay on the live panel: every team's text as it grows, and «show everyone». */
export function TeamEssays({ aid, block, state, control }: { aid: string; block: LiveBlock; state: LiveState; control: (body: any) => unknown }) {
  const t = useT();
  const q = useQuery({
    queryKey: ["teams", aid, block.id, state.teams_seq ?? 0],
    queryFn: () => api<Team[]>(`/live/${aid}/team/${block.id}`),
    refetchInterval: 3000,
  });
  const written = (x: Team) => Object.values(x.parts).map((p) => p.text).join(" ").trim();
  const rows = (q.data ?? []).filter((x) => x.n !== null || written(x));
  if (!rows.length)
    return <p className="mt-3 border-t border-slate-100 pt-3 font-sans text-sm text-slate-500">{q.isError ? errorText(q.error)
      : t("Split the class into teams above: each team's essay will appear here.", "Разделите класс на команды выше: здесь появятся их эссе.")}</p>;
  return (
    <div className="mt-3 space-y-3 border-t border-slate-100 pt-3 font-sans text-sm">
      {rows.map((x) => {
        const names = x.members.map((m) => shortName(m.name)).join(", ");
        const label = x.n === null ? names : `Team ${x.n}`;
        const shown = state.spotlight?.block_id === block.id && state.spotlight.label === label;
        return (
          <details key={label} open className="rounded-lg border border-slate-200 bg-white p-3">
            <summary className="cursor-pointer">
              <b>{x.n === null ? t("Alone", "Без команды") : `${t("Team", "Команда")} ${x.n}`}</b> · {names} · {t("words", "слов")}: {wordCount(written(x))}
              <button type="button" className={`ml-3 ${actBtn(shown ? "hint" : "brand", "sm")}`} disabled={!written(x)}
                onClick={(e) => {
                  e.preventDefault();
                  control({ action: "spotlight", spotlight: shown ? null
                    : { block_id: block.id, label, students: x.members.map((m) => m.id), value: { parts: Object.fromEntries(Object.entries(x.parts).map(([p, v]) => [p, v.text])) } } });
                }}>
                {shown ? t("stop showing", "убрать показ") : t("show everyone", "показать всем")}
              </button>
            </summary>
            <div className="mt-2 space-y-3">
              <p className="text-xs text-slate-500">{t("Type right in a paragraph or select words to mark them: the team sees it at once.",
                "Правьте прямо в абзаце или выделите слова мышкой: команда видит это сразу.")}</p>
              {(block.content.parts as TeamPart[]).map((p) => {
                const v = x.parts[p.id];
                return (
                  <div key={`${p.id}-${v?.by}`}>
                    <h4 className="mb-1 font-semibold text-slate-600">{p.title}
                      {v && x.members.length > 1 && <span className="font-normal text-slate-500"> · {shortName(x.members.find((m) => m.id === v.by)?.name ?? "")}</span>}</h4>
                    {v ? <TeamPartEdit aid={aid} block={block} part={p} text={v} /> : "—"}
                  </div>
                );
              })}
            </div>
          </details>
        );
      })}
    </div>
  );
}

/** A paragraph of a team essay the teacher corrects (README 5.60). */
function TeamPartEdit({ aid, block, part, text }: { aid: string; block: LiveBlock; part: TeamPart; text: Team["parts"][string] }) {
  const s = useTeacherText({
    aid, studentId: text.by, blockId: block.id, type: "team_writing", content: block.content,
    word: { rev: text.rev ?? 0, value: { parts: { [part.id]: text.text } }, notes: { [part.id]: text.notes ?? [] } },
  });
  const now: string = s.value.parts?.[part.id] ?? "";
  const marks = s.notes[part.id];
  return (
    <>
      <SharedText className="border-slate-300" label={part.title} text={now} marks={marks}
        onChange={(v) => s.change({ ...s.value, parts: { ...s.value.parts, [part.id]: v } })}
        onMark={(start, end, on) => s.note({ field: part.id, start, end, on })} />
      <NotesLine short texts={{ [part.id]: now }} notes={marks?.length ? { [part.id]: marks } : {}} onNote={s.note} error={s.error} />
    </>
  );
}

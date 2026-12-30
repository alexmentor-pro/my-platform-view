import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { BLOCK_LABELS } from "../blocks/Editors";
import { fmtDateTime } from "../lib/access";
import { api, errorText } from "../lib/api";
import { mskDay } from "../lib/time";
import { MaterialChecklist } from "./TeacherHomework";
import type { LiveBlock } from "../lib/live";
import { plainText } from "../lib/text";
import { Button, ErrorLine } from "../lib/ui";
import { serverText, useT } from "../lib/i18n";

interface GivenHomework {
  id: number;
  mode: string;
  group_id: number | null;
  student_id: number | null;
  due_at: string | null;
  created_at: string;
  submitted: number;
  total: number;
  tasks: number | null;
}

/** What the live panel knows about the lesson: its tasks and whom it goes to. */
interface Snap {
  lesson_id: number;
  group_id: number | null;
  student_id: number | null;
  pages: string[];
  blocks: LiveBlock[]; // tasks (gaps, choice, matching, writing, speaking, cards)
  homework_from: number | null; // first page of the linked homework
  extra_lesson_ids?: number[]; // more lessons taken in the class: their tasks can be picked too
}

/** A few words of the task, so the teacher recognises it in the list. */
function snippet(b: LiveBlock): string {
  const c = b.content ?? {};
  const raw = c.instruction || c.prompt || c.items?.[0]?.prompt || c.left?.[0]?.text || c.text || "";
  const s = plainText(String(raw)).replace(/\[\[\w+\]\]/g, "…").replace(/\s+/g, " ").trim();
  return s.length > 90 ? `${s.slice(0, 90)}…` : s;
}

/** «Домашка из урока» (10.12.2026): tick the tasks — of the lesson or of its homework — that the
 *  students do at home, and give them as one homework to the same group / student. Tasks done in
 *  class are simply left unticked; answers already given in class are carried into the homework. */
export default function HomeworkPicker({ snap }: { snap: Snap }) {
  const t = useT();
  const tasks = snap.blocks.filter((b) => b.type !== "cards");
  const first = snap.homework_from;
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(
    () => new Set(tasks.filter((b) => first !== null && b.page_index >= first).map((b) => b.id)),
  );
  const [due, setDue] = useState("");
  const [materials, setMaterials] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<{ id: number; n: number } | null>(null);
  const byPage = useMemo(() => {
    const m = new Map<number, LiveBlock[]>();
    for (const b of tasks) m.set(b.page_index, [...(m.get(b.page_index) ?? []), b]);
    return [...m.entries()].sort((a, b) => a[0] - b[0]);
  }, [tasks]);
  if (!tasks.length) return null;

  const toggle = (ids: number[], on: boolean) =>
    setPicked((p) => {
      const n = new Set(p);
      ids.forEach((i) => (on ? n.add(i) : n.delete(i)));
      return n;
    });

  // what this lesson has already given to this class / student (16.12.2026): a reload no longer
  // hides it, and giving it again the same day asks first
  const given = useQuery({
    queryKey: ["lesson-homework", snap.lesson_id, snap.group_id, snap.student_id],
    queryFn: () => api<GivenHomework[]>(`/lessons/${snap.lesson_id}/assignments`),
    select: (rows) => rows.filter((r) => r.mode !== "lesson" && r.group_id === snap.group_id && r.student_id === snap.student_id),
  });
  const qc = useQueryClient();
  const give = async () => {
    const today = mskDay();
    const same = (given.data ?? []).filter((r) => mskDay(r.created_at) === today);
    if (same.length && !confirm(t(
      `This lesson was already given as homework today (${same.length}): ${same.map((r) => `${fmtDateTime(r.created_at)}, ${r.tasks ?? "all"} tasks`).join("; ")}. Give one more?`,
      `Из этого урока сегодня уже задано (${same.length}): ${same.map((r) => `${fmtDateTime(r.created_at)}, заданий: ${r.tasks ?? "все"}`).join("; ")}. Задать ещё одну?`,
    ))) return;
    setBusy(true);
    setError(null);
    try {
      const a = await api<{ id: number }>(`/lessons/${snap.lesson_id}/assignments`, {
        method: "POST",
        json: {
          mode: "homework",
          group_id: snap.group_id,
          student_id: snap.student_id,
          block_ids: tasks.filter((b) => picked.has(b.id)).map((b) => b.id), // in the lesson's order
          extra_lesson_ids: snap.extra_lesson_ids ?? [],
          material_ids: materials,
          due_at: due ? new Date(`${due}T23:59`).toISOString() : null,
        },
      });
      setMade({ id: a.id, n: picked.size });
      qc.invalidateQueries({ queryKey: ["lesson-homework"] });
      qc.invalidateQueries({ queryKey: ["homework"] });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3 text-sm">
      <button className="flex w-full items-center justify-between text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="font-medium">{t("Homework from this lesson", "Домашка из урока")}</span>
        <span className="text-slate-500">
          {t(`ticked ${picked.size} of ${tasks.length}`, `отмечено ${picked.size} из ${tasks.length}`)} {open ? "▴" : "▾"}
        </span>
      </button>
      {open && (
        <div className="mt-3 space-y-3">
          <p className="text-xs text-slate-500">
            {t("Tick the tasks for home — from the lesson or from its homework. Leave unticked what you did in class.",
              "Отметьте задания на дом — из урока или из его домашки. То, что сделали на уроке, не отмечайте.")}
          </p>
          {byPage.map(([pi, list]) => {
            const all = list.every((b) => picked.has(b.id));
            return (
              <div key={pi}>
                <label className="flex items-center gap-2 font-medium text-slate-700">
                  <input type="checkbox" checked={all} onChange={(e) => toggle(list.map((b) => b.id), e.target.checked)} />
                  {t("P", "С")}{pi + 1}. {serverText(snap.pages[pi] ?? "")}
                </label>
                <ul className="mt-1 space-y-1 pl-6">
                  {list.map((b) => (
                    <li key={b.id}>
                      <label className="flex items-start gap-2">
                        <input type="checkbox" className="mt-1" checked={picked.has(b.id)} onChange={(e) => toggle([b.id], e.target.checked)} />
                        <span>
                          <span className="text-slate-500">{BLOCK_LABELS[b.type]}</span>
                          {snippet(b) && <> · {snippet(b)}</>}
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
          <details className="rounded-lg border border-slate-200 p-2">
            <summary className="cursor-pointer text-slate-700">
              📎 {t("Materials for this homework", "Материалы к домашке")}{materials.length ? ` · ${materials.length}` : ""}
            </summary>
            <div className="mt-2"><MaterialChecklist value={materials} onChange={setMaterials} /></div>
          </details>
          <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
            <label className="flex items-center gap-1 text-slate-600">
              {t("Due", "Срок")}
              <input type="date" value={due} onChange={(e) => setDue(e.target.value)} className="rounded border border-slate-300 px-2 py-1" />
            </label>
            <Button disabled={!picked.size || busy} onClick={give}>
              {t(`Give as homework (${picked.size})`, `Задать домашку (${picked.size})`)}
            </Button>
            {made && (
              <span className="text-emerald-700">
                {t(`Homework given: ${made.n} tasks.`, `Домашка задана: ${made.n} заданий.`)}{" "}
                <Link to={`/live/${made.id}`} className="underline">{t("answers", "ответы")}</Link>
              </span>
            )}
          </div>
          <ErrorLine text={error} />
          {!!given.data?.length && (
            <div className="rounded-lg bg-slate-50 p-2 text-xs text-slate-600">
              <p className="font-medium text-slate-700">{t("Already given from this lesson:", "Уже задано из этого урока:")}</p>
              <ul className="mt-1 space-y-0.5">
                {given.data.map((r) => (
                  <li key={r.id}>
                    <Link to={`/live/${r.id}`} className="text-brand underline">{fmtDateTime(r.created_at)}</Link>
                    {" · "}{r.tasks ? t(`${r.tasks} tasks`, `заданий: ${r.tasks}`) : t("whole lesson", "весь урок")}
                    {r.due_at && ` · ${t("due", "срок")} ${fmtDateTime(r.due_at, false)}`}
                    {" · "}{t("handed in", "сдали")} {r.submitted}/{r.total}
                  </li>
                ))}
              </ul>
              <Link to="/homework" className="mt-1 inline-block text-brand underline">{t("All homework →", "Все домашки →")}</Link>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

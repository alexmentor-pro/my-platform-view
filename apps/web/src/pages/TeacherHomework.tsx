import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { fmtDateTime } from "../lib/access";
import { api, errorText } from "../lib/api";
import { useMe } from "../lib/auth";
import { actBtn, Card, Empty, ErrorLine } from "../lib/ui";
import { locale, serverText, useT } from "../lib/i18n";
import { mskAt, mskDay, TZ } from "../lib/time";

export interface HomeworkRow {
  assignment_id: number;
  lesson_id: number;
  lesson_title: string;
  mode: "homework" | "exam" | "lesson";
  group_id: number | null;
  student_id: number | null;
  target: string;
  due_at: string | null;
  created_at: string;
  tasks: number | null;
  submitted: number;
  total: number;
  teacher_name: string;
  repeat_of: number | null;
  material_ids: number[];
}

interface BankMaterial { id: number; title: string; topic: string | null; section: string; kind: string; homework_only?: boolean }

/** Materials of the bank to attach to a homework (16.12.2026): resources first, then webinar notes. */
export function MaterialChecklist({ value, onChange }: { value: number[]; onChange: (ids: number[]) => void }) {
  const t = useT();
  const q = useQuery({ queryKey: ["materials"], queryFn: () => api<BankMaterial[]>("/materials") });
  const list = q.data ?? [];
  if (q.isLoading) return <p className="text-xs text-slate-500">{t("Loading…", "Загрузка…")}</p>;
  if (!list.length) return <p className="text-xs text-slate-500">{t("The materials bank is empty.", "Банк материалов пуст.")}</p>;
  const toggle = (id: number, on: boolean) => onChange(on ? [...value, id] : value.filter((x) => x !== id));
  const part = (section: string, title: string) => {
    const items = list.filter((m) => (section === "webinar_notes") === (m.section === "webinar_notes"));
    if (!items.length) return null;
    return (
      <div>
        <p className="font-medium text-slate-600">{title}</p>
        <div className="mt-0.5 flex flex-wrap gap-x-3 gap-y-1">
          {items.map((m) => (
            <label key={m.id} className="flex items-center gap-1">
              <input type="checkbox" checked={value.includes(m.id)} onChange={(e) => toggle(m.id, e.target.checked)} />
              {m.topic || m.title}
              {m.homework_only && <span className="text-slate-400"
                title={t("Not in the student’s Materials: opens from this homework", "Нет в «Материалах» ученика: откроется из этой домашки")}>📎</span>}
            </label>
          ))}
        </div>
      </div>
    );
  };
  return (
    <div className="space-y-1.5 text-xs">
      {part("resources", t("Materials", "Материалы"))}
      {part("webinar_notes", t("Webinar notes", "Конспекты вебинаров"))}
    </div>
  );
}

/** «Домашки» (16.12.2026): every homework and test of the teacher's students in one list, by
 *  deadline day — who it is for, who handed it in; ✎ moves the deadline, × deletes it. The same
 *  lesson given to the same class twice in a day is marked, so a repeat is easy to spot. */
export default function TeacherHomework() {
  const t = useT();
  const { data: me } = useMe();
  const [past, setPast] = useState(false);
  const q = useQuery({
    queryKey: ["homework", past],
    queryFn: () => api<HomeworkRow[]>(`/homework${past ? "?past_days=30" : ""}`),
  });
  // without a deadline and handed in by everyone: done, shown only with the past ones
  const rows = (q.data ?? []).filter((r) => past || r.due_at || r.total === 0 || r.submitted < r.total);
  const groups = new Map<string, HomeworkRow[]>();
  for (const r of rows) {
    const k = r.due_at ? mskDay(r.due_at) : "";
    groups.set(k, [...(groups.get(k) ?? []), r]);
  }
  const today = mskDay();
  const dayName = (d: string) =>
    !d ? t("No deadline", "Без срока")
      : `${d === today ? t("Today · ", "Сегодня · ") : ""}${mskAt(d).toLocaleDateString(locale(), { weekday: "long", day: "numeric", month: "long", timeZone: TZ })}`;
  const repeats = rows.filter((r) => r.repeat_of).length;

  return (
    <Card title={t("Homework", "Домашки")}
      actions={
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={past} onChange={(e) => setPast(e.target.checked)} />
          {t("also the last 30 days", "и за последние 30 дней")}
        </label>
      }>
      <p className="mb-3 text-sm text-slate-500">
        {t("Homework and tests of your students by deadline. A click opens the answers; ✎ changes the deadline, × deletes.",
          "Домашки и контрольные ваших учеников по срокам. Клик — ответы учеников; ✎ — изменить срок, × — удалить.")}
      </p>
      {repeats > 0 && (
        <p className="mb-3 rounded-lg bg-amber-50 p-2 text-sm text-amber-900">
          {t(`${repeats} look like repeats: the same lesson given to the same class or student the same day. Check them and delete the extra ones.`,
            `Похоже на повтор: ${repeats}. Тот же урок выдан той же группе или ученику в тот же день — проверьте и удалите лишние.`)}
        </p>
      )}
      {q.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty>
        : q.error ? <ErrorLine text={errorText(q.error)} />
          : !rows.length ? <Empty>{t("No homework set.", "Домашек не задано.")}</Empty>
            : (
              <div className="space-y-4">
                {[...groups].map(([day, list]) => (
                  <div key={day || "none"}>
                    <p className={`mb-1 text-xs font-medium uppercase tracking-wide ${day && day < today ? "text-slate-400" : day === today ? "text-accent-800" : "text-slate-500"}`}>
                      {dayName(day)}
                    </p>
                    <ul className="divide-y divide-slate-100">
                      {list.map((r) => <Row key={r.assignment_id} r={r} showTeacher={me?.role === "master"} />)}
                    </ul>
                  </div>
                ))}
              </div>
            )}
    </Card>
  );
}

function Row({ r, showTeacher }: { r: HomeworkRow; showTeacher: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [attaching, setAttaching] = useState<number[] | null>(null);
  const attach = useMutation({
    mutationFn: (ids: number[]) => api(`/assignments/${r.assignment_id}`, { method: "PATCH", json: { material_ids: ids } }),
    onSuccess: () => {
      setAttaching(null);
      refresh();
    },
  });
  const refresh = () => {
    for (const k of ["homework", "schedule", "dashboard"]) qc.invalidateQueries({ queryKey: [k] });
  };
  const patch = useMutation({
    mutationFn: (day: string | null) =>
      api(`/assignments/${r.assignment_id}`, { method: "PATCH", json: { due_at: day ? mskAt(day, "23:59").toISOString() : null } }),
    onSuccess: () => {
      setEditing(false);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/assignments/${r.assignment_id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  const all = r.total > 0 && r.submitted >= r.total;
  const askDelete = () => {
    const warn = r.submitted
      ? t(` ${r.submitted} student(s) have handed it in: their answers will be deleted too.`, ` Её уже сдали (${r.submitted}): их ответы тоже удалятся.`)
      : "";
    if (confirm(t(`Delete «${r.lesson_title}» for ${r.target}?`, `Удалить «${r.lesson_title}» для «${serverText(r.target)}»?`) + warn)) remove.mutate();
  };
  return (
    <li className={`flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm ${remove.isPending ? "opacity-50" : ""}`}>
      <span className="min-w-0 flex-1">
        <Link to={`/live/${r.assignment_id}`} className="font-medium text-ink hover:text-brand hover:underline">{r.lesson_title}</Link>
        <span className="text-slate-600"> · {serverText(r.target)}</span>
        {r.mode === "exam" && <span className="ml-1 rounded bg-indigo-50 px-1.5 text-xs text-indigo-700">{t("test", "контрольная")}</span>}
        {r.repeat_of && (
          <span className="ml-1 rounded bg-amber-100 px-1.5 text-xs font-medium text-amber-900"
            title={t("The same lesson was given to them the same day", "Этот же урок им уже выдан в тот же день")}>
            {t("repeat?", "повтор?")}
          </span>
        )}
        <span className="block text-xs text-slate-500">
          {r.tasks ? t(`${r.tasks} tasks · `, `${r.tasks} заданий · `) : t("whole lesson · ", "весь урок · ")}
          {t("given", "выдано")} {fmtDateTime(r.created_at)}
          {r.due_at && ` · ${t("due", "срок")} ${fmtDateTime(r.due_at, false)}`}
          {showTeacher && r.teacher_name && ` · ${r.teacher_name}`}
        </span>
      </span>
      <span className={`rounded-full px-2 py-0.5 text-xs font-medium tabular-nums ${all ? "bg-emerald-100 text-emerald-800" : r.submitted ? "bg-accent-50 text-accent-800" : "bg-slate-100 text-slate-700"}`}>
        {t("handed in", "сдали")} {r.submitted}/{r.total}
      </span>
      <span className="flex items-center gap-1">
        {editing ? (
          <>
            <input type="date" autoFocus aria-label={t("New deadline", "Новый срок")} disabled={patch.isPending}
              defaultValue={r.due_at ? mskDay(r.due_at) : ""} className="rounded border border-slate-300 px-1 text-xs"
              onChange={(e) => e.target.value && patch.mutate(e.target.value)}
              onKeyDown={(e) => e.key === "Escape" && setEditing(false)} />
            {r.due_at && <button className={actBtn("muted", "sm")} disabled={patch.isPending} onClick={() => patch.mutate(null)}>{t("no deadline", "без срока")}</button>}
            <button className={actBtn("muted", "sm")} onClick={() => setEditing(false)}>{t("cancel", "отмена")}</button>
          </>
        ) : (
          <button className={actBtn("muted", "sm")} onClick={() => setEditing(true)}>✎ {t("deadline", "срок")}</button>
        )}
        <button className={actBtn("muted", "sm")} onClick={() => setAttaching(attaching ? null : r.material_ids)}
          title={t("Materials of the bank to go with this homework", "Материалы из банка к этой домашке")}>
          📎 {r.material_ids.length || ""} {t("materials", "материалы")}
        </button>
        <button className={actBtn("danger", "sm")} disabled={remove.isPending} onClick={askDelete}>× {t("delete", "удалить")}</button>
      </span>
      {attaching && (
        <div className="w-full rounded-lg border border-slate-200 bg-slate-50 p-2">
          <MaterialChecklist value={attaching} onChange={setAttaching} />
          <div className="mt-2 flex gap-2">
            <button className={actBtn("brand", "sm")} disabled={attach.isPending} onClick={() => attach.mutate(attaching)}>{t("Save", "Сохранить")}</button>
            <button className={actBtn("muted", "sm")} onClick={() => setAttaching(null)}>{t("cancel", "отмена")}</button>
          </div>
          {attach.error && <ErrorLine text={errorText(attach.error)} />}
        </div>
      )}
      {(patch.error || remove.error) && <ErrorLine text={errorText(patch.error ?? remove.error)} />}
    </li>
  );
}

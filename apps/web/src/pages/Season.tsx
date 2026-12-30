import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { api, errorText, type Group } from "../lib/api";
import { useT } from "../lib/i18n";
import { shortName } from "../lib/quiz";
import { mskDay } from "../lib/time";
import { actBtn, Button, Card, Empty, ErrorLine, Field } from "../lib/ui";

/** The season table of quizzes (27.12.2026, apps/api/app/live/season.py): the teacher's page with
 *  the places of every Friday, and the student's short table on «Progress». */

interface Cell { place: number | null; points: number; score: number | null; manual: boolean; counted: boolean }
interface Rules { title: string; starts_on: string; ends_on: string; final_on: string | null; skip: string[]; best: number }
interface SeasonData extends Rules {
  days: { day: string; final: boolean; played: boolean }[];
  rows: { student_id: number; name: string; place: number; total: number; cells: Record<string, Cell> }[];
}
interface MySeasonData {
  title: string; best: number; played: number; total: number;
  rows: { name: string; place: number; total: number; me: boolean }[];
  quizzes: { day: string; final: boolean; place: number | null; points: number; counted: boolean }[];
}

/** "2027-01-08" → 08.01 */
const dm = (d: string) => `${d.slice(8, 10)}.${d.slice(5, 7)}`;

function RulesForm({ s, onSave, saving, onCancel }: { s: SeasonData | null; onSave: (r: Rules) => void; saving: boolean; onCancel?: () => void }) {
  const t = useT();
  const [f, setF] = useState<Rules>({
    title: s?.title ?? "", starts_on: s?.starts_on ?? mskDay(), ends_on: s?.ends_on ?? "", final_on: s?.final_on ?? null, skip: s?.skip ?? [], best: s?.best ?? 12,
  });
  const submit = (e: FormEvent) => { e.preventDefault(); onSave(f); };
  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Field label={t("Name", "Название")} value={f.title} maxLength={200} onChange={(e) => setF({ ...f, title: e.target.value })} />
        <Field label={t("First day", "Первый день")} type="date" required value={f.starts_on} onChange={(e) => setF({ ...f, starts_on: e.target.value })} />
        <Field label={t("Last day", "Последний день")} type="date" required min={f.starts_on} value={f.ends_on} onChange={(e) => setF({ ...f, ends_on: e.target.value })} />
        <Field label={t("Superfinal (counts twice)", "Суперфинал (×2)")} type="date" value={f.final_on ?? ""} onChange={(e) => setF({ ...f, final_on: e.target.value || null })} />
        <Field label={t("Best quizzes that count", "Сколько лучших в зачёт")} type="number" required min={1} max={100} value={f.best} onChange={(e) => setF({ ...f, best: Number(e.target.value) })} />
      </div>
      {f.skip.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-sm">
          <span className="text-slate-600">{t("Days without a quiz:", "Дни без квиза:")}</span>
          {f.skip.map((d) => (
            <button key={d} type="button" className={actBtn("muted", "sm")} title={t("Bring the day back", "Вернуть день")}
              onClick={() => setF({ ...f, skip: f.skip.filter((x) => x !== d) })}>{dm(d)} <X size={13} /></button>
          ))}
        </div>
      )}
      {f.final_on && f.ends_on && f.final_on <= f.ends_on && (
        <p className="text-sm text-red-700">{t("The superfinal must be after the last day.", "Суперфинал должен быть позже последнего дня.")}</p>
      )}
      <div className="flex gap-2">
        <Button disabled={saving || Boolean(f.final_on && f.final_on <= f.ends_on)}>{t("Save", "Сохранить")}</Button>
        {onCancel && <button type="button" className={actBtn("muted", "md")} onClick={onCancel}>{t("cancel", "отмена")}</button>}
      </div>
    </form>
  );
}

export function SeasonPage() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const key = ["season", id];
  const group = useQuery({ queryKey: ["group", id], queryFn: () => api<Group>(`/groups/${id}`) });
  const q = useQuery({ queryKey: key, queryFn: () => api<SeasonData | null>(`/groups/${id}/season`) });
  const [edit, setEdit] = useState(false);
  const [pick, setPick] = useState<{ day: string; student?: number } | null>(null);
  const save = useMutation({
    mutationFn: ({ path = "", method, json }: { path?: string; method: string; json: unknown }) =>
      api<SeasonData>(`/groups/${id}/season${path}`, { method, json }),
    onSuccess: (d) => { qc.setQueryData(key, d); setEdit(false); setPick(null); },
  });
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (q.error) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  const s = q.data ?? null;
  const rules = (r: Rules) => save.mutate({ method: "PUT", json: r });
  const usual = s?.days.filter((d) => !d.final) ?? [];
  const day = s?.days.find((d) => d.day === pick?.day);
  const row = s?.rows.find((r) => r.student_id === pick?.student);
  const now = row && day ? row.cells[day.day] : undefined;
  const choose = (next: { day: string; student?: number }) => {
    save.reset();
    setPick(pick?.day === next.day && pick.student === next.student ? null : next);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Link to="/groups" className="text-sm text-slate-500">← {t("Groups", "Группы")}</Link>
        <h1 className="text-xl font-semibold">{t("Quiz season", "Сезон квизов")}, {group.data?.name}</h1>
      </div>
      {!s || edit ? (
        <Card title={s ? t("Season settings", "Настройки сезона") : t("New season", "Новый сезон")}>
          {!s && <p className="mb-3 text-sm text-slate-600">{t("Every quiz that ends in a class of this group is written into the table: 10, 8, 7, 6, 5, 4, 3 points for places 1 to 7 and 2 points for everyone else who played.", "Каждый квиз, который закончился на занятии этой группы, попадает в таблицу: 10, 8, 7, 6, 5, 4, 3 балла за места с 1 по 7 и 2 балла остальным, кто играл.")}</p>}
          <RulesForm s={s} onSave={rules} saving={save.isPending} onCancel={s ? () => setEdit(false) : undefined} />
          <ErrorLine text={save.error ? errorText(save.error) : null} />
        </Card>
      ) : (
        <Card title={s.title || undefined} actions={
          <span className="flex flex-1 flex-wrap items-center justify-between gap-2 text-sm text-slate-600">
            <span>{t(`${usual.filter((d) => d.played).length} of ${usual.length} quizzes · the best ${s.best} count`, `${usual.filter((d) => d.played).length} из ${usual.length} квизов · в зачёт ${s.best} лучших`)}</span>
            <button className={actBtn("brand", "sm")} onClick={() => { save.reset(); setEdit(true); }}>{t("settings", "настроить")}</button>
          </span>}>
          {day && (
            <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-3 text-sm">
              {row ? (
                <>
                  <b>{row.name}, {dm(day.day)}</b>
                  {now?.score != null && <span className="text-slate-600">{t(`${now.score} in the quiz`, `${now.score} очков в квизе`)}</span>}
                  <label className="flex items-center gap-1.5">{t("Place", "Место")}
                    <select value={now?.manual ? String(now.place) : ""} disabled={save.isPending} className="rounded-lg border border-slate-300 bg-white px-2 py-1"
                      onChange={(e) => save.mutate({ path: `/${day.day}/${row.student_id}`, method: "PUT", json: { place: e.target.value === "" ? null : Number(e.target.value) } })}>
                      <option value="">{now && !now.manual ? t(`as in the quiz: ${now.place}`, `как в квизе: ${now.place}`) : t("as in the quiz", "как в квизе")}</option>
                      {Array.from({ length: Math.max(s.rows.length, now?.place ?? 0) }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
                      <option value="0">{t("no points", "без баллов")}</option>
                    </select>
                  </label>
                </>
              ) : (
                <>
                  <b>{dm(day.day)}</b>
                  <button className={actBtn("brand", "sm")} disabled={save.isPending}
                    title={t("From the last game of that class; places set by hand stay", "По последней игре того занятия; места, поставленные вручную, останутся")}
                    onClick={() => confirm(t("Count the day again from the last game?", "Пересчитать день по последней игре?")) && save.mutate({ path: `/${day.day}`, method: "POST", json: { action: "recount" } })}>
                    {t("count again", "пересчитать")}</button>
                  {day.played && <button className={actBtn("danger", "sm")} disabled={save.isPending}
                    onClick={() => confirm(t(`Erase all the results of ${dm(day.day)}?`, `Стереть все результаты за ${dm(day.day)}?`)) && save.mutate({ path: `/${day.day}`, method: "POST", json: { action: "clear" } })}>
                    {t("erase the results", "стереть результаты")}</button>}
                  {!day.final && <button className={actBtn("muted", "sm")} disabled={save.isPending} onClick={() => rules({ title: s.title, starts_on: s.starts_on, ends_on: s.ends_on, final_on: s.final_on, best: s.best, skip: [...s.skip, day.day] })}>
                    {t("no quiz on this day", "в этот день квиза нет")}</button>}
                </>
              )}
              <button className="ml-auto text-slate-500" aria-label={t("Close", "Закрыть")} onClick={() => setPick(null)}><X size={16} /></button>
            </div>
          )}
          <ErrorLine text={save.error ? errorText(save.error) : null} />
          {!s.rows.length ? <Empty>{t("Nobody in the group yet.", "В группе пока никого.")}</Empty> : (
            <div className="overflow-x-auto">
              <table className="w-full whitespace-nowrap text-sm">
                <thead className="text-xs text-slate-500">
                  <tr>
                    <th className="w-8 pb-2 pr-2 text-left font-normal">№</th>
                    <th className="sticky left-0 z-10 bg-white pb-2 pr-2 text-left font-normal">{t("Student", "Ученик")}</th>
                    <th className="pb-2 pr-2 text-right font-normal">{t("Total", "Итого")}</th>
                    {s.days.map((d) => (
                      <th key={d.day} className="pb-2 text-center font-normal">
                        <button type="button" aria-pressed={pick?.day === d.day && !pick.student} onClick={() => choose({ day: d.day })}
                          className={`rounded px-1.5 py-1 underline decoration-dotted underline-offset-2 hover:bg-slate-100 ${d.played ? "text-ink" : ""}`}>
                          {d.final ? `${t("Final", "Финал")} ×2 · ${dm(d.day)}` : dm(d.day)}
                        </button>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {s.rows.map((r) => (
                    <tr key={r.student_id}>
                      <td className="py-1.5 pr-2 text-slate-500">{r.place}</td>
                      <td className="sticky left-0 z-10 max-w-36 truncate bg-white pr-2 font-medium sm:max-w-none">{r.name}</td>
                      <td className="pr-2 text-right font-semibold text-brand">{r.total}</td>
                      {s.days.map((d) => {
                        const c = r.cells[d.day];
                        const on = pick?.day === d.day && pick.student === r.student_id;
                        return (
                          <td key={d.day} className="text-center">
                            <button type="button" aria-pressed={on} aria-label={`${r.name}, ${dm(d.day)}`} onClick={() => choose({ day: d.day, student: r.student_id })}
                              className={`inline-flex min-w-9 items-center justify-center gap-0.5 rounded px-1.5 py-1 hover:bg-slate-100 ${on ? "ring-2 ring-brand" : ""} ${c && !c.counted ? "text-slate-500 line-through" : ""}`}>
                              {c ? c.points : d.played ? 0 : "·"}{c?.manual && <Pencil size={11} className="text-amber-700" />}
                            </button>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="mt-3 text-xs text-slate-500">{t("Press a result to change the place, or a date to count it again. The pencil means a place set by hand; a crossed-out result is not among the best ones. 0: did not play.", "Нажмите на результат, чтобы исправить место, или на дату, чтобы пересчитать день. Карандаш: место поставлено вручную; зачёркнутое не вошло в число лучших. 0: не играл.")}</p>
        </Card>
      )}
    </div>
  );
}

/** On the student's «Progress»: nothing until the first quiz of the season has been played. */
export function MySeason() {
  const t = useT();
  const q = useQuery({ queryKey: ["my-season"], queryFn: () => api<MySeasonData[]>("/my/season") });
  return (
    <>
      {(q.data ?? []).map((s, i) => {
        const me = s.rows.find((r) => r.me)!;
        return (
          <section key={i} aria-label={t("Quiz season", "Сезон квизов")} className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
            <div>
              <h3 className="text-lg font-semibold text-ink">{t("Quiz season", "Сезон квизов")}{s.title && `: ${s.title}`}</h3>
              <p className="text-sm text-slate-600">{t(`${s.played} of ${s.total} quizzes played. Your best ${s.best} count.`, `Сыграно квизов: ${s.played} из ${s.total}. В зачёт идут ${s.best} лучших.`)}</p>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:max-w-sm">
              {([[t("Your place", "Ваше место"), me.place], [t("Points", "Баллы"), me.total]] as const).map(([label, v]) => (
                <div key={label} className="rounded-lg bg-slate-50 px-3 py-2"><small className="text-slate-600">{label}</small><p className="text-2xl font-semibold text-brand">{v}</p></div>
              ))}
            </div>
            <ol className="divide-y divide-slate-100 text-sm sm:max-w-sm">
              {s.rows.map((r, n) => (
                <li key={n} className={`flex items-center gap-2 px-2 py-1.5 ${r.me ? "rounded-lg bg-brand/10 font-semibold text-brand" : ""}`}>
                  <span className="w-6">{r.place}</span><span className="min-w-0 flex-1 truncate">{r.me ? t("You", "Вы") : shortName(r.name)}</span><span>{r.total}</span>
                </li>
              ))}
            </ol>
            <div className="text-sm">
              <p className="mb-1 text-slate-600">{t("Your points for each quiz", "Ваши баллы за каждый квиз")}</p>
              <ul className="flex flex-wrap gap-1.5">
                {s.quizzes.map((x) => (
                  <li key={x.day} className="rounded-lg border border-slate-200 px-2 py-1">
                    {x.final ? `${t("Final", "Финал")} ` : ""}{dm(x.day)} <b className={x.counted || !x.points ? "" : "text-slate-500 line-through"}>{x.points}</b>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        );
      })}
    </>
  );
}

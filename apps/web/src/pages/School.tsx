import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { fmtDate, fmtDateTime } from "../lib/access";
import { api, errorText } from "../lib/api";
import { locale, trTable, useT } from "../lib/i18n";
import { mskDay } from "../lib/time";
import { actBtn, Card, Empty, ErrorLine } from "../lib/ui";
import { money, paidFrom } from "./Pay";

/** «Школа» (25.12.2026): the master's one page about the whole school, month by month. */

interface Figures {
  active: number; joined: number; held: number; missed: number; unmarked: number; no_rate: number; unseen: number; value: number;
  earned_rub: number | null; homework_given: number; homework_done: number; avg_percent: number | null;
}
interface SchoolFigures extends Figures { income: number; income_unlinked: number; left: number | null }
interface Payer {
  student_id: number | null; name: string; teacher: string; amount: number; payments: number; lessons: number;
  last_on: string | null; sources: string[];
}
interface SchoolData {
  month: string; running: boolean; students: number; now: SchoolFigures; before: SchoolFigures;
  months: (SchoolFigures & { month: string })[];
  teachers: (Figures & { teacher_id: number; name: string; hired: boolean; students: number })[];
  payers: Payer[];
  quiet: { student_id: number; name: string; teacher: string; last_on: string | null; next_class: string | null }[];
  quiet_days: number;
  debtors: { student_id: number; name: string; teacher: string; balance: number; last_paid_on: string | null }[];
}

const th = "whitespace-normal px-2 pb-2 text-right align-bottom font-medium first:pl-0 first:text-left";
const td = "px-2 py-1.5 text-right first:pl-0 first:text-left";
const shift = (month: string, n: number) => {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y!, m! - 1 + n, 1)).toISOString().slice(0, 7);
};
const monthName = (m: string, short = false) =>
  new Date(`${m}-15T12:00:00Z`).toLocaleDateString(locale(), { month: short ? "short" : "long", year: "numeric" });
const share = (f: Figures) => (f.homework_given ? Math.round((100 * f.homework_done) / f.homework_given) : null);
const pct = (v: number | null) => (v === null ? "—" : `${v}%`);

function Tile({ title, value, now, before, show, note }: {
  title: string; value: string; now: number | null; before: number | null; show: (n: number) => string; note?: string;
}) {
  const t = useT();
  const d = now !== null && before !== null ? now - before : null;
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <p className="text-xs text-slate-500">{title}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-ink">{value}</p>
      {d !== null && (
        <p className={`text-xs tabular-nums ${d > 0 ? "text-emerald-700" : d < 0 ? "text-red-700" : "text-slate-500"}`}>
          {d === 0 ? t("same as before", "без изменений") : `${d > 0 ? "+" : "−"}${show(Math.abs(d))}`}
        </p>
      )}
      {note && <p className="mt-1 text-xs text-slate-500">{note}</p>}
    </div>
  );
}

export default function School() {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const now = mskDay().slice(0, 7);
  const asked = params.get("month") ?? "";
  const month = /^\d{4}-(0[1-9]|1[0-2])$/.test(asked) && asked <= now ? asked : now;
  const go = (m: string) => setParams(m === now ? {} : { month: m }, { replace: true });
  const q = useQuery({ queryKey: ["school", month], queryFn: () => api<SchoolData>(`/school?month=${month}`) });
  const d = q.data;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold text-ink">{t("School", "Школа")}</h1>
        <span className="flex items-center gap-2 text-sm">
          <button className={actBtn("muted", "sm")} aria-label={t("Previous month", "Предыдущий месяц")} onClick={() => go(shift(month, -1))}>◀</button>
          <span>{monthName(month)}</span>
          <button className={actBtn("muted", "sm")} disabled={month >= now} aria-label={t("Next month", "Следующий месяц")} onClick={() => go(shift(month, 1))}>▶</button>
        </span>
        <Link to="/pay" className="ml-auto text-sm text-brand">{t("lessons and pay by week →", "уроки и оплата по неделям →")}</Link>
      </div>
      {q.error && <ErrorLine text={errorText(q.error)} />}
      {!d ? !q.error && <Empty>{t("Loading…", "Загрузка…")}</Empty> : <Body d={d} />}
    </div>
  );
}

function Body({ d }: { d: SchoolData }) {
  const t = useT();
  const { now: n, before: b } = d;
  const rub = (x: number) => money(x);
  const num = (x: number) => String(x);
  return (
    <>
      <div>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Tile title={t("Paid by students", "Оплатили ученики")} value={rub(n.income)} now={n.income} before={b.income} show={rub}
            note={n.income_unlinked ? t(`${rub(n.income_unlinked)} from people not on the platform`, `из них ${rub(n.income_unlinked)} от тех, кого нет на платформе`) : undefined} />
          <Tile title={t("Earned by teachers", "Начислено преподавателям")} value={money(n.earned_rub)} now={n.earned_rub} before={b.earned_rub} show={rub} />
          <Tile title={t("Left to the school", "Остаётся школе")} value={money(n.left)} now={n.left} before={b.left} show={rub} note={t("paid by students minus teachers", "оплаты минус преподаватели")} />
          <Tile title={t("Lessons held", "Уроков проведено")} value={num(n.held)} now={n.held} before={b.held} show={num}
            note={[n.missed && t(`did not take place: ${n.missed}`, `не состоялось: ${n.missed}`), n.unmarked && t(`not marked: ${n.unmarked}`, `не отмечено: ${n.unmarked}`)].filter(Boolean).join(" · ") || undefined} />
          <Tile title={t("Active students", "Занимались")} value={t(`${n.active} of ${d.students}`, `${n.active} из ${d.students}`)} now={n.active} before={b.active} show={num}
            note={n.joined ? t(`new: ${n.joined}`, `новых: ${n.joined}`) : undefined} />
          <Tile title={t("Homework handed in", "Сдано домашек")} value={pct(share(n))} now={share(n)} before={share(b)} show={(x) => `${x}%`}
            note={n.homework_given ? t(`${n.homework_done} of ${n.homework_given}`, `${n.homework_done} из ${n.homework_given}`) : undefined} />
          <Tile title={t("Average result", "Средний результат")} value={pct(n.avg_percent)} now={n.avg_percent} before={b.avg_percent} show={(x) => `${x}%`} />
        </div>
        <p className="mt-2 text-xs text-slate-500">
          {d.running ? t("Compared with the same days of the month before.", "Сравнение с теми же днями прошлого месяца.") : t("Compared with the month before.", "Сравнение с предыдущим месяцем.")}
        </p>
      </div>
      <Payers rows={d.payers} />
      <Card title={t("Teachers", "Преподаватели")}>
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-sm tabular-nums">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className={th}>{t("Teacher", "Преподаватель")}</th>
                <th className={th}>{t("Students", "Учеников")}</th>
                <th className={th}>{t("Active", "Занимались")}</th>
                <th className={th}>{t("Lessons held", "Проведено уроков")}</th>
                <th className={th}>{t("Missed", "Не состоялось")}</th>
                <th className={th}>{t("Price for students", "Стоимость для учеников")}</th>
                <th className={th}>{t("Earned", "Начислено")}</th>
                <th className={th}>{t("Homework", "Сдано домашек")}</th>
                <th className={th}>{t("Average", "Средний результат")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {d.teachers.map((x) => (
                <tr key={x.teacher_id}>
                  <td className={td}>
                    {x.name}{!x.hired && <span className="text-xs text-slate-500"> · {t("you", "вы")}</span>}
                    {x.unmarked > 0 && <span className="block text-xs text-amber-800">{t(`not marked: ${x.unmarked}`, `не отмечено: ${x.unmarked}`)}</span>}
                    {x.hired && x.unseen > 0 && <span className="block text-xs text-amber-800">{t(`held without 20 min together in the live lesson: ${x.unseen}`, `проведено без 20 минут на живом уроке: ${x.unseen}`)}</span>}
                    {x.hired && x.no_rate > 0 && <span className="block text-xs text-red-700">{t(`lessons without a rate: ${x.no_rate}`, `уроков без ставки: ${x.no_rate}`)}</span>}
                  </td>
                  <td className={td}>{x.students}</td>
                  <td className={td}>{x.active}</td>
                  <td className={td}>{x.held}</td>
                  <td className={td}>{x.missed || "—"}</td>
                  <td className={td}>{x.value ? money(x.value) : "—"}</td>
                  <td className={td}>{x.hired ? money(x.earned_rub) : "—"}</td>
                  <td className={td}>{pct(share(x))}</td>
                  <td className={td}>{pct(x.avg_percent)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={t("In debt for lessons", "Должны за уроки")}>
          {!d.debtors.length ? <Empty>{t("No debts.", "Долгов нет.")}</Empty> : (
            <ul className="divide-y divide-slate-100 text-sm">
              {d.debtors.map((x) => (
                <li key={x.student_id} className="flex items-baseline gap-3 py-1.5">
                  <span className="min-w-0 flex-1"><Link to={`/students/${x.student_id}`} className="hover:text-brand">{x.name}</Link> <span className="text-xs text-slate-500">· {x.teacher}</span></span>
                  <b className="tabular-nums text-red-700">{money(x.balance)}</b>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-xs text-slate-500">{t("As of today, for students with a rate. Counted from 01/01/2027.", "На сегодня, по ученикам, у которых задана ставка. Считается с 01.01.2027.")}</p>
        </Card>
        <Card title={t("Gone quiet", "Давно не занимались")}>
          {!d.quiet.length ? <Empty>{t("Everyone is studying.", "Все занимаются.")}</Empty> : (
            <ul className="divide-y divide-slate-100 text-sm">
              {d.quiet.map((x) => (
                <li key={x.student_id} className="flex items-baseline gap-3 py-1.5">
                  <span className="min-w-0 flex-1"><Link to={`/students/${x.student_id}`} className="hover:text-brand">{x.name}</Link> <span className="text-xs text-slate-500">· {x.teacher}</span></span>
                  <span className="text-right text-xs text-slate-500">
                    {x.last_on ? `${t("last on", "был")} ${fmtDate(x.last_on)}` : t("nothing in 3 months", "ничего за 3 месяца")}
                    {x.next_class && <span className="block">{t("class", "урок")} {fmtDateTime(x.next_class)}</span>}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-2 text-xs text-slate-500">{t(`No lessons and no tasks, here or in the bots, for ${d.quiet_days} days or more.`, `Ни уроков, ни заданий на платформе и в ботах ${d.quiet_days} дней и дольше.`)}</p>
        </Card>
      </div>
      <Card title={t("By month", "По месяцам")}>
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-sm tabular-nums">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className={th}>{t("Month", "Месяц")}</th>
                <th className={th}>{t("Paid by students", "Оплатили ученики")}</th>
                <th className={th}>{t("Teachers", "Преподавателям")}</th>
                <th className={th}>{t("Left", "Остаётся")}</th>
                <th className={th}>{t("Lessons", "Уроков")}</th>
                <th className={th}>{t("Active", "Занимались")}</th>
                <th className={th}>{t("Homework", "Сдано домашек")}</th>
                <th className={th}>{t("Average", "Средний результат")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {d.months.map((m) => (
                <tr key={m.month}>
                  <td className={td}>{monthName(m.month, true)}</td>
                  <td className={td}>{m.income ? money(m.income) : "—"}</td>
                  <td className={td}>{m.earned_rub ? money(m.earned_rub) : "—"}</td>
                  <td className={td}>{m.income ? money(m.left) : "—"}</td>
                  <td className={td}>{m.held || "—"}</td>
                  <td className={td}>{m.active || "—"}</td>
                  <td className={td}>{pct(share(m))}</td>
                  <td className={td}>{pct(m.avg_percent)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-slate-500">
          {t("Lessons and homework are counted since the platform is in use; payments come from the bots with their history.",
            "Уроки и домашки считаются с начала работы на платформе, оплаты приходят из ботов вместе с историей.")}
        </p>
      </Card>
    </>
  );
}

const SHORT = 10;
const FILTERS = trTable({ all: ["all", "все"], ege: ["EGE bot", "бот ЕГЭ"], shared: ["IELTS bot (not EGE)", "бот IELTS (не ЕГЭ)"], manual: ["by hand", "вручную"] });

function Payers({ rows }: { rows: Payer[] }) {
  const t = useT();
  const [all, setAll] = useState(false);
  const [from, setFrom] = useState("all");
  const list = from === "all" ? rows : rows.filter((x) => x.sources.includes(from));
  return (
    <Card title={t("Payments and lessons", "Оплаты и уроки")}
      actions={
        <select className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-sm" aria-label={t("Where the payment came from", "Откуда оплата")} value={from} onChange={(e) => setFrom(e.target.value)}>
          {Object.entries(FILTERS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      }>
      {!list.length ? <Empty>{t("No payments or lessons this month.", "В этом месяце нет ни оплат, ни уроков.")}</Empty> : (
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-sm tabular-nums">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className={th}>{t("Student", "Ученик")}</th>
                <th className={th}>{t("Paid", "Оплачено")}</th>
                <th className={th}>{t("Payments", "Платежей")}</th>
                <th className={th}>{t("Lessons held", "Проведено уроков")}</th>
                <th className={th}>{t("Last payment", "Последняя оплата")}</th>
                <th className={th}>{t("Where", "Откуда")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(all ? list : list.slice(0, SHORT)).map((x) => (
                <tr key={x.student_id ?? x.name}>
                  <td className={td}>
                    {x.student_id ? <Link to={`/students/${x.student_id}`} className="hover:text-brand">{x.name}</Link> : x.name}
                    <span className={`text-xs ${x.student_id ? "text-slate-500" : "text-amber-800"}`}> · {x.student_id ? x.teacher : t("not on the platform", "нет на платформе")}</span>
                  </td>
                  <td className={`${td} font-semibold`}>{x.amount ? money(x.amount) : "—"}</td>
                  <td className={td}>{x.payments || "—"}</td>
                  <td className={td}>{x.lessons || "—"}</td>
                  <td className={td}>{x.last_on ? fmtDate(x.last_on) : "—"}</td>
                  <td className={`${td} text-xs text-slate-500`}>{x.sources.map((s) => paidFrom[s] ?? s).join(", ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.length > SHORT && <button className={`mt-2 ${actBtn("muted", "sm")}`} onClick={() => setAll(!all)}>{all ? t("show less", "свернуть") : t(`show all ${list.length}`, `показать всех: ${list.length}`)}</button>}
    </Card>
  );
}

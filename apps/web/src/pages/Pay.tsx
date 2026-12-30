import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { fmtDate, fmtDateTime } from "../lib/access";
import { api, errorText } from "../lib/api";
import { plural, trTable, useT } from "../lib/i18n";
import { addDays, mskDay, weekdayOf } from "../lib/time";
import { actBtn, Card, Empty, ErrorLine } from "../lib/ui";

/** Lessons and money (25.12.2026): the master's weekly report — who held how many lessons, what the
 *  students paid, what each hired teacher is owed. The owner's sheet «hired teachers» is the model.
 *  All sums come in kopecks / cents. */

type Money = Record<string, number>;
type Outcome = "held" | "no_show" | "cancelled";

interface TeacherWeek {
  teacher_id: number; name: string; hired: boolean;
  held: number; no_show: number; cancelled: number; unmarked: number; no_rate: number;
  value: number; earned: Money; earned_rub: number | null; margin: number | null;
  owed: Money; owed_rub: number | null; owed_lessons: number;
}
interface StudentWeek {
  student_id: number; name: string; teacher: string; lessons: number; paid_week: number;
  last_paid_on: string | null; since: string | null; opening: number; always_paid: boolean; paid: number | null; charged: number | null; balance: number | null;
}
interface LessonLine {
  slot_id: number; starts_at: string; teacher: string; target: string; students: number; outcome: Outcome | null;
  student_rate: number | null; teacher_rate: number | null; currency: string | null; paid: boolean;
  auto: boolean; together: number;
}
interface Report {
  start: string; end: string;
  usd: { rate: number | null; on: string | null; manual: boolean };
  teachers: TeacherWeek[]; students: StudentWeek[]; lessons: LessonLine[];
  total: { held: number; unmarked: number; no_rate: number; value: number; earned_rub: number | null;
    margin: number | null; owed_rub: number | null; paid_week: number };
}
interface RateRow {
  student_id: number | null; group_id: number | null; name: string; teacher_id: number; teacher: string; hired: boolean;
  student_rate: number | null; teacher_rate: number | null; currency: string; valid_from: string | null;
}
interface Payout {
  id: number; teacher_id: number; teacher: string; amount: number; currency: string; lessons: number;
  until: string; usd_rate: number | null; created_at: string;
}
interface Payment { id: number | null; on: string; amount: number; source: "ege" | "shared" | "manual" | "opening" | "auto"; note: string }

const SIGN: Record<string, string> = { RUB: "₽", USD: "$" };
export const outcomeName: Record<string, string> = trTable({
  held: ["held", "проведено"], no_show: ["no-show", "не пришёл"], cancelled: ["cancelled", "отменено"],
});

/** Everyone who is not ЕГЭ pays through the IELTS bot, whatever they study. */
export const paidFrom: Record<string, string> = trTable({
  ege: ["EGE bot", "бот ЕГЭ"], shared: ["IELTS bot (not EGE)", "бот IELTS (не ЕГЭ)"], manual: ["by hand", "вручную"],
  opening: ["opening balance", "начальный остаток"],
  auto: ["always paid", "всегда оплачено"],
});

/** 250000 → «2 500 ₽» */
export function money(x: number | null | undefined, cur = "RUB"): string {
  if (x === null || x === undefined) return "—";
  return `${(x / 100).toLocaleString("ru-RU", { minimumFractionDigits: x % 100 ? 2 : 0, maximumFractionDigits: 2 })} ${SIGN[cur] ?? cur}`;
}
const sums = (m: Money) => Object.entries(m).filter(([, v]) => v).map(([c, v]) => money(v, c)).join(" + ") || "0 ₽";
/** «2 500,50» → 250050; null when it is not a sum. */
function minor(text: string): number | null {
  const s = text.replace(/[\s\u00a0]/g, "").replace(",", ".");
  return /^-?\d{1,7}(\.\d{1,2})?$/.test(s) ? Math.round(Number(s) * 100) : null;
}
const monday = (day: string) => addDays(day, -((weekdayOf(day) + 6) % 7));

const th = "whitespace-normal px-2 pb-2 text-right align-bottom font-medium first:pl-0 first:text-left";
const td = "px-2 py-1.5 text-right first:pl-0 first:text-left";
const input = "rounded-md border border-slate-300 bg-white px-2 py-1 text-sm";

function useRefresh() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["pay"] });
}

function TeachersTable({ r }: { r: Report }) {
  const t = useT();
  const refresh = useRefresh();
  const pay = useMutation({
    mutationFn: (x: TeacherWeek) =>
      api("/pay/payouts", { method: "POST", json: { teacher_id: x.teacher_id, until: r.end, expected: x.owed } }),
    onSettled: refresh,
  });
  const ask = (x: TeacherWeek) =>
    confirm(t(`Mark ${sums(x.owed)} as paid to ${x.name} (${x.owed_lessons} lessons up to ${fmtDate(r.end)})? Send the money yourself: the platform only keeps the record.`,
      `Отметить, что ${x.name} получает ${sums(x.owed)} (уроков: ${x.owed_lessons}, по ${fmtDate(r.end)})? Деньги переведите сами: платформа только запоминает выплату.`)) && pay.mutate(x);
  return (
    <Card title={t("Teachers", "Преподаватели")}>
      <div className="overflow-x-auto">
        <table className="w-full whitespace-nowrap text-sm tabular-nums">
          <thead className="text-xs text-slate-500">
            <tr>
              <th className={th}>{t("Teacher", "Преподаватель")}</th>
              <th className={th}>{t("To pay out", "Осталось выплатить")}</th>
              <th className={th}>{t("Held", "Проведено")}</th>
              <th className={th}>{t("Missed", "Не состоялось")}</th>
              <th className={th}>{t("Price for students", "Стоимость для учеников")}</th>
              <th className={th}>{t("Earned", "Начислено")}</th>
              <th className={th}>{t("Margin", "Маржа")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {r.teachers.map((x) => (
              <tr key={x.teacher_id}>
                <td className={td}>
                  {x.name}
                  {!x.hired && <span className="text-xs text-slate-500"> · {t("you", "вы")}</span>}
                  {x.unmarked > 0 && <span className="block text-xs text-amber-800">{t(`not marked: ${x.unmarked}`, `не отмечено: ${x.unmarked}`)}</span>}
                  {x.no_rate > 0 && <span className="block text-xs text-red-700">{t(`lessons without a rate: ${x.no_rate}`, `уроков без ставки: ${x.no_rate}`)}</span>}
                </td>
                <td className={`${td} font-semibold`}>
                  {x.hired ? sums(x.owed) : "—"}
                  {x.owed.USD && x.owed_rub !== null ? <span className="block text-xs font-normal text-slate-500">≈ {money(x.owed_rub)}</span> : null}
                  {x.owed_lessons > 0 && (
                    <button className={`mt-1 ${actBtn("brand", "sm")}`} disabled={pay.isPending} onClick={() => ask(x)}>{t("mark as paid", "отметить выплату")}</button>
                  )}
                </td>
                <td className={td}>{x.held}</td>
                <td className={td}>{x.no_show + x.cancelled || "—"}</td>
                <td className={td}>{money(x.value)}</td>
                <td className={td}>{x.hired ? sums(x.earned) : "—"}</td>
                <td className={td}>{x.hired ? money(x.margin) : "—"}</td>
              </tr>
            ))}
          </tbody>
          <tfoot className="border-t border-slate-300 font-semibold">
            <tr>
              <td className={td}>{t("Total", "Итого")}</td>
              <td className={td}>{money(r.total.owed_rub)}</td>
              <td className={td}>{r.total.held}</td>
              <td className={td} />
              <td className={td}>{money(r.total.value)}</td>
              <td className={td}>{money(r.total.earned_rub)}</td>
              <td className={td}>{money(r.total.margin)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      {pay.error && <ErrorLine text={errorText(pay.error)} />}
      <UsdRate usd={r.usd} />
    </Card>
  );
}

function UsdRate({ usd }: { usd: Report["usd"] }) {
  const t = useT();
  const refresh = useRefresh();
  const [text, setText] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (rate: number | null) => api("/pay/usd", { method: "PUT", json: { rate } }),
    onSuccess: () => { setText(null); refresh(); },
  });
  return (
    <form className="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-500"
      onSubmit={(e) => { e.preventDefault(); const v = Number((text ?? "").replace(",", ".")); if (v > 1) save.mutate(v); }}>
      <span>
        {usd.rate ? `1 $ = ${usd.rate.toLocaleString("ru-RU")} ₽ · ${usd.manual ? t("typed in by you", "введён вручную") : t(`Bank of Russia, ${fmtDate(usd.on)}`, `курс ЦБ на ${fmtDate(usd.on)}`)}`
          : t("No dollar rate yet", "Курса доллара пока нет")}
      </span>
      {text === null ? (
        <button type="button" className={actBtn("muted", "sm")} onClick={() => setText(usd.rate ? String(usd.rate) : "")}>{t("change", "изменить")}</button>
      ) : (
        <>
          <input autoFocus inputMode="decimal" className={`${input} w-24`} aria-label={t("Roubles for a dollar", "Рублей за доллар")} value={text} onChange={(e) => setText(e.target.value)} />
          <button type="submit" className={actBtn("brand", "sm")}>{t("save", "сохранить")}</button>
          <button type="button" className={actBtn("muted", "sm")} onClick={() => setText(null)}>{t("cancel", "отмена")}</button>
        </>
      )}
      {usd.manual && <button type="button" className={actBtn("muted", "sm")} onClick={() => save.mutate(null)}>{t("use the Bank of Russia rate", "брать курс ЦБ")}</button>}
      {save.error && <ErrorLine text={errorText(save.error)} />}
    </form>
  );
}

/** What the student came with on the day balances start: prepaid lessons or a debt. */
function Opening({ s }: { s: StudentWeek }) {
  const t = useT();
  const refresh = useRefresh();
  const [text, setText] = useState(s.opening ? String(s.opening / 100) : "");
  const amount = text.trim() ? minor(text.replace("−", "-")) : 0;
  const save = useMutation({
    mutationFn: () => api(`/pay/students/${s.student_id}/opening`, { method: "PUT", json: { amount } }),
    onSuccess: refresh,
  });
  return (
    <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (amount !== null) save.mutate(); }}>
      <label className="flex items-center gap-2">
        {t("Opening balance on 01/01/2027, ₽", "Начальный остаток на 01.01.2027, ₽")}
        <input inputMode="text" placeholder="0" className={`${input} w-24`} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <button type="submit" className={actBtn("brand", "sm")} disabled={amount === null || amount === s.opening || save.isPending}>{t("save", "сохранить")}</button>
      <span className="w-full text-xs text-slate-500">
        {t("Prepaid for January lessons: 7000. Owed for lessons before January: −3500.", "Оплачено вперёд за январские уроки: 7000. Долг за уроки до января: -3500.")}
      </span>
      {save.error && <ErrorLine text={errorText(save.error)} />}
    </form>
  );
}

function Payments({ s }: { s: StudentWeek }) {
  const t = useT();
  const refresh = useRefresh();
  const url = `/pay/students/${s.student_id}/payments`;
  const q = useQuery({ queryKey: ["pay", "payments", s.student_id], queryFn: () => api<Payment[]>(url) });
  const [form, setForm] = useState({ paid_on: mskDay(), amount: "", note: "" });
  const amount = minor(form.amount);
  const add = useMutation({
    mutationFn: () => api(url, { method: "POST", json: { ...form, amount } }),
    onSuccess: () => { setForm({ ...form, amount: "", note: "" }); refresh(); },
  });
  const always = useMutation({
    mutationFn: (on: boolean) => api(`/pay/students/${s.student_id}/always-paid`, { method: "PUT", json: { on } }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: (id: number) => api(`/pay/payments/${id}`, { method: "DELETE" }), onSuccess: refresh });
  return (
    <div className="space-y-2 rounded-lg bg-slate-50 p-3 text-left text-sm">
      {s.since ? (
        <p className="text-xs text-slate-600">
          {s.balance === null
            ? t(`Counted from ${fmtDate(s.since)}: earlier lessons and payments stay out of the balance.`,
              `Считается с ${fmtDate(s.since)}: более ранние уроки и оплаты в остаток не входят.`)
            : t(`Counted since ${fmtDate(s.since)}: opening balance ${money(s.opening)}, paid ${money(s.paid)}, lessons for ${money(s.charged)}.`,
              `Считается с ${fmtDate(s.since)}: начальный остаток ${money(s.opening)}, оплачено ${money(s.paid)}, уроков на ${money(s.charged)}.`)}
        </p>
      ) : <p className="text-xs text-slate-600">{t("Set a rate below to start counting the balance.", "Чтобы считать остаток, задайте ставку ниже.")}</p>}
      <form className="flex flex-wrap items-center gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); if (amount) add.mutate(); }}>
        <input type="date" required className={input} aria-label={t("Date", "Дата")} value={form.paid_on} onChange={(e) => setForm({ ...form, paid_on: e.target.value })} />
        <input required inputMode="decimal" placeholder="2500" className={`${input} w-24`} aria-label={t("Sum, ₽", "Сумма, ₽")} value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
        <input maxLength={200} placeholder={t("note", "примечание")} className={`${input} w-44`} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        <button type="submit" className={actBtn("brand", "sm")} disabled={!amount || add.isPending}>{t("add a payment", "добавить оплату")}</button>
        <span className="w-full text-xs text-slate-500">{t("Payments past the bot. A refund goes with a minus: −2500.", "Оплаты мимо бота. Возврат вносится с минусом: -2500.")}</span>
      </form>
      <Opening s={s} />
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={s.always_paid} disabled={always.isPending} onChange={(e) => always.mutate(e.target.checked)} />
        {t("Lessons always count as paid", "Занятия всегда считать оплаченными")}
      </label>
      {(add.error || remove.error || always.error) && <ErrorLine text={errorText(add.error ?? remove.error ?? always.error)} />}
      <ul className="max-h-48 overflow-y-auto tabular-nums">
        {(q.data ?? []).map((p, i) => (
          <li key={i} className={`flex items-center gap-3 py-0.5 ${s.since && p.on < s.since ? "text-slate-400" : ""}`}>
            <span className="w-24">{fmtDate(p.on)}</span><span className="w-24 text-right">{money(p.amount)}</span>
            <span className="text-xs text-slate-500">{paidFrom[p.source]}{p.note && ` · ${p.note}`}</span>
            {p.id !== null && p.source !== "opening" && (
              <button className="text-red-700" aria-label={t("Delete the payment", "Удалить оплату")}
                onClick={() => confirm(t("Delete this payment?", "Удалить эту оплату?")) && remove.mutate(p.id!)}>×</button>
            )}
          </li>
        ))}
        {q.data?.length === 0 && <li className="text-xs text-slate-500">{t("No payments.", "Оплат нет.")}</li>}
      </ul>
    </div>
  );
}

function StudentsTable({ rows }: { rows: StudentWeek[] }) {
  const t = useT();
  const [open, setOpen] = useState<number | null>(null);
  return (
    <Card title={t("Students: payments and balance", "Ученики: оплаты и остаток")}>
      {!rows.length ? <Empty>{t("No students.", "Учеников нет.")}</Empty> : (
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-sm tabular-nums">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className={th}>{t("Student", "Ученик")}</th>
                <th className={th}>{t("Lessons this week", "Уроков за неделю")}</th>
                <th className={th}>{t("Paid this week", "Оплачено за неделю")}</th>
                <th className={th}>{t("Last payment", "Последняя оплата")}</th>
                <th className={th}>{t("Balance", "Остаток")}</th>
                <th />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((s) => [
                <tr key={s.student_id}>
                  <td className={td}><Link to={`/students/${s.student_id}`} className="hover:text-brand">{s.name}</Link> <span className="text-xs text-slate-500">· {s.teacher}</span></td>
                  <td className={td}>{s.lessons || "—"}</td>
                  <td className={td}>{s.paid_week ? money(s.paid_week) : "—"}</td>
                  <td className={td}>{s.last_paid_on ? fmtDate(s.last_paid_on) : "—"}</td>
                  <td className={`${td} font-semibold ${(s.balance ?? 0) < 0 ? "text-red-700" : (s.balance ?? 0) > 0 ? "text-emerald-700" : ""}`}>
                    {s.balance === null ? <span className="font-normal text-slate-500">{s.since ? t(`from ${fmtDate(s.since)}`, `с ${fmtDate(s.since)}`) : t("no rate", "нет ставки")}</span> : money(s.balance)}
                  </td>
                  <td className={td}>
                    <button className={actBtn("muted", "sm")} aria-expanded={open === s.student_id} onClick={() => setOpen(open === s.student_id ? null : s.student_id)}>{t("payments", "оплаты")}</button>
                  </td>
                </tr>,
                open === s.student_id && <tr key={`${s.student_id}p`}><td colSpan={6} className="pb-3"><Payments s={s} /></td></tr>,
              ])}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Journal({ rows }: { rows: LessonLine[] }) {
  const t = useT();
  return (
    <Card title={t("Lessons of the week", "Занятия недели")}>
      {!rows.length ? <Empty>{t("No lessons.", "Занятий нет.")}</Empty> : (
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-sm tabular-nums">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className={th}>{t("Date", "Дата")}</th>
                <th className={`${th} !text-left`}>{t("Who", "С кем")}</th>
                <th className={`${th} !text-left`}>{t("Teacher", "Преподаватель")}</th>
                <th className={`${th} !text-left`}>{t("How it went", "Как прошло")}</th>
                <th className={th}>{t("Together in the lesson", "Вместе на уроке")}</th>
                <th className={th}>{t("Student pays", "Ставка ученика")}</th>
                <th className={th}>{t("Teacher gets", "Преподавателю")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.map((x) => (
                <tr key={x.slot_id} className={x.outcome === "held" || x.outcome === null ? "" : "text-slate-400"}>
                  <td className={td}>{fmtDateTime(x.starts_at)}</td>
                  <td className={`${td} !text-left`}>{x.target}{x.students > 1 && ` · ${x.students}`}</td>
                  <td className={`${td} !text-left`}>{x.teacher}</td>
                  <td className={`${td} !text-left`}>
                    {x.outcome ? outcomeName[x.outcome] : <Link to="/schedule" className="text-amber-800 underline">{t("not marked", "не отмечено")}</Link>}
                    {x.paid && <span className="ml-1 rounded-full bg-emerald-50 px-1.5 text-xs text-emerald-800">{t("paid", "выплачено")}</span>}
                  </td>
                  <td className={td}>
                    {x.together ? `${x.together} ${t("min", "мин")}` : "—"}
                    {x.outcome === "held" && <span className={`block text-xs ${x.auto || x.together >= 20 ? "text-slate-500" : "text-amber-800"}`}>{x.auto ? t("marked by itself", "отмечено само") : t("marked by hand", "отмечено вручную")}</span>}
                  </td>
                  <td className={td}>{money(x.student_rate)}</td>
                  <td className={td}>{x.teacher_rate ? money(x.teacher_rate, x.currency ?? "RUB") : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-2 text-xs text-slate-500">
        {t("If the teacher and a student were together in the live lesson of the course for 20 minutes or more, it is marked as held by itself half an hour after its end. Marked by hand with fewer minutes: worth asking about.",
          "Если преподаватель и ученик были вместе на живом уроке по прикреплённому курсу 20 минут и дольше, урок отмечается проведённым сам через полчаса после окончания. Отмечено вручную, а минут меньше: стоит уточнить.")}
      </p>
    </Card>
  );
}

function RateForm({ r, onDone }: { r: RateRow; onDone: () => void }) {
  const t = useT();
  const refresh = useRefresh();
  const show = (x: number | null) => (x === null ? "" : String(x / 100));
  const [f, setF] = useState({ student: show(r.student_rate), teacher: show(r.teacher_rate), currency: r.currency, from: r.valid_from ? mskDay() : monday(mskDay()) });
  const student = minor(f.student), teacher = r.hired ? minor(f.teacher) : 0;
  const save = useMutation({
    mutationFn: () => api("/pay/rates", { method: "PUT", json: {
      student_id: r.student_id, group_id: r.group_id, student_rate: student, teacher_rate: teacher, currency: f.currency, valid_from: f.from,
    } }),
    onSuccess: () => { refresh(); onDone(); },
  });
  const ok = student !== null && student >= 0 && teacher !== null && teacher >= 0 && !!f.from;
  return (
    <form className="flex flex-wrap items-center gap-2 py-2 text-sm" onSubmit={(e) => { e.preventDefault(); if (ok) save.mutate(); }}>
      <label className="flex items-center gap-1">{r.group_id ? t("each student, ₽", "с каждого ученика, ₽") : t("student, ₽", "ученик, ₽")}
        <input autoFocus required inputMode="decimal" className={`${input} w-20`} value={f.student} onChange={(e) => setF({ ...f, student: e.target.value })} /></label>
      {r.hired && (
        <label className="flex items-center gap-1">{r.group_id ? t("teacher per class", "преподавателю за занятие") : t("teacher", "преподавателю")}
          <input required inputMode="decimal" className={`${input} w-20`} value={f.teacher} onChange={(e) => setF({ ...f, teacher: e.target.value })} />
          <select className={input} aria-label={t("Currency", "Валюта")} value={f.currency} onChange={(e) => setF({ ...f, currency: e.target.value })}>
            <option value="RUB">₽</option><option value="USD">$</option>
          </select></label>
      )}
      <label className="flex items-center gap-1">{t("from", "с")}
        <input type="date" required className={input} value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></label>
      <button type="submit" className={actBtn("brand", "sm")} disabled={!ok || save.isPending}>{t("save", "сохранить")}</button>
      <button type="button" className={actBtn("muted", "sm")} onClick={onDone}>{t("cancel", "отмена")}</button>
      {save.error && <ErrorLine text={errorText(save.error)} />}
    </form>
  );
}

function RatesCard() {
  const t = useT();
  const q = useQuery({ queryKey: ["pay", "rates"], queryFn: () => api<RateRow[]>("/pay/rates") });
  const [open, setOpen] = useState<string | null>(null);
  const key = (r: RateRow) => `${r.group_id ?? ""}-${r.student_id ?? ""}`;
  return (
    <Card title={t("Rates for a lesson", "Ставки за урок")}>
      <p className="mb-3 text-sm text-slate-500">
        {t("A new rate works from its date on; earlier lessons keep the old one. A student in a group needs only the group's rate.",
          "Новая ставка действует со своей даты, прошлые уроки считаются по старой. Для ученика группы достаточно ставки группы.")}
      </p>
      {q.error ? <ErrorLine text={errorText(q.error)} /> : (
        <ul className="divide-y divide-slate-100 text-sm">
          {(q.data ?? []).map((r) => (
            <li key={key(r)} className="py-1.5">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="min-w-0 flex-1">
                  {r.group_id ? <b>{t("group", "группа")} «{r.name}»</b> : r.name} <span className="text-xs text-slate-500">· {r.teacher}</span>
                </span>
                <span className="tabular-nums text-slate-700">
                  {r.valid_from ? (
                    <>{money(r.student_rate)}{r.hired && ` → ${money(r.teacher_rate, r.currency)}`} <span className="text-xs text-slate-500">{t("from", "с")} {fmtDate(r.valid_from)}</span></>
                  ) : <span className="text-slate-500">{t("no rate", "нет ставки")}</span>}
                </span>
                <button className={actBtn(r.valid_from ? "muted" : "brand", "sm")} onClick={() => setOpen(open === key(r) ? null : key(r))}>
                  {r.valid_from ? t("change", "изменить") : t("set", "задать")}
                </button>
              </div>
              {open === key(r) && <RateForm r={r} onDone={() => setOpen(null)} />}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function PayoutsCard() {
  const t = useT();
  const refresh = useRefresh();
  const q = useQuery({ queryKey: ["pay", "payouts"], queryFn: () => api<Payout[]>("/pay/payouts") });
  const undo = useMutation({ mutationFn: (id: number) => api(`/pay/payouts/${id}`, { method: "DELETE" }), onSuccess: refresh });
  if (!q.data?.length) return null;
  return (
    <Card title={t("Payouts", "Выплаты")}>
      <ul className="divide-y divide-slate-100 text-sm tabular-nums">
        {q.data.map((p) => (
          <li key={p.id} className="flex flex-wrap items-center gap-x-3 py-1.5">
            <span className="w-24 text-slate-500">{fmtDate(p.created_at)}</span>
            <span className="min-w-0 flex-1">{p.teacher} · {t(plural(p.lessons, "lesson"), `уроков: ${p.lessons}`)}, {t("up to", "по")} {fmtDate(p.until)}</span>
            <b>{money(p.amount, p.currency)}</b>
            <button className={actBtn("muted", "sm")} disabled={undo.isPending}
              onClick={() => confirm(t("Undo this payout? Its lessons will be owed again.", "Отменить эту выплату? Её уроки снова попадут в «Осталось выплатить».")) && undo.mutate(p.id)}>{t("undo", "отменить")}</button>
          </li>
        ))}
      </ul>
      {undo.error && <ErrorLine text={errorText(undo.error)} />}
    </Card>
  );
}

export default function Pay() {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const now = monday(mskDay());
  const asked = params.get("week") ?? "";
  const week = /^\d{4}-\d\d-\d\d$/.test(asked) ? monday(asked) : now;
  const go = (w: string) => setParams(w === now ? {} : { week: w }, { replace: true });
  const q = useQuery({ queryKey: ["pay", "report", week], queryFn: () => api<Report>(`/pay/report?week=${week}`) });
  const r = q.data;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold text-ink">{t("Lessons and money", "Уроки и оплата")}</h1>
        <span className="flex items-center gap-2 text-sm">
          <button className={actBtn("muted", "sm")} aria-label={t("Previous week", "Предыдущая неделя")} onClick={() => go(addDays(week, -7))}>◀</button>
          <span className="tabular-nums">{fmtDate(week)} – {fmtDate(addDays(week, 6))}</span>
          <button className={actBtn("muted", "sm")} disabled={week >= now} aria-label={t("Next week", "Следующая неделя")} onClick={() => go(addDays(week, 7))}>▶</button>
          {week !== now && <button className={actBtn("muted", "sm")} onClick={() => go(now)}>{t("this week", "эта неделя")}</button>}
        </span>
      </div>
      {q.error && <ErrorLine text={errorText(q.error)} />}
      {r && r.total.unmarked > 0 && (
        <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          {t(`${r.total.unmarked} past classes are not marked. Mark in the schedule how they went: until then they count for nobody.`,
            `Прошедших занятий без отметки: ${r.total.unmarked}. Отметьте в расписании, как они прошли: до этого они нигде не считаются.`)}{" "}
          <Link to="/schedule" className="underline">{t("Schedule →", "Расписание →")}</Link>
        </p>
      )}
      {!r ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : <><TeachersTable r={r} /><StudentsTable rows={r.students} /><Journal rows={r.lessons} /></>}
      <RatesCard />
      <PayoutsCard />
    </div>
  );
}

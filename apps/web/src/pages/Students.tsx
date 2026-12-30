import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { AccessBadge, fmtDate } from "../lib/access";
import { api, errorText, type AccessRow, type Invite, type Student, type Teacher } from "../lib/api";
import { useMe } from "../lib/auth";
import { CopyButton } from "../lib/copy";
import { actBtn, Button, Card, Empty, ErrorLine, examName, Field, Select } from "../lib/ui";
import { AutomationCard } from "./Automation";
import { BotDate, BotSyncCard } from "./BotSync";
import { trTable, useT } from "../lib/i18n";
import { Link2, Pencil, Send } from "lucide-react";
import { addDays as shiftDay, mskDay } from "../lib/time";

/** A Moscow date `days` from today, "YYYY-MM-DD". */
function addDays(days: number): string {
  return shiftDay(mskDay(), days);
}

function InviteLinks({ invites, onClose }: { invites: Invite[]; onClose: () => void }) {
  const t = useT();
  const all = invites.map((i) => `${i.full_name}: ${i.url}`).join("\n");
  return (
    <Card
      title={invites.length === 1 ? t("Invite link", "Ссылка-приглашение") : `${t("Invites", "Приглашения")} (${invites.length})`}
      actions={
        <div className="flex gap-2">
          {invites.length > 1 && <CopyButton text={all} label={t("Copy all", "Копировать все")} />}
          <button className={actBtn("muted", "md")} onClick={onClose}>{t("Close", "Закрыть")}</button>
        </div>
      }
    >
      {invites.length === 0 ? (
        <Empty>{t("All students have already signed in to the platform.", "Все ученики уже входили на платформу.")}</Empty>
      ) : (
        <ul className="space-y-2 text-sm">
          {invites.map((i) => (
            <li key={i.student_id} className="flex flex-wrap items-center gap-2">
              <span className="min-w-40 font-medium">{i.full_name}</span>
              <code className="flex-1 truncate rounded bg-slate-100 px-2 py-1 text-xs">{i.url}</code>
              <CopyButton text={i.url} />
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-xs text-slate-500">
        {t("The link is personal and works once; it is valid for 14 days. Send it to the student in a message. A new link cancels the old one.",
          "Ссылка личная и срабатывает один раз; действует 14 дней. Отправьте её ученику сообщением. Новая ссылка отменяет старую.")}
      </p>
    </Card>
  );
}

interface BotInviteAll {
  queued: { student_id: number; full_name: string; bot: string }[];
  skipped: { student_id: number; full_name: string; reason: string }[];
}

/** Why the server skipped a student (its reasons come in Russian). */
const SKIP_REASON: Record<string, string> = trTable({
  "нет Telegram ID": ["no Telegram ID", "нет Telegram ID"],
  "нет в ботах": ["not in the bots", "нет в ботах"],
  "уже отправлено": ["already sent", "уже отправлено"],
});

function BotInviteResult({ r, onClose }: { r: BotInviteAll; onClose: () => void }) {
  const t = useT();
  return (
    <Card title={t("Invites through the bot", "Приглашения через бота")}
      actions={<button className={actBtn("muted", "md")} onClick={onClose}>{t("Close", "Закрыть")}</button>}>
      <div className="space-y-2 text-sm">
        <p>
          {r.queued.length
            ? t(`Sending: ${r.queued.length}. The bots will send the links within a minute; you can see the status in the table.`,
              `Отправляются: ${r.queued.length}. Боты пришлют ссылки в течение минуты; статус виден в таблице.`)
            : t("Nothing was sent.", "Никому не отправлено.")}
        </p>
        {r.skipped.length > 0 && (
          <p className="text-slate-600">
            {t("Skipped", "Пропущены")}: {r.skipped.map((x) => `${x.full_name} (${SKIP_REASON[x.reason] ?? x.reason})`).join(", ")}.
          </p>
        )}
      </div>
    </Card>
  );
}

function BotInviteStatus({ i }: { i: NonNullable<AccessRow["bot_invite"]> }) {
  const t = useT();
  const bot = i.bot === "ielts" ? t("IELTS bot", "IELTS-бот") : t("EGE bot", "ЕГЭ-бот");
  if (i.status === "sent") return <span className="text-xs text-emerald-700">{bot}: {t("sent", "отправлено")} {fmtDate(i.at)}</span>;
  if (i.status === "failed")
    return <span className="text-xs text-red-700" title={i.error}>{bot}: {t("not delivered", "не доставлено")}</span>;
  return <span className="text-xs text-slate-500">{bot}: {t("sending…", "отправляется…")}</span>;
}

function AccessEditor({ row, onDone }: { row: AccessRow; onDone: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [date, setDate] = useState(row.valid_until ?? addDays(30));
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      api(`/students/${row.student_id}/access`, {
        method: "PUT",
        json: { product: row.product ?? "general", valid_until: date },
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["access"] });
      onDone();
    },
    onError: (e) => setError(errorText(e)),
  });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input type="date" value={date} onChange={(e) => setDate(e.target.value)}
        className="rounded-md border border-slate-300 px-2 py-1 text-xs" />
      {[30, 90].map((d) => (
        <button key={d} type="button" className="rounded-md border border-slate-300 px-2 py-1 text-xs"
          onClick={() => setDate(addDays(d))}>
          +{t(`${d} days`, `${d} дн.`)}
        </button>
      ))}
      <button type="button" className="rounded-md bg-brand px-2 py-1 text-xs text-white"
        disabled={save.isPending} onClick={() => save.mutate()}>
        {t("Save", "Сохранить")}
      </button>
      <button type="button" className={actBtn("muted", "sm")} onClick={onDone}>{t("cancel", "отмена")}</button>
      <ErrorLine text={error} />
    </div>
  );
}

export default function Students() {
  const t = useT();
  const { data: me } = useMe();
  const isMaster = me?.role === "master";
  const qc = useQueryClient();
  const students = useQuery({ queryKey: ["students"], queryFn: () => api<Student[]>("/students") });
  const [showArchive, setShowArchive] = useState(false);
  const [examFilter, setExamFilter] = useState("");
  const [teacherFilter, setTeacherFilter] = useState("");
  const [showForm, setShowForm] = useState(false);
  const archived = useQuery({
    queryKey: ["students", "archived"],
    queryFn: () => api<Student[]>("/students?archived=true"),
  });
  const access = useQuery({
    queryKey: ["access"],
    queryFn: () => api<AccessRow[]>("/access"),
    // while a bot is still sending invites, refresh their status
    refetchInterval: (q) =>
      q.state.data?.some((a) => a.bot_invite && ["queued", "sending"].includes(a.bot_invite.status)) ? 15_000 : false,
  });
  const teachers = useQuery({ queryKey: ["teachers"], queryFn: () => api<Teacher[]>("/teachers"), enabled: isMaster });
  const teacherName = (id: number) => teachers.data?.find((x) => x.id === id)?.full_name ?? `#${id}`;
  const accessOf = new Map(access.data?.map((a) => [a.student_id, a]));
  const attention = (isMaster ? access.data ?? [] : []).filter(
    (a) => a.state !== "open" && (a.state !== "active" || (a.days_left !== null && a.days_left <= 5)),
  );

  const [invites, setInvites] = useState<Invite[] | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [listError, setListError] = useState<string | null>(null);

  const invite = useMutation({
    mutationFn: (id: number) => api<Invite>(`/students/${id}/invite`, { method: "POST" }),
    onSuccess: (i) => setInvites([i]),
    onError: (e) => setListError(errorText(e)),
  });
  const inviteAll = useMutation({
    mutationFn: () => api<Invite[]>("/students/invite-all", { method: "POST" }),
    onSuccess: setInvites,
    onError: (e) => setListError(errorText(e)),
  });
  // through the ЕГЭ / IELTS bot (stage 11): the bot sends the link within a minute
  const [botResult, setBotResult] = useState<BotInviteAll | null>(null);
  const inviteBot = useMutation({
    mutationFn: (id: number) => api(`/students/${id}/invite-bot`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["access"] }),
    onError: (e) => setListError(errorText(e)),
  });
  const inviteAllBot = useMutation({
    mutationFn: () => api<BotInviteAll>("/students/invite-all-bot", { method: "POST" }),
    onSuccess: (r) => {
      setBotResult(r);
      qc.invalidateQueries({ queryKey: ["access"] });
    },
    onError: (e) => setListError(errorText(e)),
  });
  const botReachable = (access.data ?? []).filter((a) => a.bot && !a.last_login_at).length;

  const [form, setForm] = useState({ full_name: "", email: "", exam_code: "ege", telegram_id: "", teacher_id: "" });
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () =>
      api<Student>("/students", {
        method: "POST",
        json: {
          full_name: form.full_name,
          email: form.email || null,
          exam_code: form.exam_code || null,
          telegram_id: form.telegram_id ? Number(form.telegram_id) : null,
          teacher_id: form.teacher_id ? Number(form.teacher_id) : null,
        },
      }),
    onSuccess: () => {
      setForm({ ...form, full_name: "", email: "", telegram_id: "" });
      setError(null);
      qc.invalidateQueries({ queryKey: ["students"] });
      qc.invalidateQueries({ queryKey: ["access"] });
      qc.invalidateQueries({ queryKey: ["teachers"] });
    },
    onError: (e) => setError(errorText(e)),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  // filters: by exam and (admin) by teacher
  const shown = (students.data ?? []).filter(
    (s) =>
      (!examFilter || (examFilter === "none" ? !s.exam_code : s.exam_code === examFilter)) &&
      (!teacherFilter || s.teacher_id === Number(teacherFilter)),
  );
  const filterCls = "rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm";
  const th = "px-2 pb-2 align-bottom font-medium first:pl-0";
  const td = "px-2 py-2.5 first:pl-0";

  return (
    <div className="space-y-6">
      {invites && <InviteLinks invites={invites} onClose={() => setInvites(null)} />}
      {botResult && <BotInviteResult r={botResult} onClose={() => setBotResult(null)} />}

      {isMaster && <BotSyncCard access={access.data ?? []} />}

      {attention.length > 0 && (
        <Card title={t("Needs attention: access", "Требуют внимания: доступ")}>
          <ul className="grid gap-x-8 divide-y divide-slate-100 text-sm md:grid-cols-2 md:divide-y-0">
            {attention.map((a) => (
              <li key={a.student_id} className="flex items-center justify-between py-1.5">
                <span>{a.full_name}</span>
                <span className="flex items-center gap-2">
                  <span className="text-slate-500">{fmtDate(a.valid_until)}</span>
                  <AccessBadge a={a} />
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {showArchive && (
        <Card
          title={`${t("Archive", "Архив")}${archived.data ? ` (${archived.data.length})` : ""}`}
          actions={
            <button type="button" className={actBtn("brand", "sm")} onClick={() => setShowArchive(false)}>
              {t("close", "закрыть")}
            </button>
          }
        >
          {!archived.data?.length ? (
            <Empty>{t("Nobody in the archive.", "В архиве никого нет.")}</Empty>
          ) : (
            <ul className="divide-y divide-slate-100 text-sm">
              {archived.data.map((s) => (
                <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
                  <Link to={`/students/${s.id}`} className="font-medium hover:text-brand">{s.full_name}</Link>
                  <span className="text-slate-500">
                    {s.exam_code ? examName[s.exam_code] ?? s.exam_code : "—"}
                    {isMaster && ` · ${teacherName(s.teacher_id)}`}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-xs text-slate-500">
            {isMaster
              ? t("Archived students can't sign in. Bring a student back or delete them for good on the student's page.",
                "Ученики в архиве не могут войти. Вернуть или удалить навсегда — в карточке ученика.")
              : t("Archived students can't sign in. Bring a student back on the student's page.",
                "Ученики в архиве не могут войти. Вернуть — в карточке ученика.")}
          </p>
        </Card>
      )}

      <Card
        title={`${t("Students", "Ученики")}${students.data
          ? shown.length === students.data.length ? ` (${students.data.length})` : ` (${shown.length} / ${students.data.length})`
          : ""}`}
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Link to="/parent-reports" className="px-1 text-sm text-brand">{t("reports for parents →", "отчёты родителям →")}</Link>
            <Button className="!px-3 !py-1.5 text-sm" onClick={() => setShowForm(!showForm)}>
              {showForm ? t("Close the form", "Закрыть форму") : t("+ New student", "+ Новый ученик")}
            </Button>
            {botReachable > 0 && (
              <Button variant="outline" className="!px-3 !py-1.5 text-sm" disabled={inviteAllBot.isPending}
                onClick={() => window.confirm(t(`Send invites through the bot to ${botReachable} students who haven't signed in yet?`,
                  `Отправить приглашения через бота ${botReachable} ученикам, которые ещё не входили?`)) && inviteAllBot.mutate()}>
                {t("Invite through the bot", "Пригласить через бота")} ({botReachable})
              </Button>
            )}
            <Button variant="outline" className="!px-3 !py-1.5 text-sm" disabled={inviteAll.isPending} onClick={() => inviteAll.mutate()}>
              {t("Links for everyone who hasn't signed in", "Ссылки всем, кто не входил")}
            </Button>
            {!showArchive && (archived.data?.length ?? 0) > 0 && (
              <button type="button" className={actBtn("muted", "sm")} onClick={() => setShowArchive(true)}>
                {t("Archive", "Архив")} ({archived.data?.length})
              </button>
            )}
          </div>
        }
      >
        {(showForm || (students.data && !students.data.length)) && (
          <form onSubmit={submit} className="mb-5 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <p className="mb-3 font-medium">{t("New student", "Новый ученик")}</p>
            <div className={`grid items-end gap-3 sm:grid-cols-2 ${isMaster ? "lg:grid-cols-6" : "lg:grid-cols-5"}`}>
              <Field label={t("First and last name", "Имя и фамилия")} required value={form.full_name}
                onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
              <Field label={t("E-mail (optional)", "E-mail (можно позже)")} type="email" value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })} />
              <Field label={t("Telegram ID (optional)", "Telegram ID (необязательно)")} inputMode="numeric" pattern="[0-9]*" value={form.telegram_id}
                onChange={(e) => setForm({ ...form, telegram_id: e.target.value })} />
              <Select label={t("Exam", "Экзамен")} value={form.exam_code} onChange={(e) => setForm({ ...form, exam_code: e.target.value })}>
                <option value="ege">{examName.ege}</option>
                <option value="ielts">IELTS</option>
                <option value="">—</option>
              </Select>
              {isMaster && (
                <Select label={t("Teacher", "Учитель")} value={form.teacher_id}
                  onChange={(e) => setForm({ ...form, teacher_id: e.target.value })}>
                  <option value="">{t("Me", "Я сам(а)")}</option>
                  {teachers.data?.filter((x) => x.id !== me?.id && x.is_active).map((x) => (
                    <option key={x.id} value={x.id}>{x.full_name}</option>
                  ))}
                </Select>
              )}
              <Button type="submit" disabled={create.isPending} className="w-full">{t("Add", "Добавить")}</Button>
            </div>
            <p className="mt-2 text-xs text-slate-500">
              {t("The student can add the e-mail on the first sign-in.", "E-mail ученик может указать сам при первом входе.")}
            </p>
            <ErrorLine text={error} />
          </form>
        )}

        <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <select className={filterCls} value={examFilter} onChange={(e) => setExamFilter(e.target.value)}
            aria-label={t("Exam", "Экзамен")}>
            <option value="">{t("All exams", "Все экзамены")}</option>
            <option value="ege">{examName.ege}</option>
            <option value="ielts">IELTS</option>
            <option value="none">{t("No exam", "Без экзамена")}</option>
          </select>
          {isMaster && (
            <select className={filterCls} value={teacherFilter} onChange={(e) => setTeacherFilter(e.target.value)}
              aria-label={t("Teacher", "Учитель")}>
              <option value="">{t("All teachers", "Все учителя")}</option>
              {teachers.data?.map((x) => <option key={x.id} value={x.id}>{x.full_name}</option>)}
            </select>
          )}
          {(examFilter || teacherFilter) && (
            <button type="button" className={actBtn("muted", "sm")} onClick={() => { setExamFilter(""); setTeacherFilter(""); }}>
              {t("Reset", "Сбросить")}
            </button>
          )}
        </div>

        <ErrorLine text={listError} />
        {students.isLoading ? (
          <Empty>{t("Loading…", "Загрузка…")}</Empty>
        ) : !students.data?.length ? (
          <Empty>{t("No students yet — add the first one above.", "Пока нет учеников — добавьте первого выше.")}</Empty>
        ) : !shown.length ? (
          <Empty>{t("No students match the filters.", "Под фильтры никто не подходит.")}</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className={th}>{t("Student", "Ученик")}</th>
                  <th className={th}>E-mail</th>
                  <th className={th}>Telegram ID</th>
                  <th className={th}>{t("Exam", "Экзамен")}</th>
                  {isMaster && <th className={th}>{t("Teacher", "Учитель")}</th>}
                  {isMaster && <th className={th}>{t("Access until", "Доступ до")}</th>}
                  <th className={th}>{t("Last sign-in", "Вход")}</th>
                  <th className={`${th} text-right`}>{t("Invite", "Пригласить")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {shown.map((s) => {
                  const a = accessOf.get(s.id);
                  return (
                    <tr key={s.id} className="align-middle hover:bg-slate-50/60">
                      <td className={`${td} font-medium`}>
                        <Link to={`/students/${s.id}`} className="hover:text-brand">{s.full_name}</Link>
                      </td>
                      <td className={`${td} max-w-[11rem] truncate text-slate-600`} title={s.email ?? ""}>{s.email ?? <span className="text-slate-400">—</span>}</td>
                      <td className={`${td} whitespace-nowrap tabular-nums text-slate-600`}>{s.telegram_id ?? <span className="text-slate-400">—</span>}</td>
                      <td className={`${td} whitespace-nowrap`}>{s.exam_code ? examName[s.exam_code] ?? s.exam_code : "—"}</td>
                      {isMaster && <td className={`${td} whitespace-nowrap`}>{teacherName(s.teacher_id)}</td>}
                      {isMaster && <td className={td}>
                        {editing === s.id && a ? (
                          <AccessEditor row={a} onDone={() => setEditing(null)} />
                        ) : (
                          <div className="flex flex-col items-start gap-0.5">
                            <span className="flex items-center gap-1.5 whitespace-nowrap tabular-nums">
                              {fmtDate(a?.valid_until ?? null)}
                              {a && (
                                <button className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-brand"
                                  title={t("Change the access term", "Изменить срок доступа")} onClick={() => setEditing(s.id)}>
                                  <Pencil size={14} />
                                </button>
                              )}
                            </span>
                            {a && <AccessBadge a={a} />}
                            {a && <BotDate a={a} />}
                          </div>
                        )}
                      </td>}
                      <td className={`${td} whitespace-nowrap tabular-nums text-slate-600`}>
                        {a?.last_login_at ? fmtDate(a.last_login_at) : <span className="text-slate-400">{t("never", "не входил")}</span>}
                      </td>
                      <td className={`${td} text-right`}>
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          <button className={actBtn("brand", "sm")} onClick={() => invite.mutate(s.id)}
                            title={a?.last_login_at ? t("A new sign-in link to send yourself", "Новая ссылка для входа — отправить самому")
                              : t("An invite link to send yourself", "Ссылка-приглашение — отправить самому")}>
                            <Link2 size={14} />{t("link", "ссылка")}
                          </button>
                          {a?.bot && (
                            <button className={actBtn("brand", "sm")} disabled={inviteBot.isPending}
                              onClick={() => inviteBot.mutate(s.id)}
                              title={a.last_login_at ? t("The bot sends a new sign-in link", "Бот пришлёт новую ссылку для входа")
                                : t("The bot sends the invite", "Бот пришлёт приглашение")}>
                              <Send size={14} />{t("bot", "в бот")}
                            </button>
                          )}
                        </div>
                        {a?.bot_invite && <div className="mt-0.5"><BotInviteStatus i={a.bot_invite} /></div>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {isMaster && <OpenAccessCard />}
      {isMaster && <AutomationCard />}
    </div>
  );
}

/** Exams open to every student whatever the payment (IELTS by default since 05.12.2026). */
function OpenAccessCard() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["access-settings"], queryFn: () => api<{ open: string[] }>("/access/settings") });
  const save = useMutation({
    mutationFn: (open: string[]) => api("/access/settings", { method: "PUT", json: { open } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["access-settings"] });
      qc.invalidateQueries({ queryKey: ["access"] });
    },
  });
  const open = q.data?.open ?? [];
  const ielts = open.includes("ielts");
  return (
    <Card title={t("Access without payment", "Доступ без оплаты")}>
      {/* full width under the table (moved from the side column, 07.12.2026) */}
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={ielts} disabled={!q.data || save.isPending}
          onChange={() => save.mutate(ielts ? open.filter((p) => p !== "ielts") : [...open, "ielts"])} />
        <span>
          {t("IELTS: access is open to all students", "IELTS: доступ открыт всем ученикам")}
          <span className="block text-xs text-slate-500">
            {t("No term and no payment. Untick it to bring back the “access until” term for IELTS students.",
              "Без срока и без оплаты. Снимите галочку, чтобы у учеников IELTS снова действовал срок «доступ до».")}
          </span>
        </span>
      </label>
    </Card>
  );
}

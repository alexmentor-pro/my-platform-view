import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { fmtDate, fmtDateTime } from "../lib/access";
import { api, errorText, type AuditRow, type Teacher, type TeacherSummary } from "../lib/api";
import { CopyButton } from "../lib/copy";
import { actBtn, Button, Card, Empty, ErrorLine, Field } from "../lib/ui";
import { trTable, useT } from "../lib/i18n";
import { TeacherGrants } from "./TeacherGrants";

const ACTIONS: Record<string, string> = trTable({
  login: ["signed in", "вошёл"],
  password_changed: ["changed the password", "сменил пароль"],
  "2fa_enabled": ["turned on 2FA", "включил 2FA"],
  "2fa_disabled": ["turned off 2FA", "отключил 2FA"],
  invite_accepted: ["accepted the invite", "принял приглашение"],
  teacher_created: ["added a teacher", "добавил учителя"],
  teacher_invited: ["gave a teacher a link", "выдал ссылку учителю"],
  teacher_activated: ["switched a teacher on", "включил учителя"],
  teacher_deactivated: ["switched a teacher off", "отключил учителя"],
  teacher_2fa_reset: ["reset a teacher's 2FA", "сбросил 2FA учителя"],
  student_created: ["added a student", "добавил ученика"],
  student_invited: ["gave a student a link", "выдал ссылку ученику"],
  student_reassigned: ["handed a student over", "передал ученика"],
  recording_consent: ["changed recording consent", "изменил согласие на запись"],
  access_set: ["changed the access term", "изменил срок доступа"],
  group_reassigned: ["handed a group over", "передал группу"],
  group_deleted: ["deleted a group", "удалил группу"],
  course_copied: ["copied a course", "скопировал курс"],
  course_deleted: ["deleted a course", "удалил курс"],
  library_published: ["published to the library", "опубликовал в библиотеку"],
  library_removed: ["removed from the library", "убрал из библиотеки"],
  assigned: ["assigned a lesson", "назначил урок"],
  assignment_deleted: ["deleted an assignment", "удалил назначение"],
  slot_created: ["planned a lesson", "запланировал занятие"],
  slot_deleted: ["deleted a lesson", "удалил занятие"],
  slot_moved: ["moved a lesson", "перенёс занятие"],
  class_outcome: ["marked how a lesson went", "отметил, как прошло занятие"],
  teacher_grants: ["opened courses to a teacher", "открыл курсы учителю"],
  teacher_author: ["changed the right to make courses", "изменил право создавать курсы"],
  rate_set: ["set a rate", "задал ставку"],
  usd_rate: ["changed the dollar rate", "изменил курс доллара"],
  payout: ["marked a payout", "отметил выплату"],
  payout_undone: ["undid a payout", "отменил выплату"],
  payment_added: ["added a payment", "добавил оплату"],
  payment_deleted: ["deleted a payment", "удалил оплату"],
  opening_balance: ["set an opening balance", "задал начальный остаток"],
  always_paid: ["changed “lessons always count as paid”", "изменил «занятия всегда оплачены»"],
  homework_nudged: ["reminded of homework", "напомнил о домашке"],
  parent_report_sent: ["sent a report to parents", "отправил отчёт родителям"],
  parent_report_unsent: ["unmarked a report to parents", "снял отметку с отчёта родителям"],
  automation: ["changed automatic jobs", "изменил автоматические действия"],
  lesson_started: ["started a lesson", "начал урок"],
  recording_uploaded: ["uploaded a recording", "загрузил запись"],
  notes_published: ["published notes", "опубликовал конспект"],
  review_approved: ["approved a review", "одобрил проверку"],
  review_returned: ["sent work back for rework", "вернул работу на доработку"],
  legal_published: ["published a new version of a document", "опубликовал новую редакцию документа"],
  login_telegram: ["signed in through the bot", "вошёл через бота"],
  avatar_changed: ["changed the photo", "сменил фото"],
  access_open: ["changed access without payment", "изменил доступ без оплаты"],
  ai_limit_set: ["changed the AI limit", "изменил лимит AI"],
  botsync_auto: ["changed auto access from the bot", "изменил автосрок из бота"],
  consent_given: ["gave consent", "дал согласие"],
  parent_consent_given: ["parent gave consent", "родитель дал согласие"],
  parent_link_issued: ["gave a link for a parent", "выдал ссылку родителю"],
  lesson_ended: ["ended a lesson", "закончил урок"],
  lesson_resumed: ["continued a lesson", "продолжил урок"],
  material_created: ["added a material", "добавил материал"],
  material_updated: ["changed a material", "изменил материал"],
  material_deleted: ["deleted a material", "удалил материал"],
  student_archived: ["moved a student to the archive", "отправил ученика в архив"],
  student_restored: ["brought a student back from the archive", "вернул ученика из архива"],
  student_deleted: ["deleted a student", "удалил ученика"],
  student_signed_up: ["signed up", "зарегистрировался"],
  student_invited_bot: ["invited a student through the bot", "пригласил ученика через бота"],
  students_invited_bot: ["invited students through the bot", "пригласил учеников через бота"],
  vocab_list_assigned: ["gave a word list", "дал список слов"],
  vocab_settings_set: ["changed vocabulary settings", "изменил настройки словаря"],
  vocab_words_added: ["added words", "добавил слова"],
  vocab_word_fixed: ["fixed a translation", "исправил перевод"],
  vocab_word_removed: ["removed a word", "убрал слово"],
});

const OBJECTS: Record<string, string> = trTable({
  student: ["student", "ученик"], group: ["group", "группа"], course: ["course", "курс"],
  assignment: ["assignment", "назначение"], slot: ["lesson", "занятие"], user: ["user", "пользователь"],
  recording: ["recording", "запись"], review: ["work", "работа"], legal_doc: ["document version", "редакция"],
  material: ["material", "материал"], word_list: ["word list", "список слов"], vocab_word: ["word", "слово"], bot: ["bot", "бот"],
});

function AuditLog({ teachers }: { teachers: Teacher[] }) {
  const t = useT();
  const [who, setWho] = useState("");
  const log = useQuery({
    queryKey: ["audit", who],
    queryFn: () => api<AuditRow[]>(`/audit?limit=200${who ? `&user_id=${who}` : ""}`),
  });
  return (
    <Card title={t("Activity log", "Журнал действий")}
      actions={
        <select className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={who} onChange={(e) => setWho(e.target.value)}>
          <option value="">{t("everyone", "все")}</option>
          {teachers.map((tc) => <option key={tc.id} value={tc.id}>{tc.full_name}</option>)}
        </select>
      }>
      {!log.data?.length ? (
        <Empty>{t("No entries.", "Записей нет.")}</Empty>
      ) : (
        <div className="max-h-96 overflow-y-auto">
          <table className="w-full text-sm">
            <tbody className="divide-y divide-slate-100">
              {log.data.map((a) => (
                <tr key={a.id}>
                  <td className="whitespace-nowrap py-1 pr-3 tabular-nums text-slate-500">{fmtDateTime(a.at, false)}</td>
                  <td className="whitespace-nowrap py-1 pr-3">{a.user_name ?? "—"}</td>
                  <td className="py-1 text-slate-700">
                    {ACTIONS[a.action] ?? a.action}
                    {a.object_id !== null && <span className="text-slate-400"> · {OBJECTS[a.object_type] ?? a.object_type} #{a.object_id}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function Summary() {
  const t = useT();
  const s = useQuery({ queryKey: ["teachers-summary"], queryFn: () => api<TeacherSummary[]>("/teachers/summary") });
  return (
    <Card title={t("Last 30 days", "Сводка за 30 дней")}>
      {!s.data?.length ? (
        <Empty>{t("Loading…", "Загрузка…")}</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500">
              <tr>
                <th className="pb-2 font-medium">{t("Teacher", "Учитель")}</th>
                <th className="pb-2 text-right font-medium">{t("Students", "Учеников")}</th>
                <th className="pb-2 text-right font-medium">{t("Groups", "Групп")}</th>
                <th className="pb-2 text-right font-medium">{t("Live lessons", "Живых уроков")}</th>
                <th className="pb-2 text-right font-medium">{t("Homework set", "Задано ДЗ")}</th>
                <th className="pb-2 text-right font-medium">{t("Work handed in", "Сдано работ")}</th>
                <th className="pb-2 text-right font-medium">{t("Average %", "Средний %")}</th>
                <th className="pb-2 text-right font-medium">{t("Lessons this week", "Занятий на неделе")}</th>
                <th className="pb-2 text-right font-medium">{t("Last seen", "Был")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {s.data.map((tc) => (
                <tr key={tc.teacher_id} className={tc.is_active ? "" : "text-slate-400"}>
                  <td className="py-1.5">{tc.full_name}</td>
                  <td className="text-right">{tc.students}</td>
                  <td className="text-right">{tc.groups}</td>
                  <td className="text-right">{tc.lessons_30d}</td>
                  <td className="text-right">{tc.homework_30d}</td>
                  <td className="text-right">{tc.submitted_30d}</td>
                  <td className="text-right">{tc.avg_percent_30d ?? "—"}</td>
                  <td className="text-right">{tc.upcoming_7d}</td>
                  <td className="text-right text-slate-500">{tc.last_login_at ? fmtDate(tc.last_login_at) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export default function Teachers() {
  const t = useT();
  const qc = useQueryClient();
  const teachers = useQuery({ queryKey: ["teachers"], queryFn: () => api<Teacher[]>("/teachers") });
  const [form, setForm] = useState({ full_name: "", email: "" });
  const [link, setLink] = useState<{ name: string; url: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [grants, setGrants] = useState<Teacher | null>(null);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["teachers"] });
    qc.invalidateQueries({ queryKey: ["teachers-summary"] });
    qc.invalidateQueries({ queryKey: ["audit"] });
  };
  const showLink = (tc: Teacher) => tc.invite_url && setLink({ name: tc.full_name, url: tc.invite_url });

  const create = useMutation({
    mutationFn: () => api<Teacher>("/teachers", { method: "POST", json: form }),
    onSuccess: (tc) => {
      setForm({ full_name: "", email: "" });
      setError(null);
      showLink(tc);
      refresh();
    },
    onError: (e) => setError(errorText(e)),
  });
  const act = (p: Promise<Teacher>) => p.then((tc) => { showLink(tc); refresh(); }).catch((e) => setError(errorText(e)));

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  return (
    <div className="space-y-6">
      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="min-w-0 space-y-6">
          {link && (
            <Card title={`${t("Invite", "Приглашение")}: ${link.name}`}
              actions={<button className={actBtn("muted", "md")} onClick={() => setLink(null)}>{t("Close", "Закрыть")}</button>}>
              <div className="flex items-center gap-2">
                <code className="flex-1 truncate rounded bg-slate-100 px-2 py-1 text-xs">{link.url}</code>
                <CopyButton text={link.url} />
              </div>
              <p className="mt-2 text-xs text-slate-500">
                {t("With this link the teacher sets their own password. The link works once and is valid for 14 days.",
                  "По ссылке учитель сам задаст пароль. Ссылка срабатывает один раз и действует 14 дней.")}
              </p>
              <p className="mt-3 text-sm">{t("Send the one-page memo along with it:", "Вместе с ней отправьте памятку на одну страницу:")}</p>
              <div className="mt-1 flex items-center gap-2">
                <code className="flex-1 truncate rounded bg-slate-100 px-2 py-1 text-xs">{`${location.origin}/help/teacher`}</code>
                <CopyButton text={`${location.origin}/help/teacher`} />
              </div>
            </Card>
          )}
          {grants && <TeacherGrants teacher={grants} onClose={() => setGrants(null)} />}
          <Card title={t("Teachers", "Учителя")}>
            <ErrorLine text={error} />
            {!teachers.data?.length ? (
              <Empty>{t("Loading…", "Загрузка…")}</Empty>
            ) : (
              <div className="overflow-x-auto"><table className="w-full text-sm">
                <thead className="text-left text-slate-500">
                  <tr>
                    <th className="pb-2 font-medium">{t("Name", "Имя")}</th>
                    <th className="pb-2 font-medium">{t("Status", "Статус")}</th>
                    <th className="pb-2 text-right font-medium">{t("Students", "Учеников")}</th>
                    <th className="pb-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {teachers.data.map((tc) => (
                    <tr key={tc.id} className={tc.is_active ? "" : "text-slate-400"}>
                      <td className="py-2">
                        {tc.full_name}
                        <div className="text-xs text-slate-500">{tc.email}</div>
                        {tc.role === "teacher" && (
                          <button className="text-left text-xs text-brand underline" onClick={() => setGrants(tc)}>
                            {tc.can_author ? t("own courses and the whole library", "свои курсы и вся библиотека") : t(`courses: ${tc.courses ?? 0}, materials: ${tc.materials ?? 0}`, `курсов: ${tc.courses ?? 0}, материалов: ${tc.materials ?? 0}`)}
                          </button>
                        )}
                      </td>
                      <td className="py-2 text-xs">
                        {tc.role === "master" ? t("admin", "мастер") : !tc.is_active ? t("switched off", "отключён")
                          : !tc.has_password ? t("hasn't accepted the invite", "не принял приглашение") : t("active", "активен")}
                        {tc.totp_enabled && <span className="ml-1 rounded-full bg-emerald-50 px-1.5 text-emerald-700">2FA</span>}
                      </td>
                      <td className="py-2 text-right tabular-nums">{tc.students}</td>
                      <td className="py-2 text-right text-xs">
                        {tc.role === "teacher" && (
                          <span className="flex justify-end gap-3">
                            {tc.is_active && (
                              <button className={actBtn()} onClick={() => act(api(`/teachers/${tc.id}/invite`, { method: "POST" }))}>
                                {tc.has_password ? t("password reset link", "ссылка для сброса") : t("new link", "новая ссылка")}
                              </button>
                            )}
                            {tc.totp_enabled && (
                              <button className={actBtn("muted")}
                                onClick={() => confirm(t(`Reset 2FA for ${tc.full_name}?`, `Сбросить 2FA у ${tc.full_name}?`)) && act(api(`/teachers/${tc.id}`, { method: "PATCH", json: { reset_2fa: true } }))}>
                                {t("reset 2FA", "сбросить 2FA")}
                              </button>
                            )}
                            <button className={actBtn(tc.is_active ? "danger" : "brand")}
                              onClick={() =>
                                (!tc.is_active || confirm(t(`Switch off ${tc.full_name}? They won't be able to sign in. Hand their students over to another teacher first.`,
                                  `Отключить ${tc.full_name}? Учитель не сможет войти. Учеников стоит заранее передать другому учителю.`))) &&
                                act(api(`/teachers/${tc.id}`, { method: "PATCH", json: { is_active: !tc.is_active } }))}>
                              {tc.is_active ? t("switch off", "отключить") : t("switch on", "включить")}
                            </button>
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table></div>
            )}
          </Card>
        </div>
        <Card title={t("Invite a teacher", "Пригласить учителя")}>
          <form onSubmit={submit} className="space-y-3">
            <Field label={t("First and last name", "Имя и фамилия")} required value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
            <Field label={t("E-mail (will be the login)", "E-mail (будет логином)")} type="email" required value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })} />
            <Button type="submit" disabled={create.isPending} className="w-full">{t("Get an invite link", "Получить ссылку-приглашение")}</Button>
            <p className="text-xs text-slate-500">{t("The teacher opens the link, sets a password and signs in. Then open courses and materials to them: until then their lists are empty.", "Учитель откроет ссылку, задаст пароль и войдёт. После этого откройте ему курсы и материалы: до этого списки у него пустые.")}</p>
          </form>
        </Card>
      </div>
      <Summary />
      <AuditLog teachers={teachers.data ?? []} />
    </div>
  );
}

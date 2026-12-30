import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { fmtDate } from "../lib/access";
import { api, errorText, type HistoryRow, type Student, type Teacher } from "../lib/api";
import { useMe } from "../lib/auth";
import { CopyButton } from "../lib/copy";
import { firstName } from "../lib/names";
import { editionDate } from "../lib/legal";
import { Button, Card, Empty, ErrorLine, examName, Field, Select } from "../lib/ui";
import { useT } from "../lib/i18n";

function ProfileForm({ s }: { s: Student }) {
  const t = useT();
  const { data: me } = useMe();
  const isMaster = me?.role === "master";
  const qc = useQueryClient();
  const teachers = useQuery({ queryKey: ["teachers"], queryFn: () => api<Teacher[]>("/teachers"), enabled: isMaster });
  const init = () => ({
    full_name: s.full_name,
    call_name: s.call_name ?? "",
    gender: s.gender ?? "",
    email: s.email ?? "",
    exam_code: s.exam_code ?? "",
    telegram_id: s.telegram_id ? String(s.telegram_id) : "",
    call_url: s.call_url ?? "",
    recording_consent: s.recording_consent,
    exam_date: s.exam_date ?? "",
    teacher_id: String(s.teacher_id),
    notes: s.notes,
  });
  const [form, setForm] = useState(init);
  useEffect(() => setForm(init()), [s]); // eslint-disable-line react-hooks/exhaustive-deps
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const json: Record<string, unknown> = {
        full_name: form.full_name,
        call_name: form.call_name.trim(),
        gender: form.gender || null,
        email: form.email || null,
        exam_code: form.exam_code || null,
        telegram_id: form.telegram_id ? Number(form.telegram_id) : null,
        call_url: form.call_url || null,
        recording_consent: form.recording_consent,
        exam_date: form.exam_date || null,
        notes: form.notes,
      };
      if (isMaster && Number(form.teacher_id) !== s.teacher_id) {
        if (!confirm(t("Hand the student over to another teacher? They will leave the old teacher's groups; the history stays.",
          "Передать ученика другому учителю? Он выйдет из групп прежнего учителя, история сохранится."))) {
          throw new Error("cancelled");
        }
        json.teacher_id = Number(form.teacher_id);
      }
      return api<Student>(`/students/${s.id}`, { method: "PATCH", json });
    },
    onSuccess: (st) => {
      qc.setQueryData(["student", String(s.id)], st);
      qc.invalidateQueries({ queryKey: ["students"] });
      qc.invalidateQueries({ queryKey: ["student-history", String(s.id)] });
      setError(null);
      setMsg(t("Saved", "Сохранено"));
      setTimeout(() => setMsg(null), 2000);
    },
    onError: (e) => e.message !== "cancelled" && setError(errorText(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      <Field label={t("First and last name", "Имя и фамилия")} required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
      <Field label={t("How to address the student", "Как обращаться")} value={form.call_name} maxLength={60}
        placeholder={firstName(form.full_name) || t("first name", "имя")}
        title={t("Shown in the greeting. Empty — the first name is taken from the full name.",
          "Так платформа здоровается с учеником. Пусто — имя берётся из «Имя и фамилия».")}
        onChange={(e) => setForm({ ...form, call_name: e.target.value })} />
      <Select label={t("Feedback in Russian", "Обращение в фидбэке")} value={form.gender}
        onChange={(e) => setForm({ ...form, gender: e.target.value as typeof form.gender })}>
        <option value="">{t("not set: no gender shown", "не указано: без рода")}</option>
        <option value="f">{t("a girl: «ты сделала»", "девушка: «ты сделала»")}</option>
        <option value="m">{t("a boy: «ты сделал»", "юноша: «ты сделал»")}</option>
      </Select>
      <Field label="E-mail" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
      <div className="grid grid-cols-2 gap-3">
        <Select label={t("Exam", "Экзамен")} value={form.exam_code} onChange={(e) => setForm({ ...form, exam_code: e.target.value })}>
          <option value="ege">{examName.ege}</option>
          <option value="ielts">IELTS</option>
          <option value="">—</option>
        </Select>
        <Field label="Telegram ID" inputMode="numeric" pattern="[0-9]*" value={form.telegram_id}
          onChange={(e) => setForm({ ...form, telegram_id: e.target.value })} />
      </div>
      <Field label={t("Exam date — the student sees “N days to the exam”", "Дата экзамена — ученик видит «до экзамена N дней»")} type="date" value={form.exam_date}
        onChange={(e) => setForm({ ...form, exam_date: e.target.value })} />
      <Field label={t("Call room link (permanent)", "Ссылка на комнату звонка (постоянная)")} type="url" placeholder="https://telemost.yandex.ru/…"
        value={form.call_url} onChange={(e) => setForm({ ...form, call_url: e.target.value })} />
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={form.recording_consent}
          onChange={(e) => setForm({ ...form, recording_consent: e.target.checked })} />
        <span>
          {t("Has consent to lesson recording", "Есть согласие на запись уроков")}
          <span className="block text-xs text-slate-500">{t("For under-18s — a parent's written consent.", "Для несовершеннолетних — письменное согласие родителя.")}</span>
        </span>
      </label>
      {isMaster && (
        <Select label={t("Teacher", "Учитель")} value={form.teacher_id} onChange={(e) => setForm({ ...form, teacher_id: e.target.value })}>
          {teachers.data?.filter((x) => x.is_active).map((x) => <option key={x.id} value={x.id}>{x.full_name}</option>)}
        </Select>
      )}
      <label className="block text-sm">
        <span className="mb-1 block text-slate-600">{t("Notes (only teachers see them)", "Заметки (видят только учителя)")}</span>
        <textarea className="h-20 w-full rounded-lg border border-slate-300 px-3 py-2" value={form.notes}
          onChange={(e) => setForm({ ...form, notes: e.target.value })} />
      </label>
      <ErrorLine text={error} />
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={save.isPending}>{t("Save", "Сохранить")}</Button>
        {msg && <span className="text-sm text-emerald-700">{msg}</span>}
      </div>
    </form>
  );
}

interface ConsentRow {
  kind: "student" | "parent";
  version: string;
  given_by: string;
  recording: boolean;
  given_at: string;
  current: boolean; // still valid: no edition asking again was published after it
}

interface ConsentsOut {
  student_version: string;
  parent_version: string;
  items: ConsentRow[];
}

/** Consents to personal data processing: the student's own and the parent's (README 10.3). */
function ConsentsCard({ s }: { s: Student }) {
  const t = useT();
  const consents = useQuery({
    queryKey: ["consents", s.id],
    queryFn: () => api<ConsentsOut>(`/students/${s.id}/consents`),
  });
  const [link, setLink] = useState<{ url: string; expires_at: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const issue = useMutation({
    mutationFn: () => api<{ url: string; expires_at: string }>(`/students/${s.id}/parent-link`, { method: "POST" }),
    onSuccess: setLink,
    onError: (e) => setError(errorText(e)),
  });
  const items = consents.data?.items ?? [];
  const own = items.find((c) => c.kind === "student" && c.current);
  const parent = items.find((c) => c.kind === "parent" && c.current);
  // given to an earlier edition, but a new one asks again
  const oldOwn = !own && items.find((c) => c.kind === "student");
  const oldParent = !parent && items.find((c) => c.kind === "parent");
  const newEdition = (v: string | undefined) =>
    v ? t(`the new version of ${fmtDate(v.slice(0, 10))}`, `новой редакции от ${editionDate(v)}`) : t("the new version", "новой редакции");
  return (
    <Card title={t("Consents", "Согласия")}>
      <ul className="space-y-2 text-sm">
        <li>
          <span className="text-slate-500">{t("Student", "Ученик")}: </span>
          {own ? (
            t(`given ${fmtDate(own.given_at)}`, `дано ${fmtDate(own.given_at)}`)
          ) : oldOwn ? (
            <span className="text-amber-700">
              {t(`needed again for ${newEdition(consents.data?.student_version)} — we'll ask at the next sign-in`,
                `нужно заново для ${newEdition(consents.data?.student_version)} — попросим при следующем входе`)}
            </span>
          ) : (
            <span className="text-amber-700">{t("not yet — we'll ask at the first sign-in", "ещё нет — появится при первом входе")}</span>
          )}
        </li>
        <li>
          <span className="text-slate-500">{t("Parent", "Родитель")}: </span>
          {parent ? (
            <>
              {parent.given_by}, {fmtDate(parent.given_at)}
              <span className="block text-xs text-slate-500">
                {parent.recording ? t("including lesson recording", "в том числе на запись занятий") : t("without lesson recording", "без записи занятий")}
              </span>
            </>
          ) : oldParent ? (
            <span className="text-amber-700">
              {t(`missing for ${newEdition(consents.data?.parent_version)} (earlier: ${oldParent.given_by}, ${fmtDate(oldParent.given_at)}) — send the parent a new link`,
                `нет для ${newEdition(consents.data?.parent_version)} (прежнее: ${oldParent.given_by}, ${fmtDate(oldParent.given_at)}) — отправьте родителю новую ссылку`)}
            </span>
          ) : (
            <span className="text-amber-700">{t("none (needed if the student is under 18)", "нет (нужно, если ученику нет 18)")}</span>
          )}
        </li>
      </ul>
      {!s.archived && (
        <div className="mt-3 space-y-2">
          <button type="button" disabled={issue.isPending} onClick={() => issue.mutate()}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50">
            {parent ? t("New link for the parent", "Новая ссылка для родителя") : t("Link for the parent", "Ссылка для родителя")}
          </button>
          {link && (
            <div className="space-y-1 rounded-lg bg-slate-50 p-2 text-xs">
              <div className="break-all">{link.url}</div>
              <div className="flex items-center gap-2">
                <CopyButton text={link.url} />
                <span className="text-slate-500">{t(`valid until ${fmtDate(link.expires_at)}, works once`, `действует до ${fmtDate(link.expires_at)}, один раз`)}</span>
              </div>
            </div>
          )}
        </div>
      )}
      <ErrorLine text={error} />
    </Card>
  );
}

/** Archive (teacher or master) and permanent deletion (master, archived students only). */
function ArchiveCard({ s }: { s: Student }) {
  const t = useT();
  const { data: me } = useMe();
  const isMaster = me?.role === "master";
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const refresh = () => {
    for (const k of ["students", "access", "teachers", "groups", "schedule"]) qc.invalidateQueries({ queryKey: [k] });
  };
  const move = useMutation({
    mutationFn: (to: "archive" | "restore") => api<Student>(`/students/${s.id}/${to}`, { method: "POST" }),
    onSuccess: (st) => {
      qc.setQueryData(["student", String(s.id)], st);
      refresh();
      setError(null);
    },
    onError: (e) => setError(errorText(e)),
  });
  const erase = useMutation({
    mutationFn: () => api(`/students/${s.id}`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      qc.removeQueries({ queryKey: ["student", String(s.id)] });
      navigate("/students");
    },
    onError: (e) => setError(errorText(e)),
  });
  const archive = () => {
    if (
      confirm(
        t(
          `Move “${s.full_name}” to the archive?\n\n` +
            "• the student won't be able to sign in, and their sign-in links will stop working;\n" +
            "• they will leave their groups, and their future one-to-one lessons will be removed from the schedule;\n" +
            "• their work, reviews and stats stay.\n\nYou can bring them back at any time.",
          `Отправить «${s.full_name}» в архив?\n\n` +
            "• ученик не сможет войти, его ссылки входа перестанут работать;\n" +
            "• он выйдет из групп, его будущие индивидуальные занятия удалятся из расписания;\n" +
            "• работы, разборы и статистика сохранятся.\n\nВернуть можно в любой момент.",
        ),
      )
    )
      move.mutate("archive");
  };
  const remove = () => {
    const typed = prompt(
      t(
        `Delete “${s.full_name}” for good?\n\nThis erases the profile, access, assignments, answers, reviews, ` +
          "voice recordings and one-to-one lesson recordings, and their part in group lesson notes. It can't be undone.\n\n" +
          "To confirm, type the student's full name:",
        `Удалить «${s.full_name}» навсегда?\n\nСотрутся профиль, доступ, назначения, ответы, разборы, ` +
          "записи голоса и индивидуальные записи уроков, его часть в конспектах групповых уроков. Отменить нельзя.\n\n" +
          "Чтобы подтвердить, введите имя ученика полностью:",
      ),
    );
    if (typed === null) return;
    if (typed.trim() !== s.full_name.trim()) {
      setError(t("The name doesn't match — the student was not deleted", "Имя введено неверно — ученик не удалён"));
      return;
    }
    erase.mutate();
  };
  return (
    <Card title={t("Archive and deletion", "Архив и удаление")}>
      {s.archived ? (
        <div className="space-y-3 text-sm">
          <p className="text-slate-600">
            {t("The student is in the archive: they can't sign in and don't show up in school lists and stats. Their work and history are kept.",
              "Ученик в архиве: войти не может, в списках и статистике школы не показывается. Работы и история сохранены.")}
          </p>
          <div className="flex flex-wrap gap-3">
            <Button disabled={move.isPending} onClick={() => move.mutate("restore")}>{t("Bring back from the archive", "Вернуть из архива")}</Button>
            {isMaster && (
              <button type="button" disabled={erase.isPending} onClick={remove}
                className="rounded-lg border border-red-300 px-3 py-2 text-red-700 hover:bg-red-50">
                {t("Delete for good", "Удалить навсегда")}
              </button>
            )}
          </div>
          <p className="text-xs text-slate-500">
            {t("Once back, the student rejoins the groups they left. Check the access term and extend it if needed, and give them a new sign-in link.",
              "После возвращения ученик снова попадёт в группы, из которых вышел. Срок доступа проверьте и при необходимости продлите, ссылку для входа выдайте новую.")}
          </p>
        </div>
      ) : (
        <div className="space-y-3 text-sm">
          <p className="text-slate-600">
            {t("Finished their lessons or taking a break? Move them to the archive. You can delete a student for good only from the archive.",
              "Закончил заниматься или ушёл на перерыв — отправьте в архив. Удалить навсегда можно только из архива.")}
          </p>
          <button type="button" disabled={move.isPending} onClick={archive}
            className="rounded-lg border border-slate-300 px-3 py-2 hover:bg-slate-50">
            {t("Move to the archive", "Отправить в архив")}
          </button>
        </div>
      )}
      <ErrorLine text={error} />
    </Card>
  );
}

/** Student card. `extra` is filled by later stages (statistics, notes). */
export default function StudentPage({ extra }: { extra?: (s: Student) => ReactNode }) {
  const t = useT();
  const { id = "" } = useParams();
  const s = useQuery({ queryKey: ["student", id], queryFn: () => api<Student>(`/students/${id}`) });
  const history = useQuery({ queryKey: ["student-history", id], queryFn: () => api<HistoryRow[]>(`/students/${id}/history`) });
  if (s.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!s.data) return <Card><ErrorLine text={errorText(s.error)} /></Card>;
  const st = s.data;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/students" className="text-sm text-slate-500">← {t("Students", "Ученики")}</Link>
        <h1 className="text-xl font-semibold">{st.full_name}</h1>
        {st.archived && <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs text-slate-700">{t("archived", "в архиве")}</span>}
        {st.call_url && !st.archived && (
          <a href={st.call_url} target="_blank" rel="noreferrer" className="rounded-lg bg-brand px-3 py-1 text-sm text-white">
            {t("Call", "Позвонить")}
          </a>
        )}
      </div>
      {extra?.(st)}
      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <Card title={t("Profile", "Профиль")}><ProfileForm s={st} /></Card>
        <div className="space-y-6">
          <Card title={t("Teachers", "Учителя")}>
            <ul className="space-y-1 text-sm">
              {history.data?.map((h, i) => (
                <li key={i} className={h.to_at ? "text-slate-500" : "font-medium"}>
                  {h.teacher_name}: {fmtDate(h.from_at)} — {h.to_at ? fmtDate(h.to_at) : t("now", "сейчас")}
                </li>
              ))}
            </ul>
          </Card>
          <ConsentsCard s={st} />
          <ArchiveCard s={st} />
        </div>
      </div>
    </div>
  );
}

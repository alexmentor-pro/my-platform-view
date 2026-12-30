import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, errorText, type Group, type Student, type Teacher } from "../lib/api";
import { useMe } from "../lib/auth";
import { actBtn, Button, Card, Empty, ErrorLine, examName, Field, Select } from "../lib/ui";
import { useT } from "../lib/i18n";

function GroupSettings({ group, teachers, onDone }: { group: Group; teachers: Teacher[] | undefined; onDone: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [form, setForm] = useState({ name: group.name, call_url: group.call_url ?? "", teacher_id: String(group.teacher_id) });
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () => {
      const json: Record<string, unknown> = { name: form.name, call_url: form.call_url || null };
      if (teachers && Number(form.teacher_id) !== group.teacher_id) {
        if (!confirm(t("Hand the group over to another teacher, with its students? The history stays.", "Передать группу другому учителю вместе с учениками? История сохранится.")))
          throw new Error("cancelled");
        json.teacher_id = Number(form.teacher_id);
      }
      return api<Group>(`/groups/${group.id}`, { method: "PATCH", json });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["groups"] });
      qc.invalidateQueries({ queryKey: ["students"] });
      onDone();
    },
    onError: (e) => e.message !== "cancelled" && setError(errorText(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(`/groups/${group.id}`, { method: "DELETE" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["groups"] }),
    onError: (e) => setError(errorText(e)),
  });
  return (
    <div className="mb-3 space-y-3 rounded-lg bg-slate-50 p-3">
      <Field label={t("Name", "Название")} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
      <Field label={t("Call room link", "Ссылка на комнату звонка")} type="url" value={form.call_url}
        onChange={(e) => setForm({ ...form, call_url: e.target.value })} />
      {teachers && (
        <Select label={t("Teacher", "Учитель")} value={form.teacher_id} onChange={(e) => setForm({ ...form, teacher_id: e.target.value })}>
          {teachers.filter((x) => x.is_active).map((x) => <option key={x.id} value={x.id}>{x.full_name}</option>)}
        </Select>
      )}
      <ErrorLine text={error} />
      <div className="flex items-center gap-2">
        <Button className="!py-1.5" disabled={save.isPending} onClick={() => save.mutate()}>{t("Save", "Сохранить")}</Button>
        <button className={actBtn("muted", "md")} onClick={onDone}>{t("cancel", "отмена")}</button>
        <button className={`ml-auto ${actBtn("danger", "sm")}`}
          onClick={() => confirm(t(`Delete the group “${group.name}”? The students stay; lessons assigned to the group will be deleted.`,
            `Удалить группу «${group.name}»? Ученики останутся, назначенные группе уроки удалятся.`)) && remove.mutate()}>
          {t("delete group", "удалить группу")}
        </button>
      </div>
    </div>
  );
}

function GroupCard({ group, students, teachers }: { group: Group; students: Student[]; teachers?: Teacher[] }) {
  const t = useT();
  const qc = useQueryClient();
  const [pick, setPick] = useState("");
  const [edit, setEdit] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const byId = new Map(students.map((s) => [s.id, s]));
  const candidates = students.filter((s) => s.teacher_id === group.teacher_id && !group.member_ids.includes(s.id));

  const change = useMutation({
    mutationFn: ({ add, id }: { add: boolean; id: number }) =>
      add
        ? api<Group>(`/groups/${group.id}/members`, { method: "POST", json: { student_id: id } })
        : api<Group>(`/groups/${group.id}/members/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      setPick("");
      setError(null);
      qc.invalidateQueries({ queryKey: ["groups"] });
    },
    onError: (e) => setError(errorText(e)),
  });

  return (
    <Card
      title={group.name}
      actions={
        <span className="flex items-center gap-2">
          {teachers && <span className="text-xs text-slate-500">{teachers.find((x) => x.id === group.teacher_id)?.full_name}</span>}
          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">
            {group.exam_code ? examName[group.exam_code] ?? group.exam_code : t("no exam", "без экзамена")}
          </span>
          <Link to={`/groups/${group.id}/stats`} className="text-xs text-brand underline">{t("stats", "статистика")}</Link>
          <Link to={`/groups/${group.id}/season`} className="text-xs text-brand underline">{t("quiz season", "сезон квизов")}</Link>
          <button className={actBtn("brand", "sm")} onClick={() => setEdit(!edit)}>{t("settings", "настроить")}</button>
        </span>
      }
    >
      {edit && <GroupSettings group={group} teachers={teachers} onDone={() => setEdit(false)} />}
      {group.call_url && (
        <a href={group.call_url} target="_blank" rel="noreferrer" className="mb-3 inline-block text-sm text-brand underline">
          {t("Call the group", "Позвонить группе")}
        </a>
      )}
      {group.member_ids.length === 0 ? (
        <Empty>{t("Nobody in the group yet.", "В группе пока никого.")}</Empty>
      ) : (
        <ul className="mb-3 divide-y divide-slate-100 text-sm">
          {group.member_ids.map((id) => (
            <li key={id} className="flex items-center justify-between py-1.5">
              <Link to={`/students/${id}`} className="hover:text-brand">{byId.get(id)?.full_name ?? `#${id}`}</Link>
              <button className={actBtn("danger", "sm")}
                onClick={() => change.mutate({ add: false, id })}>
                {t("remove", "убрать")}
              </button>
            </li>
          ))}
        </ul>
      )}
      {candidates.length > 0 && (
        <div className="flex items-end gap-2">
          <div className="flex-1">
            <Select label={t("Add a student", "Добавить ученика")} value={pick} onChange={(e) => setPick(e.target.value)}>
              <option value="">{t("— choose —", "— выберите —")}</option>
              {candidates.map((s) => (
                <option key={s.id} value={s.id}>{s.full_name}</option>
              ))}
            </Select>
          </div>
          <Button disabled={!pick || change.isPending} onClick={() => change.mutate({ add: true, id: Number(pick) })}>
            {t("Add", "Добавить")}
          </Button>
        </div>
      )}
      <ErrorLine text={error} />
    </Card>
  );
}

export default function Groups() {
  const t = useT();
  const { data: me } = useMe();
  const isMaster = me?.role === "master";
  const teachers = useQuery({ queryKey: ["teachers"], queryFn: () => api<Teacher[]>("/teachers"), enabled: isMaster });
  const qc = useQueryClient();
  const groups = useQuery({ queryKey: ["groups"], queryFn: () => api<Group[]>("/groups") });
  const students = useQuery({ queryKey: ["students"], queryFn: () => api<Student[]>("/students") });
  const [form, setForm] = useState({ name: "", exam_code: "ege", call_url: "" });
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () =>
      api<Group>("/groups", {
        method: "POST",
        json: { name: form.name, exam_code: form.exam_code || null, call_url: form.call_url || null },
      }),
    onSuccess: () => {
      setForm({ ...form, name: "", call_url: "" });
      setError(null);
      qc.invalidateQueries({ queryKey: ["groups"] });
    },
    onError: (e) => setError(errorText(e)),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
      <div className="space-y-4">
        {groups.isLoading ? (
          <Empty>{t("Loading…", "Загрузка…")}</Empty>
        ) : !groups.data?.length ? (
          <Card><Empty>{t("No groups yet.", "Групп пока нет.")}</Empty></Card>
        ) : (
          groups.data.map((g) => <GroupCard key={g.id} group={g} students={students.data ?? []} teachers={isMaster ? teachers.data : undefined} />)
        )}
      </div>
      <Card title={t("New group", "Новая группа")}>
        <form onSubmit={submit} className="space-y-3">
          <Field label={t("Name", "Название")} required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <Select label={t("Exam", "Экзамен")} value={form.exam_code} onChange={(e) => setForm({ ...form, exam_code: e.target.value })}>
            <option value="ege">{examName.ege}</option>
            <option value="ielts">IELTS</option>
            <option value="">—</option>
          </Select>
          <Field label={t("Call room link", "Ссылка на комнату звонка")} type="url" placeholder="https://telemost.yandex.ru/…"
            value={form.call_url} onChange={(e) => setForm({ ...form, call_url: e.target.value })} />
          <ErrorLine text={error} />
          <Button type="submit" disabled={create.isPending} className="w-full">{t("Create", "Создать")}</Button>
        </form>
      </Card>
    </div>
  );
}

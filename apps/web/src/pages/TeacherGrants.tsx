import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, errorText, type Course, type Teacher } from "../lib/api";
import { useT } from "../lib/i18n";
import { actBtn, Button, Card, Empty, ErrorLine } from "../lib/ui";

interface Grants { course_ids: number[]; material_ids: number[] }
interface BankMaterial { id: number; title: string; topic: string | null; section: string }

/** Which courses and materials a teacher sees: the master ticks them (25.12.2026). */
export function TeacherGrants({ teacher, onClose }: { teacher: Teacher; onClose: () => void }) {
  const t = useT();
  const grants = useQuery({ queryKey: ["grants", teacher.id], queryFn: () => api<Grants>(`/teachers/${teacher.id}/grants`) });
  const courses = useQuery({ queryKey: ["courses"], queryFn: () => api<Course[]>("/courses") });
  const materials = useQuery({ queryKey: ["materials"], queryFn: () => api<BankMaterial[]>("/materials") });
  const error = grants.error ?? courses.error ?? materials.error;
  return (
    <Card title={`${t("Courses and materials", "Курсы и материалы")}: ${teacher.full_name}`}
      actions={<button className={actBtn("muted", "sm")} onClick={onClose}>{t("close", "закрыть")}</button>}>
      {error ? <ErrorLine text={errorText(error)} /> : !grants.data || !courses.data || !materials.data ? <Empty>{t("Loading…", "Загрузка…")}</Empty>
        : <Form key={teacher.id} teacher={teacher} start={grants.data} courses={courses.data} materials={materials.data} onClose={onClose} />}
    </Card>
  );
}

function Form({ teacher, start, courses, materials, onClose }: {
  teacher: Teacher; start: Grants; courses: Course[]; materials: BankMaterial[]; onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [g, setG] = useState(start);
  const [author, setAuthor] = useState(!!teacher.can_author);
  const save = useMutation({
    mutationFn: async () => {
      await api(`/teachers/${teacher.id}/grants`, { method: "PUT", json: g });
      if (author !== !!teacher.can_author) await api(`/teachers/${teacher.id}`, { method: "PATCH", json: { can_author: author } });
    },
    onSuccess: () => {
      for (const k of ["grants", "teachers"]) qc.invalidateQueries({ queryKey: [k] });
      onClose();
    },
  });
  const list = (key: keyof Grants, title: string, items: { id: number; name: string }[]) => {
    if (!items.length) return null;
    const all = items.length > 0 && items.every((x) => g[key].includes(x.id));
    return (
      <fieldset className="min-w-0">
        <legend className="mb-1 flex items-center gap-3 text-sm font-medium">{title}
          <button type="button" className="text-xs font-normal text-brand underline" onClick={() => {
            const ids = items.map((x) => x.id);
            setG({ ...g, [key]: all ? g[key].filter((x) => !ids.includes(x)) : [...new Set([...g[key], ...ids])] });
          }}>{all ? t("none", "снять все") : t("all", "выбрать все")}</button></legend>
        <div className="max-h-72 space-y-1 overflow-y-auto text-sm">
          {items.map((x) => (
            <label key={x.id} className="flex items-start gap-2">
              <input type="checkbox" className="mt-1" checked={g[key].includes(x.id)}
                onChange={(e) => setG({ ...g, [key]: e.target.checked ? [...g[key], x.id] : g[key].filter((i) => i !== x.id) })} />
              <span className="min-w-0">{x.name}</span>
            </label>
          ))}
        </div>
      </fieldset>
    );
  };
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <p className="text-sm text-slate-500">
        {t("The teacher sees only what is ticked: teaches from it and sets homework, but cannot change it. Homework already given stays after a course is unticked.",
          "Преподаватель видит только отмеченное: ведёт по нему уроки и задаёт домашку, но не может его менять. Если снять галочку, уже заданные домашки останутся.")}
      </p>
      <div className="grid gap-6 md:grid-cols-2">
        {list("course_ids", t("Courses", "Курсы"), courses.filter((c) => c.owner_id !== teacher.id).map((c) => ({ id: c.id, name: c.title })))}
        <div className="space-y-4">
          {list("material_ids", t("Materials", "Материалы"), materials.filter((m) => m.section !== "webinar_notes").map((m) => ({ id: m.id, name: m.topic || m.title })))}
          {list("material_ids", t("Webinar notes", "Конспекты вебинаров"), materials.filter((m) => m.section === "webinar_notes").map((m) => ({ id: m.id, name: m.topic || m.title })))}
        </div>
      </div>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={author} onChange={(e) => setAuthor(e.target.checked)} />
        <span>{t("May make courses of their own and copy the ones from the library", "Может создавать свои курсы и копировать курсы из библиотеки")}
          <span className="block text-xs text-slate-500">{t("Leave it off for a hired teacher: with it the whole library and all materials are open.", "Для наёмного преподавателя не включайте: с этой галочкой открыты вся библиотека и все материалы.")}</span></span>
      </label>
      {save.error && <ErrorLine text={errorText(save.error)} />}
      <Button type="submit" disabled={save.isPending}>{t("Save", "Сохранить")}</Button>
    </form>
  );
}

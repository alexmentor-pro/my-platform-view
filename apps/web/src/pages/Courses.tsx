import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, errorText, type Course, type Unit } from "../lib/api";
import { useMe } from "../lib/auth";
import { actBtn, Button, Card, Empty, ErrorLine, examName, Field, Select } from "../lib/ui";
import { plural, useT } from "../lib/i18n";

function useCopyCourse() {
  const qc = useQueryClient();
  const nav = useNavigate();
  return useMutation({
    mutationFn: (c: Course) => api<Course>(`/courses/${c.id}/copy`, { method: "POST", json: {} }),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ["courses"] });
      nav(`/courses/${c.id}`);
    },
  });
}

export function CourseList() {
  const t = useT();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const nav = useNavigate();
  const courses = useQuery({ queryKey: ["courses"], queryFn: () => api<Course[]>("/courses") });
  const [form, setForm] = useState({ title: "", exam_code: "ege", in_library: false });
  const [error, setError] = useState<string | null>(null);
  const copy = useCopyCourse();
  const create = useMutation({
    mutationFn: () => api<Course>("/courses", { method: "POST", json: { ...form, exam_code: form.exam_code || null } }),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ["courses"] });
      nav(`/courses/${c.id}`);
    },
    onError: (e) => setError(errorText(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate();
  };

  return (
    <div className={me?.can_author ? "grid gap-6 lg:grid-cols-[1fr_320px]" : ""}>
      <Card title={t("Courses", "Курсы")}>
        <ErrorLine text={copy.error ? errorText(copy.error) : null} />
        {courses.isLoading ? (
          <Empty>{t("Loading…", "Загрузка…")}</Empty>
        ) : !courses.data?.length ? (
          <Empty>{me?.can_author ? t("No courses yet.", "Курсов пока нет.") : t("The admin has not opened any courses to you yet.", "Мастер пока не открыл вам курсы.")}</Empty>
        ) : (
          <ul className="divide-y divide-slate-100">
            {courses.data.map((c) => (
              <li key={c.id} className="flex items-center justify-between py-2">
                <Link to={`/courses/${c.id}`} className="font-medium hover:text-brand">{c.title}</Link>
                <span className="flex items-center gap-2 text-xs">
                  {!c.editable && me?.can_author && (
                    <button className={actBtn()} disabled={copy.isPending}
                      onClick={() => confirm(t(`Copy “${c.title}” to your courses to edit it? The original stays in the library.`,
                        `Скопировать «${c.title}» к себе, чтобы править? Оригинал останется в библиотеке.`)) && copy.mutate(c)}>
                      {t("copy to my courses", "копировать себе")}
                    </button>
                  )}
                  {c.exam_code && <span className="rounded-full bg-slate-100 px-2 py-0.5">{examName[c.exam_code] ?? c.exam_code}</span>}
                  {c.in_library && <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-indigo-700">{t("library", "библиотека")}</span>}
                  {!c.editable && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-500">{t("view only", "только просмотр")}</span>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {me?.can_author && <Card title={t("New course", "Новый курс")}>
        <form onSubmit={submit} className="space-y-3">
          <Field label={t("Title", "Название")} required value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          <Select label={t("Exam", "Экзамен")} value={form.exam_code} onChange={(e) => setForm({ ...form, exam_code: e.target.value })}>
            <option value="ege">{examName.ege}</option>
            <option value="ielts">IELTS</option>
            <option value="">—</option>
          </Select>
          {me?.role === "master" && (
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={form.in_library} onChange={(e) => setForm({ ...form, in_library: e.target.checked })} />
              {t("Add to the shared library (teachers can see it but not change it)", "В общую библиотеку (учителя видят, но не меняют)")}
            </label>
          )}
          <ErrorLine text={error} />
          <Button type="submit" disabled={create.isPending} className="w-full">{t("Create", "Создать")}</Button>
        </form>
      </Card>}
    </div>
  );
}

/** Units under the heading of their section, in the order the sections first appear. */
function groupUnits(units: Unit[]): { section: string; units: Unit[] }[] {
  const out: { section: string; units: Unit[] }[] = [];
  for (const u of units) {
    const g = out.find((x) => x.section === u.section);
    if (g) g.units.push(u);
    else out.push({ section: u.section, units: [u] });
  }
  return out;
}

/** A section of a course, folded until opened. What is open is kept while the tab lives,
 *  so coming back from a lesson shows the same place. */
function Section({ id, title, units, onRename, children }: {
  id: string; title: string; units: number; onRename?: () => void; children: ReactNode;
}) {
  const t = useT();
  const key = `course.section.${id}`;
  const [open, setOpen] = useState(() => {
    try {
      return sessionStorage.getItem(key) === "1";
    } catch {
      return false; // storage blocked
    }
  });
  const toggle = () => {
    try {
      sessionStorage.setItem(key, open ? "0" : "1");
    } catch {
      /* storage blocked: folded again after a reload */
    }
    setOpen(!open);
  };
  return (
    <section className="space-y-4">
      <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
        <h2 className="min-w-0 flex-1">
          <button type="button" aria-expanded={open} onClick={toggle} className="flex w-full items-center gap-3 text-left text-lg font-semibold hover:text-brand">
            <span aria-hidden className={`text-sm text-slate-400 transition-transform ${open ? "rotate-90" : ""}`}>▶</span>
            <span className="min-w-0">{title}</span>
            <span className="ml-auto shrink-0 text-sm font-normal text-slate-500">{t(plural(units, "unit"), `тем: ${units}`)}</span>
          </button>
        </h2>
        {onRename && <button type="button" className={actBtn("muted", "sm")} onClick={onRename}>{t("rename", "переименовать")}</button>}
      </div>
      {open && <div className="space-y-6 sm:pl-4">{children}</div>}
    </section>
  );
}

export function CoursePage() {
  const t = useT();
  const { id } = useParams();
  const { data: me } = useMe();
  const copy = useCopyCourse();
  const qc = useQueryClient();
  const course = useQuery({ queryKey: ["course", id], queryFn: () => api<Course>(`/courses/${id}`) });
  const [unitTitle, setUnitTitle] = useState("");
  const [lessonTitle, setLessonTitle] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["course", id] });
  const run = (p: Promise<unknown>) => p.then(refresh).catch((e) => setError(errorText(e)));
  /** Ask for a new title and save it (course, unit or lesson: the same PATCH {title}). */
  const rename = (path: string, current: string) => {
    const title = window.prompt(t("New title", "Новое название"), current)?.trim();
    if (title && title !== current) run(api(path, { method: "PATCH", json: { title } }));
  };

  const c = course.data;
  if (course.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!c) return <Card><ErrorLine text={errorText(course.error)} /></Card>;

  /** Put units under a section heading; an empty name takes them out of it. */
  const setSection = (units: Unit[], current: string) => {
    const section = window.prompt(t("Section (e.g. Reading). Leave empty for no section.", "Раздел (например, Reading). Пусто — без раздела."), current)?.trim();
    if (section === undefined || section === current) return;
    run(Promise.all(units.map((u) => api(`/units/${u.id}`, { method: "PATCH", json: { section } }))));
  };
  const unitCard = (u: Unit) => (
    <Card key={u.id} title={u.title}
      actions={c.editable && (<div className="flex flex-col items-end gap-2 sm:flex-row sm:items-center">
        <button type="button" className={actBtn("muted", "sm")} onClick={() => rename(`/units/${u.id}`, u.title)}>
          {t("rename", "переименовать")}
        </button>
        <button type="button" className={actBtn("muted", "sm")} onClick={() => setSection([u], u.section)}>
          {t("section", "раздел")}
        </button>
        <button className={actBtn("danger", "sm")}
          onClick={() => confirm(t(`Delete the unit “${u.title}” with all its lessons?`, `Удалить тему «${u.title}» со всеми уроками?`)) && run(api(`/units/${u.id}`, { method: "DELETE" }))}>
          {t("delete unit", "удалить тему")}
        </button>
      </div>)}>
      <ol className="mb-3 space-y-1">
        {u.lessons.map((l, i) => (
          <li key={l.id}>
            <Link to={`/lessons/${l.id}`} className="hover:text-brand">{i + 1}. {l.title}</Link>
            {c.editable && (
              <button type="button" className="ml-2 text-xs text-slate-500 hover:text-brand"
                aria-label={t(`Rename “${l.title}”`, `Переименовать «${l.title}»`)}
                onClick={() => rename(`/lessons/${l.id}`, l.title)}>
                {t("rename", "переименовать")}
              </button>
            )}
            {l.imported && !l.reviewed && (
              <span className="ml-2 rounded-full bg-amber-50 px-2 py-0.5 text-xs text-amber-700">
                {t("import not checked", "импорт не проверен")}{l.flags ? ` · ${t(plural(l.flags, "note"), `${l.flags} замеч.`)}` : ""}
              </span>
            )}
          </li>
        ))}
        {!u.lessons.length && <li className="text-sm text-slate-500">{t("No lessons yet.", "Уроков пока нет.")}</li>}
      </ol>
      {c.editable && (
        <form className="flex gap-2" onSubmit={(e) => {
          e.preventDefault();
          const title = lessonTitle[u.id]?.trim();
          if (title) run(api(`/units/${u.id}/lessons`, { method: "POST", json: { title } }).then(() => setLessonTitle({ ...lessonTitle, [u.id]: "" })));
        }}>
          <input className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" placeholder={t("New lesson title", "Название нового урока")}
            value={lessonTitle[u.id] ?? ""} onChange={(e) => setLessonTitle({ ...lessonTitle, [u.id]: e.target.value })} />
          <Button type="submit" className="!py-1.5">{t("Add lesson", "Добавить урок")}</Button>
        </form>
      )}
    </Card>
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/courses" className="text-sm text-slate-500">← {t("Courses", "Курсы")}</Link>
        <h1 className="text-xl font-semibold">{c.title}</h1>
        {c.editable && (
          <button type="button" className={actBtn("muted", "sm")} onClick={() => rename(`/courses/${c.id}`, c.title)}>
            {t("rename", "переименовать")}
          </button>
        )}
        {c.in_library && <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">{t("library", "библиотека")}</span>}
        {!c.editable && me?.can_author && (
          <Button className="!py-1.5" disabled={copy.isPending} onClick={() => copy.mutate(c)}>
            {copy.isPending ? t("Copying…", "Копируем…") : t("Copy to my courses and edit", "Скопировать себе и править")}
          </Button>
        )}
        {me?.role === "master" && (
          <label className="flex items-center gap-2 text-sm text-slate-600">
            <input type="checkbox" checked={c.in_library}
              onChange={(e) => run(api(`/courses/${c.id}`, { method: "PATCH", json: { in_library: e.target.checked } }))} />
            {t("in the shared library", "в общей библиотеке")}
          </label>
        )}
        {c.editable && (
          <label className="ml-auto flex items-center gap-2 text-sm text-slate-600">
            {t("Course colour", "Цвет курса")}
            <input type="color" value={c.theme.accent ?? "#3b6fd6"}
              onChange={(e) => run(api(`/courses/${c.id}`, { method: "PATCH", json: { theme: { ...c.theme, accent: e.target.value } } }))} />
          </label>
        )}
      </div>
      <ErrorLine text={error ?? (copy.error ? errorText(copy.error) : null)} />
      {!c.editable && (
        <p className="text-sm text-slate-500">
          {!me?.can_author ? t("The admin opened this course to you: teach from it and set homework. Changes made by the admin come through by themselves.",
            "Этот курс открыл вам мастер: ведите по нему уроки и задавайте домашку. Его правки подтянутся сами.") : t("A course from the shared library: you can assign it to students as it is (the admin's updates come through by themselves) or copy it to your courses and change it.",
            "Курс из общей библиотеки: его можно назначать ученикам как есть (обновления мастера подтянутся сами) или скопировать себе и менять.")}
        </p>
      )}
      {!c.units?.length && <Card><Empty>{t("No units in this course yet.", "В курсе пока нет тем.")} {c.editable ? t("Add the first one below.", "Добавьте первую ниже.") : ""}</Empty></Card>}
      {groupUnits(c.units ?? []).map((g) => g.section ? (
        <Section key={g.section} id={`${c.id}:${g.section}`} title={g.section} units={g.units.length}
          onRename={c.editable ? () => setSection(g.units, g.section) : undefined}>
          {g.units.map(unitCard)}
        </Section>
      ) : g.units.map(unitCard))}
      {c.editable && (
        <form className="flex gap-2" onSubmit={(e) => {
          e.preventDefault();
          if (unitTitle.trim()) run(api(`/courses/${c.id}/units`, { method: "POST", json: { title: unitTitle } }).then(() => setUnitTitle("")));
        }}>
          <input className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm" placeholder={t("New unit (e.g. Unit 1. Travel)", "Новая тема (например, Unit 1. Travel)")}
            value={unitTitle} onChange={(e) => setUnitTitle(e.target.value)} />
          <Button type="submit">{t("Add unit", "Добавить тему")}</Button>
        </form>
      )}
    </div>
  );
}

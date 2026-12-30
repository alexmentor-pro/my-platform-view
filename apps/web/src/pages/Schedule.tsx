import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { fmtDateTime } from "../lib/access";
import { api, errorText, type Course, type Group, type Slot, type SlotHomework, type Student } from "../lib/api";
import { useMe } from "../lib/auth";
import { actBtn, Button, Card, Empty, ErrorLine, Field, Select } from "../lib/ui";
import { locale, plural, ruPlural, serverText, useT } from "../lib/i18n";
import { addDays, msk, mskAt, mskDay, TZ, weekdayOf } from "../lib/time";
import { outcomeName } from "./Pay";

/** "Начать урок": opens the call room in a new tab and the live panel here. */
export function useStartSlot() {
  const nav = useNavigate();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (slot: Slot) => {
      // Open the tab synchronously (popup blockers), then point it at the room.
      const tab = slot.call_url ? window.open("about:blank", "_blank") : null;
      return api<{ assignment_id: number | null; call_url: string | null }>(`/schedule/${slot.id}/start`, {
        method: "POST",
      }).then((r) => ({ r, tab }));
    },
    onSuccess: ({ r, tab }) => {
      if (tab && r.call_url) tab.location.href = r.call_url;
      qc.invalidateQueries({ queryKey: ["schedule"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      if (r.assignment_id) nav(`/live/${r.assignment_id}`);
    },
  });
}

/** Course → lesson picker for one class: lessons are tied to single classes, not to the series. */
function LessonPicker({ slot, onDone, adding = false }: { slot: Slot; onDone: () => void; adding?: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const courses = useQuery({ queryKey: ["courses"], queryFn: () => api<Course[]>("/courses") });
  const [courseId, setCourseId] = useState(() => {
    try {
      return localStorage.getItem("schedule.course") ?? "";
    } catch {
      return "";
    }
  });
  const course = useQuery({
    queryKey: ["course", courseId],
    queryFn: () => api<Course>(`/courses/${courseId}`),
    enabled: !!courseId,
  });
  const save = useMutation({
    // «+ ещё урок» (13.12.2026): one more lesson after the ones the class already has
    // «весь юнит» (25.12.2026): all its lessons at once; the server puts them in order
    mutationFn: ({ lessonId, unitId }: { lessonId?: number | null; unitId?: number }) =>
      unitId ? api<Slot>(`/schedule/${slot.id}/unit`, { method: "POST", json: { unit_id: unitId, add: adding } })
      : api<Slot>(`/schedule/${slot.id}`, {
        method: "PATCH",
        json: adding
          ? { extra_lesson_ids: [...(slot.extra_lessons ?? []).map((x) => x.id), lessonId] }
          : { lesson_id: lessonId },
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedule"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone();
    },
  });
  const pickCourse = (v: string) => {
    setCourseId(v);
    try {
      localStorage.setItem("schedule.course", v);
    } catch {
      /* private mode */
    }
  };
  return (
    <div className="flex w-full flex-wrap items-center gap-2 pb-1 pt-1 text-xs">
      <select className="rounded-md border border-slate-300 px-2 py-1" value={courseId} onChange={(e) => pickCourse(e.target.value)}
        aria-label={t("Course", "Курс")}>
        <option value="">{t("— course —", "— курс —")}</option>
        {courses.data?.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
      </select>
      {courseId && (
        <select className="max-w-full rounded-md border border-slate-300 px-2 py-1" value={slot.lesson_id ?? ""} autoFocus
          aria-label={t("Lesson", "Урок")} disabled={save.isPending}
          onChange={(e) => {
            const v = e.target.value;
            if (v.startsWith("unit-")) save.mutate({ unitId: Number(v.slice(5)) });
            else if (v) save.mutate({ lessonId: Number(v) });
          }}>
          <option value="">{adding ? t("— one more lesson or a whole unit —", "— ещё урок или весь юнит —") : t("— lesson or a whole unit —", "— урок или весь юнит —")}</option>
          {course.data?.units?.map((u) => {
            const lessons = u.lessons.filter((l) => !adding || (l.id !== slot.lesson_id && !slot.extra_lessons?.some((x) => x.id === l.id)));
            return (
              <optgroup key={u.id} label={u.section ? `${u.section} · ${u.title}` : u.title}>
                {lessons.length > 1 && (
                  <option value={`unit-${u.id}`}>
                    ★ {lessons.length < u.lessons.length ? t("The rest of the unit", "Весь остальной юнит") : t("The whole unit", "Весь юнит целиком")}
                  </option>
                )}
                {lessons.map((l) => <option key={l.id} value={l.id}>{l.title}{l.homework_id ? t(" + homework", " + ДЗ") : ""}</option>)}
              </optgroup>
            );
          })}
        </select>
      )}
      {slot.lesson_id && !adding && (
        <button className={actBtn("danger")} disabled={save.isPending} onClick={() => save.mutate({ lessonId: null })}>{t("remove lesson", "убрать урок")}</button>
      )}
      <button className={actBtn("muted")} onClick={onDone}>{t("cancel", "отмена")}</button>
      {save.error && <ErrorLine text={errorText(save.error)} />}
    </div>
  );
}

/** «перенести» (25.12.2026): another day and time for this one class; the rest of its series stays.
 *  Moscow time, like everywhere on the schedule. */
function SlotMove({ slot, onDone, onMoved }: { slot: Slot; onDone: () => void; onMoved: (day: string) => void }) {
  const t = useT();
  const qc = useQueryClient();
  const [day, setDay] = useState(mskDay(slot.starts_at));
  const [time, setTime] = useState(msk(slot.starts_at).toISOString().slice(11, 16));
  const at = day && time ? mskAt(day, time) : null;
  const same = at?.getTime() === new Date(slot.starts_at).getTime();
  const move = useMutation({
    mutationFn: (starts: Date) =>
      api<Slot>(`/schedule/${slot.id}`, { method: "PATCH", json: { starts_at: starts.toISOString() } }),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: ["schedule"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      onDone();
      onMoved(mskDay(s.starts_at));
    },
  });
  const input = "rounded-md border border-slate-300 bg-white px-2 py-1";
  return (
    <form className="flex w-full flex-wrap items-center gap-2 pb-1 pt-1 text-xs" onSubmit={(e) => { e.preventDefault(); if (at && !same) move.mutate(at); }}
      onKeyDown={(e) => e.key === "Escape" && onDone()}>
      <span className="text-slate-600">{t("Move to", "Перенести на")}</span>
      <input type="date" required autoFocus className={input} aria-label={t("New date", "Новая дата")} value={day} onChange={(e) => setDay(e.target.value)} />
      <input type="time" required className={input} aria-label={t("New time", "Новое время")} value={time} onChange={(e) => setTime(e.target.value)} />
      <span className="text-slate-500">{t("Moscow time", "по Москве")}</span>
      <button type="submit" className="rounded-lg bg-brand px-3 py-1 font-medium text-white disabled:opacity-50" disabled={!at || same || move.isPending}>
        {t("Move", "Перенести")}
      </button>
      <button type="button" className={actBtn("muted")} onClick={onDone}>{t("cancel", "отмена")}</button>
      {slot.series && <span className="w-full text-slate-500">{t("Only this class moves, the other weeks stay as they are.", "Переносится только это занятие, остальные недели не меняются.")}</span>}
      {move.error && <ErrorLine text={errorText(move.error)} />}
    </form>
  );
}

/** How the class went (25.12.2026): For a group — who was there. */
function SlotOutcome({ slot, onDone }: { slot: Slot; onDone: () => void }) {
  const t = useT();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const groups = useQuery({ queryKey: ["groups"], queryFn: () => api<Group[]>("/groups"), enabled: !!slot.group_id });
  const students = useQuery({ queryKey: ["students"], queryFn: () => api<Student[]>("/students"), enabled: !!slot.group_id });
  const ids = groups.data?.find((g) => g.id === slot.group_id)?.member_ids ?? [];
  const members = (students.data ?? []).filter((s) => ids.includes(s.id));
  const [absent, setAbsent] = useState<number[] | null>(null);
  const away = absent ?? (slot.attendees ? members.filter((m) => !slot.attendees!.includes(m.id)).map((m) => m.id) : []);
  const save = useMutation({
    mutationFn: (outcome: "held" | "no_show" | "cancelled") =>
      api<Slot>(`/schedule/${slot.id}/outcome`, { method: "PUT", json: {
        outcome, ...(slot.group_id && outcome === "held" && members.length ? { attendees: members.filter((m) => !away.includes(m.id)).map((m) => m.id) } : {}),
      } }),
    onSuccess: () => {
      for (const k of ["schedule", "dashboard", "pay"]) qc.invalidateQueries({ queryKey: [k] });
      onDone();
    },
  });
  const past = mskDay(slot.starts_at) <= mskDay();
  return (
    <div className="flex w-full flex-wrap items-center gap-2 pb-1 pt-1 text-xs">
      {past && members.length > 0 && (
        <span className="flex w-full flex-wrap items-center gap-x-3 gap-y-1">
          <span className="text-slate-600">{t("Who was there:", "Кто был:")}</span>
          {members.map((m) => (
            <label key={m.id} className="flex items-center gap-1">
              <input type="checkbox" checked={!away.includes(m.id)} onChange={(e) => setAbsent(e.target.checked ? away.filter((x) => x !== m.id) : [...away, m.id])} />
              {m.full_name}
            </label>
          ))}
        </span>
      )}
      {past && <button className="rounded-lg bg-brand px-3 py-1 font-medium text-white disabled:opacity-50" disabled={save.isPending || (!!slot.group_id && (!groups.data || !students.data))} onClick={() => save.mutate("held")}>{t("Held", "Проведено")}</button>}
      {past && <button className={actBtn("muted")} disabled={save.isPending} onClick={() => save.mutate("no_show")}>{t("Didn't come", "Не пришёл")}</button>}
      <button className={actBtn("muted")} disabled={save.isPending}
        onClick={() => confirm(t("Cancel this class? It leaves the students' schedule.", "Отменить это занятие? Оно уйдёт из расписания ученика.")) && save.mutate("cancelled")}>{t("Cancelled", "Отменено")}</button>
      <button className={actBtn("muted")} onClick={onDone}>{t("close", "закрыть")}</button>
      {me?.role === "master" && <span className="w-full text-slate-500">{t("Only a held class counts for the student's payment and the teacher's pay.", "В оплату ученика и выплату преподавателю идёт только проведённое занятие.")}</span>}
      {save.error && <ErrorLine text={errorText(save.error)} />}
    </div>
  );
}

/** Deleting a class (30.12.2026): one «OK» used to wipe out the whole series. Now two buttons say what
 *  each of them deletes. */
function SlotDelete({ slot, onDone }: { slot: Slot; onDone: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const next = useQuery({
    queryKey: ["schedule", "following", slot.id],
    queryFn: () => api<{ count: number; last: string; with_lesson: number }>(`/schedule/${slot.id}/following`),
    enabled: !!slot.series,
    staleTime: 0,
  });
  const remove = useMutation({
    mutationFn: (following: boolean) => api(`/schedule/${slot.id}?following=${following}`, { method: "DELETE" }),
    onSuccess: () => {
      onDone();
      for (const k of ["schedule", "dashboard"]) qc.invalidateQueries({ queryKey: [k] });
    },
  });
  const n = next.data?.count ?? 1;
  const busy = remove.isPending || (!!slot.series && next.isPending);
  const last = next.data && new Date(next.data.last).toLocaleDateString(locale(), { day: "numeric", month: "long", timeZone: TZ });
  return (
    <div className="flex w-full flex-wrap items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-xs" role="group" aria-label={t("Delete the class", "Удалить занятие")}>
      <span className="w-full font-medium text-slate-800">
        {t("Delete the class", "Удалить занятие")} {fmtDateTime(slot.starts_at)}, {serverText(slot.target)}?
      </span>
      <button type="button" className="rounded-lg bg-red-700 px-2.5 py-1 text-[0.9rem] font-medium text-white hover:bg-red-800 disabled:opacity-50" disabled={busy} onClick={() => remove.mutate(false)}>
        {n > 1 ? t("Only this class", "Только это занятие") : t("Delete", "Удалить")}
      </button>
      {n > 1 && (
        <button type="button" className={`${actBtn("danger", "sm")} whitespace-normal! text-left`} disabled={busy} onClick={() => remove.mutate(true)}>
          {t(`This and all the following: ${n} classes, up to ${last}`, `Это и все следующие: ${ruPlural(n, "занятие", "занятия", "занятий")}, по ${last}`)}
        </button>
      )}
      <button type="button" className={actBtn("muted", "sm")} onClick={onDone}>{t("don't delete", "не удалять")}</button>
      {n > 1 && !!next.data?.with_lesson && (
        <span className="w-full text-slate-600">
          {t(`With a lesson already attached: ${next.data.with_lesson} of ${n}.`, `Из них с уже назначенными уроками: ${next.data.with_lesson} из ${n}.`)}
        </span>
      )}
      {!slot.ended && (
        <span className="w-full text-slate-600">
          {t("If the class was only called off, you can keep it in the history: “how it went” → “Cancelled”.", "Если урок просто отменился, его можно оставить в истории: «как прошло» → «Отменено».")}
        </span>
      )}
      {(remove.error || next.error) && <ErrorLine text={errorText(remove.error ?? next.error)} />}
    </div>
  );
}

export function SlotRow({ s, showTeacher, canDelete, onMoved, canBind }: {
  s: Slot; showTeacher?: boolean; canDelete?: boolean; onMoved?: (day: string) => void; canBind?: boolean;
}) {
  const t = useT();
  const { data: me } = useMe();
  const start = useStartSlot();
  const [picking, setPicking] = useState<false | "main" | "extra">(false);
  const [moving, setMoving] = useState(false);
  const [allShown, setAllShown] = useState(false); // a whole unit is a long list
  const [marking, setMarking] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const qc = useQueryClient();
  const extras = s.extra_lessons ?? [];
  const dropExtra = useMutation({
    mutationFn: (id: number) =>
      api<Slot>(`/schedule/${s.id}`, { method: "PATCH", json: { extra_lesson_ids: extras.filter((x) => x.id !== id).map((x) => x.id) } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedule"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
  const end = useMutation({
    mutationFn: (on: boolean) => api<Slot>(`/schedule/${s.id}/end`, { method: "POST", json: { on } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["schedule"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
  const now = Date.now();
  const begins = new Date(s.starts_at).getTime();
  const soon = !s.ended && begins - now < 30 * 60_000 && begins + s.minutes * 60_000 > now;
  // a class is ended only by hand: once it has begun (or was started), offer «закончить»
  const canEnd = !s.ended && (!!s.assignment_id || begins <= now);
  return (
    <li className={`flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm ${soon ? "rounded-lg bg-brand/5 px-2" : ""} ${s.ended ? "opacity-60" : ""}`}>
      <span className="w-28 shrink-0 tabular-nums text-slate-600">{fmtDateTime(s.starts_at)}</span>
      <span className="min-w-0 grow basis-40 sm:basis-80">
        <span className="font-medium">{serverText(s.target)}</span>
        {s.title && <span className="text-slate-600"> · {s.title}</span>}
        <span className="block text-xs text-slate-500">
          {s.minutes} {t("min", "мин")}
          {s.lesson_title && (
            <>
              {" · "}
              <Link to={`/lessons/${s.lesson_id}`} className="underline">{s.lesson_title}</Link>
              {(allShown || extras.length <= 3 ? extras : extras.slice(0, 2)).map((x) => (
                <span key={x.id}>
                  {" + "}
                  <Link to={`/lessons/${x.id}`} className="underline">{x.title}</Link>
                  {canBind && (
                    <button className="ml-0.5 text-red-600 hover:text-red-800" disabled={dropExtra.isPending}
                      title={t("Remove this lesson from the class", "Убрать этот урок из занятия")} onClick={() => dropExtra.mutate(x.id)}>×</button>
                  )}
                </span>
              ))}
              {extras.length > 3 && (
                <>
                  {" "}
                  <button className={actBtn("muted")} aria-expanded={allShown} onClick={() => setAllShown(!allShown)}>
                    {allShown ? t("show less", "свернуть") : t(`+ ${extras.length - 2} more`, `+ ещё ${extras.length - 2}`)}
                  </button>
                </>
              )}
            </>
          )}
          {canBind && !picking && !s.locked && (
            <>
              {" · "}
              <button className={actBtn()} onClick={() => setPicking("main")}>
                {s.lesson_id ? t("change lesson", "сменить урок") : t("attach a lesson", "привязать урок")}
              </button>
              {s.lesson_id && extras.length < 20 && (
                <>
                  {" "}
                  <button className={actBtn()} onClick={() => setPicking("extra")}
                    title={t("Take one more lesson or a whole unit in the same class", "Пройти на этом занятии ещё один урок или целый юнит")}>
                    {t("+ lesson / unit", "+ урок / юнит")}
                  </button>
                </>
              )}
            </>
          )}
          {s.series && ` · ${t("weekly", "еженедельно")}`}
          {showTeacher && ` · ${s.teacher_name}`}
          {!s.call_url && ` · ${t("no call link", "нет ссылки на звонок")}`}
        </span>
      </span>
      <span className="flex flex-wrap items-center gap-2">
        {s.assignment_id ? (
          <Link to={`/live/${s.assignment_id}`} className="rounded-lg border border-brand px-3 py-1 text-xs text-brand">
            {t("Lesson panel", "Панель урока")}
          </Link>
        ) : null}
        {!s.locked && (s.call_url || s.lesson_id) && (
          // orange: an action tied to time (design 06.12.2026)
          <button className="rounded-lg bg-accent px-3 py-1 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
            disabled={start.isPending} onClick={() => start.mutate(s)}
            title={s.lesson_id ? t("Open the call and the live lesson", "Открыть звонок и живой урок") : t("Open the call", "Открыть звонок")}>
            {s.lesson_id ? t("Start lesson", "Начать урок") : t("Call", "Позвонить")}
          </button>
        )}
        {s.ended ? (
          <>
            <span className={`rounded-full px-2 py-0.5 text-xs ${s.outcome === "held" || !s.outcome ? "bg-emerald-50 text-emerald-800" : "bg-slate-200 text-slate-700"}`}>{outcomeName[s.outcome ?? "held"]}</span>
            {!!s.together && <span className="text-xs text-slate-500" title={s.auto ? t("Marked by itself: you were together in the live lesson", "Отмечено само: вы были вместе на живом уроке") : undefined}>{t(`together ${s.together} min`, `вместе ${s.together} мин`)}</span>}
            {s.locked && me?.role === "master" && <span className="text-xs text-slate-500">{t("paid out", "выплачено")}</span>}
            {!s.locked && <button className={actBtn("muted", "sm")} disabled={end.isPending} onClick={() => end.mutate(false)}
              title={t("Put the class back on the schedule and the home pages", "Вернуть занятие в расписание и на главные")}>
              {t("bring back", "вернуть")}
            </button>}
          </>
        ) : canEnd && (
          <button className={actBtn("muted", "sm")} disabled={end.isPending}
            onClick={() => confirm(t("End this class? It counts as held and leaves the home pages; on a live lesson the answers close.",
              "Закончить это занятие? Оно засчитается как проведённое и уйдёт с главных страниц; на живом уроке ответы закроются.")) && end.mutate(true)}>
            {t("end", "закончить")}
          </button>
        )}
        {!s.locked && (canEnd || onMoved) && (
          <button className={actBtn("muted", "sm")} aria-expanded={marking} onClick={() => setMarking(!marking)}
            title={t("Held, didn't come or cancelled; who was in the group", "Проведено, не пришёл или отменено; кто был в группе")}>
            {t("how it went", "как прошло")}
          </button>
        )}
        {onMoved && !s.ended && (
          <button className={actBtn("muted", "sm")} aria-expanded={moving} onClick={() => setMoving(!moving)}
            title={t("Move this class to another day or time", "Перенести это занятие на другой день или время")}>
            {t("move", "перенести")}
          </button>
        )}
        {canDelete && !s.locked && (
          <button className={actBtn("danger", "sm")} aria-expanded={deleting} onClick={() => setDeleting(!deleting)}>{t("delete", "удалить")}</button>
        )}
      </span>
      {!!s.homework?.length && <SlotHomeworkLine items={s.homework} />}
      {picking && <LessonPicker slot={s} adding={picking === "extra"} onDone={() => setPicking(false)} />}
      {marking && <SlotOutcome slot={s} onDone={() => setMarking(false)} />}
      {deleting && <SlotDelete slot={s} onDone={() => setDeleting(false)} />}
      {moving && onMoved && <SlotMove slot={s} onDone={() => setMoving(false)} onMoved={onMoved} />}
      {dropExtra.error && <ErrorLine text={errorText(dropExtra.error)} />}
      {start.error && <ErrorLine text={errorText(start.error)} />}
      {end.error && <ErrorLine text={errorText(end.error)} />}
    </li>
  );
}

/** «ДЗ к уроку»: the homework due by this class, who handed it in; a click opens the answers,
 *  ✎ moves the deadline, × deletes it (13.12.2026: a homework given twice by mistake). */
export function SlotHomeworkLine({ items }: { items: SlotHomework[] }) {
  const t = useT();
  return (
    <span className="flex w-full flex-wrap gap-1.5 text-xs">
      <span className="font-medium text-slate-600">{t("Homework for this class:", "ДЗ к уроку:")}</span>
      {items.map((h) => <HomeworkChip key={h.assignment_id} h={h} />)}
    </span>
  );
}

function HomeworkChip({ h }: { h: SlotHomework }) {
  const t = useT();
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["schedule"] });
    qc.invalidateQueries({ queryKey: ["dashboard"] });
  };
  const patch = useMutation({
    mutationFn: (day: string | null) =>
      api(`/assignments/${h.assignment_id}`, { method: "PATCH", json: { due_at: day ? mskAt(day, "23:59").toISOString() : null } }),
    onSuccess: () => {
      setEditing(false);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/assignments/${h.assignment_id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  const all = h.total > 0 && h.submitted >= h.total;
  const tone = all ? "bg-emerald-100 text-emerald-800" : h.submitted ? "bg-accent-50 text-accent-800" : "bg-slate-100 text-slate-700";
  const askDelete = () => {
    const warn = h.submitted
      ? t(` ${h.submitted} student(s) have already handed it in: their answers will be deleted too.`, ` Её уже сдали (${h.submitted}): их ответы тоже удалятся.`)
      : "";
    if (confirm(t(`Delete the homework «${h.lesson_title}»?`, `Удалить домашку «${h.lesson_title}»?`) + warn)) remove.mutate();
  };
  return (
    <span className={`inline-flex items-center gap-1 rounded-full py-0.5 pl-2 pr-1 ${tone} ${remove.isPending ? "opacity-50" : ""}`}>
      <Link to={`/live/${h.assignment_id}`} className="hover:underline" title={t("Open the students' answers", "Открыть ответы учеников")}>
        {h.lesson_title} · {t("handed in", "сдали")} {h.submitted}/{h.total}
        {!editing && (h.due_at ? ` · ${t("due", "до")} ${fmtDateTime(h.due_at, false)}` : ` · ${t("no deadline", "без срока")}`)}
      </Link>
      {editing ? (
        <>
          <input type="date" autoFocus aria-label={t("New deadline", "Новый срок")} disabled={patch.isPending}
            defaultValue={h.due_at ? mskDay(h.due_at) : ""} className="rounded border border-slate-300 bg-white px-1 text-xs text-slate-800"
            onChange={(e) => e.target.value && patch.mutate(e.target.value)}
            onKeyDown={(e) => e.key === "Escape" && setEditing(false)} />
          {h.due_at && (
            <button type="button" className="px-1 hover:underline" disabled={patch.isPending} onClick={() => patch.mutate(null)}>
              {t("no deadline", "без срока")}
            </button>
          )}
          <button type="button" className="px-1" onClick={() => setEditing(false)} aria-label={t("Cancel", "Отмена")}>↩</button>
        </>
      ) : (
        <button type="button" className="rounded-full px-1 hover:bg-white/70" onClick={() => setEditing(true)}
          title={t("Change the deadline", "Изменить срок")} aria-label={t("Change the deadline", "Изменить срок")}>✎</button>
      )}
      <button type="button" className="rounded-full px-1 text-red-700 hover:bg-white/70" disabled={remove.isPending} onClick={askDelete}
        title={t("Delete this homework", "Удалить эту домашку")} aria-label={t("Delete this homework", "Удалить эту домашку")}>×</button>
      {(patch.error || remove.error) && <span className="text-red-700">{errorText(patch.error ?? remove.error)}</span>}
    </span>
  );
}

function dayKey(iso: string) {
  const d = new Date(iso);
  return d.toLocaleDateString(locale(), { weekday: "long", day: "numeric", month: "long", timeZone: TZ });
}

/** The school year ends on 31 May: the next one from the Moscow day `d` ("YYYY-MM-DD"). */
export function endOfMay(d: string): string {
  const [y, m] = d.split("-").map(Number);
  return `${m! > 5 ? y! + 1 : y}-05-31`;
}

const DAYS = [
  { d: 1, en: "Mo", ru: "Пн" }, { d: 2, en: "Tu", ru: "Вт" }, { d: 3, en: "We", ru: "Ср" }, { d: 4, en: "Th", ru: "Чт" },
  { d: 5, en: "Fr", ru: "Пт" }, { d: 6, en: "Sa", ru: "Сб" }, { d: 0, en: "Su", ru: "Вс" },
];
const DAY_WORDS: [RegExp, number][] = [
  [/monday|понедельник/i, 1], [/tuesday|вторник/i, 2], [/wednesday|сред/i, 3], [/thursday|четверг/i, 4],
  [/friday|пятниц/i, 5], [/saturday|суббот/i, 6], [/sunday|воскресень/i, 0],
];
const SHORT = ["вс", "пн", "вт", "ср", "чт", "пт", "сб"];
const SHORT_EN = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/** Every class: the picked weekdays at `time`, from `from` to `until` (Moscow dates and time). */
export function occurrences(days: number[], time: string, from: string, until: string, now = Date.now()): Date[] {
  const [h] = time.split(":").map(Number);
  if (!days.length || Number.isNaN(h) || !from || !until) return [];
  const out: Date[] = [];
  for (let d = from, i = 0; d <= until && i < 400; d = addDays(d, 1), i++) {
    if (days.includes(weekdayOf(d))) {
      const at = mskAt(d, time);
      if (at.getTime() > now) out.push(at);
    }
  }
  return out;
}

interface Habit { days: number[]; time: string; minutes: string }

function habits(): Record<string, Habit> {
  try {
    return JSON.parse(localStorage.getItem("schedule.habits") ?? "{}") ?? {};
  } catch {
    return {};
  }
}

function NewSlot() {
  const t = useT();
  const qc = useQueryClient();
  const groups = useQuery({ queryKey: ["groups"], queryFn: () => api<Group[]>("/groups") });
  const students = useQuery({ queryKey: ["students"], queryFn: () => api<Student[]>("/students") });
  const today = mskDay(); // Moscow date
  const last = habits()["*"];
  const [form, setForm] = useState({
    target: "", weekly: true, days: [] as number[], time: last?.time ?? "19:30", minutes: last?.minutes ?? "90",
    from: today, until: endOfMay(today), date: today, title: "",
  });
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  // One choice of the group fills in the rest: its weekday (a group called «Monday»), or what
  // was used for it last time.
  const pickTarget = (target: string) => {
    const h = habits()[target];
    const name = target.startsWith("g:") ? groups.data?.find((g) => `g:${g.id}` === target)?.name ?? "" : "";
    const byName = DAY_WORDS.find(([re]) => re.test(name))?.[1];
    setForm((f) => ({
      ...f,
      target,
      days: h?.days ?? (byName !== undefined ? [byName] : f.days),
      time: h?.time ?? f.time,
      minutes: h?.minutes ?? f.minutes,
    }));
    setDone(null);
  };
  const toggleDay = (d: number) =>
    setForm((f) => ({ ...f, days: f.days.includes(d) ? f.days.filter((x) => x !== d) : [...f.days, d] }));

  const times = form.weekly
    ? occurrences(form.days, form.time, form.from, form.until)
    : occurrences([weekdayOf(form.date)], form.time, form.date, form.date);

  const create = useMutation({
    mutationFn: () => {
      const [kind, id] = form.target.split(":");
      return api<Slot[]>("/schedule", {
        method: "POST",
        json: {
          group_id: kind === "g" ? Number(id) : null,
          student_id: kind === "s" ? Number(id) : null,
          starts: times.map((x) => x.toISOString()),
          minutes: Number(form.minutes),
          title: form.title,
        },
      });
    },
    onSuccess: (slots) => {
      setError(null);
      setDone(t(`Lessons added: ${slots.length}. Attach lessons to them in the list on the left.`,
        `Добавлено занятий: ${slots.length}. Уроки к ним привязываются в списке слева.`));
      try {
        const h = habits();
        const habit = { days: form.days, time: form.time, minutes: form.minutes };
        localStorage.setItem("schedule.habits", JSON.stringify({ ...h, [form.target]: habit, "*": habit }));
      } catch {
        /* private mode */
      }
      setForm((f) => ({ ...f, title: "", target: "" })); // a second click would add the same classes again
      qc.invalidateQueries({ queryKey: ["schedule"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
    onError: (e) => setError(errorText(e)),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (times.length > 200) return setError(t("Too many lessons at once: 200 at most.", "Слишком много занятий за раз: не больше 200."));
    create.mutate();
  };
  const fmtDay = (day: string) => mskAt(day).toLocaleDateString(locale(), { day: "numeric", month: "long", timeZone: TZ });
  const daysText = [...form.days].sort((a, b) => ((a + 6) % 7) - ((b + 6) % 7)).map((d) => t(SHORT_EN[d], SHORT[d])).join(", ");

  return (
    <Card title={t("New lesson", "Новое занятие")}>
      <form onSubmit={submit} className="space-y-3">
        <Select label={t("Who with", "С кем")} required value={form.target} onChange={(e) => pickTarget(e.target.value)}>
          <option value="">{t("— choose —", "— выберите —")}</option>
          {!!groups.data?.length && (
            <optgroup label={t("Groups", "Группы")}>
              {groups.data.map((g) => <option key={g.id} value={`g:${g.id}`}>{g.name}</option>)}
            </optgroup>
          )}
          {!!students.data?.length && (
            <optgroup label={t("One-to-one", "Индивидуально")}>
              {students.data.map((s) => <option key={s.id} value={`s:${s.id}`}>{s.full_name}</option>)}
            </optgroup>
          )}
        </Select>
        <div className="inline-flex w-full rounded-lg border border-slate-300 p-0.5 text-sm" role="tablist">
          {[true, false].map((w) => (
            <button key={String(w)} type="button" role="tab" aria-selected={form.weekly === w}
              onClick={() => setForm({ ...form, weekly: w })}
              className={`flex-1 rounded-md px-3 py-1.5 ${form.weekly === w ? "bg-brand text-white" : "text-slate-600 hover:bg-slate-100"}`}>
              {w ? t("Every week", "Каждую неделю") : t("Once", "Один раз")}
            </button>
          ))}
        </div>
        {form.weekly ? (
          <div className="text-sm">
            <span className="mb-1 block text-slate-600">{t("Days", "Дни")}</span>
            <div className="flex gap-1">
              {DAYS.map(({ d, en, ru }) => (
                <button key={d} type="button" aria-pressed={form.days.includes(d)} onClick={() => toggleDay(d)}
                  className={`h-9 flex-1 rounded-lg border text-sm ${form.days.includes(d) ? "border-brand bg-brand text-white" : "border-slate-300 text-slate-600 hover:bg-slate-50"}`}>
                  {t(en, ru)}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <Field label={t("Date", "Дата")} type="date" required value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} />
        )}
        <div className="grid grid-cols-2 gap-3">
          <Field label={t("Time", "Время")} type="time" required value={form.time} onChange={(e) => setForm({ ...form, time: e.target.value })} />
          <Field label={t("Minutes", "Минут")} type="number" min={10} max={480} value={form.minutes}
            onChange={(e) => setForm({ ...form, minutes: e.target.value })} />
        </div>
        {form.weekly && (
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("From", "С")} type="date" required value={form.from} onChange={(e) => setForm({ ...form, from: e.target.value })} />
            <Field label={t("Until", "По")} type="date" required value={form.until} onChange={(e) => setForm({ ...form, until: e.target.value })} />
          </div>
        )}
        <Field label={t("Topic (optional)", "Тема (необязательно)")} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
        <p className="text-sm text-slate-600">
          {!form.target ? t("Choose a group or a student.", "Выберите группу или ученика.")
            : form.weekly && !form.days.length ? t("Tick the days of the week.", "Отметьте дни недели.")
            : !times.length ? t("No lessons fit these dates: check the dates and the time.", "В эти даты занятий не получается: проверьте даты и время.")
            : form.weekly ? t(`${plural(times.length, "lesson")}: ${daysText} at ${form.time}, from ${fmtDay(form.from)} to ${fmtDay(form.until)}.`,
              `${times.length} занятий: ${daysText} в ${form.time}, с ${fmtDay(form.from)} по ${fmtDay(form.until)}.`)
            : t(`One lesson: ${fmtDay(form.date)} at ${form.time}.`, `Одно занятие: ${fmtDay(form.date)} в ${form.time}.`)}
        </p>
        <ErrorLine text={error} />
        {done && <p className="text-sm text-emerald-700">{done}</p>}
        <Button type="submit" disabled={create.isPending || !form.target || !times.length} className="w-full">
          {times.length > 1 ? t(`Add ${times.length} lessons`, `Добавить ${times.length} занятий`) : t("Add", "Добавить")}
        </Button>
      </form>
    </Card>
  );
}

type View = "week" | "month";
const WEEKDAYS = [1, 2, 3, 4, 5, 6, 0];

/** Monday of the Moscow week of `day` ("YYYY-MM-DD"). */
function mondayOf(day: string): string {
  return addDays(day, -((weekdayOf(day) + 6) % 7));
}

/** Schedule (13.12.2026): a week or a month as a table Monday to Friday (Saturday and Sunday
 *  appear when something is on them), ◀ ▶ to go back to past weeks and months, a day opens as the
 *  detailed list below. Each class shows the homework due by it and who has handed it in. */
export default function Schedule() {
  const t = useT();
  const { data: me } = useMe();
  const today = mskDay();
  const [view, setView] = useState<View>("week");
  const [anchor, setAnchor] = useState(() => mondayOf(today)); // week: its Monday; month: "YYYY-MM-01"
  const [open, setOpen] = useState<string | null>(today);

  const monthStart = `${anchor.slice(0, 7)}-01`;
  const gridFrom = view === "week" ? anchor : mondayOf(monthStart);
  const monthEnd = (() => {
    const [y, m] = monthStart.split("-").map(Number);
    return addDays(`${m === 12 ? y! + 1 : y}-${String(m === 12 ? 1 : m! + 1).padStart(2, "0")}-01`, -1);
  })();
  const gridTo = view === "week" ? addDays(anchor, 6) : addDays(mondayOf(monthEnd), 6);
  const days: string[] = [];
  for (let d = gridFrom; d <= gridTo; d = addDays(d, 1)) days.push(d);
  const current = today >= gridFrom && today <= gridTo;

  const slots = useQuery({
    queryKey: ["schedule", gridFrom, gridTo, current],
    // the current period also brings earlier classes nobody has ended; a past one shows only itself
    queryFn: () => api<Slot[]>(`/schedule?start=${mskAt(gridFrom).toISOString()}&end=${mskAt(addDays(gridTo, 1)).toISOString()}${current ? "" : "&exact=true"}`),
  });

  // a moved class opens on its new day, on another week or month too
  const showDay = (d: string) => {
    if (d < gridFrom || d > gridTo) setAnchor(view === "week" ? mondayOf(d) : `${d.slice(0, 7)}-01`);
    setOpen(d);
  };

  const byDay = new Map<string, Slot[]>();
  const earlier: Slot[] = [];
  for (const s of slots.data ?? []) {
    const d = mskDay(s.starts_at);
    if (d < gridFrom) earlier.push(s);
    else byDay.set(d, [...(byDay.get(d) ?? []), s]);
  }
  const weekend = days.some((d) => [6, 0].includes(weekdayOf(d)) && byDay.has(d));
  const cols = WEEKDAYS.filter((w) => weekend || (w >= 1 && w <= 5));
  const rows: string[][] = [];
  for (let i = 0; i < days.length; i += 7) rows.push(days.slice(i, i + 7).filter((d) => cols.includes(weekdayOf(d))));

  const go = (dir: -1 | 1) => {
    if (view === "week") setAnchor(addDays(anchor, 7 * dir));
    else {
      const [y, m] = monthStart.split("-").map(Number);
      const n = m! - 1 + dir;
      setAnchor(`${y! + Math.floor(n / 12)}-${String(((n % 12) + 12) % 12 + 1).padStart(2, "0")}-01`);
    }
    setOpen(null);
  };
  const switchView = (v: View) => {
    setView(v);
    setAnchor(v === "week" ? mondayOf(open ?? today) : `${(open ?? today).slice(0, 7)}-01`);
  };
  const fmt = (d: string, o: Intl.DateTimeFormatOptions) => mskAt(d).toLocaleDateString(locale(), { ...o, timeZone: TZ });
  const label = view === "week"
    ? `${fmt(gridFrom, { day: "numeric", month: "short" })} – ${fmt(addDays(gridFrom, 6), { day: "numeric", month: "short", year: "numeric" })}`
    : fmt(monthStart, { month: "long", year: "numeric" });
  const clock = (iso: string) => new Date(iso).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", timeZone: TZ });
  const openList = open ? byDay.get(open) ?? [] : [];

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
      <Card title={t("Schedule", "Расписание")}
        actions={
          <div className="flex flex-wrap items-center gap-1.5 text-sm">
            <div className="inline-flex rounded-lg border border-slate-300 p-0.5" role="tablist">
              {(["week", "month"] as const).map((v) => (
                <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => switchView(v)}
                  className={`rounded-md px-2.5 py-1 ${view === v ? "bg-brand text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                  {v === "week" ? t("Week", "Неделя") : t("Month", "Месяц")}
                </button>
              ))}
            </div>
            <button type="button" className={actBtn("muted")} onClick={() => go(-1)} aria-label={t("Earlier", "Раньше")}>◀</button>
            <span className="min-w-36 text-center font-medium tabular-nums first-letter:uppercase">{label}</span>
            <button type="button" className={actBtn("muted")} onClick={() => go(1)} aria-label={t("Later", "Позже")}>▶</button>
            {!current && (
              <button type="button" className={actBtn()} onClick={() => { setAnchor(view === "week" ? mondayOf(today) : `${today.slice(0, 7)}-01`); setOpen(today); }}>
                {t("Today", "Сегодня")}
              </button>
            )}
          </div>
        }>
        {earlier.length > 0 && (
          <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3">
            <p className="text-sm font-medium text-amber-900">{t("Earlier classes not ended yet", "Прошедшие занятия, которые не закончены")}</p>
            <ul className="divide-y divide-amber-100">
              {earlier.map((s) => <SlotRow key={s.id} s={s} showTeacher={me?.role === "master"} canDelete onMoved={showDay} canBind />)}
            </ul>
          </div>
        )}
        {slots.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : (
          <div className="space-y-2">
            <div className="hidden gap-1.5 text-center text-xs font-medium uppercase tracking-wide text-slate-500 sm:grid"
              style={{ gridTemplateColumns: `repeat(${cols.length}, minmax(0, 1fr))` }}>
              {cols.map((w) => <span key={w}>{t(SHORT_EN[w], SHORT[w])}</span>)}
            </div>
            {rows.map((row, ri) => (
              <div key={ri} className="grid gap-1.5 sm:[grid-template-columns:var(--cols)]"
                style={{ ["--cols" as string]: `repeat(${cols.length}, minmax(0, 1fr))` }}>
                {row.map((d) => {
                  const list = byDay.get(d) ?? [];
                  const out = view === "month" && d.slice(0, 7) !== monthStart.slice(0, 7);
                  const isOpen = open === d;
                  return (
                    <button key={d} type="button" onClick={() => setOpen(isOpen ? null : d)} aria-expanded={isOpen}
                      className={`flex min-h-20 min-w-0 flex-col gap-1 rounded-lg border p-1.5 text-left text-xs transition sm:min-h-28 ${isOpen ? "border-brand ring-2 ring-brand/30" : "border-slate-200 hover:border-brand/40"} ${d === today ? "bg-brand/5" : "bg-white"} ${out ? "opacity-50" : ""}`}>
                      <span className={`flex items-baseline justify-between gap-1 ${d === today ? "font-semibold text-brand" : "text-slate-600"}`}>
                        <span><span className="sm:hidden">{t(SHORT_EN[weekdayOf(d)], SHORT[weekdayOf(d)])} </span>{fmt(d, { day: "numeric", month: view === "week" ? "short" : undefined })}</span>
                        {list.length > 0 && <span className="text-slate-400">{list.length}</span>}
                      </span>
                      {list.slice(0, view === "month" ? 3 : 8).map((s) => {
                        const hw = s.homework ?? [];
                        const done = hw.reduce((n, h) => n + h.submitted, 0);
                        const total = hw.reduce((n, h) => n + h.total, 0);
                        return (
                          <span key={s.id} className={`block truncate rounded px-1 py-0.5 ${s.ended ? "bg-slate-100 text-slate-500" : "bg-brand/10 text-ink"}`}>
                            <b className="tabular-nums">{clock(s.starts_at)}</b> {serverText(s.target)}
                            {view === "week" && s.lesson_title && (
                              <span className="block truncate text-slate-500">{[s.lesson_title, ...(s.extra_lessons ?? []).map((x) => x.title)].join(" + ")}</span>
                            )}
                            {hw.length > 0 && (
                              <span className={`block truncate ${total && done >= total ? "text-emerald-700" : "text-accent-800"}`}>
                                {t("HW", "ДЗ")} {done}/{total}
                              </span>
                            )}
                          </span>
                        );
                      })}
                      {list.length > (view === "month" ? 3 : 8) && <span className="text-slate-500">+{list.length - (view === "month" ? 3 : 8)}</span>}
                    </button>
                  );
                })}
              </div>
            ))}
            {!byDay.size && <Empty>{t("No lessons in this period.", "В этот период занятий нет.")}</Empty>}
          </div>
        )}
        {open && (
          <div className="mt-4 border-t border-slate-100 pt-3">
            <p className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">{dayKey(mskAt(open).toISOString())}</p>
            {openList.length ? (
              <ul className="divide-y divide-slate-100">
                {openList.map((s) => <SlotRow key={s.id} s={s} showTeacher={me?.role === "master"} canDelete onMoved={showDay} canBind />)}
              </ul>
            ) : <p className="text-sm text-slate-500">{t("No lessons this day.", "В этот день занятий нет.")}</p>}
          </div>
        )}
      </Card>
      <NewSlot />
    </div>
  );
}

// Teacher: a student's dictionary and progress, word lists, the group overview, the master's settings (stage 13).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { fmtDate } from "../lib/access";
import { api, errorText, type Group, type Student } from "../lib/api";
import { useMe } from "../lib/auth";
import { actBtn, Button, Card, Empty, ErrorLine, examName } from "../lib/ui";
import {
  byPractice,
  fmtDay,
  meaning,
  SOURCE,
  STATUS,
  vocabError,
  type VocabEntry,
  type VocabSummary,
  type WordList,
  type WordListDetail,
} from "../lib/vocab";
import { StageDots } from "./Vocab";
import { plural, tr, useT } from "../lib/i18n";

const err = (e: unknown) => vocabError(e) ?? errorText(e);

interface StudentVocabData {
  summary: VocabSummary;
  words: VocabEntry[];
  hard: VocabEntry[];
  sessions: { id: number; kind: string; status: string; created_at: string; finished_at: string | null; score: number | null; max_score: number | null; words: number }[];
}

function Tiles({ items }: { items: [number | string, string][] }) {
  return (
    <div className="grid grid-cols-3 gap-2 text-center sm:grid-cols-6">
      {items.map(([n, label]) => (
        <div key={label} className="rounded-lg bg-slate-50 p-2">
          <div className="text-xl font-semibold tabular-nums">{n}</div>
          <div className="text-xs text-slate-500">{label}</div>
        </div>
      ))}
    </div>
  );
}

function ListPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const t = useT();
  const lists = useQuery({ queryKey: ["word-lists"], queryFn: () => api<WordList[]>("/vocab/lists") });
  const groups = useMemo(() => {
    const g: Record<string, WordList[]> = {};
    for (const l of lists.data ?? []) {
      const k = l.in_library ? `${t("Library", "Библиотека")} · ${examName[l.exam_code ?? ""] ?? t("other", "другое")}` : t("My lists", "Мои списки");
      (g[k] ??= []).push(l);
    }
    return g;
  }, [lists.data, t]);
  return (
    <select className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm" value={value}
      onChange={(e) => onChange(e.target.value)}>
      <option value="">{t("— word list —", "— список слов —")}</option>
      {Object.entries(groups).map(([k, ls]) => (
        <optgroup key={k} label={k}>
          {ls.map((l) => <option key={l.id} value={l.id}>{l.title} ({l.count})</option>)}
        </optgroup>
      ))}
    </select>
  );
}

const pasteHint = () =>
  tr("One per line: word = translation | example\nperseverance = упорство\ntake for granted",
    "По одному на строке: слово = перевод | пример\nperseverance = упорство\ntake for granted");

/** Section on the student's page. */
export function StudentVocab({ id }: { id: number }) {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["student-vocab", id], queryFn: () => api<StudentVocabData>(`/students/${id}/vocab`) });
  const [text, setText] = useState("");
  const [listId, setListId] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["student-vocab", id] });
  const add = useMutation({
    mutationFn: () => api<{ added: number }>(`/students/${id}/vocab/words`, { method: "POST", json: { text } }),
    onSuccess: (r) => { setText(""); setMsg(t(`Words added: ${r.added}. New words come to the student a few at a time every day.`, `Добавлено слов: ${r.added}. Новые слова приходят ученику понемногу каждый день.`)); refresh(); },
  });
  const assign = useMutation({
    mutationFn: () => api<{ added: number }>(`/vocab/lists/${listId}/assign`, { method: "POST", json: { student_ids: [id] } }),
    onSuccess: (r) => { setMsg(t(`New words added from the list: ${r.added}.`, `Из списка добавлено новых слов: ${r.added}.`)); refresh(); },
  });
  const act = useMutation({
    mutationFn: ({ sw, action }: { sw: number; action: "known" | "reset" | "accept" | "delete" }) =>
      action === "delete"
        ? api(`/vocab/student-words/${sw}`, { method: "DELETE" })
        : api(`/vocab/student-words/${sw}`, { method: "PATCH", json: { action } }),
    onSuccess: refresh,
  });
  const d = q.data;
  const sorted = useMemo(() => [...(d?.words ?? [])].sort(byPractice), [d]);
  return (
    <Card title={t("Student's dictionary", "Словарь ученика")}>
      {q.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : !d ? <ErrorLine text={errorText(q.error)} /> : (
        <div className="space-y-5">
          <Tiles items={[
            [d.summary.total, t("words in all", "всего слов")],
            [d.summary.due, t("for today", "на сегодня")],
            [d.summary.overdue, t("overdue", "просрочено")],
            [d.summary.learning, t("learning", "учит")],
            [d.summary.learned, t("learned", "выучено")],
            [d.summary.streak, t("days in a row", "дней подряд")],
          ]} />
          <p className="text-xs text-slate-500">
            {t(`AI practice left this week: ${d.summary.ai_left} of ${d.summary.ai_limit}. New words in the queue: ${d.summary.new}.`,
              `AI-тренировок на этой неделе осталось: ${d.summary.ai_left} из ${d.summary.ai_limit}. В очереди новых слов: ${d.summary.new}.`)}
          </p>

          <div className="grid gap-5 lg:grid-cols-2">
            <div>
              <h3 className="mb-2 text-sm font-semibold">{t("Difficult words", "Трудные слова")}</h3>
              {d.hard.length ? (
                <ul className="space-y-1 text-sm">
                  {d.hard.map((w) => (
                    <li key={w.id} className="flex justify-between gap-2">
                      <span><b>{w.term}</b> — {w.translation}</span>
                      <span className="shrink-0 text-xs text-slate-500">{t(`wrong ${w.wrong}, lapses ${w.lapses}`, `ошибок ${w.wrong}, откатов ${w.lapses}`)}</span>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-slate-500">{t("None yet.", "Пока нет.")}</p>}
            </div>
            <div>
              <h3 className="mb-2 text-sm font-semibold">{t("Practice, last 2 weeks", "Тренировки за 2 недели")}</h3>
              {d.sessions.length ? (
                <ul className="space-y-1 text-sm tabular-nums">
                  {d.sessions.slice(0, 10).map((s) => (
                    <li key={s.id} className="flex justify-between gap-2">
                      <span>{fmtDate(s.created_at)} · {s.kind === "ai" ? t("with AI", "с AI") : t("quick", "быстрая")} · {t("words", "слов")} {s.words}</span>
                      <span className="text-slate-500">
                        {s.status === "done" ? `${s.score ?? 0}/${s.max_score ?? 0}` : s.status === "failed" ? t("AI didn't answer", "AI не ответил") : t("not finished", "не закончена")}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm text-slate-500">{t("No practice.", "Не тренировался.")}</p>}
            </div>
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <div>
              <h3 className="mb-2 text-sm font-semibold">{t("Add words", "Добавить слова")}</h3>
              <textarea className="h-24 w-full rounded-lg border border-slate-300 p-2 text-sm" placeholder={pasteHint()}
                value={text} onChange={(e) => setText(e.target.value)} />
              <Button className="mt-2 !py-1" disabled={!text.trim() || add.isPending} onClick={() => add.mutate()}>{t("Add", "Добавить")}</Button>
              <p className="mt-1 text-xs text-slate-500">{t("You can skip the translation — AI fills it in, with a definition and an example.", "Перевод можно не писать — его, определение и пример заполнит AI.")}</p>
            </div>
            <div>
              <h3 className="mb-2 text-sm font-semibold">{t("Give a word list", "Дать список слов")}</h3>
              <div className="flex gap-2">
                <ListPicker value={listId} onChange={setListId} />
                <Button className="!py-1" disabled={!listId || assign.isPending} onClick={() => assign.mutate()}>{t("Give", "Дать")}</Button>
              </div>
              <Link to="/vocab-lists" className="mt-2 inline-block text-xs text-brand underline">{t("All word lists", "Все списки слов")}</Link>
            </div>
          </div>
          <ErrorLine text={add.error ? err(add.error) : assign.error ? err(assign.error) : act.error ? err(act.error) : null} />
          {msg && <p className="text-sm text-emerald-700">{msg}</p>}

          {d.words.length > 0 && (
            <div>
              <h3 className="mb-2 text-sm font-semibold">{t("All words", "Все слова")} ({d.words.length})</h3>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-left text-xs text-slate-500">
                    <tr>
                      <th className="pb-1 font-normal">{t("Word", "Слово")}</th><th className="pb-1 font-normal">{t("Stage", "Ступень")}</th>
                      <th className="pb-1 font-normal">{t("Review", "Повтор")}</th><th className="pb-1 font-normal">{t("From", "Откуда")}</th>
                      <th className="pb-1 text-right font-normal">✓ / ✗</th><th />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(showAll ? sorted : sorted.slice(0, 30)).map((w) => (
                      <tr key={w.id}>
                        <td className="py-1.5 pr-2">
                          <b>{w.term}</b> <span className="text-slate-600">— {meaning(w)}</span>
                        </td>
                        <td className="pr-2"><StageDots stage={w.stage} status={w.status} /></td>
                        <td className="pr-2 text-xs text-slate-500">{w.status === "learned" || w.status === "new" ? STATUS[w.status] : w.due ? t("today", "сегодня") : fmtDay(w.due_at)}</td>
                        <td className="pr-2 text-xs text-slate-500">{SOURCE[w.source] ?? w.source}</td>
                        <td className="pr-2 text-right text-xs tabular-nums text-slate-500">{w.correct}/{w.wrong}</td>
                        <td className="whitespace-nowrap text-right text-xs">
                          {w.status === "suggested" && <button className={`mr-2 ${actBtn()}`} onClick={() => act.mutate({ sw: w.id, action: "accept" })}>{t("accept", "принять")}</button>}
                          {w.status !== "new" && w.status !== "suggested" && (
                            <button className={`mr-2 ${actBtn("muted")}`} title={t("Start the word again", "Начать слово заново")}
                              onClick={() => act.mutate({ sw: w.id, action: "reset" })}>{t("restart", "заново")}</button>
                          )}
                          <button className={actBtn("danger")} onClick={() => confirm(t(`Remove “${w.term}” from the student's dictionary?`, `Убрать «${w.term}» из словаря ученика?`)) && act.mutate({ sw: w.id, action: "delete" })}>{t("remove", "убрать")}</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {d.words.length > 30 && !showAll && (
                <button className={`mt-2 ${actBtn("brand", "md")}`} onClick={() => setShowAll(true)}>{t("Show all", "Показать все")}</button>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

/** Group stats page: who practises words. */
export function GroupVocab() {
  const t = useT();
  const { id } = useParams();
  const q = useQuery({ queryKey: ["group-vocab", id], queryFn: () => api<{ students: any[] }>(`/groups/${id}/vocab`) });
  const [listId, setListId] = useState("");
  const qc = useQueryClient();
  const assign = useMutation({
    mutationFn: () => api<{ added: number; students: number }>(`/vocab/lists/${listId}/assign`, { method: "POST", json: { group_id: Number(id) } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["group-vocab", id] }),
  });
  if (!q.data) return null;
  return (
    <Card title={t("Words", "Слова")}>
      <div className="mb-3 flex flex-wrap gap-2">
        <ListPicker value={listId} onChange={setListId} />
        <Button className="!py-1" disabled={!listId || assign.isPending} onClick={() => assign.mutate()}>{t("Give to the group", "Дать группе")}</Button>
      </div>
      <ErrorLine text={assign.error ? err(assign.error) : null} />
      {assign.data && <p className="mb-2 text-sm text-emerald-700">{t(`New words added: ${assign.data.added} (students: ${assign.data.students}).`, `Добавлено новых слов: ${assign.data.added} (учеников: ${assign.data.students}).`)}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="text-left text-xs text-slate-500">
            <tr>
              <th className="pb-2 font-normal">{t("Student", "Ученик")}</th><th className="pb-2 text-right font-normal">{t("Words", "Слов")}</th>
              <th className="pb-2 text-right font-normal">{t("For today", "На сегодня")}</th><th className="pb-2 text-right font-normal">{t("Overdue", "Просрочено")}</th>
              <th className="pb-2 text-right font-normal">{t("Learned", "Выучено")}</th><th className="pb-2 text-right font-normal">{t("Practice this week", "Тренировок за неделю")}</th>
              <th className="pb-2 text-right font-normal">{t("Last", "Последняя")}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {q.data.students.map((r) => (
              <tr key={r.student_id}>
                <td className="py-1.5"><Link to={`/students/${r.student_id}`} className="hover:text-brand">{r.name}</Link></td>
                <td className="text-right">{r.total}</td>
                <td className="text-right">{r.due}</td>
                <td className={`text-right ${r.overdue > 10 ? "text-amber-700" : ""}`}>{r.overdue}</td>
                <td className="text-right">{r.learned}</td>
                <td className="text-right">{r.sessions_week}</td>
                <td className="text-right text-slate-500">{r.last_practice ? fmtDate(r.last_practice) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ListView({ id, onClose }: { id: number; onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const q = useQuery({ queryKey: ["word-list", id], queryFn: () => api<WordListDetail>(`/vocab/lists/${id}`) });
  const students = useQuery({ queryKey: ["students"], queryFn: () => api<Student[]>("/students") });
  const groups = useQuery({ queryKey: ["groups"], queryFn: () => api<Group[]>("/groups") });
  const [target, setTarget] = useState("");
  const [edit, setEdit] = useState<{ id: number; translation: string } | null>(null);
  const assign = useMutation({
    mutationFn: () => {
      const [kind, tid] = target.split(":");
      return api<{ added: number; students: number }>(`/vocab/lists/${id}/assign`, {
        method: "POST", json: kind === "g" ? { group_id: Number(tid) } : { student_ids: [Number(tid)] },
      });
    },
  });
  const fix = useMutation({
    mutationFn: (e: { id: number; translation: string }) => api(`/vocab/words/${e.id}`, { method: "PATCH", json: { translation: e.translation } }),
    onSuccess: () => { setEdit(null); qc.invalidateQueries({ queryKey: ["word-list", id] }); },
  });
  const remove = useMutation({
    mutationFn: () => api(`/vocab/lists/${id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["word-lists"] }); onClose(); },
  });
  const d = q.data;
  if (!d) return <Card><Empty>{t("Loading…", "Загрузка…")}</Empty></Card>;
  const canEdit = me?.role === "master" || d.owner_id === me?.id;
  return (
    <Card title={d.title} actions={<button className={actBtn("muted", "md")} onClick={onClose}>✕ {t("Close", "Закрыть")}</button>}>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <select className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm" value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">{t("— give to —", "— кому дать —")}</option>
          <optgroup label={t("Groups", "Группы")}>{groups.data?.map((g) => <option key={g.id} value={`g:${g.id}`}>{g.name}</option>)}</optgroup>
          <optgroup label={t("Students", "Ученики")}>{students.data?.filter((s) => !s.archived).map((s) => <option key={s.id} value={`s:${s.id}`}>{s.full_name}</option>)}</optgroup>
        </select>
        <Button className="!py-1" disabled={!target || assign.isPending} onClick={() => assign.mutate()}>{t("Give the words", "Дать слова")}</Button>
        {canEdit && !d.in_library && (
          <button className={actBtn("danger", "md")} onClick={() => confirm(t("Delete the list? Students keep the words.", "Удалить список? У учеников слова останутся.")) && remove.mutate()}>{t("Delete list", "Удалить список")}</button>
        )}
      </div>
      <ErrorLine text={assign.error ? err(assign.error) : fix.error ? err(fix.error) : null} />
      {assign.data && <p className="mb-2 text-sm text-emerald-700">{t(`Done: ${plural(assign.data.students, "student")}, ${plural(assign.data.added, "new word")}. New words come a few at a time every day.`,
              `Готово: учеников ${assign.data.students}, новых слов ${assign.data.added}. Новые слова приходят понемногу каждый день.`)}</p>}
      <ul className="divide-y divide-slate-100 text-sm">
        {d.words.map((w) => (
          <li key={w.id} className="flex flex-wrap items-baseline gap-2 py-1.5">
            <b>{w.term}</b>
            {edit?.id === w.id ? (
              <form className="flex flex-1 gap-2" onSubmit={(e) => { e.preventDefault(); fix.mutate(edit); }}>
                <input className="flex-1 rounded border border-slate-300 px-2 py-0.5" value={edit.translation} autoFocus
                  onChange={(e) => setEdit({ id: w.id, translation: e.target.value })} />
                <button className={actBtn()}>{t("save", "сохранить")}</button>
              </form>
            ) : (
              <>
                <span className="flex-1 text-slate-600">— {w.state === "pending" ? <i>{t("filling in…", "заполняется…")}</i> : w.translation}</span>
                <button className={actBtn("muted", "sm")} title={t("Fix the translation (for everyone learning this word)", "Исправить перевод (у всех, кто учит это слово)")}
                  onClick={() => setEdit({ id: w.id, translation: w.translation })}>{t("fix", "исправить")}</button>
              </>
            )}
            {w.example && <span className="basis-full text-xs italic text-slate-500">{w.example}</span>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** /vocab-lists — library and the teacher's own lists. */
export function WordLists() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["word-lists"], queryFn: () => api<WordList[]>("/vocab/lists") });
  const [open, setOpen] = useState<number | null>(null);
  const [exam, setExam] = useState("");
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [newExam, setNewExam] = useState("ege");
  const create = useMutation({
    mutationFn: () => api<WordListDetail>("/vocab/lists", { method: "POST", json: { title, exam_code: newExam || null, text } }),
    onSuccess: (l) => { setCreating(false); setTitle(""); setText(""); setOpen(l.id); qc.invalidateQueries({ queryKey: ["word-lists"] }); },
  });
  const shown = (q.data ?? []).filter((l) => !exam || l.exam_code === exam);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{t("Word lists", "Списки слов")}</h1>
        <select className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={exam} onChange={(e) => setExam(e.target.value)}>
          <option value="">{t("all exams", "все экзамены")}</option><option value="ege">{examName.ege}</option><option value="ielts">IELTS</option>
        </select>
        <Button className="ml-auto !py-1" onClick={() => setCreating(!creating)}>{t("New list", "Новый список")}</Button>
      </div>
      <p className="text-sm text-slate-500">
        {t("A list puts words into students' personal dictionaries: they come a few at a time every day and are reviewed on a schedule. The library has the Outcomes word lists and the EGE topics from the bots.",
          "Список даёт слова в личные словари учеников: они приходят понемногу каждый день и повторяются по расписанию. Библиотека — словари Outcomes и темы ЕГЭ из ботов.")}
      </p>
      {creating && (
        <Card title={t("New list", "Новый список")}>
          <div className="space-y-2">
            <div className="flex flex-wrap gap-2">
              <input className="min-w-48 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" placeholder={t("Title, e.g. “Unit 5 — extra”", "Название, например «Unit 5 — extra»")}
                value={title} onChange={(e) => setTitle(e.target.value)} />
              <select className="rounded-lg border border-slate-300 px-2 py-1.5 text-sm" value={newExam} onChange={(e) => setNewExam(e.target.value)}>
                <option value="ege">{examName.ege}</option><option value="ielts">IELTS</option><option value="">{t("no exam", "без экзамена")}</option>
              </select>
            </div>
            <textarea className="h-40 w-full rounded-lg border border-slate-300 p-2 text-sm" placeholder={pasteHint()}
              value={text} onChange={(e) => setText(e.target.value)} />
            <ErrorLine text={create.error ? err(create.error) : null} />
            <Button disabled={!title.trim() || !text.trim() || create.isPending} onClick={() => create.mutate()}>{t("Create", "Создать")}</Button>
          </div>
        </Card>
      )}
      {open !== null && <ListView id={open} onClose={() => setOpen(null)} />}
      <Card>
        {q.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : !shown.length ? <Empty>{t("No lists.", "Списков нет.")}</Empty> : (
          <ul className="divide-y divide-slate-100 text-sm">
            {shown.map((l) => (
              <li key={l.id}>
                <button className="flex w-full items-center gap-3 px-2 py-2 text-left hover:bg-slate-50" onClick={() => { setOpen(l.id); window.scrollTo({ top: 0 }); }}>
                  <span className="flex-1">{l.title}</span>
                  {!l.in_library && <span className="rounded-full bg-slate-100 px-2 text-xs text-slate-600">{t("mine", "мой")}</span>}
                  <span className="text-xs text-slate-500">{t(plural(l.count, "word"), `${l.count} слов`)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

/** AI page (master): vocabulary limits. */
export function VocabSettingsCard() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["vocab-settings"], queryFn: () => api<{ weekly_ai: number; new_per_day: number }>("/vocab/settings") });
  const [weekly, setWeekly] = useState("");
  const [perDay, setPerDay] = useState("");
  useEffect(() => {
    if (q.data) {
      setWeekly(String(q.data.weekly_ai));
      setPerDay(String(q.data.new_per_day));
    }
  }, [q.data]);
  const save = useMutation({
    mutationFn: () => api("/vocab/settings", { method: "PUT", json: { weekly_ai: Number(weekly), new_per_day: Number(perDay) } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["vocab-settings"] }),
  });
  return (
    <Card title={t("Vocabulary", "Словарь")}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <label className="flex items-center gap-2">{t("AI word practice per student per week:", "AI-тренировок слов на ученика в неделю:")}
          <input className="w-20 rounded-lg border border-slate-300 px-2 py-1" type="number" min={0} max={100} value={weekly} onChange={(e) => setWeekly(e.target.value)} />
        </label>
        <label className="flex items-center gap-2">{t("New words per day:", "Новых слов в день:")}
          <input className="w-20 rounded-lg border border-slate-300 px-2 py-1" type="number" min={1} max={100} value={perDay} onChange={(e) => setPerDay(e.target.value)} />
        </label>
        <Button className="!py-1" disabled={save.isPending} onClick={() => save.mutate()}>{t("Save", "Сохранить")}</Button>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {t("Separate from the writing and speaking check limit. One AI practice costs about $0.02 (Opus 5.5 writes the tasks, Haiku 5.5 checks the sentences); quick reviews without AI are unlimited.",
          "Отдельно от лимита проверок письма и речи. Одна AI-тренировка — около $0,02 (задания пишет Opus 5.5, предложения проверяет Haiku 5.5); быстрые повторения без AI не ограничены.")}
      </p>
      <ErrorLine text={save.error ? errorText(save.error) : null} />
    </Card>
  );
}

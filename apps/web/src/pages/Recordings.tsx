import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { fmtDateTime } from "../lib/access";
import { api, ApiError, errorText, type Group, type LessonNotes, type Recording, type Slot, type Student } from "../lib/api";
import { actBtn, Button, Card, Empty, ErrorLine, Field, Select } from "../lib/ui";
import { serverText, trTable, useT } from "../lib/i18n";

const STATUS_NAME = trTable<Recording["status"]>({
  queued: ["in the queue", "в очереди"],
  processing: ["transcribing…", "расшифровываем…"],
  ready: ["notes ready", "конспект готов"],
  failed: ["error", "ошибка"],
});
const STATUS_CLS: Record<Recording["status"], string> = {
  queued: "bg-slate-100 text-slate-600",
  processing: "bg-amber-50 text-amber-700",
  ready: "bg-emerald-50 text-emerald-700",
  failed: "bg-red-50 text-red-700",
};

function Upload() {
  const t = useT();
  const qc = useQueryClient();
  const groups = useQuery({ queryKey: ["groups"], queryFn: () => api<Group[]>("/groups") });
  const students = useQuery({ queryKey: ["students"], queryFn: () => api<Student[]>("/students") });
  const since = new Date(Date.now() - 14 * 86400_000).toISOString();
  const slots = useQuery({
    queryKey: ["schedule", "recent"],
    queryFn: () => api<Slot[]>(`/schedule?start=${since}&end=${new Date(Date.now() + 86400_000).toISOString()}`),
  });
  const [target, setTarget] = useState("");
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!file || !target) return;
    const [kind, id] = target.split(":");
    const fd = new FormData();
    fd.append(kind === "slot" ? "slot_id" : kind === "g" ? "group_id" : "student_id", id);
    if (title) fd.append("title", title);
    fd.append("file", file);
    // XHR for upload progress: recordings can be hundreds of megabytes.
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/recordings");
    xhr.withCredentials = true;
    xhr.upload.onprogress = (ev) => ev.lengthComputable && setProgress(Math.round((ev.loaded * 100) / ev.total));
    xhr.onload = () => {
      setProgress(null);
      if (xhr.status === 201) {
        setFile(null);
        setTitle("");
        setError(null);
        qc.invalidateQueries({ queryKey: ["recordings"] });
      } else {
        let detail: unknown = null;
        try {
          detail = JSON.parse(xhr.responseText).detail;
        } catch {
          /* not JSON */
        }
        setError(errorText(new ApiError(xhr.status, detail)));
      }
    };
    xhr.onerror = () => {
      setProgress(null);
      setError(t("The connection dropped during the upload", "Сеть оборвалась во время загрузки"));
    };
    setProgress(0);
    xhr.send(fd);
  }

  return (
    <Card title={t("Upload a lesson recording", "Загрузить запись урока")}>
      <form onSubmit={submit} className="space-y-3">
        <Select label={t("Lesson", "Урок")} required value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">{t("— choose —", "— выберите —")}</option>
          {!!slots.data?.length && (
            <optgroup label={t("From the schedule (2 weeks)", "Из расписания (2 недели)")}>
              {slots.data.filter((s) => new Date(s.starts_at).getTime() < Date.now()).reverse().map((s) => (
                <option key={s.id} value={`slot:${s.id}`}>{fmtDateTime(s.starts_at)} · {serverText(s.target)}</option>
              ))}
            </optgroup>
          )}
          <optgroup label={t("Group", "Группа")}>
            {groups.data?.map((g) => <option key={g.id} value={`g:${g.id}`}>{g.name}</option>)}
          </optgroup>
          <optgroup label={t("Student", "Ученик")}>
            {students.data?.map((s) => <option key={s.id} value={`s:${s.id}`}>{s.full_name}</option>)}
          </optgroup>
        </Select>
        <Field label={t("Topic (optional)", "Тема (необязательно)")} value={title} onChange={(e) => setTitle(e.target.value)} />
        <label className="block text-sm">
          <span className="mb-1 block text-slate-600">{t("Recording file (audio or video)", "Файл записи (аудио или видео)")}</span>
          <input type="file" accept="audio/*,video/*" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm" />
        </label>
        {file && <p className="text-xs text-slate-500">{(file.size / 1024 / 1024).toFixed(1)} {t("MB", "МБ")}</p>}
        {progress !== null && (
          <div className="h-2 rounded bg-slate-100"><div className="h-2 rounded bg-brand" style={{ width: `${progress}%` }} /></div>
        )}
        <ErrorLine text={error} />
        <Button type="submit" disabled={progress !== null || !file || !target} className="w-full">
          {progress !== null ? `${t("Uploading…", "Загружаем…")} ${progress}%` : t("Upload", "Загрузить")}
        </Button>
        <p className="text-xs text-slate-500">
          {t("Audio is enough for the notes, and it is many times smaller than video. Video is kept for 90 days; the transcript and notes are kept for good. Only students who consented to recording may be recorded.",
            "Для конспекта достаточно аудио — оно в десятки раз меньше видео. Видео хранится 90 дней, расшифровка и конспект — всегда. Записывать можно только учеников с согласием на запись.")}
        </p>
      </form>
    </Card>
  );
}

export function RecordingList() {
  const t = useT();
  const list = useQuery({
    queryKey: ["recordings"],
    queryFn: () => api<Recording[]>("/recordings"),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === "queued" || r.status === "processing") ? 5000 : false),
  });
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
      <Card title={t("Recordings and notes", "Записи и конспекты")}>
        {list.isLoading ? (
          <Empty>{t("Loading…", "Загрузка…")}</Empty>
        ) : !list.data?.length ? (
          <Empty>{t("No recordings yet.", "Записей пока нет.")}</Empty>
        ) : (
          <ul className="divide-y divide-slate-100 text-sm">
            {list.data.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-3 py-2">
                <span className="w-28 tabular-nums text-slate-600">{fmtDateTime(r.held_at)}</span>
                <Link to={`/recordings/${r.id}`} className="min-w-0 flex-1 font-medium hover:text-brand">
                  {r.target}{r.title ? ` · ${r.title}` : ""}
                </Link>
                <span className={`rounded-full px-2 py-0.5 text-xs ${STATUS_CLS[r.status]}`}>{STATUS_NAME[r.status]}</span>
                {r.published_at && <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700">{t("sent to students", "отправлен ученикам")}</span>}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Upload />
    </div>
  );
}

// ── notes editor ─────────────────────────────────────────────────────────

const lines = (a: string[]) => a.join("\n");
const unlines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

function Area({ label, value, onChange, rows = 3 }: { label: string; value: string; onChange: (v: string) => void; rows?: number }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-slate-600">{label}</span>
      <textarea rows={rows} className="w-full rounded-lg border border-slate-300 px-3 py-2" value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** Pairs as "a — b — c" lines, so the teacher edits plain text. */
function triples<T extends Record<string, string>>(rows: T[], keys: (keyof T)[]) {
  return rows.map((r) => keys.map((k) => r[k]).join(" — ")).join("\n");
}
function untriples(s: string, keys: string[]) {
  return unlines(s).map((l) => {
    const parts = l.split(" — ");
    return Object.fromEntries(keys.map((k, i) => [k, (i === keys.length - 1 ? parts.slice(i).join(" — ") : parts[i]) ?? ""]));
  });
}

function NotesEditor({ notes, onChange }: { notes: LessonNotes; onChange: (n: LessonNotes) => void }) {
  const t = useT();
  const set = (patch: Partial<LessonNotes>) => onChange({ ...notes, ...patch });
  return (
    <div className="space-y-3">
      <Field label={t("Topic", "Тема")} value={notes.topic} onChange={(e) => set({ topic: e.target.value })} />
      <Area label={t("The lesson in short", "Кратко об уроке")} value={notes.summary} onChange={(v) => set({ summary: v })} />
      <Area label={t("What we covered (one per line)", "Что прошли (по строке)")} value={lines(notes.covered)} onChange={(v) => set({ covered: unlines(v) })} />
      <Area label={t("Vocabulary: word — meaning — example", "Лексика: слово — значение — пример")} rows={5} value={triples(notes.vocabulary, ["item", "meaning", "example"])}
        onChange={(v) => set({ vocabulary: untriples(v, ["item", "meaning", "example"]) as LessonNotes["vocabulary"] })} />
      <Area label={t("Grammar: rule — example", "Грамматика: правило — пример")} value={triples(notes.grammar, ["point", "example"])}
        onChange={(v) => set({ grammar: untriples(v, ["point", "example"]) as LessonNotes["grammar"] })} />
      <Area label={t("Homework", "Домашнее задание")} rows={2} value={notes.homework} onChange={(v) => set({ homework: v })} />
      <Area label={t("Review before next time (one per line)", "Повторить к следующему разу (по строке)")} value={lines(notes.review_next)} onChange={(v) => set({ review_next: unlines(v) })} />
      {notes.students?.map((st, i) => (
        <div key={i} className="rounded-lg border border-slate-200 p-3">
          <p className="mb-2 text-sm font-medium">
            {st.name} {st.student_id ? "" : <span className="text-amber-700">{t("(student not identified — not shown to students)", "(ученик не определён — ученикам не показывается)")}</span>}
          </p>
          <Area label={t("What went well", "Что получилось")} rows={2} value={st.did_well} onChange={(v) => {
            const students = [...(notes.students ?? [])];
            students[i] = { ...st, did_well: v };
            set({ students });
          }} />
          <Area label={t("Mistakes: said — better — why", "Ошибки: сказал — правильно — почему")} rows={4} value={triples(st.mistakes, ["said", "better", "why"])}
            onChange={(v) => {
              const students = [...(notes.students ?? [])];
              students[i] = { ...st, mistakes: untriples(v, ["said", "better", "why"]) as typeof st.mistakes };
              set({ students });
            }} />
        </div>
      ))}
      {notes.teacher && (
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="mb-2 text-sm font-medium">{t("Teacher only", "Только для учителя")}</p>
          <Area label={t("Where they got stuck", "На чём застряли")} value={lines(notes.teacher.stuck_on)} onChange={(v) => set({ teacher: { ...notes.teacher!, stuck_on: unlines(v) } })} />
          <Area label={t("Who needs support", "Кого подтянуть")} value={lines(notes.teacher.needs_support)} onChange={(v) => set({ teacher: { ...notes.teacher!, needs_support: unlines(v) } })} />
          <Area label={t("Ideas for the next lesson", "Идеи на следующий урок")} value={lines(notes.teacher.next_lesson_ideas)} onChange={(v) => set({ teacher: { ...notes.teacher!, next_lesson_ideas: unlines(v) } })} />
        </div>
      )}
    </div>
  );
}

function fmtTime(s: number) {
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
}

export function RecordingPage() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["recording", id],
    queryFn: () => api<Recording>(`/recordings/${id}`),
    refetchInterval: (x) => (x.state.data && ["queued", "processing"].includes(x.state.data.status) ? 5000 : false),
  });
  const [notes, setNotes] = useState<LessonNotes | null>(null);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (q.data?.notes && Object.keys(q.data.notes).length && !dirty) setNotes(q.data.notes);
  }, [q.data, dirty]);
  const [addVocab, setAddVocab] = useState(true);
  const act = useMutation({
    mutationFn: (fn: () => Promise<Recording>) => fn(),
    onSuccess: (r) => {
      qc.setQueryData(["recording", id], r);
      qc.invalidateQueries({ queryKey: ["recordings"] });
      setDirty(false);
      setError(null);
    },
    onError: (e) => setError(errorText(e)),
  });
  const r = q.data;
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!r) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  const save = () => api<Recording>(`/recordings/${r.id}`, { method: "PATCH", json: { notes } });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/recordings" className="text-sm text-slate-500">← {t("Recordings", "Записи")}</Link>
        <h1 className="text-xl font-semibold">{r.target}{r.title ? ` · ${r.title}` : ""}</h1>
        <span className="text-sm text-slate-500">{fmtDateTime(r.held_at)}</span>
        <span className={`rounded-full px-2 py-0.5 text-xs ${STATUS_CLS[r.status]}`}>{STATUS_NAME[r.status]}</span>
      </div>
      {r.status === "failed" && (
        <Card>
          <p className="mb-2 text-sm text-red-700">{t("It didn't work", "Не получилось")}: {r.error}</p>
          <Button onClick={() => act.mutate(() => api(`/recordings/${r.id}/retry`, { method: "POST" }))}>{t("Try again", "Повторить")}</Button>
        </Card>
      )}
      {r.media_available && <audio controls preload="none" src={`/api/recordings/${r.id}/media`} className="w-full" />}
      <ErrorLine text={error} />
      {notes && (
        <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
          <Card title={t("Notes", "Конспект")}
            actions={
              <div className="flex items-center gap-2">
                <Button className="!py-1.5" disabled={!dirty || act.isPending} onClick={() => act.mutate(save)}>{t("Save", "Сохранить")}</Button>
                {r.published_at ? (
                  <button className={actBtn("muted", "md")}
                    onClick={() => act.mutate(() => api(`/recordings/${r.id}/publish`, { method: "POST", json: { on: false } }))}>
                    {t("hide from students", "скрыть от учеников")}
                  </button>
                ) : (
                  <Button className="!py-1.5 bg-emerald-600" disabled={act.isPending}
                    onClick={() => act.mutate(async () => {
                      if (dirty) await save();
                      return api(`/recordings/${r.id}/publish`, { method: "POST", json: { on: true, add_vocab: addVocab } });
                    })}>
                    {t("Send to students", "Отправить ученикам")}
                  </Button>
                )}
                {!r.published_at && (notes.vocabulary?.length ?? 0) > 0 && (
                  <label className="flex items-center gap-1 text-xs text-slate-600" title={t("Words from “New vocabulary” go to the personal dictionaries of this lesson's students", "Слова из раздела «Новая лексика» попадут в личные словари учеников этого урока")}>
                    <input type="checkbox" checked={addVocab} onChange={(e) => setAddVocab(e.target.checked)} />
                    {t("vocabulary to dictionaries", "лексику — в словари")} ({notes.vocabulary!.length})
                  </label>
                )}
              </div>
            }>
            <NotesEditor notes={notes} onChange={(n) => { setNotes(n); setDirty(true); }} />
          </Card>
          <Card title={t("Transcript", "Расшифровка")}>
            <div className="max-h-[70vh] space-y-1 overflow-y-auto text-sm">
              {r.transcript?.map((s, i) => (
                <p key={i}><span className="mr-2 tabular-nums text-slate-400">{fmtTime(s.start)}</span>{s.text}</p>
              ))}
            </div>
            <button className={`mt-3 ${actBtn("muted", "sm")}`}
              onClick={() => confirm(t("Make the notes again? Your edits will be lost.", "Сделать конспект заново? Ваши правки пропадут.")) &&
                act.mutate(() => api(`/recordings/${r.id}/retry`, { method: "POST" }))}>
              {t("remake the notes", "пересоздать конспект")}
            </button>
          </Card>
        </div>
      )}
      {!notes && r.status !== "failed" && <Card><Empty>{t("Transcribing the recording and preparing the notes — usually 5–15 minutes.", "Расшифровываем запись и готовим конспект — обычно 5–15 минут.")}</Empty></Card>}
      <button className={actBtn("danger", "sm")}
        onClick={() => confirm(t("Delete the recording, transcript and notes? This can't be undone.", "Удалить запись, расшифровку и конспект? Это нельзя отменить.")) &&
          api(`/recordings/${r.id}`, { method: "DELETE" }).then(() => history.back())}>
        {t("delete recording", "удалить запись")}
      </button>
    </div>
  );
}

/** Notes as a student (or the teacher in preview) reads them. */
export function NotesView({ n }: { n: LessonNotes }) {
  const t = useT();
  return (
    <div className="space-y-4 text-sm">
      {n.summary && <p>{n.summary}</p>}
      {!!n.covered.length && <Section title={t("What we covered", "Что прошли")}><ul className="list-disc pl-5">{n.covered.map((x, i) => <li key={i}>{x}</li>)}</ul></Section>}
      {!!n.vocabulary.length && (
        <Section title={t("New vocabulary", "Новая лексика")}>
          <table className="w-full"><tbody className="divide-y divide-slate-100">
            {n.vocabulary.map((v, i) => (
              // phone: the example goes under the word instead of a third narrow column
              <tr key={i} className="block py-1 align-top sm:table-row sm:py-0">
                <td className="inline pr-3 font-medium sm:table-cell sm:py-1">{v.item}</td>
                <td className="inline pr-3 sm:table-cell sm:py-1">{v.meaning}</td>
                <td className="block italic text-slate-600 sm:table-cell sm:py-1">{v.example}</td>
              </tr>
            ))}
          </tbody></table>
        </Section>
      )}
      {!!n.grammar.length && <Section title={t("Grammar", "Грамматика")}>{n.grammar.map((g, i) => <p key={i}><b>{g.point}</b> — <i>{g.example}</i></p>)}</Section>}
      {n.mine && (
        <Section title={t("Just for you", "Лично вам")}>
          {n.mine.did_well && <p className="mb-2"><span className="font-medium text-emerald-700">{t("Went well", "Получилось")}: </span>{n.mine.did_well}</p>}
          {n.mine.mistakes.map((m, i) => (
            <p key={i}><span className="text-red-700 line-through">{m.said}</span> → <b className="text-emerald-700">{m.better}</b> <span className="text-slate-500">· {m.why}</span></p>
          ))}
        </Section>
      )}
      {n.homework && <Section title={t("Homework", "Домашнее задание")}><p>{n.homework}</p></Section>}
      {!!n.review_next.length && <Section title={t("Review before the next lesson", "Повторить к следующему уроку")}><ul className="list-disc pl-5">{n.review_next.map((x, i) => <li key={i}>{x}</li>)}</ul></Section>}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <div><p className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-400">{title}</p>{children}</div>;
}

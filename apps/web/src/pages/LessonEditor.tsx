import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { BLOCK_LABELS, BlockEditor, EMPTY, type Draft } from "../blocks/Editors";
import { cardClass, columnOf, isScript, PageGrid, PASSAGE_CHARS, PRESETS, themeStyle } from "../blocks/layout";
import { isComplete } from "../blocks/formats";
import { BlockView, MATERIAL } from "../blocks/Views";
import {
  api,
  errorText,
  type Assignment,
  type Block,
  type BlockType,
  type BlockResult,
  type Course,
  type Group,
  type Lesson,
  type LessonPage,
  type Mode,
  type Student,
  type StudentResult,
} from "../lib/api";
import { fmtDate } from "../lib/access";
import { actBtn, Button, Card, Empty, ErrorLine, Select } from "../lib/ui";
import { serverText, useT } from "../lib/i18n";
import { OutcomeLine } from "../lib/outcome";
import { mskAt } from "../lib/time";

const TYPES = Object.keys(BLOCK_LABELS) as BlockType[];
// English names for the page layouts (blocks/layout.tsx keeps the Russian ones)
const PRESET_EN: Record<string, { label: string; hint: string }> = {
  single: { label: "One column", hint: "Everything one under another — handy on a phone" },
  reading: { label: "Reading", hint: "Text and media on the left (pinned), tasks on the right" },
};

const CONVERTIBLE: BlockType[] = ["gap_fill", "choice", "matching", "short_answer", "writing", "text"];

/** Prefill a new task type from an imported text block, so nothing has to be retyped. */
function draftFrom(type: BlockType, text: string): Draft {
  const d = structuredClone(EMPTY[type]);
  if (type === "gap_fill") d.content.text = text;
  if (type === "writing") d.content.prompt = text;
  if (type === "text") d.content.text = text;
  return d;
}

function BlockCard({
  block, page, editable, first, last, onMove, onChanged, flags,
}: {
  block: Block; page: LessonPage; editable: boolean; first: boolean; last: boolean;
  onMove: (dir: -1 | 1) => void; onChanged: () => void; flags?: string[];
}) {
  const t = useT();
  const [editing, setEditing] = useState(false);
  const [convertTo, setConvertTo] = useState<BlockType | null>(null);
  const [draft, setDraft] = useState<Draft>({ content: block.content, answer_key: block.answer_key });
  const [error, setError] = useState<string | null>(null);
  const convert = useMutation({
    mutationFn: () => api(`/blocks/${block.id}/convert`, { method: "POST", json: { type: convertTo, ...draft } }),
    onSuccess: () => { setConvertTo(null); setError(null); onChanged(); },
    onError: (e) => setError(errorText(e)),
  });
  const save = useMutation({
    mutationFn: () => api(`/blocks/${block.id}`, { method: "PATCH", json: draft }),
    onSuccess: () => { setEditing(false); setError(null); onChanged(); },
    onError: (e) => setError(errorText(e)),
  });
  const remove = useMutation({ mutationFn: () => api(`/blocks/${block.id}`, { method: "DELETE" }), onSuccess: onChanged });
  const setColumn = (col: "left" | "right") =>
    api(`/pages/${page.id}`, {
      method: "PATCH",
      json: { layout: { ...page.layout, columns: { ...(page.layout.columns ?? {}), [block.id]: col } } },
    }).then(onChanged);
  const teacherNote = block.type === "text" && block.content.teacher_only;

  return (
    <div className={`rounded-xl border bg-white p-4 shadow-sm ${teacherNote ? "border-amber-300 bg-amber-50/40" : "border-slate-200"}`}>
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span className="rounded bg-slate-100 px-2 py-0.5">{BLOCK_LABELS[block.type]}</span>
        {teacherNote && <span className="rounded bg-amber-100 px-2 py-0.5 text-amber-800">{t("teacher only", "только учителю")}</span>}
        {editable && !editing && !convertTo && block.type === "text" && (
          <select className="rounded border border-slate-300 px-1 py-0.5" value=""
            onChange={(e) => {
              const bt = e.target.value as BlockType;
              setConvertTo(bt);
              setDraft(draftFrom(bt, block.content.text));
            }}>
            <option value="">{t("turn into…", "превратить в…")}</option>
            {CONVERTIBLE.filter((bt) => bt !== "text").map((bt) => <option key={bt} value={bt}>{BLOCK_LABELS[bt]}</option>)}
          </select>
        )}
        {editable && !editing && !convertTo && (
          <span className="ml-auto flex items-center gap-2">
            {isScript(block) ? (
              <span title={t("Audioscripts always go under the tasks, full width", "Аудиоскрипты всегда идут под заданиями во всю ширину")}>{t("under the tasks", "под заданиями")}</span>
            ) : page.layout.preset === "reading" && (
              <select className="rounded border border-slate-300 px-1 py-0.5" value={columnOf(page.layout, block)}
                onChange={(e) => setColumn(e.target.value as "left" | "right")}>
                <option value="left">{t("left", "слева")}</option>
                <option value="right">{t("right", "справа")}</option>
              </select>
            )}
            <button disabled={first} onClick={() => onMove(-1)} className="px-1 disabled:opacity-30" title={t("Up", "Выше")}>↑</button>
            <button disabled={last} onClick={() => onMove(1)} className="px-1 disabled:opacity-30" title={t("Down", "Ниже")}>↓</button>
            <button onClick={() => setEditing(true)} className={actBtn()}>{t("edit", "изменить")}</button>
            <button onClick={() => confirm(t("Delete the block?", "Удалить блок?")) && remove.mutate()} className={actBtn("danger")}>{t("delete", "удалить")}</button>
          </span>
        )}
      </div>
      {flags?.length ? (
        <ul className="mb-3 space-y-1 rounded-lg bg-amber-50 p-2 text-xs text-amber-800">
          {flags.map((f, i) => <li key={i}>⚠ {f}</li>)}
          <li className="text-amber-700/80">{t("The note disappears when you edit, convert or delete the block.", "Замечание исчезнет, когда вы измените, превратите или удалите блок.")}</li>
        </ul>
      ) : null}
      {convertTo ? (
        <div className="space-y-3">
          <div className="rounded-lg bg-slate-50 p-3 text-sm">
            <p className="mb-1 text-xs text-slate-500">{t("The block's original text:", "Исходный текст блока:")}</p>
            <pre className="whitespace-pre-wrap font-sans">{block.content.text}</pre>
          </div>
          <p className="text-sm font-medium">{t("New type", "Новый тип")}: {BLOCK_LABELS[convertTo]}</p>
          <BlockEditor type={convertTo} draft={draft} set={setDraft} />
          <ErrorLine text={error} />
          <div className="flex gap-2">
            <Button onClick={() => convert.mutate()} disabled={convert.isPending}>{t("Save as a task", "Сохранить как задание")}</Button>
            <button className={actBtn("muted", "md")} onClick={() => { setConvertTo(null); setDraft({ content: block.content, answer_key: block.answer_key }); }}>
              {t("Cancel", "Отмена")}
            </button>
          </div>
        </div>
      ) : editing ? (
        <div className="space-y-3">
          <BlockEditor type={block.type} draft={draft} set={setDraft} />
          <ErrorLine text={error} />
          <div className="flex gap-2">
            <Button onClick={() => save.mutate()} disabled={save.isPending}>{t("Save", "Сохранить")}</Button>
            <button className={actBtn("muted", "md")} onClick={() => { setEditing(false); setDraft({ content: block.content, answer_key: block.answer_key }); }}>
              {t("Cancel", "Отмена")}
            </button>
          </div>
        </div>
      ) : (
        <BlockView id={block.id} type={block.type} content={block.content} readOnly
          value={keyAsValue(block)} result={keyPreview(block)} />
      )}
    </div>
  );
}

/** The answer key written into the task's fields, so the teacher sees the solved task. */
function keyAsValue(b: Block) {
  const k = b.answer_key ?? {};
  switch (b.type) {
    case "gap_fill":
      return { gaps: Object.fromEntries(Object.entries(k.gaps ?? {}).map(([i, a]) => [i, (a as string[])[0]])) };
    case "choice":
      return { items: k.items };
    case "matching":
      return { pairs: k.pairs };
    case "short_answer":
      return { items: Object.fromEntries(Object.entries(k.items ?? {}).map(([i, a]) => [i, (a as string[])[0]])) };
    case "writing":
      return { text: k.sample };
    default:
      return undefined;
  }
}

/** In the editor show the correct answers right in the task (all marked as correct). */
function keyPreview(b: Block) {
  const k = b.answer_key ?? {};
  if (b.type === "text")
    return k.highlights?.length ? { points: null, max_points: null, items: {}, solution: k } : undefined;
  if (b.type === "quiz") return { points: null, max_points: null, items: {}, solution: k };
  const ids = Object.keys(k.gaps ?? k.items ?? k.pairs ?? {});
  if (!ids.length) return undefined;
  return { points: null, max_points: null, items: Object.fromEntries(ids.map((i) => [i, true])), solution: k };
}

/** Local, resettable practice in the teacher's student preview. No assignment or attempt is created. */
function PracticePreview({ page }: { page: LessonPage }) {
  const t = useT();
  const [values, setValues] = useState<Record<number, any>>({});
  const tasks = page.blocks.filter(b => ["choice", "gap_fill", "matching", "short_answer"].includes(b.type));
  const ready = tasks.length > 0 && tasks.every(b => isComplete(b.type, b.content, values[b.id]));
  const check = useMutation({
    mutationFn: async () => {
      const results: Record<number, BlockResult> = {};
      await Promise.all(tasks.map(async b => {
        const mark = await api<BlockResult>("/blocks/" + b.id + "/check", { method: "POST", json: values[b.id] });
        results[b.id] = { ...mark, solution: b.answer_key };
      }));
      return results;
    },
  });
  const marks = Object.values(check.data ?? {});
  const score = marks.reduce((n, r) => n + (r.points ?? 0), 0);
  const total = marks.reduce((n, r) => n + (r.max_points ?? 0), 0);
  return (
    <div className="space-y-4">
      <PageGrid layout={page.layout} blocks={page.blocks.filter(b => !b.content.teacher_only)}
        render={b => (
          <div key={b.id} className={`border-slate-200 ${cardClass(b)}`}>
            <BlockView id={b.id} type={b.type} readOnly={check.isPending || check.isSuccess}
              value={values[b.id]} onChange={v => setValues(prev => ({ ...prev, [b.id]: v }))}
              result={check.data?.[b.id]}
              content={isScript(b) && !check.isSuccess ? { script: true, hidden: true, text: "" } : b.content} />
          </div>
        )} />
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-white p-4">
        <p className="text-sm">{t("Teacher preview · No student record is saved.", "Просмотр учителя · Результат не сохраняется.")}</p>
        {check.isSuccess ? <>
          <strong>{page.layout.optional_practice ? t("C1 score", "Баллы C1") : t("Score", "Баллы")}: {score} / {total}</strong>
          <Button variant="outline" onClick={() => { setValues({}); check.reset(); }}>
            {t("Try again", "Ещё раз")}
          </Button>
        </> : <Button disabled={!ready || check.isPending} onClick={() => check.mutate()}>
          {page.layout.optional_practice ? t("Submit C1", "Сдать C1") : t("Check answers", "Проверить ответы")}
        </Button>}
      </div>
      {check.isError && <ErrorLine text={errorText(check.error)} />}
    </div>
  );
}

function NewBlock({ pageId, onCreated }: { pageId: number; onCreated: () => void }) {
  const t = useT();
  const [type, setType] = useState<BlockType | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => api(`/pages/${pageId}/blocks`, { method: "POST", json: { type, ...draft } }),
    onSuccess: () => { setType(null); setDraft(null); setError(null); onCreated(); },
    onError: (e) => setError(errorText(e)),
  });
  if (!type || !draft)
    return (
      <div className="rounded-xl border-2 border-dashed border-slate-300 p-4">
        <p className="mb-2 text-sm text-slate-500">{t("Add a block", "Добавить блок")}:</p>
        <div className="flex flex-wrap gap-2">
          {TYPES.map((bt) => (
            <button key={bt} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm hover:border-brand"
              onClick={() => { setType(bt); setDraft(structuredClone(EMPTY[bt])); }}>
              {BLOCK_LABELS[bt]}
            </button>
          ))}
        </div>
      </div>
    );
  return (
    <Card title={`${t("New block", "Новый блок")}: ${BLOCK_LABELS[type]}`}>
      <div className="space-y-3">
        <BlockEditor type={type} draft={draft} set={setDraft} />
        <ErrorLine text={error} />
        <div className="flex gap-2">
          <Button onClick={() => create.mutate()} disabled={create.isPending}>{t("Add", "Добавить")}</Button>
          <button className={actBtn("muted", "md")} onClick={() => { setType(null); setDraft(null); }}>{t("Cancel", "Отмена")}</button>
        </div>
      </div>
    </Card>
  );
}

// Picked homework keeps every resource on a page with a selected task.
// Only offer the shorter route if it drops exactly one ungraded introduction.
function shortPrep(le: Lesson): number[] | undefined {
  if (!le.source?.beginner_intro || le.source.protected_paper || le.source.teacher_reference) return;
  const [intro, ...practice] = le.pages;
  if (!intro || intro.title !== le.source.beginner_intro || !practice.length) return;
  const tasks = (p: LessonPage) => p.blocks.filter((b) => !MATERIAL.includes(b.type));
  if (tasks(intro).length || practice.some((p) => !tasks(p).length)) return;
  const ids = practice.flatMap(tasks).map((b) => b.id);
  return ids.length <= 500 ? ids : undefined;
}

function AssignPanel({ lessonId, protectedPaper, guided, shortIds, onAssigned }: {
  lessonId: number; protectedPaper: boolean; guided: boolean; shortIds?: number[]; onAssigned: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const groups = useQuery({ queryKey: ["groups"], queryFn: () => api<Group[]>("/groups") });
  const students = useQuery({ queryKey: ["students"], queryFn: () => api<Student[]>("/students") });
  const list = useQuery({ queryKey: ["assignments", lessonId], queryFn: () => api<Assignment[]>(`/lessons/${lessonId}/assignments`) });
  const [target, setTarget] = useState("");
  const [mode, setMode] = useState<Mode>("homework");
  const [due, setDue] = useState("");
  const [after, setAfter] = useState(false);
  const [hideScripts, setHideScripts] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const assign = useMutation({
    mutationFn: () => {
      const [kind, id] = target.split(":");
      return api(`/lessons/${lessonId}/assignments`, {
        method: "POST",
        json: {
          mode: protectedPaper ? "exam" : shortIds ? "homework" : mode,
          block_ids: shortIds,
          [kind === "g" ? "group_id" : "student_id"]: Number(id),
          due_at: due ? mskAt(due, "23:59").toISOString() : null, // end of the Moscow day
          show_results: !protectedPaper && after ? "after_review" : "immediately",
          hide_scripts: protectedPaper || guided || hideScripts,
        },
      });
    },
    onSuccess: () => { onAssigned(); setTarget(""); setError(null); qc.invalidateQueries({ queryKey: ["assignments", lessonId] }); },
    onError: (e) => setError(errorText(e)),
  });
  const results = useQuery({
    queryKey: ["results", open],
    queryFn: () => api<StudentResult[]>(`/assignments/${open}/results`),
    enabled: open !== null,
  });
  const modeName: Record<Mode, string> = { homework: t("homework", "ДЗ"), lesson: t("in class", "на уроке"), exam: t("test", "контрольная") };
  const statusName = { not_started: t("not started", "не начинал"), in_progress: t("in progress", "в процессе"), submitted: t("handed in", "сдал") };

  return (
    <Card title={t("Assign", "Назначить")}>
      <div className="space-y-3">
        <Select label={t("To", "Кому")} value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">{t("— choose —", "— выберите —")}</option>
          <optgroup label={t("Groups", "Группы")}>
            {groups.data?.map((g) => <option key={g.id} value={`g:${g.id}`}>{g.name}</option>)}
          </optgroup>
          <optgroup label={t("Students", "Ученики")}>
            {students.data?.map((s) => <option key={s.id} value={`s:${s.id}`}>{s.full_name}</option>)}
          </optgroup>
        </Select>
        <div className="grid grid-cols-2 gap-2">
          <Select label={t("How", "Как")} value={protectedPaper ? "exam" : shortIds ? "homework" : mode} disabled={protectedPaper || !!shortIds} onChange={(e) => setMode(e.target.value as Mode)}>
            <option value="homework">{t("Homework", "Домашнее задание")}</option>
            <option value="lesson">{t("In class", "На уроке")}</option>
            <option value="exam">{t("Test", "Контрольная")}</option>
          </Select>
          <label className="block text-sm">
            <span className="mb-1 block text-slate-600">{t("Due", "Срок")}</span>
            <input type="date" className="w-full rounded-lg border border-slate-300 px-2 py-2" value={due} onChange={(e) => setDue(e.target.value)} />
          </label>
        </div>
        {protectedPaper && <p className="text-sm text-slate-600">{t(
          "Assigns the full test. Keys and transcripts appear after the student submits.",
          "Назначается весь тест. Ключи и аудиоскрипты открываются после сдачи.",
        )}</p>}
        {!protectedPaper && <><label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={after} onChange={(e) => setAfter(e.target.checked)} />
          {t("Show the student the result only after I check it", "Показать результат ученику только после моей проверки")}
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={guided || hideScripts} disabled={guided} onChange={(e) => setHideScripts(e.target.checked)} />
          {t("Hide audioscripts (the student sees them after the check; in class — when you show them)", "Скрыть аудиоскрипты (ученик увидит их после проверки; на уроке — когда вы их покажете)")}
        </label></>}
        {shortIds && <p className="text-sm text-slate-600">{t(
          "Homework without the beginner introduction. All practice tasks are included.",
          "Домашнее задание без вводной части. Все упражнения сохранены.",
        )}</p>}
        <ErrorLine text={error} />
        <Button className="w-full" disabled={!target || assign.isPending} onClick={() => assign.mutate()}>{t("Assign", "Назначить")}</Button>
      </div>
      {!!list.data?.length && (
        <ul className="mt-4 divide-y divide-slate-100 border-t border-slate-100 text-sm">
          {list.data.map((a) => (
            <li key={a.id} className="py-2">
              <button className="flex w-full items-center justify-between text-left" onClick={() => setOpen(open === a.id ? null : a.id)}>
                <span>{serverText(a.target)} · {modeName[a.mode]}{a.due_at ? ` ${t("by", "до")} ${fmtDate(a.due_at)}` : ""}</span>
                <span className="text-slate-500">{t("handed in", "сдали")} {a.submitted}/{a.total}</span>
              </button>
              {a.mode === "homework" && (
                <Link to={`/live/${a.id}`} className="mt-1 inline-block rounded-lg border border-brand px-3 py-1 text-xs text-brand">
                  {t("Students' answers (also unfinished)", "Ответы учеников (и несданные)")}
                </Link>
              )}
              {a.mode === "lesson" && (
                <Link to={`/live/${a.id}`} className="mt-1 inline-block rounded-lg bg-brand px-3 py-1 text-xs text-white">
                  {t("Open the live lesson panel", "Открыть панель живого урока")}
                </Link>
              )}
              {open === a.id && (
                <ul className="mt-2 space-y-1 rounded-lg bg-slate-50 p-2">
                  {results.data?.map((r) => (
                    <li key={r.student_id} className="flex justify-between gap-2">
                      <span>{r.full_name}<OutcomeLine o={r.outcome} className="flex" /></span>
                      <span className="text-slate-600">
                        {statusName[r.status]}{r.score !== null ? ` · ${r.score}/${r.max_score}` : ""}
                      </span>
                    </li>
                  ))}
                  {results.data?.length === 0 && <li className="text-slate-500">{t("No students in the group.", "В группе нет учеников.")}</li>}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function LessonEditor() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const lesson = useQuery({ queryKey: ["lesson", id], queryFn: () => api<Lesson>(`/lessons/${id}`) });
  const [pageIdx, setPageIdx] = useState(0);
  const [introFor, setIntroFor] = useState<number | null>(null);
  const [preview, setPreview] = useState(false);
  const [practice, setPractice] = useState<Record<number,any>>({});
  const [showSource, setShowSource] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["lesson", id] });
  const run = (p: Promise<unknown>) => p.then(refresh).catch((e) => setError(errorText(e)));

  const le = lesson.data;
  if (lesson.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!le) return <Card><ErrorLine text={errorText(lesson.error)} /></Card>;
  const practiceIds = shortPrep(le);
  const skipIntro = !!practiceIds && introFor !== le.id;
  const pages = skipIntro ? le.pages.slice(1) : le.pages;
  const page = pages.includes(le.pages[pageIdx]) ? le.pages[pageIdx] : pages[0];

  const move = (i: number, dir: -1 | 1) => {
    const ids = page.blocks.map((b) => b.id);
    [ids[i], ids[i + dir]] = [ids[i + dir], ids[i]];
    run(api(`/pages/${page.id}/reorder`, { method: "POST", json: { block_ids: ids } }));
  };

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_320px]" style={themeStyle(le.theme)}>
      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <Link to={`/courses/${le.course_id}`} className="text-sm text-slate-500">← {le.course_title}</Link>
          <h1 className="text-xl font-semibold">{le.title}</h1>
          {!le.editable && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-500">{t("view only", "только просмотр")}</span>}
          <HomeworkLink le={le} onSave={(homework_id) => run(api(`/lessons/${le.id}`, { method: "PATCH", json: { homework_id } }))} />
          <label className="ml-auto flex items-center gap-2 text-sm">
            <input type="checkbox" checked={preview} onChange={(e) => setPreview(e.target.checked)} />
            {t("Student view", "Как видит ученик")}
          </label>
        </div>

        {practiceIds && <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm">
          <label className="flex cursor-pointer items-center gap-2 text-base font-semibold text-slate-900">
            <input type="checkbox" className="h-5 w-5 accent-brand" checked={!skipIntro} onChange={(e) => {
              setIntroFor(e.target.checked ? le.id : null);
              setPageIdx(e.target.checked ? 0 : 1);
              setPreview(true);
            }} />
            {t("Show beginner explanations", "Показать пояснения для начинающих")}
          </label>
          <span aria-live="polite" className="text-slate-600">
            {skipIntro
              ? t("Hidden. Check to include the introduction in the next homework assignment.",
                  "Скрыто. Поставьте галочку, чтобы добавить вводную часть в следующее домашнее задание.")
              : t("The next assignment includes the introduction. This resets after you assign it.",
                  "Вводная часть войдёт в следующее задание. После назначения галочка снимется.")}
          </span>
        </div>}
        <div className="flex flex-wrap items-center gap-1">
          {pages.map((p, i) => (
            <button key={p.id} onClick={() => setPageIdx(le.pages.indexOf(p))}
              className={`rounded-lg px-3 py-1.5 text-sm ${p.id === page.id ? "bg-brand text-white" : "bg-white text-slate-600 border border-slate-200"}`}>
              {p.title ? serverText(p.title) : t(`Page ${i + 1}`, `Страница ${i + 1}`)}
              {p.blocks.some((b) => le.source?.flags?.[String(b.id)]) && <span className="ml-1 text-amber-500">⚠</span>}
            </button>
          ))}
          {le.editable && (
            <button className={actBtn("brand", "md")}
              onClick={() => run(api(`/lessons/${le.id}/pages`, { method: "POST", json: {} }).then(() => setPageIdx(le.pages.length)))}>
              + {t("page", "страница")}
            </button>
          )}
        </div>

        {le.source?.sha256 && (
          <div className={`flex flex-wrap items-center gap-3 rounded-xl p-3 text-sm ${le.source.reviewed ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-900"}`}>
            <span>
              {t("Imported from", "Импортировано из")} <b>{le.source.file_name}</b>{le.source.part ? ` (${le.source.part})` : ""}.{" "}
              {le.source.reviewed
                ? t("Checked.", "Проверено.")
                : `${t("Not checked", "Не проверено")}${Object.keys(le.source.flags ?? {}).length ? `, ${t("notes", "замечаний")}: ${Object.keys(le.source.flags ?? {}).length}` : ""}.`}
            </span>
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={showSource} onChange={(e) => setShowSource(e.target.checked)} />
              {t("original text alongside", "исходный текст рядом")}
            </label>
            {le.editable && (
              <button className="ml-auto rounded-lg border border-current px-3 py-1"
                onClick={() => run(api(`/lessons/${le.id}`, { method: "PATCH", json: { reviewed: !le.source.reviewed } }))}>
                {le.source.reviewed ? t("Remove the mark", "Снять отметку") : t("Mark the lesson as checked", "Отметить урок проверенным")}
              </button>
            )}
          </div>
        )}

        {le.editable && !preview && (
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-3 text-sm">
            <input className="rounded-md border border-slate-300 px-2 py-1" placeholder={t("Page title", "Название страницы")} defaultValue={page.title}
              key={`t${page.id}`} onBlur={(e) => e.target.value !== page.title && run(api(`/pages/${page.id}`, { method: "PATCH", json: { title: e.target.value } }))} />
            <span className="text-slate-500">{t("Layout", "Макет")}:</span>
            {PRESETS.map((p) => (
              <label key={p.id} className="flex items-center gap-1" title={t(PRESET_EN[p.id]?.hint ?? p.hint, p.hint)}>
                <input type="radio" checked={(page.layout.preset ?? "single") === p.id}
                  onChange={() => run(api(`/pages/${page.id}`, { method: "PATCH", json: { layout: { ...page.layout, preset: p.id } } }))} />
                {t(PRESET_EN[p.id]?.label ?? p.label, p.label)}
              </label>
            ))}
            {page.blocks.some((b) => b.type === "choice") &&
              page.blocks.some((b) => b.type === "text" && !b.content?.teacher_only && (b.content?.text ?? "").length >= PASSAGE_CHARS) && (
              // reading tasks (10.12.2026): the words of the text that prove each answer, for checking students' evidence
              <button className={actBtn("muted", "sm")}
                title={t("AI finds the words of the text that prove each right answer; they appear as “> …” lines in the questions, check them.",
                  "AI найдёт в тексте слова, которые доказывают каждый правильный ответ; они появятся строками «> …» в вопросах — проверьте их.")}
                onClick={() => run(api<{ questions: number; found: number; already: number }>(`/pages/${page.id}/evidence/suggest`, { method: "POST" })
                  .then((r) => alert(t(`Evidence found: ${r.found}. Already had it: ${r.already}. Questions: ${r.questions}.`,
                    `Найдено доказательств: ${r.found}. Уже было: ${r.already}. Вопросов: ${r.questions}.`))))}>
                📎 {t("AI: find the evidence", "AI: найти доказательства")}
              </button>
            )}
            {le.pages.length > 1 && (
              <button className={`ml-auto ${actBtn("danger", "sm")}`}
                onClick={() => confirm(t("Delete the page with all its blocks?", "Удалить страницу со всеми блоками?")) && run(api(`/pages/${page.id}`, { method: "DELETE" }).then(() => setPageIdx(0)))}>
                {t("delete page", "удалить страницу")}
              </button>
            )}
          </div>
        )}
        <ErrorLine text={error} />

        {preview && (page.layout.optional_practice || page.blocks.some(b => /^(lex|link)\d+_/.test(b.content.cards?.[0]?.id) || /^Rebuild the (paragraph|report|essay)\./.test(b.content.instruction))) ? <PracticePreview key={page.id} page={page} /> : preview ? (
          <PageGrid layout={page.layout} blocks={page.blocks.filter((b) => !(b.type === "text" && b.content.teacher_only))}
            render={(b) => {
              const ref = b.content.clinic?.ref ?? b.content.read_ref;
              const saved = ref && practice[le.pages.flatMap(p=>p.blocks).find(x=>x.content.draft_ref===ref)?.id ?? -1];
              return <div key={b.id} className={`border-slate-200 ${cardClass(b)}`}>
                <BlockView id={b.id} type={b.type} previewClinic
                  original={saved?.text} originalParts={saved?.parts}
                  value={practice[b.id]} onChange={v=>setPractice(prev=>({...prev,[b.id]:v}))}
                  content={(le.source?.guided_listening || le.source?.protected_paper) && isScript(b)
                    ? { script: true, hidden: true, text: "" } : b.content} />
              </div>;
            }} />
        ) : (
          <div className={le.source?.sha256 && showSource ? "grid gap-4 2xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]" : ""}>
          {le.source?.sha256 && showSource && (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm 2xl:sticky 2xl:top-4 2xl:max-h-[calc(100vh-2rem)] 2xl:self-start 2xl:overflow-y-auto">
              <p className="mb-2 text-xs uppercase tracking-wide text-slate-400">{t("Original text from the docx", "Исходный текст из docx")}</p>
              {(le.source.pages?.[String(page.id)] ?? []).map((line, i) => (
                <p key={i} className={`whitespace-pre-wrap py-0.5 ${line.startsWith("• ") ? "pl-3" : ""}`}>{line}</p>
              ))}
              {!le.source.pages?.[String(page.id)]?.length && <p className="text-slate-500">{t("No original for this page.", "Для этой страницы исходника нет.")}</p>}
            </div>
          )}
          <div className="min-w-0 space-y-4">
            {!page.blocks.length && <Card><Empty>{t("No blocks on this page yet.", "На странице пока нет блоков.")}</Empty></Card>}
            {page.blocks.map((b, i) => (
              <BlockCard key={`${b.id}-${JSON.stringify(b.content).length}`} block={b} page={page} editable={le.editable}
                first={i === 0} last={i === page.blocks.length - 1} onMove={(d) => move(i, d)} onChanged={refresh}
                flags={le.source?.flags?.[String(b.id)]} />
            ))}
            {le.editable && <NewBlock pageId={page.id} onCreated={refresh} />}
          </div>
          </div>
        )}
      </div>
      <div className="space-y-4">
        {le.source?.teacher_reference
          ? <p className="text-sm text-slate-600">{t("Teacher reference", "Материал для преподавателя")}</p>
          : <AssignPanel key={le.id} lessonId={le.id} protectedPaper={Boolean(le.source?.protected_paper)}
              guided={!!le.source?.guided_listening} shortIds={skipIntro ? practiceIds : undefined}
              onAssigned={() => { if (practiceIds) { setIntroFor(null); setPageIdx(1); } }} />}
        <p className="px-1 text-xs text-slate-500">
          {t("In the editor, the right answers are green. The student doesn't see them, and after handing in sees them only if the result is shown straight away.",
            "В редакторе правильные ответы подсвечены зелёным. Ученик их не видит, а после сдачи — только если результат открыт сразу.")}
        </p>
      </div>
    </div>
  );
}

/** «Домашка к уроку»: its pages follow the lesson's on a live lesson, so whoever finishes
 *  early goes on with the homework (06.12.2026). */
function HomeworkLink({ le, onSave }: { le: Lesson; onSave: (id: number | null) => void }) {
  const t = useT();
  const course = useQuery({ queryKey: ["course", String(le.course_id)], queryFn: () => api<Course>(`/courses/${le.course_id}`) });
  const lessons = (course.data?.units ?? []).flatMap((u) => u.lessons.map((l) => ({ ...l, unit: u.title })));
  const hw = lessons.find((l) => l.id === le.homework_id);
  if (!le.editable)
    return hw ? <Link to={`/lessons/${hw.id}`} className="text-sm text-slate-500 underline">{t("Homework", "Домашка")}: {hw.title}</Link> : null;
  return (
    <label className="flex items-center gap-1.5 text-sm text-slate-500" title={t("On a live lesson, the homework pages come after the lesson pages", "На живом уроке страницы домашки идут после страниц урока")}>
      {t("Homework", "Домашка")}:
      <select className="max-w-56 rounded-md border border-slate-300 px-2 py-1 text-slate-700" value={le.homework_id ?? ""}
        onChange={(e) => onSave(e.target.value ? Number(e.target.value) : null)}>
        <option value="">{t("— none —", "— нет —")}</option>
        {course.data?.units?.map((u) => (
          <optgroup key={u.id} label={u.section ? `${u.section} · ${u.title}` : u.title}>
            {u.lessons.filter((l) => l.id !== le.id).map((l) => <option key={l.id} value={l.id}>{l.title}</option>)}
          </optgroup>
        ))}
      </select>
      {hw && <Link to={`/lessons/${hw.id}`} className="underline">{t("open", "открыть")}</Link>}
    </label>
  );
}

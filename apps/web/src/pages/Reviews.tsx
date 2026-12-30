import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { FeedbackView } from "../blocks/Feedback";
import { DraftFields, WritingClinic } from "../blocks/WritingClinic";
import { Highlighted } from "../blocks/Views";
import { fmtDateTime } from "../lib/access";
import { api, errorText, type Costs, type ReviewFull, type ReviewRow } from "../lib/api";
import { RichText } from "../lib/text";
import { Button, Card, Empty, ErrorLine } from "../lib/ui";
import { tr, trTable, useT } from "../lib/i18n";

export const KIND: Record<string, string> = trTable({
  ege_37: ["EGE 37", "ЕГЭ 37"], ege_38: ["EGE 38", "ЕГЭ 38"], ielts_t1: ["IELTS T1", "IELTS T1"],
  ielts_t1a: ["IELTS T1 Academic", "IELTS T1 Academic"], ielts_t1g: ["IELTS T1 General", "IELTS T1 General"],
  ielts_t2: ["IELTS T2", "IELTS T2"], writing: ["writing", "письмо"], speaking: ["speaking", "устный ответ"],
  ege_oral_2: ["EGE speaking 2", "ЕГЭ устн. 2"], ege_oral_3: ["EGE speaking 3", "ЕГЭ устн. 3"],
  ege_oral_4: ["EGE speaking 4", "ЕГЭ устн. 4"], ielts_speaking: ["IELTS Speaking", "IELTS Speaking"],
  lesson_transcript: ["lesson transcript", "расшифровка урока"], lesson_notes: ["lesson notes", "конспект урока"],
  errors_extract: ["marking mistakes", "разметка ошибок"], explain: ["“why it's wrong”", "«почему ошибка»"],
  ocr: ["photo → text", "фото → текст"], hw_summary: ["homework summary", "сводка по ДЗ"],
  speaking_stt: ["speaking transcript", "расшифровка устного ответа"], vocab_gen: ["words: exercises", "слова: задания"],
  vocab_check: ["words: sentence check", "слова: проверка предложений"], vocab_enrich: ["words: cards", "слова: карточки"],
});

function statusBadge(r: ReviewRow) {
  if (r.approved) return [tr("approved", "одобрено"), "bg-emerald-50 text-emerald-700"];
  if (r.returned) return [tr("sent back", "на доработке"), "bg-amber-50 text-amber-700"];
  return {
    queued: [tr("in the queue", "в очереди"), "bg-slate-100 text-slate-600"],
    processing: [tr("AI is checking", "проверяет AI"), "bg-slate-100 text-slate-600"],
    ready: [tr("waiting for you", "ждёт вас"), "bg-indigo-50 text-indigo-700"],
    failed: [tr("AI error", "ошибка AI"), "bg-red-50 text-red-700"],
    skipped: [tr("no AI (limit)", "без AI (лимит)"), "bg-amber-50 text-amber-700"],
  }[r.status];
}

export function ReviewList() {
  const t = useT();
  const [pending, setPending] = useState(true);
  const list = useQuery({
    queryKey: ["reviews", pending],
    queryFn: () => api<ReviewRow[]>(`/reviews?pending=${pending}`),
    refetchInterval: 30_000,
  });
  return (
    <Card title={t("Reviews", "Проверка работ")}
      actions={
        <div className="flex gap-1 rounded-lg bg-slate-100 p-1 text-sm">
          {[true, false].map((p) => (
            <button key={String(p)} onClick={() => setPending(p)}
              className={`rounded-md px-3 py-1 ${pending === p ? "bg-white shadow-sm" : "text-slate-600"}`}>
              {p ? t("Waiting for review", "Ждут проверки") : t("All", "Все")}
            </button>
          ))}
        </div>
      }>
      {list.isLoading ? (
        <Empty>{t("Loading…", "Загрузка…")}</Empty>
      ) : !list.data?.length ? (
        <Empty>{pending ? t("Everything is checked.", "Всё проверено.") : t("No work yet.", "Работ пока нет.")}</Empty>
      ) : (
        <ul className="divide-y divide-slate-100 text-sm">
          {list.data.map((r) => {
            const [label, cls] = statusBadge(r);
            return (
              <li key={r.id}>
                <Link to={`/reviews/${r.id}`} className="flex flex-wrap items-center gap-3 rounded-lg px-2 py-2 hover:bg-slate-50">
                  <span className="w-28 tabular-nums text-slate-500">{fmtDateTime(r.created_at, false)}</span>
                  <span className="min-w-0 flex-1"><b>{r.student_name}</b> · {r.lesson_title}</span>
                  <span className="text-xs text-slate-500">{KIND[r.kind] ?? r.kind}</span>
                  {r.score != null && <span className="tabular-nums">{r.score}/{r.max_score}</span>}
                  <span className={`rounded-full px-2 py-0.5 text-xs ${cls}`}>{label}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}

function DraftEditor({ value, change, setScore, task1 }: {
  value: ReviewFull["ai"]; change: (v: ReviewFull["ai"]) => void;
  setScore: (s: string) => void; task1: boolean;
}) {
  const t = useT();
  const field = "block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800";
  const list = value.criteria ?? [];
  function update(i: number, patch: { score?: number | null; comment?: string }) {
    const criteria = list.map((c, j) => i === j ? {...c, ...patch} : c);
    change({...value, criteria});
    if (patch.score !== undefined) {
      // the Pronunciation band is empty until the teacher listens and sets it
      if (task1) setScore(criteria.some((c) => c.score == null) ? "" : String(Math.floor(criteria.reduce((n, c) => n + (c.score ?? 0), 0) / 2) / 2));
      else if (criteria.length === 1) setScore(String(patch.score ?? ""));
    }
  }
  return <div className="space-y-4 text-sm">
    {list.map((c, i) => <div key={i} className="space-y-2 border-b border-slate-200 pb-4">
      <label className="flex items-center justify-between gap-2 font-semibold">
        <span>{c.code} {c.name}</span>
        <span className="flex items-center gap-1">
          <input type="number" min={0} max={c.max ?? undefined} step={task1 ? 1 : 0.5}
            className="w-16 rounded-lg border border-slate-300 p-2" value={c.score ?? ""} placeholder={c.score == null ? "?" : undefined}
            onChange={e => update(i, {score: e.target.value === "" ? null : Number(e.target.value)})} /> / {c.max}
        </span>
      </label>
      <textarea className={field} rows={5} aria-label={c.name} value={c.comment} onChange={e => update(i, {comment:e.target.value})} />
    </div>)}
    {(["summary","strengths","transcript"] as const).map(key => value[key] != null &&
      <label key={key} className="block font-medium">{key === "summary" ? t("Summary","Итог") : key === "strengths" ? t("Strengths","Сильные стороны") : t("Transcript","Расшифровка")}
        <textarea className={field} rows={3} value={value[key]} onChange={e => change({...value,[key]:e.target.value})} />
      </label>)}
    <label className="block font-medium">{t("Next steps · one per line","Рекомендации · по одной на строку")}
      <textarea className={field} rows={5} value={value.recommendations?.join("\n") ?? ""}
        onChange={e => change({...value,recommendations:e.target.value.split("\n")})} />
    </label>
    {value.errors?.map((error,i) => <div className="rounded-xl bg-slate-50 p-3 space-y-2" key={i}>
      {(["quote","correction","type","explanation"] as const).map((key,j) => <label key={key} className="block">
        {[t("Student wording","Цитата"),t("Correction","Исправление"),t("Category","Категория"),t("Explanation","Объяснение")][j]}
        <textarea className={field} rows={key==="explanation"?3:1} value={error[key]}
          onChange={e=> change({...value,errors:value.errors?.map((x,n)=>n===i?{...x,[key]:e.target.value}:x)})}/>
      </label>)}
      <button className="text-red-700" onClick={()=>change({...value,errors:value.errors?.filter((_,j)=>i!==j)})}>{t("Remove correction","Удалить исправление")}</button>
    </div>)}
    <button className="text-brand underline" onClick={()=>change({...value,errors:[...(value.errors??[]),{quote:"",correction:"",type:"grammar",explanation:""}]})}>{t("Add correction","Добавить исправление")}</button>
  </div>
}

/** Whole bands per criterion, half bands overall: IELTS writing, and speaking where the teacher sets Pronunciation. */
const wholeBands = (kind: string, draft: ReviewFull["ai"] | null) => ["ielts_t1a", "ielts_t2"].includes(kind)
  || (kind === "ielts_speaking" && !!draft?.criteria?.some((c) => c.code === "P"));

export function ReviewPage() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["review", id],
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    queryFn: () => api<ReviewFull>(`/reviews/${id}`),
    refetchInterval: (x) => (x.state.data && ["queued", "processing"].includes(x.state.data.status) ? 5000 : false),
  });
  const [draft, setDraft] = useState<ReviewFull["ai"]>();
  const [score, setScore] = useState("");
  const [comment, setComment] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!q.data) return;
    const f = q.data.final?.score != null ? q.data.final : q.data.ai;
    setDraft(q.data.block.content.approve_feedback && f?.format === "structured" ? f : undefined);
    setScore(f?.score != null && !f.criteria?.some((c) => c.score == null) ? String(f.score) : "");
    setComment(q.data.final?.teacher_comment ?? "");
  }, [q.data]);
  const act = useMutation({
    mutationFn: (fn: () => Promise<ReviewFull>) => fn(),
    onSuccess: (r) => {
      qc.setQueryData(["review", id], r);
      qc.invalidateQueries({ queryKey: ["reviews"] });
      setError(null);
    },
    onError: (e) => setError(errorText(e)),
  });
  const r = q.data;
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!r) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  const ai = r.ai && Object.keys(r.ai).length ? { ...r.ai, status: "ready" as const } : null;

  const busy = r.block.content.approve_feedback && (r.returned || ["queued","processing"].includes(r.status));
  const numeric = Number(score.replace(",", "."));
  const invalid = draft && (!score.trim() || !Number.isFinite(numeric) || numeric < 0 || numeric > (draft.max_score ?? 10) ||
    (wholeBands(r.kind, draft) && (numeric*2%1 !== 0 || draft.criteria?.some(c=>c.score==null||!Number.isInteger(c.score)||c.score<0||c.score>9))));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/reviews" className="text-sm text-slate-500">← {t("Reviews", "Проверка")}</Link>
        <h1 className="text-xl font-semibold">{r.student_name}</h1>
        <span className="text-sm text-slate-500">{r.lesson_title} · {KIND[r.kind] ?? r.kind} · {fmtDateTime(r.created_at)}</span>
        <Link to={`/students/${r.student_id}`} className="text-sm text-brand underline">{t("student's page", "карточка ученика")}</Link>
      </div>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card title={t("Student's work", "Работа ученика")}>
          <div className="mb-3 rounded-lg bg-slate-50 p-3 text-sm"><RichText text={r.block.content.prompt ?? ""} /></div>
          {r.block.content.approve_feedback && r.block.content.instruction && <div className="mb-3 text-sm text-slate-600"><RichText text={r.block.content.instruction} /></div>}
          {r.block.content.teacher_questions && <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
            <p className="mb-1 font-semibold text-amber-900">{t("Your questions", "Ваши вопросы")}</p>
            <RichText text={r.block.content.teacher_questions} /></div>}
          {!!r.context_notes?.length && <details open={r.kind === "ielts_t2"} className="mb-4 rounded-lg border p-3 text-sm">
            <summary className="cursor-pointer font-semibold">{t("Exercise materials","Материалы задания")}</summary>
            {r.context_notes.map((s,i)=><div className="mt-3" key={i}><RichText text={s}/></div>)}
          </details>}
          {r.figures?.map((url,i)=><a key={url} href={url} target="_blank" rel="noreferrer" className="mb-4 block text-sm text-brand">
            <img src={url} alt={t("Source figure","Исходная иллюстрация")+" "+(i+1)} className="mb-2 w-full" />
            {t("Open original figure","Открыть оригинал")} ↗</a>)}
          {r.tables?.map((table,i)=><div key={i} className="mb-4 overflow-auto text-sm">
            <table><caption className="font-semibold">{table.caption}</caption><tbody>
              {table.rows.map((row,j)=><tr key={j} className={j===0?"font-semibold bg-slate-100":""}>{row.map((v,k)=><td key={k} className="border p-2">{v}</td>)}</tr>)}
            </tbody></table></div>)}
          {r.block.type === "speaking" ? (
            <audio controls src={`/api/reviews/${r.id}/audio`} className="w-full" />
          ) : r.block.content.clinic ? (
            <WritingClinic id={r.id} type="writing" content={r.block.content} value={r.answer} readOnly highlight={draft?.errors ?? ai?.errors} />
          ) : r.block.content.draft_fields?.length && r.answer?.parts?.length === r.block.content.draft_fields.length ? (
            // several questions in one task: each answer under its question, as the student saw it
            <DraftFields id={r.id} type="writing" content={r.block.content} value={r.answer} readOnly highlight={draft?.errors ?? ai?.errors} />
          ) : (
            <Highlighted text={r.answer?.text ?? ""} errors={draft?.errors ?? ai?.errors ?? []} />
          )}
          {r.block.answer_key?.sample && (
            <details className="mt-3 text-sm">
              <summary className="cursor-pointer text-slate-500">{t("Model answer", "Образец ответа")}</summary>
              <p className="mt-2 whitespace-pre-wrap">{r.block.answer_key.sample}</p>
            </details>
          )}
        </Card>
        <div className="space-y-4">
          {r.status === "skipped" && <Card>{t("Weekly AI limit reached. You can give feedback manually.","Достигнут недельный лимит. Оставьте комментарий вручную.")}</Card>}
          {r.status === "failed" && (
            <Card>
              <p className="mb-2 text-sm text-red-700">{t("AI couldn't check it", "AI не справился")}: {r.error}</p>
              <Button onClick={() => act.mutate(() => api(`/reviews/${r.id}/retry`, { method: "POST" }))}>{t("Check again", "Проверить ещё раз")}</Button>
            </Card>
          )}
          {["queued", "processing"].includes(r.status) && <Card><Empty>{t("AI is checking the work…", "AI проверяет работу…")}</Empty></Card>}
          {draft ? <Card title={r.approved ? t("Edit approved feedback","Изменить проверку") : t("Review draft","Черновик проверки")}>
            <p className="mb-4 text-sm text-slate-600">{r.approved ? t("Changes appear after you save.","Изменения появятся после сохранения.") : t("Only you can see this draft. Edit it before approval.","Черновик виден только вам до одобрения.")}</p>
            <DraftEditor value={draft} change={setDraft} setScore={setScore} task1={wholeBands(r.kind, draft)} />
            <details className="mt-4"><summary className="cursor-pointer text-sm font-medium">{t("Preview student feedback","Предпросмотр для ученика")}</summary>
              <FeedbackView f={{...draft, status:"ready", approved:true, score:numeric, teacher_comment:comment}} />
            </details>
          </Card> : ai && <FeedbackView f={ai} teacher />}
          <Card title={t("Your decision", "Ваше решение")}>
            <div className="space-y-3 text-sm">
              <label className="flex items-center gap-2">
                {t("Score", "Балл")}
                <input className="w-24 rounded-lg border border-slate-300 px-2 py-1" inputMode="decimal" value={score}
                  onChange={(e) => setScore(e.target.value)} />
                {ai?.max_score != null && <span className="text-slate-500">{t("out of", "из")} {ai.max_score}</span>}
              </label>
              <label className="block">
                <span className="mb-1 block text-slate-600">{t("Comment for the student", "Комментарий ученику")}</span>
                <textarea rows={4} className="w-full rounded-lg border border-slate-300 px-3 py-2" value={comment}
                  onChange={(e) => setComment(e.target.value)} />
              </label>
              <ErrorLine text={error} />
              <div className="flex flex-wrap gap-2">
                {invalid && <ErrorLine text={draft?.criteria?.some((c) => c.score == null)
                  ? t("Listen to the recording and set the Pronunciation band.", "Прослушайте запись и поставьте балл за произношение (Pronunciation).")
                  : t("Check the score and criterion bands.","Проверьте баллы.")} />}
                <Button className="bg-emerald-600" disabled={act.isPending || busy || invalid || (r.block.content.approve_feedback && r.status !== "ready" && !comment.trim())}
                  onClick={() => act.mutate(() => api(`/reviews/${r.id}/approve`, {
                    method: "POST", json: { final: draft, score: score === "" ? null : Number(score.replace(",", ".")), teacher_comment: comment },
                  }))}>
                  {r.approved ? t("Save", "Сохранить") : t("Approve and show the student", "Одобрить и показать ученику")}
                </Button>
                <Button className="bg-amber-600" disabled={act.isPending || busy || !comment.trim()}
                  title={comment.trim() ? "" : t("Write what to fix", "Напишите, что исправить")}
                  onClick={() => act.mutate(() => api(`/reviews/${r.id}/return`, { method: "POST", json: { teacher_comment: comment } }))}>
                  {t("Send back for rework", "Вернуть на доработку")}
                </Button>
              </div>
              <p className="text-xs text-slate-500">
                {r.approved ? t("The student sees your saved feedback.","Ученик видит сохранённый разбор.") : r.returned ? t("Waiting for a revised submission.","Ожидается доработка.") : r.show_results === "immediately"
                  ? t("The student already sees the AI feedback. Approving adds your score and comment.", "Ученик уже видит разбор AI. Одобрение добавит ваш балл и комментарий.")
                  : t("The student will see the feedback only after you approve it.", "Ученик увидит разбор только после вашего одобрения.")}
              </p>
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}

export function AiCosts() {
  const t = useT();
  const qc = useQueryClient();
  const [days, setDays] = useState(30);
  const c = useQuery({ queryKey: ["ai-costs", days], queryFn: () => api<Costs>(`/ai/costs?days=${days}`) });
  const [limit, setLimit] = useState("");
  useEffect(() => {
    if (c.data) setLimit(String(c.data.weekly_limit));
  }, [c.data]);
  const save = useMutation({
    mutationFn: () => api("/ai/settings", { method: "PUT", json: { weekly_limit: Number(limit) } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai-costs"] }),
  });
  const d = c.data;
  const maxDay = Math.max(0.0001, ...(d?.by_day.map((x) => x.usd) ?? [0]));
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{t("AI costs", "Расходы на AI")}</h1>
        <select className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={7}>{t("7 days", "7 дней")}</option><option value={30}>{t("30 days", "30 дней")}</option><option value={90}>{t("90 days", "90 дней")}</option>
        </select>
        {d && <span className="text-sm text-slate-600">{t("total", "всего")} <b>${d.total_usd.toFixed(2)}</b> · {t("requests", "запросов")} {d.calls}</span>}
      </div>
      <Card title={t("By day", "По дням")}>
        {!d?.by_day.length ? <Empty>{t("No costs.", "Расходов нет.")}</Empty> : (
          <div className="flex h-32 items-end gap-1">
            {d.by_day.map((x) => (
              <div key={x.day} className="flex-1 rounded-t bg-brand/70" style={{ height: `${(x.usd / maxDay) * 100}%` }}
                title={`${x.day}: $${x.usd.toFixed(3)}`} />
            ))}
          </div>
        )}
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={t("By kind", "По видам")}>
          <table className="w-full text-sm"><tbody className="divide-y divide-slate-100 tabular-nums">
            {d?.by_kind.map((k) => <tr key={k.kind}><td className="py-1">{KIND[k.kind] ?? k.kind}</td><td className="text-right">{k.calls}</td><td className="text-right">${k.usd.toFixed(3)}</td></tr>)}
          </tbody></table>
        </Card>
        <Card title={t("By student", "По ученикам")}>
          <table className="w-full text-sm"><tbody className="divide-y divide-slate-100 tabular-nums">
            {d?.by_student.map((s) => <tr key={s.student_id}><td className="py-1"><Link to={`/students/${s.student_id}`} className="hover:text-brand">{s.name}</Link></td><td className="text-right">{s.calls}</td><td className="text-right">${s.usd.toFixed(3)}</td></tr>)}
          </tbody></table>
        </Card>
      </div>
      <Card title={t("Limit", "Лимит")}>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          {t("AI checks (writing, speaking, photos) per student per week:", "AI-проверок (письмо, устные ответы, фото) на ученика в неделю:")}
          <input className="w-20 rounded-lg border border-slate-300 px-2 py-1" type="number" min={0} value={limit} onChange={(e) => setLimit(e.target.value)} />
          <Button className="!py-1" disabled={save.isPending} onClick={() => save.mutate()}>{t("Save", "Сохранить")}</Button>
          <span className="text-slate-500">{t("Over the limit, work goes to the teacher without AI.", "Сверх лимита работа уходит учителю без AI.")}</span>
        </div>
      </Card>
    </div>
  );
}

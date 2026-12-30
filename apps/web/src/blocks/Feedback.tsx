import type { Feedback } from "../lib/api";
import { RichText, Said } from "../lib/text";
import { trTable, useT } from "../lib/i18n";

const TYPES: Record<string, string> = trTable({
  grammar: ["grammar", "грамматика"], vocabulary: ["vocabulary", "лексика"], spelling: ["spelling", "орфография"],
  punctuation: ["punctuation", "пунктуация"], style: ["style", "стиль"], content: ["content", "содержание"],
});

/** AI / teacher review of a written or spoken answer. */
export function FeedbackView({ f, teacher = false }: { f: Feedback; teacher?: boolean }) {
  const t = useT();
  if (f.status === "pending")
    return <Note tone="slate">{t("Your submission is being reviewed. You can return to this page later.", "Работа на проверке. Вы можете вернуться к ней позже.")}</Note>;
  if (f.status === "waiting_teacher") return <Note tone="slate">{t("Work handed in; feedback will appear after your teacher checks it.", "Работа сдана, разбор появится после проверки учителем.")}</Note>;
  if (f.status === "skipped")
    return <Note tone="amber">{f.reason === "weekly_limit" ? t("No AI checks left this week — your teacher will check the work.", "Лимит AI-проверок на неделю исчерпан — работу проверит учитель.") : t("No automatic check was made.", "Автоматическая проверка не выполнялась.")}</Note>;

  const pct = f.score != null && f.max_score ? f.score / f.max_score : null;
  return (
    <div className="space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <b className="text-base">{t("Feedback", "Разбор")}</b>
        {f.score != null && (
          <span className={`rounded-full px-2.5 py-0.5 font-semibold tabular-nums ${pct !== null && pct >= 0.75 ? "bg-emerald-100 text-emerald-800" : pct !== null && pct >= 0.5 ? "bg-amber-100 text-amber-800" : "bg-red-100 text-red-800"}`}>
            {f.band != null ? `Band ${f.score}` : `${f.score} / ${f.max_score}`}
          </span>
        )}
        {f.word_count != null && <span className="text-slate-500">{t("words", "слов")}: {f.word_count}</span>}
        {/* who the feedback is from (12.12.2026): the teacher's confirmed or edited review, or AI's */}
        {f.approved || f.returned
          ? <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-800">{t("Reviewed by your teacher", "Проверено учителем")}</span>
          : <span className="rounded-full bg-brand/10 px-2 py-0.5 text-xs font-semibold text-brand">{t("AI feedback", "Разбор AI")}</span>}
        {f.returned && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-800">{t("sent back for rework", "на доработке")}</span>}
      </div>
      {f.teacher_comment && (
        <div className="rounded-lg border-l-4 border-brand bg-white p-3">
          <p className="mb-1 text-xs font-medium text-slate-500">{t("Teacher's comment", "Комментарий учителя")}</p>
          <p className="whitespace-pre-wrap">{f.teacher_comment}</p>
        </div>
      )}
      {f.notice && <Note tone="amber">{f.notice}</Note>}
      {!!f.criteria?.length && (
        // a table on wide screens; on a phone each criterion is a small block (name + score, comment below)
        <div className="divide-y divide-indigo-100">
          {f.criteria.map((c, i) => (
            <div key={i} className="grid grid-cols-[1fr_auto] gap-x-3 py-1.5 sm:grid-cols-[12rem_4rem_1fr]">
              <span><b>{c.code}</b> {c.name}</span>
              <span className="tabular-nums">{c.score}{c.max != null ? ` / ${c.max}` : ""}</span>
              <span className="col-span-2 text-slate-700 sm:col-span-1"><Said text={c.comment} /></span>
            </div>
          ))}
        </div>
      )}
      {f.format === "ege" && f.text && (
        <details open={!f.criteria?.length || teacher} className="rounded-lg bg-white p-3">
          <summary className="cursor-pointer text-slate-600">{t("Detailed feedback by criteria", "Подробный разбор по критериям")}</summary>
          <div className="mt-2"><RichText text={f.text} /></div>
        </details>
      )}
      {f.summary && <p><Said text={f.summary} /></p>}
      {f.strengths && <p><span className="font-medium text-emerald-700">{t("Went well", "Получилось")}: </span><Said text={f.strengths} /></p>}
      {!!f.errors?.length && (
        <div>
          <p className="mb-1 font-medium">{t("Mistakes", "Ошибки")}</p>
          <ul className="space-y-1">
            {f.errors.map((e, i) => (
              <li key={i}>
                <span className="text-red-700 line-through decoration-red-400">{e.quote}</span> →{" "}
                <span className="font-medium text-emerald-700">{e.correction}</span>
                <span className="text-slate-500"> · {TYPES[e.type] ?? e.type}. <Said text={e.explanation} /></span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {!!f.recommendations?.length && (
        <div>
          <p className="mb-1 font-medium">{t("What to do next", "Что делать дальше")}</p>
          <ol className="list-decimal space-y-0.5 pl-5">{f.recommendations.map((r, i) => <li key={i}><Said text={r} /></li>)}</ol>
        </div>
      )}
      {f.transcript && (
        <details className="rounded-lg bg-white p-3">
          <summary className="cursor-pointer text-slate-600">{t("Answer transcript", "Расшифровка ответа")}</summary>
          <p className="mt-2 whitespace-pre-wrap">{f.transcript}</p>
        </details>
      )}
    </div>
  );
}

function Note({ tone, children }: { tone: "slate" | "amber"; children: React.ReactNode }) {
  return (
    <p className={`rounded-lg p-3 text-sm ${tone === "amber" ? "bg-amber-50 text-amber-800" : "bg-slate-100 text-slate-600"}`}>{children}</p>
  );
}

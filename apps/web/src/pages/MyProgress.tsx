import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { fmtDate } from "../lib/access";
import { api, errorText, type HistoryRow } from "../lib/api";
import { RichText } from "../lib/text";
import { Empty, ErrorLine } from "../lib/ui";
import { useT } from "../lib/i18n";
import { MySeason } from "./Season";
import { StatsView, type StudentStatsData } from "./Stats";

/** Progress (12.12.2026): every lesson, homework and bot-checked task once, newest first, with who
 *  reviewed it — then the skills and results charts. A platform work opens the same page as the
 *  homework (its feedback inside); a task from Telegram opens the bot's feedback here. */

const num = (x: number) => (Number.isInteger(x) ? String(x) : x.toFixed(1));

function useLabels() {
  const t = useT();
  return {
    kind: (r: HistoryRow) =>
      r.kind === "classwork" ? t("Classwork", "Классная работа")
        : r.kind === "homework" ? t("Homework", "Домашняя работа")
          : r.kind === "mock_test" ? t("Mock test", "Пробник")
            : t("Writing", "Письмо"),
    title: (r: HistoryRow) => {
      if (r.title) return r.title;
      if (r.kind === "mock_test") return r.task ? t(`EGE mock test · variant ${r.task}`, `Пробник ЕГЭ · вариант ${r.task}`) : t("EGE mock test", "Пробник ЕГЭ");
      if (r.key.startsWith("tg:ielts")) return `IELTS Writing ${r.task.replace(/^task_?/i, "Task ")}`.trim();
      return /^\d+$/.test(r.task) ? t(`EGE task ${r.task}`, `ЕГЭ, задание ${r.task}`) : r.task || t("Task", "Задание");
    },
    source: (r: HistoryRow) => (r.source === "telegram" ? "Telegram" : "AlexMentor"),
    feedback: (r: HistoryRow) =>
      r.feedback === "teacher" ? t("Reviewed by your teacher", "Проверено учителем")
        : r.feedback === "ai" ? t("AI feedback", "Разбор AI")
          : r.feedback === "pending" ? t("Being checked", "На проверке")
            : r.status === "in_progress" ? t("In progress", "В работе") : "",
    score: (r: HistoryRow) =>
      r.band !== null ? `Band ${num(r.band)}` : r.score !== null && r.max_score ? `${num(r.score)} / ${num(r.max_score)}` : "",
  };
}

function BotFeedback({ row, onClose }: { row: HistoryRow; onClose: () => void }) {
  const t = useT();
  const L = useLabels();
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    // the dialog goes away with the component; closing it here would fire onClose on a remount
    if (box.current && !box.current.open) box.current.showModal?.();
  }, []);
  return (
    <dialog ref={box} onClose={onClose} aria-labelledby="bot-feedback-title"
      className="hub-dialog w-[min(42rem,calc(100vw-2rem))] max-h-[85vh] overflow-y-auto">
      <h3 id="bot-feedback-title" tabIndex={-1} autoFocus className="text-xl font-semibold text-ink outline-none">{L.title(row)} {L.score(row) && <span className="text-brand">· {L.score(row)}</span>}</h3>
      <p className="mt-1 text-sm text-slate-600">Telegram · {row.at ? fmtDate(row.at) : ""} · {L.feedback(row)}</p>
      {row.prompt && (
        <details className="mt-3 rounded-lg bg-slate-50 p-3 text-sm">
          <summary className="cursor-pointer text-slate-600">{t("The task", "Задание")}</summary>
          <p className="mt-2 whitespace-pre-wrap">{row.prompt}</p>
        </details>
      )}
      <div className="mt-3 text-sm"><RichText text={row.text} /></div>
      <form method="dialog" className="mt-4">
        <button className="hub-button px-4">{t("Close", "Закрыть")}</button>
      </form>
    </dialog>
  );
}

export function MyProgress() {
  const t = useT();
  const L = useLabels();
  const history = useQuery({ queryKey: ["my-history"], queryFn: () => api<HistoryRow[]>("/my/history") });
  const stats = useQuery({ queryKey: ["my-stats"], queryFn: () => api<StudentStatsData>("/my/stats") });
  const [open, setOpen] = useState<HistoryRow | null>(null);
  const [filter, setFilter] = useState<"all" | "classwork" | "homework" | "telegram">("all");
  const rows = history.data ?? [];
  const reviewed = rows.filter((r) => r.feedback === "ai" || r.feedback === "teacher").length;
  const shown = rows.filter((r) =>
    filter === "all" ? true : filter === "telegram" ? r.source === "telegram" : r.source === "platform" && r.kind === filter);
  const hasBot = rows.some((r) => r.source === "telegram");
  const tabs: [typeof filter, string][] = [
    ["all", t("All", "Все")],
    ["classwork", t("Classwork", "Классные")],
    ["homework", t("Homework", "Домашние")],
    ...(hasBot ? [["telegram", "Telegram"] as [typeof filter, string]] : []),
  ];

  return (
    <section className="space-y-4">
      <div>
        <h2 className="hub-title">{t("Progress", "Прогресс")}</h2>
        <p className="text-sm text-slate-600">{hasBot ? t("Work from AlexMentor and Telegram", "Работы в AlexMentor и в Telegram") : t("Work in AlexMentor", "Работы в AlexMentor")}</p>
      </div>
      <MySeason />
      {history.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : history.error ? <ErrorLine text={errorText(history.error)} /> : (
        <>
          <p className="hub-line"><b className="text-3xl font-semibold text-brand">{reviewed}</b> {t(reviewed === 1 ? "reviewed piece of work" : "reviewed pieces of work", "работ с разбором")}
            <small>{t(`${rows.length} in all`, `всего ${rows.length}`)}</small></p>
          <div>
            <h3 className="mb-1 text-lg font-semibold text-ink">{t("Assignments and feedback", "Работы и разборы")}</h3>
            <div className="mb-2 flex flex-wrap gap-1" role="group" aria-label={t("Show", "Показать")}>
              {tabs.map(([k, label]) => (
                <button key={k} type="button" aria-pressed={filter === k} onClick={() => setFilter(k)}
                  className={`rounded-lg px-2.5 py-1 text-sm ${filter === k ? "bg-brand/10 font-semibold text-brand" : "text-slate-600 hover:bg-slate-100"}`}>{label}</button>
              ))}
            </div>
            {!shown.length ? <Empty>{t("No work here yet.", "Здесь пока нет работ.")}</Empty> : (
              <ul>
                {shown.map((r) => {
                  const fb = L.feedback(r);
                  const line = [L.kind(r), L.source(r), r.at ? fmtDate(r.at) : "", L.score(r)].filter(Boolean).join(" · ");
                  const body = (
                    <>
                      <span className="font-semibold text-ink">{L.title(r)}</span>
                      <small>
                        {line}
                        {fb && <> · <span className={r.feedback === "teacher" ? "font-semibold text-emerald-800" : r.feedback === "ai" ? "font-semibold text-brand" : ""}>{fb}</span></>}
                        {(r.assignment_id || r.text) && " →"}
                      </small>
                    </>
                  );
                  return (
                    <li key={r.key}>
                      {r.assignment_id ? (
                        <Link to={`/a/${r.assignment_id}${r.block_id ? `?block=${r.block_id}` : ""}`} className="hub-line">{body}</Link>
                      ) : r.text ? (
                        <button type="button" onClick={() => setOpen(r)} className="hub-line">{body}</button>
                      ) : <div className="hub-line">{body}</div>}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </>
      )}
      {stats.data && (
        <details className="group">
          <summary className="cursor-pointer text-lg font-semibold text-ink">{t("Skills and results", "Навыки и результаты")}</summary>
          <div className="mt-3"><StatsView s={stats.data} /></div>
        </details>
      )}
      {open && <BotFeedback row={open} onClose={() => setOpen(null)} />}
    </section>
  );
}

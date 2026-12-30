import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { fmtDate } from "../lib/access";
import { api, errorText } from "../lib/api";
import { CopyButton } from "../lib/copy";
import { locale, useT } from "../lib/i18n";
import { mskDay } from "../lib/time";
import { actBtn, Button, Card, Empty, ErrorLine } from "../lib/ui";

interface Report {
  id: number; student_id: number; student_name: string; month: string;
  data: { text: string }; created_at: string; sent_at: string | null;
}

/** "2026-12" moved by n months */
const shift = (month: string, n: number) => {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y!, m! - 1 + n, 1)).toISOString().slice(0, 7);
};
const lastMonth = () => shift(mskDay().slice(0, 7), -1);

function Row({ r }: { r: Report }) {
  const t = useT();
  const qc = useQueryClient();
  const [text, setText] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (json: { text?: string; sent?: boolean }) => api(`/parent-reports/${r.id}`, { method: "PATCH", json }),
    onSuccess: () => { setText(null); qc.invalidateQueries({ queryKey: ["parent-reports"] }); },
  });
  return (
    <li className={`space-y-2 py-3 ${r.sent_at ? "opacity-60" : ""}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Link to={`/students/${r.student_id}`} className="mr-auto font-medium hover:text-brand">{r.student_name}</Link>
        <Link to={`/students/${r.student_id}/report`} className="text-xs text-slate-500 underline">{t("full report (PDF)", "подробный отчёт (PDF)")}</Link>
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={!!r.sent_at} disabled={save.isPending} onChange={(e) => save.mutate({ sent: e.target.checked })} />
          {r.sent_at ? `${t("sent", "отправлен")} ${fmtDate(r.sent_at)}` : t("sent", "отправлен")}
        </label>
      </div>
      {text === null ? (
        <>
          <p className="whitespace-pre-line rounded-lg bg-slate-50 p-3 text-sm">{r.data.text}</p>
          <span className="flex gap-2 text-sm"><CopyButton text={r.data.text} /><button className={actBtn("muted", "sm")} onClick={() => setText(r.data.text)}>{t("edit", "изменить")}</button></span>
        </>
      ) : (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) save.mutate({ text }); }}>
          <textarea autoFocus rows={8} maxLength={5000} className="w-full rounded-lg border border-slate-300 p-3 text-sm" aria-label={t("Text for the parents", "Текст для родителей")} value={text} onChange={(e) => setText(e.target.value)} />
          <span className="flex gap-2"><button className={actBtn("brand", "sm")} disabled={save.isPending}>{t("save", "сохранить")}</button>
            <button type="button" className={actBtn("muted", "sm")} onClick={() => setText(null)}>{t("cancel", "отмена")}</button></span>
        </form>
      )}
      {save.error && <ErrorLine text={errorText(save.error)} />}
    </li>
  );
}

/** «Отчёты родителям» (25.12.2026): made by themselves on the 1st, sent by the teacher. */
export default function ParentReports() {
  const t = useT();
  const qc = useQueryClient();
  const [month, setMonth] = useState(lastMonth);
  const q = useQuery({ queryKey: ["parent-reports", month], queryFn: () => api<Report[]>(`/parent-reports?month=${month}`) });
  const prepare = useMutation({
    mutationFn: () => api("/parent-reports", { method: "POST", json: { month } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["parent-reports"] }),
  });
  const name = new Date(`${month}-15T12:00:00Z`).toLocaleDateString(locale(), { month: "long", year: "numeric" });
  const rows = q.data ?? [];
  return (
    <Card title={t("Reports for parents", "Отчёты родителям")}
      actions={
        <span className="flex items-center gap-2 text-sm">
          <button className={actBtn("muted", "sm")} aria-label={t("Previous month", "Предыдущий месяц")} onClick={() => setMonth(shift(month, -1))}>◀</button>
          <span>{name}</span>
          <button className={actBtn("muted", "sm")} disabled={month >= mskDay().slice(0, 7)} aria-label={t("Next month", "Следующий месяц")} onClick={() => setMonth(shift(month, 1))}>▶</button>
        </span>
      }>
      <p className="mb-3 text-sm text-slate-500">
        {t("On the 1st the platform sums up the past month for every student. Read the text, add a few words, copy it and send it to the parents yourself.",
          "1-го числа платформа сама подводит итоги прошлого месяца по каждому ученику. Прочитайте текст, допишите пару слов, скопируйте и отправьте родителям сами.")}
      </p>
      <Button variant="outline" disabled={prepare.isPending} onClick={() => prepare.mutate()}>
        {rows.length ? t("Count again those not sent", "Пересчитать неотправленные") : t("Prepare now", "Подготовить сейчас")}
      </Button>
      {(q.error || prepare.error) && <ErrorLine text={errorText(q.error ?? prepare.error)} />}
      {q.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : !rows.length ? <Empty>{t("No reports for this month yet.", "За этот месяц отчётов пока нет.")}</Empty>
        : <ul className="mt-3 divide-y divide-slate-100">{rows.map((r) => <Row key={r.id} r={r} />)}</ul>}
    </Card>
  );
}

/** A line on the teacher's home while last month's reports wait to be sent. */
export function ParentReportsNote() {
  const t = useT();
  const month = lastMonth();
  const q = useQuery({ queryKey: ["parent-reports", month], queryFn: () => api<Report[]>(`/parent-reports?month=${month}`) });
  const left = (q.data ?? []).filter((r) => !r.sent_at).length;
  if (!left || Number(mskDay().slice(8)) > 15) return null;
  return (
    <div className="rounded-lg bg-brand/5 p-3 text-sm text-ink">
      {t(`Reports for parents are ready, not sent yet: ${left}.`, `Готовы отчёты родителям за прошлый месяц, ещё не отправлено: ${left}.`)}{" "}
      <Link to="/parent-reports" className="text-brand underline">{t("Open →", "Открыть →")}</Link>
    </div>
  );
}

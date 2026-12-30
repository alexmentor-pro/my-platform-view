import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { fmtDate, fmtDateTime } from "../lib/access";
import { api, errorText } from "../lib/api";
import { plural, serverText, useT } from "../lib/i18n";
import { actBtn, Card, Empty, ErrorLine } from "../lib/ui";

interface Debt {
  assignment_id: number; lesson_id: number; lesson_title: string; student_id: number; student_name: string;
  due_at: string | null; days_late: number; state: "not_started" | "in_progress" | "filled";
  done: number; total: number; nudged_at: string | null;
}

interface PracticeRow {
  assignment_id: number; student_id: number; student_name: string; state: "not_started" | "in_progress" | "done";
  since: string; done: number; total: number; submitted_at: string | null; score: number | null; max_score: number | null; finished: number;
}

const SHORT = 6;

function Row({ d }: { d: Debt }) {
  const t = useT();
  const qc = useQueryClient();
  const nudge = useMutation({
    mutationFn: () => api<{ at: string }>(`/homework/${d.assignment_id}/nudge`, { method: "POST", json: { student_id: d.student_id } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["debts"] }),
  });
  const recent = d.nudged_at && Date.now() - new Date(d.nudged_at).getTime() < 20 * 3600_000;
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
      <span className="min-w-0 flex-1">
        <Link to={`/students/${d.student_id}`} className="font-medium hover:text-brand">{d.student_name}</Link>
        <span className="block text-xs text-slate-500">
          <Link to={`/live/${d.assignment_id}`} className="hover:underline" title={t("Open the answers", "Открыть ответы")}>{serverText(d.lesson_title)}</Link>
          {d.due_at && ` · ${t("due", "срок")} ${fmtDate(d.due_at)}`}
          {" · "}{d.state === "not_started" ? t("not started", "не начато") : t(`done ${d.done} of ${d.total}`, `сделано ${d.done} из ${d.total}`)}
        </span>
      </span>
      {d.days_late > 0 && <span className="rounded-full bg-red-50 px-2 py-0.5 text-xs text-red-700">{t(plural(d.days_late, "day"), `${d.days_late} дн.`)}</span>}
      {recent ? <span className="text-xs text-slate-500">{t("reminded", "напомнили")} {fmtDateTime(d.nudged_at!, false)}</span> : (
        <button className={actBtn("muted", "sm")} disabled={nudge.isPending} onClick={() => nudge.mutate()}
          title={t("A message in Telegram from the bot (10:00–21:00)", "Сообщение от бота в Telegram (с 10:00 до 21:00)")}>{t("remind", "напомнить")}</button>
      )}
      {nudge.error && <span className="w-full"><ErrorLine text={errorText(nudge.error)} /></span>}
    </li>
  );
}

/** Teacher's home: who has not handed in; the work that is all done but «Сдать» was not pressed
 *  stands first (25.12.2026). */
export function DebtsCard() {
  const t = useT();
  const q = useQuery({ queryKey: ["debts"], queryFn: () => api<Debt[]>("/homework/debts"), refetchInterval: 300_000 });
  const [all, setAll] = useState(false);
  const rows = q.data ?? [];
  const filled = rows.filter((d) => d.state === "filled");
  const late = rows.filter((d) => d.state !== "filled");
  return (
    <Card title={`${t("Not handed in", "Не сдали домашку")}${rows.length ? ` (${rows.length})` : ""}`}
      actions={<Link to="/homework" className="text-sm text-brand">{t("all homework →", "все домашки →")}</Link>}>
      {q.error ? <ErrorLine text={errorText(q.error)} /> : q.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty>
        : !rows.length ? <Empty>{t("Everyone has handed in.", "Все всё сдали.")}</Empty> : (
          <div className="space-y-3 text-sm">
            {filled.length > 0 && (
              <div className="rounded-lg bg-amber-50 px-3 py-2">
                <p className="text-xs font-medium text-amber-900">{t("All done, but “Hand in” was not pressed", "Всё сделано, но не нажали «Сдать»")}</p>
                <ul className="divide-y divide-amber-100">{filled.map((d) => <Row key={`${d.assignment_id}-${d.student_id}`} d={d} />)}</ul>
              </div>
            )}
            {late.length > 0 && (
              <ul className="divide-y divide-slate-100">
                {(all ? late : late.slice(0, SHORT)).map((d) => <Row key={`${d.assignment_id}-${d.student_id}`} d={d} />)}
              </ul>
            )}
            {late.length > SHORT && <button className={actBtn("muted", "sm")} onClick={() => setAll(!all)}>{all ? t("show less", "свернуть") : t(`show all ${late.length}`, `показать все: ${late.length}`)}</button>}
          </div>
        )}
    </Card>
  );
}

/** Teacher's home: «Работа над ошибками» makes itself, so here is only who has done it (30.12.2026). */
export function PracticeCard() {
  const t = useT();
  const q = useQuery({ queryKey: ["practice"], queryFn: () => api<PracticeRow[]>("/homework/practice"), refetchInterval: 300_000 });
  const [all, setAll] = useState(false);
  const rows = q.data ?? [];
  const waiting = rows.filter((r) => r.state !== "done");
  const done = rows.filter((r) => r.state === "done");
  const row = (r: PracticeRow) => (
    <li key={r.assignment_id} className="flex items-center gap-3 py-1.5">
      <span className="min-w-0 flex-1">
        <Link to={`/students/${r.student_id}`} className="font-medium hover:text-brand">{r.student_name}</Link>
        <span className="block text-xs text-slate-500">
          <Link to={`/live/${r.assignment_id}`} className="hover:underline" title={t("Open the answers", "Открыть ответы")}>
            {r.state === "done" ? `${t("done", "сдано")} ${fmtDateTime(r.submitted_at!, false)}`
              : `${r.state === "not_started" ? t("not started", "не начато") : t(`done ${r.done} of ${r.total}`, `сделано ${r.done} из ${r.total}`)} · ${t("since", "с")} ${fmtDate(r.since)}`}
          </Link>
          {r.finished > (r.state === "done" ? 1 : 0) && ` · ${t(`${r.finished} done in a month`, `за месяц сделано: ${r.finished}`)}`}
        </span>
      </span>
      {r.state === "done" && r.max_score !== null && r.max_score > 0 && (
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs tabular-nums text-slate-700">{r.score}/{r.max_score}</span>
      )}
    </li>
  );
  return (
    <Card title={t("Going over mistakes", "Работа над ошибками")}
      actions={rows.length > 0 && <span className="whitespace-nowrap text-sm text-slate-500">{t(`${done.length} of ${rows.length} done`, `сделали ${done.length} из ${rows.length}`)}</span>}>
      {q.error ? <ErrorLine text={errorText(q.error)} /> : q.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty>
        : !rows.length ? <Empty>{t("Nobody has mistakes to go over yet.", "Пока никому нечего повторять.")}</Empty> : (
          <div className="space-y-3 text-sm">
            {waiting.length > 0 && (
              <div>
                <p className="text-xs font-medium text-slate-600">{t("Not done yet", "Ещё не сделали")}</p>
                <ul className="divide-y divide-slate-100">{(all ? waiting : waiting.slice(0, SHORT)).map(row)}</ul>
                {waiting.length > SHORT && <button className={actBtn("muted", "sm")} onClick={() => setAll(!all)}>{all ? t("show less", "свернуть") : t(`show all ${waiting.length}`, `показать все: ${waiting.length}`)}</button>}
              </div>
            )}
            {done.length > 0 && (
              <div>
                <p className="text-xs font-medium text-slate-600">{t("Done", "Сделали")}</p>
                <ul className="divide-y divide-slate-100">{done.map(row)}</ul>
              </div>
            )}
          </div>
        )}
    </Card>
  );
}

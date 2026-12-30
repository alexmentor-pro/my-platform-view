import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { AccessBadge, fmtDate, fmtDateTime } from "../lib/access";
import { api, type AccessRow, type Dashboard, type ReviewRow } from "../lib/api";
import { OutcomeLine } from "../lib/outcome";
import { useMe } from "../lib/auth";
import { actBtn, Card, Empty } from "../lib/ui";
import { DebtsCard, PracticeCard } from "./Debts";
import { ParentReportsNote } from "./ParentReports";
import { KIND } from "./Reviews";
import { SlotRow } from "./Schedule";
import { trTable, useT } from "../lib/i18n";

const modeName = trTable({ homework: ["homework", "ДЗ"], lesson: ["lesson", "урок"], exam: ["test", "контрольная"] });

const WIDGET_NAMES: Record<string, string> = trTable({
  live: ["Live lessons now", "Идут живые уроки"],
  upcoming: ["Upcoming lessons", "Ближайшие занятия"],
  debts: ["Homework not handed in", "Не сдали домашку"],
  practice: ["Going over mistakes", "Работа над ошибками"],
  recent: ["Handed-in work", "Сданные работы"],
  reviews: ["Waiting for review", "Ждут проверки"],
  access: ["Access ending", "Доступ заканчивается"],
  overview: ["Whole school (admin)", "Школа целиком (мастер)"],
});

interface Widgets {
  order: string[];
  hidden: string[];
}

function pct(score: number | null, max: number | null) {
  if (score === null || !max) return null;
  return Math.round((score * 100) / max);
}

function Overview() {
  const t = useT();
  const q = useQuery({ queryKey: ["stats-overview"], queryFn: () => api<any>("/stats/overview") });
  const d = q.data;
  if (!d) return null;
  const tiles: [string, string][] = [
    [t("Students", "Учеников"), `${d.students}`],
    [t("Active in 7 days", "Активны за 7 дней"), `${d.active_7d}`],
    [t("Work handed in, 30 days", "Сдано работ за 30 дней"), `${d.submitted_30d}`],
    [t("Average result", "Средний результат"), d.avg_percent_30d === null ? "—" : `${Math.round(d.avg_percent_30d)}%`],
    [t("Waiting for review", "Ждут проверки"), `${d.reviews_waiting}`],
    [t("AI, 30 days", "AI за 30 дней"), `$${d.ai_usd_30d.toFixed(2)}`],
  ];
  return (
    <Card title={t("Whole school", "Школа целиком")}>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        {tiles.map(([l, v]) => (
          <div key={l}><p className="text-xs text-slate-500">{l}</p><p className="text-xl font-semibold tabular-nums">{v}</p></div>
        ))}
      </div>
    </Card>
  );
}

function PendingReviews() {
  const t = useT();
  const q = useQuery({ queryKey: ["reviews", true], queryFn: () => api<ReviewRow[]>("/reviews?pending=true") });
  const rows = (q.data ?? []).filter((r) => r.status === "ready" || r.status === "failed" || r.status === "skipped");
  return (
    <Card title={`${t("Waiting for review", "Ждут проверки")}${rows.length ? ` (${rows.length})` : ""}`}
      actions={<Link to="/reviews" className="text-sm text-brand">{t("all →", "все →")}</Link>}>
      {!rows.length ? <Empty>{t("Everything is checked.", "Всё проверено.")}</Empty> : (
        <ul className="divide-y divide-slate-100 text-sm">
          {rows.slice(0, 6).map((r) => (
            <li key={r.id}>
              <Link to={`/reviews/${r.id}`} className="flex gap-3 py-1.5 hover:text-brand">
                <span className="flex-1"><b>{r.student_name}</b> · {r.lesson_title}</span>
                <span className="text-xs text-slate-500">{KIND[r.kind] ?? r.kind}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function Home() {
  const t = useT();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const d = useQuery({ queryKey: ["dashboard"], queryFn: () => api<Dashboard>("/dashboard"), refetchInterval: 60_000 });
  const expiring = useQuery({ queryKey: ["access", "expiring"], queryFn: () => api<AccessRow[]>("/access?expiring=true"), enabled: me?.role === "master" });
  const widgets = useQuery({ queryKey: ["widgets"], queryFn: () => api<Widgets>("/me/widgets") });
  const [editing, setEditing] = useState(false);
  const saveW = useMutation({
    mutationFn: (w: Widgets) => api<Widgets>("/me/widgets", { method: "PUT", json: w }),
    onMutate: (w) => qc.setQueryData(["widgets"], w),
  });
  const data = d.data;
  const isMaster = me?.role === "master";

  const render: Record<string, () => ReactNode> = {
    overview: () => (isMaster ? <Overview /> : null),
    live: () =>
      data?.open_live.length ? (
        <Card title={t("Live lessons now", "Идут живые уроки")}>
          <ul className="divide-y divide-slate-100 text-sm">
            {data.open_live.map((l) => (
              <li key={l.assignment_id} className="flex items-center justify-between py-1.5">
                <span>{l.lesson_title} <span className="text-slate-500">· {t("started", "начат")} {fmtDateTime(l.created_at, false)}</span></span>
                <Link to={`/live/${l.assignment_id}`} className="rounded-lg bg-accent px-3 py-1 text-xs font-medium text-white hover:opacity-90">{t("lesson panel", "панель урока")}</Link>
              </li>
            ))}
          </ul>
        </Card>
      ) : null,
    upcoming: () => (
      <Card title={t("Upcoming lessons", "Ближайшие занятия")}
        actions={<Link to="/schedule" className="text-sm text-brand">{t("full schedule →", "всё расписание →")}</Link>}>
        {d.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : !data?.upcoming.length ? (
          <Empty>
            {t("No lessons this week.", "На неделю занятий нет.")}{" "}
            <Link to="/schedule" className="text-brand underline">{t("Plan one", "Запланировать")}</Link>
          </Empty>
        ) : (
          <ul className="divide-y divide-slate-100">
            {data.upcoming.map((s) => <SlotRow key={s.id} s={s} showTeacher={isMaster} />)}
          </ul>
        )}
      </Card>
    ),
    recent: () => (
      <Card title={t("Handed-in work (2 weeks)", "Сданные работы (2 недели)")}>
        {!data?.recent.length ? <Empty>{t("Nothing handed in yet.", "Пока ничего не сдано.")}</Empty> : (
          <ul className="divide-y divide-slate-100 text-sm">
            {data.recent.map((w) => {
              const p = pct(w.score, w.max_score);
              return (
                <li key={`${w.assignment_id}-${w.student_id}`} className="flex items-center gap-3 py-1.5">
                  <span className="min-w-0 flex-1">
                    <Link to={`/students/${w.student_id}`} className="font-medium hover:text-brand">{w.student_name}</Link>
                    <span className="block truncate text-xs text-slate-500">
                      <Link to={`/lessons/${w.lesson_id}`} className="hover:underline">{w.lesson_title}</Link> ·{" "}
                      {modeName[w.mode]} · {fmtDateTime(w.submitted_at, false)}
                    </span>
                    <OutcomeLine o={w.outcome} />
                  </span>
                  {p !== null && (
                    <span className={`rounded-full px-2 py-0.5 text-xs tabular-nums ${p >= 80 ? "bg-emerald-50 text-emerald-700" : p >= 50 ? "bg-amber-50 text-amber-700" : "bg-red-50 text-red-700"}`}>
                      {w.score}/{w.max_score}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    ),
    debts: () => <DebtsCard />,
    practice: () => <PracticeCard />,
    reviews: () => <PendingReviews />,
    access: () =>
      expiring.data?.length ? (
        <Card title={t("Access ending or ended", "Доступ заканчивается или закончился")}>
          <ul className="divide-y divide-slate-100 text-sm">
            {expiring.data.map((a) => (
              <li key={a.student_id} className="flex items-center justify-between py-1.5">
                <span>{a.full_name}</span>
                <span className="flex items-center gap-2">
                  <span className="text-slate-500">{fmtDate(a.valid_until)}</span>
                  <AccessBadge a={a} />
                </span>
              </li>
            ))}
          </ul>
        </Card>
      ) : null,
  };

  const w = widgets.data ?? { order: Object.keys(WIDGET_NAMES), hidden: [] };
  const move = (id: string, dir: -1 | 1) => {
    const order = [...w.order];
    const i = order.indexOf(id);
    const j = i + dir;
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    saveW.mutate({ ...w, order });
  };
  const toggle = (id: string) =>
    saveW.mutate({ ...w, hidden: w.hidden.includes(id) ? w.hidden.filter((x) => x !== id) : [...w.hidden, id] });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-2xl font-semibold text-ink">{t("Hello", "Здравствуйте")}, {me?.full_name}!</h1>
        {data && (
          <span className="text-sm text-slate-500">
            <Link to="/students" className="hover:text-brand">{t("students", "учеников")}: {data.students}</Link> ·{" "}
            <Link to="/groups" className="hover:text-brand">{t("groups", "групп")}: {data.groups}</Link>
          </span>
        )}
        <button className={`ml-auto ${actBtn("muted", "md")}`} onClick={() => setEditing(!editing)}>
          {editing ? t("done", "готово") : t("customise this page", "настроить главную")}
        </button>
      </div>

      {me && !me.totp_enabled && (
        <div className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
          {t("Turn on two-factor sign-in protection — it takes a minute.", "Включите двухфакторную защиту входа — это минута.")}{" "}
          <Link to="/account" className="underline">{t("Profile →", "Профиль →")}</Link>
        </div>
      )}

      <ParentReportsNote />

      {editing && (
        <Card title={t("Home page blocks", "Блоки главной")}>
          <ul className="space-y-1 text-sm">
            {w.order.filter((id) => (id !== "overview" && id !== "access") || isMaster).map((id) => (
              <li key={id} className="flex items-center gap-3">
                <input type="checkbox" checked={!w.hidden.includes(id)} onChange={() => toggle(id)} />
                <span className="flex-1">{WIDGET_NAMES[id]}</span>
                <button className="rounded border border-slate-300 px-2" onClick={() => move(id, -1)} aria-label={t("up", "выше")}>↑</button>
                <button className="rounded border border-slate-300 px-2" onClick={() => move(id, 1)} aria-label={t("down", "ниже")}>↓</button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        {w.order.filter((id) => !w.hidden.includes(id) && render[id]).map((id) => {
          const node = render[id]();
          if (!node) return null;
          const wide = id === "overview" || id === "live" || id === "access";
          // min-w-0: long one-line rows (truncate) shrink to the phone width instead of widening the page
          return <div key={id} className={`min-w-0 ${wide ? "lg:col-span-2" : ""}`}>{node}</div>;
        })}
      </div>
    </div>
  );
}

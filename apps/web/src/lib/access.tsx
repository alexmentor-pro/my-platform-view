import type { Access, AccessState } from "./api";
import { locale, plural, tr, trTable } from "./i18n";
import { msk, mskDay, TZ } from "./time";

const label = trTable<AccessState>({
  open: ["open", "открыт"],
  active: ["active", "активен"],
  grace: ["grace period", "льготный период"],
  expired: ["paused", "приостановлен"],
  none: ["not set", "не задан"],
});

const tone: Record<AccessState, string> = {
  open: "bg-emerald-50 text-emerald-700",
  active: "bg-emerald-50 text-emerald-700",
  grace: "bg-amber-50 text-amber-700",
  expired: "bg-red-50 text-red-700",
  none: "bg-slate-100 text-slate-600",
};

export function fmtDate(d: string | null): string {
  if (!d) return "—";
  // a moment (e.g. last sign-in) → its Moscow day; a plain date stays as it is
  const [y, m, day] = (d.length > 10 ? mskDay(d) : d.slice(0, 10)).split("-").map(Number);
  return new Date(Date.UTC(y!, m! - 1, day!)).toLocaleDateString(locale(), { timeZone: "UTC" }); // 06.12.2026 / 06/12/2026
}

export function AccessBadge({ a, soonDays = 5 }: { a: Pick<Access, "state" | "days_left">; soonDays?: number }) {
  const soon = a.state === "active" && a.days_left !== null && a.days_left <= soonDays;
  const cls = soon ? "bg-amber-50 text-amber-700" : tone[a.state];
  const text = soon
    ? a.days_left === 0 ? tr("last day today", "сегодня последний день") : tr(`${plural(a.days_left!, "day")} left`, `осталось ${a.days_left} дн.`)
    : label[a.state];
  return <span className={`inline-block rounded-full px-2 py-0.5 text-xs ${cls}`}>{text}</span>;
}

/** Moscow date and time, e.g. "пн 01.12 18:30" / "Mon 01/12 18:30" (lib/time.ts). */
export function fmtDateTime(iso: string | null, withWeekday = true): string {
  if (!iso) return "—";
  const d = msk(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  const day = `${pad(d.getUTCDate())}${tr("/", ".")}${pad(d.getUTCMonth() + 1)}`;
  const wd = withWeekday ? new Date(iso).toLocaleDateString(locale(), { weekday: "short", timeZone: TZ }) + " " : "";
  return `${wd}${day} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
}

/** The platform's clock: Moscow time (UTC+3, no DST since 2014), whatever the computer's own
 *  time zone is (owner's decision 08.12.2026). Every time shown or typed in is Moscow time;
 *  the server counts days the same way (app/core/clock.py). */

export const TZ = "Europe/Moscow";
const OFFSET = 3 * 3600_000;

/** A Date whose UTC fields read as Moscow wall time: msk(x).getUTCHours() is the Moscow hour. */
export function msk(x: Date | string | number = Date.now()): Date {
  return new Date(new Date(x).getTime() + OFFSET);
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "YYYY-MM-DD" of the Moscow day of a moment (default: now). */
export function mskDay(x: Date | string | number = Date.now()): string {
  const d = msk(x);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

/** The moment of Moscow wall time `day` ("YYYY-MM-DD") at `time` ("HH:MM"). */
export function mskAt(day: string, time = "00:00"): Date {
  const [y, m, d] = day.split("-").map(Number);
  const [h, mi] = time.split(":").map(Number);
  return new Date(Date.UTC(y!, m! - 1, d!, h || 0, mi || 0) - OFFSET);
}

/** "YYYY-MM-DD" plus `n` days (calendar arithmetic, no time zone involved). */
export function addDays(day: string, n: number): string {
  const [y, m, d] = day.split("-").map(Number);
  const t = new Date(Date.UTC(y!, m! - 1, d! + n));
  return `${t.getUTCFullYear()}-${pad(t.getUTCMonth() + 1)}-${pad(t.getUTCDate())}`;
}

/** Day of the week of "YYYY-MM-DD": 0 Sunday … 6 Saturday. */
export function weekdayOf(day: string): number {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y!, m! - 1, d!)).getUTCDay();
}

/** Whole Moscow days from today to `day` ("YYYY-MM-DD" or a moment). */
export function daysFromToday(day: string): number {
  const target = day.length > 10 ? mskDay(day) : day.slice(0, 10);
  return Math.round((Date.parse(`${target}T00:00Z`) - Date.parse(`${mskDay()}T00:00Z`)) / 86_400_000);
}

import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CalendarClock, Check, Clock, Flame, Minus, PartyPopper, Target, TrendingUp, X } from "lucide-react";
import { Link } from "react-router-dom";
import { api, errorText, type MyAssignment, type MyWeek, type Slot } from "../lib/api";
import { useCourseBot } from "../lib/bots";
import { locale, plural, ruPlural, serverText, useT } from "../lib/i18n";
import { addDays, daysFromToday, mskAt, mskDay, TZ } from "../lib/time";
import { Empty, ErrorLine, examName } from "../lib/ui";
import type { StudentStatsData } from "./Stats";

/* The student's home (25.12.2026, the owner's mock-up): the week as a checklist on the left; the days
   to the exam, the streak, the share of right answers and the mock tests on the right. On a phone the
   week comes first. Every tick comes from the server (app/learn/week.py): nothing is ticked by hand. */

type Mark = "done" | "todo" | "missed" | "wait" | "none";

const num = (x: number) => (Number.isInteger(x) ? String(x) : x.toLocaleString(locale(), { maximumFractionDigits: 1 }));
const dayMonth = (iso: string) => new Date(iso).toLocaleDateString(locale(), { day: "numeric", month: "long", timeZone: TZ });
const clock = (iso: string) => new Date(iso).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", timeZone: TZ });
const weekday = (iso: string, style: "long" | "short" = "long") => new Date(iso).toLocaleDateString(locale(), { weekday: style, timeZone: TZ });

function MarkIcon({ mark }: { mark: Mark }) {
  const t = useT();
  const look: Record<Mark, [string, string]> = {
    done: ["border-emerald-700 bg-emerald-50 text-emerald-800 week-tick", t("Done", "Сделано")],
    todo: ["border-slate-300", t("Not done yet", "Ещё не сделано")],
    missed: ["border-red-700 bg-red-50 text-red-700", t("Missed", "Пропущено")],
    wait: ["border-slate-300 text-slate-500", t("Waiting for the teacher's mark", "Ждёт отметки преподавателя")],
    none: ["border-dashed border-slate-300 text-slate-500", t("Not counted", "Не считается")],
  };
  const [cls, label] = look[mark];
  return (
    <span role="img" aria-label={label} title={label}
      className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2 ${cls}`}>
      {mark === "done" ? <Check size={16} strokeWidth={3} /> : mark === "missed" ? <X size={16} strokeWidth={3} />
        : mark === "wait" ? <Clock size={14} /> : mark === "none" ? <Minus size={14} /> : null}
    </span>
  );
}

function Row({ mark, title, note, to, href, children }: {
  mark: Mark; title: string; note?: ReactNode; to?: string; href?: string | null; children?: ReactNode;
}) {
  const box = "group flex w-full items-start gap-3 rounded-xl px-2 py-2.5 text-left";
  const live = `${box} transition hover:bg-brand/5 focus-visible:outline-2 focus-visible:outline-brand`;
  const body = (
    <>
      <MarkIcon mark={mark} />
      <span className="min-w-0 flex-1">
        <span className="block font-semibold text-ink first-letter:uppercase">{title}</span>
        {note && <span className="block text-sm text-slate-600">{note}</span>}
      </span>
      {(to || href) && <ArrowRight size={18} aria-hidden className="mt-1 shrink-0 text-brand transition group-hover:translate-x-0.5" />}
    </>
  );
  return (
    <li className="py-1">
      {to ? <Link to={to} className={live}>{body}</Link>
        : href ? <a href={href} target="_blank" rel="noopener noreferrer" className={live}>{body}</a>
          : <div className={box}>{body}</div>}
      {children}
    </li>
  );
}

/** A work under «Homework» or «Coming up»: its name, the deadline, a link to it. */
function WorkLink({ a, late, done }: { a: MyAssignment; late?: boolean; done?: boolean }) {
  const t = useT();
  const when = done ? t("handed in", "сдано")
    : late ? t("overdue", "срок прошёл")
      : a.due_at ? t(`due ${weekday(a.due_at, "short")}, ${dayMonth(a.due_at)}`, `до ${dayMonth(a.due_at)}, ${weekday(a.due_at, "short")}`) : t("no deadline", "без срока");
  return (
    <Link to={`/a/${a.id}`} className="flex items-baseline justify-between gap-3 rounded-lg px-2 py-1.5 text-sm hover:bg-brand/5">
      <span className={`min-w-0 ${done ? "text-slate-500" : "text-ink"}`}>{serverText(a.lesson_title)}</span>
      <span className={`shrink-0 ${done ? "text-emerald-800" : late ? "font-semibold text-red-700" : "text-slate-600"}`}>{when}</span>
    </Link>
  );
}

function WeekCard({ w, items, slots, product }: { w: MyWeek; items: MyAssignment[]; slots: Slot[]; product: string | null | undefined }) {
  const t = useT();
  const bot = useCourseBot(product);
  const byId = new Map(items.map((a) => [a.id, a]));
  const all = w.total > 0 && w.done === w.total;
  const times = (n: number) => t(`${plural(n, "round")} this week`, `${ruPlural(n, "тренировка", "тренировки", "тренировок")} на этой неделе`);

  const classes = w.classes.map((c) => {
    const at = `${dayMonth(c.starts_at)}, ${clock(c.starts_at)}`;
    const said = {
      attended: t("you were there", "вы были на уроке"),
      missed: t("missed", "пропущен"),
      cancelled: t("cancelled", "отменён"),
      held: t("held", "прошёл"),
      unmarked: t("waiting for the teacher's mark", "ждёт отметки преподавателя"),
      upcoming: mskDay(c.starts_at) === mskDay() ? t("today", "сегодня") : "",
    }[c.state];
    const mark: Mark = { attended: "done", missed: "missed", cancelled: "none", held: "none", unmarked: "wait", upcoming: "todo" }[c.state] as Mark;
    return (
      <Row key={c.slot_id} mark={mark} title={t(`Lesson, ${weekday(c.starts_at)}`, `Урок, ${weekday(c.starts_at)}`)}
        to={c.assignment_id !== null && byId.has(c.assignment_id) ? `/a/${c.assignment_id}` : undefined}
        note={[at, said, c.title && serverText(c.title)].filter(Boolean).join(" · ")} />
    );
  });

  const hw = w.homework.filter((h) => byId.has(h.assignment_id));
  const handed = hw.filter((h) => h.done).length;
  const fixes = items.filter((a) => a.practice && a.status !== "submitted");

  // what comes after Sunday, up to a week from now: the plan must not go blank at the weekend
  const from = mskAt(addDays(w.end, 1)).getTime();
  const till = Date.now() + 7 * 86_400_000;
  const soon = (iso: string | null) => !!iso && new Date(iso).getTime() >= from && new Date(iso).getTime() <= till;
  const nextClasses = slots.filter((s) => soon(s.starts_at));
  const nextWorks = items.filter((a) => a.mode !== "lesson" && a.status !== "submitted" && soon(a.due_at));

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="hub-title">{t("Weekly plan", "План недели")}</h2>
        <p className="text-sm text-slate-600">{dayMonth(`${w.start}T12:00+03:00`)} – {dayMonth(`${w.end}T12:00+03:00`)}</p>
      </div>
      {w.total > 0 && (
        <div className="mt-3 flex items-center gap-3">
          <div className="week-bar h-3 flex-1 overflow-hidden rounded-full bg-slate-200" role="progressbar"
            aria-label={t("Done this week", "Сделано за неделю")} aria-valuemin={0} aria-valuemax={w.total} aria-valuenow={w.done}>
            <span className={all ? "bg-emerald-700" : "bg-brand"} style={{ width: `${(100 * w.done) / w.total}%` }} />
          </div>
          <b className="text-sm text-ink tabular-nums">{t(`${w.done} of ${w.total}`, `${w.done} из ${w.total}`)}</b>
        </div>
      )}
      {all && (
        <p className="mt-3 flex items-center gap-2 rounded-xl bg-emerald-50 px-3 py-2 text-sm font-semibold text-emerald-800">
          <PartyPopper size={18} className="shrink-0" />{t("The whole week is done — well done!", "Вся неделя закрыта — отличная работа!")}
        </p>
      )}
      <ul className="mt-2 divide-y divide-slate-100">
        {classes.length ? classes : (
          <Row mark="none" title={t("Lessons", "Уроки")} note={t("None on the schedule this week.", "На этой неделе в расписании нет.")} />
        )}
        <Row mark={!hw.length ? "none" : handed === hw.length ? "done" : "todo"} title={t("Homework on the platform", "Домашка на платформе")}
          to={hw.length ? undefined : "/homework"}
          note={hw.length ? t(`${handed} of ${hw.length} handed in`, `Сдано ${handed} из ${hw.length}`) : t("Nothing to hand in this week.", "На эту неделю ничего не задано.")}>
          {hw.length > 0 && (
            <div className="pb-1 pl-10">
              {hw.map((h) => <WorkLink key={h.assignment_id} a={byId.get(h.assignment_id)!} late={h.late} done={h.done} />)}
            </div>
          )}
        </Row>
        {w.bot && (
          <>
            <Row mark={w.bot.grammar ? "done" : "todo"} title={t("Grammar in the bot", "Грамматика в боте")} href={bot}
              note={w.bot.grammar ? times(w.bot.grammar) : t("Do one round in Telegram.", "Сделайте одну тренировку в Telegram.")} />
            <Row mark={w.bot.vocab ? "done" : "todo"} title={t("Vocabulary in the bot", "Лексика в боте")} href={bot}
              note={w.bot.vocab ? times(w.bot.vocab) : t("Do one round in Telegram.", "Сделайте одну тренировку в Telegram.")} />
          </>
        )}
        <Row mark={w.vocab.rounds ? "done" : w.vocab.waiting ? "todo" : "none"} title={t("Vocabulary on the platform", "Словарь на платформе")} to="/vocab"
          note={[
            w.vocab.rounds ? times(w.vocab.rounds) : "",
            w.vocab.waiting ? t(`${plural(w.vocab.waiting, "word")} to practise`, `на повторение: ${ruPlural(w.vocab.waiting, "слово", "слова", "слов")}`)
              : w.vocab.rounds ? "" : t("No words to practise now — add new ones.", "Сейчас повторять нечего — добавьте новые слова."),
          ].filter(Boolean).join(" · ")} />
      </ul>
      {w.bot && (
        <p className="mt-1 text-xs text-slate-500">
          {w.bot.stale ? t("There has been no news from the bot for a while: ticks for the bot may be late.", "От бота давно нет данных: галочки за бота могут запаздывать.")
            : t("Practice in the bot appears here within 5 minutes.", "Тренировки из бота появляются здесь в течение 5 минут.")}
        </p>
      )}
      {fixes.length > 0 && (
        <div className="mt-3 border-t border-slate-200 pt-3">
          <h3 className="px-2 text-sm font-semibold text-slate-600">{t("Extra: work on your mistakes", "Дополнительно: работа над ошибками")}</h3>
          {fixes.slice(0, 3).map((a) => <WorkLink key={a.id} a={a} late={!!a.due_at && new Date(a.due_at).getTime() < Date.now()} />)}
        </div>
      )}
      {nextClasses.length + nextWorks.length > 0 && (
        <div className="mt-3 border-t border-slate-200 pt-3">
          <h3 className="px-2 text-sm font-semibold text-slate-600">{t("Coming up next week", "На следующей неделе")}</h3>
          {nextClasses.map((s) => (
            <p key={s.id} className="flex items-baseline justify-between gap-3 px-2 py-1.5 text-sm">
              <span className="min-w-0 text-ink">{t("Lesson", "Урок")}{(s.title || s.lesson_title) && ` · ${s.title || s.lesson_title}`}</span>
              <span className="shrink-0 text-slate-600">{weekday(s.starts_at, "short")}, {dayMonth(s.starts_at)}, {clock(s.starts_at)}</span>
            </p>
          ))}
          {nextWorks.map((a) => <WorkLink key={a.id} a={a} />)}
        </div>
      )}
      <p className="mt-3 px-2 text-xs text-slate-500">{t("All times are Moscow time.", "Время везде московское.")}</p>
    </section>
  );
}

// ── the right side ───────────────────────────────────────────────────────

const big = { fontFamily: "var(--font-round)" };

function Part({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div className="flex gap-3 py-4 first:pt-0 last:pb-0">
      <span className="mt-0.5 shrink-0">{icon}</span>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

function Countdown({ date, product }: { date: string; product: string | null | undefined }) {
  const t = useT();
  const left = daysFromToday(date);
  if (left < 0) return null;
  const exam = product === "ege" || product === "ielts" ? examName[product] : null;
  const day = new Date(`${date}T12:00+03:00`).toLocaleDateString(locale(), { day: "numeric", month: "long", year: "numeric", timeZone: TZ });
  return (
    <Part icon={<CalendarClock size={26} className="text-brand" />}>
      {left === 0 ? <p className="text-xl font-bold text-accent-800">{t("The exam is today — good luck!", "Экзамен сегодня — удачи!")}</p> : (
        <>
          <p className="text-3xl font-bold leading-none text-ink" style={big}>{t(plural(left, "day"), ruPlural(left, "день", "дня", "дней"))}</p>
          <p className="mt-1 text-sm text-slate-600">{t(`to ${exam ? `the ${exam} exam` : "the exam"}, ${day}`, `до ${exam ?? "экзамена"}, ${day}`)}</p>
        </>
      )}
    </Part>
  );
}

function Streak({ s, start }: { s: StudentStatsData; start: string }) {
  const t = useT();
  const n = s.summary.streak_days ?? 0;
  const today = mskDay();
  const says = n >= 5 ? t("A great rhythm, keep it going.", "Отличный ритм, не сбавляйте.")
    : n >= 1 ? t("One task a day keeps the streak alive.", "Одно задание в день сохраняет серию.")
      : t("Do one short task today to start a new streak.", "Сделайте сегодня одно небольшое задание — начнётся новая серия.");
  return (
    <Part icon={<Flame size={26} className={n ? "text-accent" : "text-slate-300"} />}>
      <p className="text-3xl font-bold leading-none text-ink" style={big}>
        {n} <span className="text-base font-semibold">{t(n === 1 ? "day in a row" : "days in a row", ruPlural(n, "день подряд", "дня подряд", "дней подряд").replace(/^\d+ /, ""))}</span>
      </p>
      <ul className="mt-3 flex max-w-xs justify-between gap-1" aria-label={t("Active days this week", "Активные дни этой недели")}>
        {Array.from({ length: 7 }, (_, i) => addDays(start, i)).map((d) => {
          const on = !!s.calendar[d];
          return (
            <li key={d} className="flex flex-col items-center gap-1 text-xs text-slate-600">
              <span className={`flex h-7 w-7 items-center justify-center rounded-full ${on ? "bg-accent-50 text-accent" : "bg-slate-100"} ${d === today ? "ring-2 ring-brand" : ""}`}>
                {on && <Flame size={15} aria-hidden />}
              </span>
              {weekday(`${d}T12:00+03:00`, "short")}
              <span className="sr-only">{on ? t("active", "есть занятия") : t("no work", "нет занятий")}</span>
            </li>
          );
        })}
      </ul>
      <p className="mt-2 text-sm text-slate-600">{says} {t(`Active days in the last 30: ${s.summary.active_days_30}.`, `Активных дней за последние 30: ${s.summary.active_days_30}.`)}</p>
    </Part>
  );
}

function Accuracy({ s }: { s: StudentStatsData }) {
  const t = useT();
  const { avg_percent: avg, recent_percent: recent } = s.summary;
  return (
    <Part icon={<Target size={26} className="text-brand" />}>
      <p className="text-sm font-semibold text-ink">{t("Right answers", "Правильные ответы")}</p>
      {avg === null ? <p className="mt-1 text-sm text-slate-600">{t("The percentage appears after your first handed-in work.", "Процент появится после первой сданной работы.")}</p> : (
        <>
          <p className="mt-1 text-3xl font-bold leading-none text-ink" style={big}>{Math.round(avg)}%</p>
          <div className="week-bar mt-2 h-2.5 overflow-hidden rounded-full bg-slate-200" aria-hidden><span className="bg-brand" style={{ width: `${avg}%` }} /></div>
          <p className="mt-2 text-sm text-slate-600">
            {t("On average for your works on the platform", "В среднем за работы на платформе")}
            {recent !== null && Math.round(recent) !== Math.round(avg) && t(`; the last 5: ${Math.round(recent)}%`, `; за последние 5: ${Math.round(recent)}%`)}
          </p>
        </>
      )}
    </Part>
  );
}

/** ЕГЭ: the average mock test in test points («вторичные баллы»); the sum is the server's. */
function Mocks({ s }: { s: StudentStatsData }) {
  const t = useT();
  const m = s.mocks;
  const name = { test: t("test", "тест"), "37": t("e-mail (37)", "письмо (37)"), "38": t("report (38)", "проект (38)"), oral_exam: t("speaking", "устная часть") };
  return (
    <Part icon={<TrendingUp size={26} className="text-brand" />}>
      <p className="text-sm font-semibold text-ink">{t("Mock tests on average", "Пробники в среднем")}</p>
      {!m ? (
        <p className="mt-1 text-sm text-slate-600">{t("No mock tests yet. Do a variant in the Telegram bot, and your forecast appears here.", "Пробников пока нет. Решите вариант в Telegram-боте, и здесь появится прогноз.")}</p>
      ) : (
        <>
          <p className="mt-1 text-3xl font-bold leading-none text-ink" style={big}>
            ≈ {m.test_points} <span className="text-base font-semibold">{t("of 100", "из 100")}</span>
          </p>
          <p className="mt-2 text-sm text-slate-600">
            {t(`Forecast: about ${m.primary} of ${m.primary_max} primary points, ${plural(m.mocks, "mock test")}.`,
              `Прогноз: около ${m.primary} из ${m.primary_max} первичных баллов, ${ruPlural(m.mocks, "пробник", "пробника", "пробников")}.`)}
          </p>
          <ul className="mt-2 flex flex-wrap gap-1.5 text-xs">
            {m.parts.filter((p) => p.points !== null).map((p) => (
              <li key={p.part} className="rounded-full bg-slate-100 px-2.5 py-1 text-slate-700">{name[p.part]} <b className="tabular-nums">{num(p.points!)} / {p.max}</b></li>
            ))}
          </ul>
          {m.estimated.length > 0 && (
            <p className="mt-2 text-xs text-slate-500">
              {t("No results yet for: ", "Ещё нет результатов: ")}{m.estimated.map((p) => name[p as keyof typeof name]).join(", ")}
              {t(". We count them at the level of the rest.", ". Считаем их на уровне остальных частей.")}
            </p>
          )}
        </>
      )}
    </Part>
  );
}

/** IELTS has bands, not test points: the average of the last three checked works. */
function Band({ s }: { s: StudentStatsData }) {
  const t = useT();
  const inBot = (s.bot?.ielts?.writing ?? []).map((w) => w.band).filter((b): b is number => b !== null).slice(0, 3);
  const band = s.summary.ielts_band ?? (inBot.length ? Math.round((inBot.reduce((x, y) => x + y, 0) / inBot.length) * 2) / 2 : null);
  return (
    <Part icon={<TrendingUp size={26} className="text-brand" />}>
      <p className="text-sm font-semibold text-ink">{t("Average band", "Средний балл IELTS")}</p>
      {band === null ? <p className="mt-1 text-sm text-slate-600">{t("Appears after your first checked Writing or Speaking.", "Появится после первой проверенной работы Writing или Speaking.")}</p> : (
        <>
          <p className="mt-1 text-3xl font-bold leading-none text-ink" style={big}>{band.toFixed(1)}</p>
          <p className="mt-2 text-sm text-slate-600">{s.summary.ielts_band !== null ? t("Your last checked works, Writing and Speaking", "По последним проверенным работам, Writing и Speaking") : t("Your last Writing checks in the bot", "По последним проверкам Writing в боте")}</p>
        </>
      )}
    </Part>
  );
}

export function WeekPanel({ items, slots, product, examDate }: {
  items: MyAssignment[]; slots: Slot[]; product: string | null | undefined; examDate: string | null;
}) {
  const t = useT();
  // back from a task or from the bot: the ticks must be fresh
  const week = useQuery({ queryKey: ["my-week"], queryFn: () => api<MyWeek>("/my/week"), refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const stats = useQuery({ queryKey: ["my-stats"], queryFn: () => api<StudentStatsData>("/my/stats"), refetchOnMount: "always" });
  const s = stats.data;
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      {week.data ? <WeekCard w={week.data} items={items} slots={slots} product={product} />
        : week.error ? <ErrorLine text={errorText(week.error)} /> : <Empty>{t("Loading…", "Загрузка…")}</Empty>}
      <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
        <h2 className="hub-title">{t("Your progress", "Ваш прогресс")}</h2>
        <div className="mt-4 divide-y divide-slate-200">
          {examDate && <Countdown date={examDate} product={product} />}
          {s && week.data && <Streak s={s} start={week.data.start} />}
          {s && <Accuracy s={s} />}
          {s && product === "ege" && <Mocks s={s} />}
          {s && product === "ielts" && <Band s={s} />}
        </div>
        {stats.error && <ErrorLine text={errorText(stats.error)} />}
        <Link to="/progress" className="mt-4 inline-block text-sm font-semibold text-brand hover:underline">{t("All progress →", "Весь прогресс →")}</Link>
      </section>
    </div>
  );
}

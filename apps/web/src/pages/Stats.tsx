import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { Link, useParams } from "react-router-dom";
import { fmtDate } from "../lib/access";
import { api, errorText } from "../lib/api";
import { OutcomeLine, type Outcome } from "../lib/outcome";
import { Card, Empty, ErrorLine, examName } from "../lib/ui";
import { KIND } from "./Reviews";
import { plural, trTable, useT } from "../lib/i18n";
import { addDays, mskDay, weekdayOf } from "../lib/time";

export interface StudentStatsData {
  student: { id: number; full_name: string; exam_code?: string | null };
  summary: {
    avg_percent: number | null;
    recent_percent: number | null;
    writing_percent: number | null;
    ielts_band: number | null;
    works_submitted: number;
    homework_done: number;
    homework_total: number;
    homework_on_time: number;
    lessons_attended: number;
    lessons_total: number;
    active_days_30: number;
    last_activity: string | null;
    items_right?: number; items_wrong?: number; items_blank?: number; // all handed-in work
    streak_days?: number; // days in a row with any activity, up to today
  };
  works: {
    assignment_id: number; lesson_id: number; lesson_title: string; unit_title: string; course_title: string;
    mode: string; assigned_at: string; due_at: string | null; status: string; submitted_at: string | null;
    on_time: boolean; score: number | null; max_score: number | null;
    outcome?: Outcome | null; // handed in: right / wrong / not attempted
  }[];
  skills: { skill: string; percent: number | null; items: number }[];
  topics: { topic: string; percent: number; items: number }[];
  reviews: { at: string; kind: string; score: number; max_score: number; approved: boolean;
    criteria: { code: string; score: number; max: number | null }[] }[];
  calendar: Record<string, number>;
  notes: { id: number; title: string; held_at: string; published: boolean }[];
  bot?: BotStats | null; // the bots' history (stage 11)
  mocks?: MockForecast | null; // ЕГЭ: the average mock test (app/core/ege.py)
}

export interface MockForecast {
  mocks: number;
  primary: number; primary_max: number; test_points: number;
  parts: { part: "test" | "37" | "38" | "oral_exam"; points: number | null; max: number }[];
  estimated: string[]; // parts never done yet, counted at the level of the others
}

interface BotStats {
  ege?: {
    writing: { id: number; at: string | null; task: string; score: number | null; max_score: number | null;
      percent: number | null; variant: number | null; prompt: string; feedback: string }[];
    writing_percent: number | null;
    oral_percent: number | null;
    variants: { id: number; at: string | null; variant: number; attempt_no: number; first: boolean;
      sections: Record<string, number>; total: number; percent: number | null; thresholds_missed: string }[];
    variant_percent: number | null;
    sections: Record<string, { max: number; percent: number | null }>;
    tasks: { task: number; percent: number | null; points: number; max_points: number }[];
    practice: { kind: string; mode: string; sessions: number; correct: number; total: number; percent: number | null; last_at: string | null }[];
    practice_30: number;
    mistakes: { at: string | null; kind: string; mode: string; prompt: string; chosen: string; correct: string }[];
    placement: { at: string | null; level: string; score: number } | null;
  } | null;
  ielts?: {
    writing: { id: number; at: string | null; task: string; band: number | null; criteria: Record<string, number | null>; prompt: string; feedback: string }[];
    placement: { at: string | null; level: string | null; band: string | null; score: number | null } | null;
  } | null;
}

const SKILL: Record<string, string> = trTable({
  listening: ["Listening", "Аудирование"], reading: ["Reading", "Чтение"], grammar: ["Grammar", "Грамматика"],
  vocabulary: ["Vocabulary", "Лексика"], writing: ["Writing", "Письмо"], speaking: ["Speaking", "Говорение"],
});
const MODE: Record<string, string> = trTable({ homework: ["homework", "ДЗ"], lesson: ["lesson", "урок"], exam: ["test", "контрольная"] });

/** Sequential single hue (brand) by share: light → dark. */
function seq(p: number) {
  return `color-mix(in oklab, var(--color-brand) ${Math.round(15 + p * 0.85)}%, white)`;
}

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{value}</p>
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

/** Percent per submitted work over time: one series, bars from a zero baseline. */
function ScoresChart({ works }: { works: StudentStatsData["works"] }) {
  const t = useT();
  const pts = works.filter((w) => w.score !== null && w.max_score).slice().reverse().slice(-30);
  if (!pts.length) return <Empty>{t("No work handed in yet.", "Пока нет сданных работ.")}</Empty>;
  return (
    <div>
      <div className="relative flex h-40 items-end gap-[2px] border-b border-slate-300">
        {[50, 100].map((g) => (
          <div key={g} className="pointer-events-none absolute inset-x-0 border-t border-dashed border-slate-200" style={{ bottom: `${g}%` }}>
            <span className="absolute -top-2 -left-1 -translate-x-full text-[10px] text-slate-400">{g}%</span>
          </div>
        ))}
        {pts.map((w) => {
          const p = (100 * (w.score ?? 0)) / (w.max_score || 1);
          return (
            <div key={w.assignment_id} className="group relative flex h-full max-w-12 flex-1 items-end">
              <div className="w-full rounded-t-[4px] bg-brand/80 group-hover:bg-brand" style={{ height: `${Math.max(p, 1)}%` }} />
              <div className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1 hidden w-48 -translate-x-1/2 rounded-lg pop-note px-2 py-1 text-xs group-hover:block">
                {w.lesson_title} · {MODE[w.mode] ?? w.mode}<br />
                {w.score}/{w.max_score} ({Math.round(p)}%) · {fmtDate(w.submitted_at)}
              </div>
            </div>
          );
        })}
      </div>
      <p className="mt-1 text-xs text-slate-500">{t("Each bar is a handed-in piece of work, oldest on the left.", "Каждый столбик — сданная работа, слева старые.")}<span className="pointer-coarse:hidden">{t(" Hover to see the details.", " Наведите, чтобы увидеть детали.")}</span></p>
    </div>
  );
}

/** All handed-in work: a wrong answer and an untouched field are different problems (20.12.2026). */
function OutcomeBar({ o }: { o: Outcome }) {
  const t = useT();
  const all = o.right + o.wrong + o.blank;
  if (!all) return null;
  const parts: [string, number, string][] = [
    [t("right", "верно"), o.right, "bg-emerald-500"],
    [t("wrong", "сделано неверно"), o.wrong, "bg-red-500"],
    [t("not attempted", "не приступал"), o.blank, "bg-slate-400"],
  ];
  return (
    <div className="mt-4">
      <div className="flex h-3 gap-[2px] overflow-hidden rounded-full">
        {parts.map(([name, n, cls]) => n > 0 && <div key={name} className={cls} style={{ width: `${(100 * n) / all}%` }} />)}
      </div>
      <ul className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-sm">
        {parts.map(([name, n, cls]) => (
          <li key={name} className="flex items-center gap-1.5 tabular-nums">
            <span className={`h-2.5 w-2.5 rounded-sm ${cls}`} />{name}: <b>{n}</b> <span className="text-slate-500">({Math.round((100 * n) / all)}%)</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Skills({ skills }: { skills: StudentStatsData["skills"] }) {
  const t = useT();
  return (
    <ul className="space-y-2 text-sm">
      {skills.map((s) => (
        <li key={s.skill} className="flex items-center gap-3" title={s.items ? t(`${plural(s.items, "item")} checked`, `${s.items} проверенных пунктов`) : t("no data", "нет данных")}>
          <span className="w-28 shrink-0">{SKILL[s.skill]}</span>
          <span className="h-3 flex-1 rounded bg-slate-100">
            {s.percent !== null && <span className="block h-3 rounded bg-brand/80" style={{ width: `${Math.max(s.percent, 1)}%` }} />}
          </span>
          <span className="w-12 text-right tabular-nums text-slate-600">{s.percent === null ? "—" : `${Math.round(s.percent)}%`}</span>
        </li>
      ))}
    </ul>
  );
}

function Topics({ topics }: { topics: StudentStatsData["topics"] }) {
  const t = useT();
  if (!topics.length) return <Empty>{t("No data.", "Нет данных.")}</Empty>;
  return (
    <div className="flex flex-wrap gap-1.5">
      {topics.map((x) => (
        <span key={x.topic} className="rounded-md px-2 py-1 text-xs" title={t(plural(x.items, "item"), `${x.items} пунктов`)}
          style={{ background: seq(100 - x.percent), color: x.percent < 45 ? "white" : "inherit" }}>
          {x.topic} · <b className="tabular-nums">{Math.round(x.percent)}%</b>
        </span>
      ))}
    </div>
  );
}

/** GitHub-style activity calendar for the last 26 weeks. */
function Calendar({ days }: { days: Record<string, number> }) {
  const t = useT();
  const end = mskDay(); // Moscow days, as the server counts them
  const start = addDays(end, -7 * 26 + 1 - ((weekdayOf(end) + 6) % 7));
  const cols: { date: string; n: number }[][] = [];
  for (let key = start; key <= end; key = addDays(key, 1)) {
    if (((weekdayOf(key) + 6) % 7) === 0 || !cols.length) cols.push([]);
    cols[cols.length - 1].push({ date: key, n: days[key] ?? 0 });
  }
  const max = Math.max(1, ...Object.values(days));
  // on a narrow screen the calendar scrolls: start at the latest weeks (on the right)
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (box.current) box.current.scrollLeft = box.current.scrollWidth;
  }, []);
  return (
    <div className="overflow-x-auto" ref={box}>
      <div className="flex gap-[3px]">
        {cols.map((c, i) => (
          <div key={i} className="flex flex-col gap-[3px]">
            {c.map((x) => (
              <div key={x.date} className="h-3 w-3 rounded-[3px]" title={`${fmtDate(x.date)}: ${x.n ? t(plural(x.n, "action"), `${x.n} действий`) : t("no activity", "нет занятий")}`}
                style={{ background: x.n ? seq((100 * x.n) / max) : "var(--color-slate-100)" }} />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

function Criteria({ reviews }: { reviews: StudentStatsData["reviews"] }) {
  const t = useT();
  const withCrit = reviews.filter((r) => r.criteria.length).slice(-8);
  if (!withCrit.length) return <Empty>{t("No checked writing or speaking yet.", "Пока нет проверенных письменных и устных работ.")}</Empty>;
  const codes = [...new Set(withCrit.flatMap((r) => r.criteria.map((c) => c.code)))];
  return (
    <div className="overflow-x-auto">
      <table className="text-sm">
        <thead className="text-xs text-slate-500">
          <tr><th className="pr-3 text-left font-normal">{t("Work", "Работа")}</th>{codes.map((c) => <th key={c} className="px-2 font-normal">{c}</th>)}<th className="px-2 font-normal">{t("Total", "Итог")}</th></tr>
        </thead>
        <tbody className="tabular-nums">
          {withCrit.map((r, i) => (
            <tr key={i}>
              <td className="whitespace-nowrap py-1 pr-3 text-slate-600">{fmtDate(r.at)} · {KIND[r.kind] ?? r.kind}</td>
              {codes.map((c) => {
                const x = r.criteria.find((y) => y.code === c);
                const p = x && x.max ? (100 * x.score) / x.max : null;
                return (
                  <td key={c} className="px-2 text-center">
                    {x ? <span className="rounded px-1.5" style={{ background: p !== null ? seq(p) : undefined, color: p !== null && p > 60 ? "white" : undefined }}>{x.score}</span> : "·"}
                  </td>
                );
              })}
              <td className="px-2 text-center font-medium">{r.score}/{r.max_score}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const BOT_TASK: Record<string, string> = trTable({
  "37": ["Task 37", "Задание 37"], "38": ["Task 38", "Задание 38"], oral_exam: ["Speaking", "Устная часть"],
});
const BOT_SECTION: Record<string, string> = trTable({
  listening: ["Listening", "Аудирование"], reading: ["Reading", "Чтение"], grammar: ["Grammar", "Грамматика"], vocab: ["Vocabulary", "Лексика"],
});
const PRACTICE: Record<string, string> = trTable({
  vocab: ["Vocabulary", "Лексика"], grammar: ["Grammar", "Грамматика"], exam: ["EGE format", "в формате ЕГЭ"],
  wordform: ["word formation", "словообразование"], lexical: ["vocabulary", "лексика"], random: ["mixed", "вперемешку"],
  mixed_grammar: ["mixed", "вперемешку"], present_tenses: ["present tenses", "настоящие времена"],
  past_tenses: ["past tenses", "прошедшие времена"], future_tenses: ["future tenses", "будущие времена"],
  conditionals: ["conditionals", "условные предложения"], passive: ["passive voice", "страдательный залог"],
  pronouns: ["pronouns", "местоимения"], modals: ["modal verbs", "модальные глаголы"], articles: ["articles", "артикли"],
  gerund_infinitive: ["gerund and infinitive", "герундий и инфинитив"],
});
/** The bots write prompts in Telegram HTML (<b>…</b>): show them as plain text. */
const plain = (t: string) => t.replace(/<[^>]+>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");

function Bars({ items }: { items: { key: string | number; percent: number; tip: string }[] }) {
  const t = useT();
  if (!items.length) return <Empty>{t("No data.", "Нет данных.")}</Empty>;
  return (
    <div>
      <div className="relative flex h-32 items-end gap-[2px] border-b border-slate-300">
        {[50, 100].map((g) => (
          <div key={g} className="pointer-events-none absolute inset-x-0 border-t border-dashed border-slate-200" style={{ bottom: `${g}%` }} />
        ))}
        {items.map((x) => (
          <div key={x.key} className="group relative flex h-full max-w-12 flex-1 items-end">
            <div className="w-full rounded-t-[4px] bg-brand/80 group-hover:bg-brand" style={{ height: `${Math.max(x.percent, 1)}%` }} />
            <div className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1 hidden w-44 -translate-x-1/2 rounded-lg pop-note px-2 py-1 text-xs group-hover:block">
              {x.tip}
            </div>
          </div>
        ))}
      </div>
      <p className="mt-1 text-xs text-slate-500">{t("Oldest on the left.", "Слева старые.")}<span className="pointer-coarse:hidden">{t(" Hover to see the details.", " Наведите, чтобы увидеть детали.")}</span></p>
    </div>
  );
}

function BotHistory({ b }: { b: BotStats }) {
  const t = useT();
  const e = b.ege;
  const i = b.ielts;
  const pctTxt = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${Math.round(v)}%`);
  return (
    <div className="space-y-4">
      {e && (
        <>
          <h2 className="pt-2 text-lg font-semibold">
            {t("From the EGE bot", "Из ЕГЭ-бота")}
            {e.placement && <span className="ml-2 text-sm font-normal text-slate-500">{t("placement test", "входной тест")}: {e.placement.level}, {fmtDate(e.placement.at)}</span>}
          </h2>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label={t("Writing 37/38 (last 5)", "Письмо 37/38 (5 последних)")} value={pctTxt(e.writing_percent)}
              hint={`${t("checks", "проверок")}: ${e.writing.filter((w) => w.task === "37" || w.task === "38").length}`} />
            <Tile label={t("Last mock exam", "Последний пробник")} value={e.variants[0] ? `${e.variants[0].total}/42` : "—"}
              hint={e.variants[0] ? `${t("variant", "вариант")} ${e.variants[0].variant} · ${fmtDate(e.variants[0].at)}` : t("no mock exams", "пробников не было")} />
            <Tile label={t("Speaking (last 5)", "Устная часть (5 последних)")} value={pctTxt(e.oral_percent)} />
            <Tile label={t("Practice, 30 days", "Тренировки за 30 дней")} value={String(e.practice_30)}
              hint={`${t("total", "всего")}: ${e.practice.reduce((n, p) => n + p.sessions, 0)}`} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title={t("Writing and speaking checks", "Проверки письма и устной части")}>
              <Bars items={e.writing.filter((w) => w.percent !== null).slice(0, 30).reverse().map((w) => ({
                key: w.id, percent: w.percent ?? 0,
                tip: `${BOT_TASK[w.task] ?? w.task}: ${w.score}/${w.max_score} · ${fmtDate(w.at)}`,
              }))} />
            </Card>
            <Card title={t("Mock exams by section (last 5)", "Пробники по разделам (5 последних)")}>
              {!e.variants.length ? <Empty>{t("No mock exams.", "Пробников не было.")}</Empty> : (
                <ul className="space-y-2 text-sm">
                  {Object.entries(e.sections).map(([k, v]) => (
                    <li key={k} className="flex items-center gap-3" title={`${t("max", "максимум")} ${v.max}`}>
                      <span className="w-28 shrink-0">{BOT_SECTION[k] ?? k}</span>
                      <span className="h-3 flex-1 rounded bg-slate-100">
                        {v.percent !== null && <span className="block h-3 rounded bg-brand/80" style={{ width: `${Math.max(v.percent, 1)}%` }} />}
                      </span>
                      <span className="w-12 text-right tabular-nums text-slate-600">{pctTxt(v.percent)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
          {e.tasks.length > 0 && (
            <Card title={t("Mock exam tasks: weakest to strongest (last 10 mock exams)", "Задания пробников: от слабых к сильным (10 последних пробников)")}>
              <Topics topics={e.tasks.filter((t) => t.percent !== null).sort((a, z) => (a.percent ?? 0) - (z.percent ?? 0))
                .map((t) => ({ topic: `№ ${t.task}`, percent: t.percent ?? 0, items: t.max_points }))} />
            </Card>
          )}
          {e.practice.length > 0 && (
            <Card title={t("Practice in the bot", "Тренировки в боте")}>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr><th className="pb-1 font-normal">{t("Topic", "Тема")}</th><th className="pb-1 text-right font-normal">{t("Sessions", "Сессий")}</th>
                    <th className="pb-1 text-right font-normal">{t("Right", "Верно")}</th><th className="pb-1 text-right font-normal">{t("Last", "Последняя")}</th></tr>
                </thead>
                <tbody className="divide-y divide-slate-100 tabular-nums">
                  {e.practice.map((p) => (
                    <tr key={`${p.kind}-${p.mode}`}>
                      <td className="py-1">{PRACTICE[p.kind] ?? p.kind}{p.mode && `: ${PRACTICE[p.mode] ?? p.mode}`}</td>
                      <td className="text-right">{p.sessions}</td>
                      <td className="text-right">{pctTxt(p.percent)} <span className="text-xs text-slate-400">({p.correct}/{p.total})</span></td>
                      <td className="text-right text-slate-500">{fmtDate(p.last_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
          {e.mistakes.length > 0 && (
            <Card title={t("Recent mistakes in practice", "Последние ошибки в тренировках")}>
              <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto text-sm">
                {e.mistakes.map((m, k) => (
                  <li key={k} className="py-1.5">
                    <p className="whitespace-pre-wrap">{plain(m.prompt)}</p>
                    <p className="text-xs">
                      <span className="text-red-700 line-through">{m.chosen || "—"}</span>{" → "}
                      <span className="text-emerald-700">{m.correct}</span>
                      <span className="text-slate-400"> · {fmtDate(m.at)}</span>
                    </p>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          {e.writing.length > 0 && (
            <Card title={t("Checks in the bot", "Проверки в боте")}>
              <ul className="max-h-[32rem] divide-y divide-slate-100 overflow-y-auto text-sm">
                {e.writing.map((w) => (
                  <li key={w.id} className="py-1.5">
                    <details>
                      <summary className="cursor-pointer">
                        {fmtDate(w.at)} · {BOT_TASK[w.task] ?? w.task}{w.variant ? `, ${t("variant", "вариант")} ${w.variant}` : ""} ·{" "}
                        <b className="tabular-nums">{w.score ?? "—"}/{w.max_score ?? "—"}</b>
                      </summary>
                      {w.prompt && <p className="mt-1 whitespace-pre-wrap text-xs text-slate-500">{plain(w.prompt)}</p>}
                      <p className="mt-1 whitespace-pre-wrap text-slate-700">{plain(w.feedback)}</p>
                    </details>
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </>
      )}
      {i && (
        <>
          <h2 className="pt-2 text-lg font-semibold">
            {t("From the IELTS bot", "Из IELTS-бота")}
            {i.placement && <span className="ml-2 text-sm font-normal text-slate-500">{t("placement test", "входной тест")}: {i.placement.level ?? "—"}{i.placement.band ? `, band ${i.placement.band}` : ""}</span>}
          </h2>
          <Card title={t("Writing in the bot", "Письмо в боте")}>
            {!i.writing.length ? <Empty>{t("No writing checks in the bot.", "Проверок письма в боте не было.")}</Empty> : (
              <ul className="divide-y divide-slate-100 text-sm">
                {i.writing.map((w) => (
                  <li key={w.id} className="py-1.5">
                    <details>
                      <summary className="cursor-pointer">
                        {fmtDate(w.at)} · {w.task} · band <b>{w.band ?? "—"}</b>
                        <span className="text-xs text-slate-500"> (TA {w.criteria.ta ?? "—"}, CC {w.criteria.cc ?? "—"}, LR {w.criteria.lr ?? "—"}, GRA {w.criteria.gra ?? "—"})</span>
                      </summary>
                      <p className="mt-1 whitespace-pre-wrap text-slate-700">{plain(w.feedback)}</p>
                    </details>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

export function StatsView({ s, staff = false }: { s: StudentStatsData; staff?: boolean }) {
  const t = useT();
  const m = s.summary;
  const pctTxt = (v: number | null) => (v === null ? "—" : `${Math.round(v)}%`);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile label={t("Average result (last 5)", "Средний результат (5 последних)")} value={pctTxt(m.recent_percent)} hint={`${t("all time", "за всё время")} ${pctTxt(m.avg_percent)}`} />
        {m.ielts_band !== null ? (
          <Tile label={t("Writing/speaking band", "Band за письмо/говорение")} value={String(m.ielts_band)} hint={t("average of recent checks", "среднее последних проверок")} />
        ) : (
          <Tile label={t("Writing (last 5)", "Письмо (5 последних)")} value={pctTxt(m.writing_percent)} hint={t("by EGE criteria", "по критериям ЕГЭ")} />
        )}
        <Tile label={t("Homework", "Домашние задания")} value={`${m.homework_done}/${m.homework_total}`} hint={`${t("on time", "в срок")}: ${m.homework_on_time}`} />
        <Tile label={t("Lessons", "Уроки")} value={`${m.lessons_attended}/${m.lessons_total}`} hint={`${t("active days of 30", "активных дней за 30")}: ${m.active_days_30}`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={t("Results", "Результаты работ")}><ScoresChart works={s.works} /><OutcomeBar o={{ right: m.items_right ?? 0, wrong: m.items_wrong ?? 0, blank: m.items_blank ?? 0 }} /></Card>
        <Card title={t("Skills (by task type)", "Навыки (по типам заданий)")}><Skills skills={s.skills} /></Card>
      </div>
      <Card title={t("Topics: weakest to strongest", "Темы: от слабых к сильным")}><Topics topics={s.topics} /></Card>
      <Card title={t("Writing and speaking by criteria", "Письмо и говорение по критериям")}><Criteria reviews={s.reviews} /></Card>
      <Card title={t("Activity calendar (6 months)", "Календарь занятий (полгода)")}><Calendar days={s.calendar} /></Card>
      <Card title={t("Work history", "История работ")}>
        {!s.works.length ? <Empty>{t("No tasks yet.", "Заданий пока не было.")}</Empty> : (
          <div className="max-h-96 overflow-y-auto">
            <table className="w-full text-sm">
              <tbody className="divide-y divide-slate-100">
                {s.works.map((w) => (
                  <tr key={w.assignment_id}>
                    <td className="py-1.5 pr-3 text-slate-500">{fmtDate(w.assigned_at)}</td>
                    <td className="py-1.5 pr-3">
                      {staff ? <Link to={`/lessons/${w.lesson_id}`} className="hover:text-brand">{w.lesson_title}</Link> : w.lesson_title}
                      <span className="text-xs text-slate-500"> · {w.unit_title} · {MODE[w.mode] ?? w.mode}</span>
                      <OutcomeLine o={w.outcome} className="flex" />
                    </td>
                    <td className="py-1.5 text-right tabular-nums">
                      {w.status === "submitted" ? `${w.score}/${w.max_score}` : w.status === "in_progress" ? t("started", "начато") : t("not started", "не начато")}
                      {w.status === "submitted" && !w.on_time && w.due_at && <span className="ml-1 text-xs text-amber-700">{t("late", "позже срока")}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {s.bot && <BotHistory b={s.bot} />}
      {!!s.notes.length && (
        <Card title={t("Lesson notes", "Конспекты уроков")}>
          <ul className="text-sm">
            {s.notes.map((n) => (
              <li key={n.id} className="py-1">
                <Link to={staff ? `/recordings/${n.id}` : `/notes/${n.id}`} className="hover:text-brand">{fmtDate(n.held_at)} · {n.title || t("Lesson", "Урок")}</Link>
                {staff && !n.published && <span className="ml-2 text-xs text-slate-500">{t("not sent", "не отправлен")}</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

export function StudentStats({ id }: { id: number }) {
  const t = useT();
  const q = useQuery({ queryKey: ["stats", "student", id], queryFn: () => api<StudentStatsData>(`/stats/students/${id}`) });
  if (q.isLoading) return <Empty>{t("Counting the stats…", "Считаем статистику…")}</Empty>;
  if (!q.data) return <ErrorLine text={errorText(q.error)} />;
  return (
    <div className="space-y-2">
      <div className="flex justify-end">
        <Link to={`/students/${id}/report`} className="text-sm text-brand underline">{t("Report for parents (PDF)", "Отчёт для родителей (PDF)")}</Link>
      </div>
      <StatsView s={q.data} staff />
    </div>
  );
}

/** Print-friendly report; the browser's "Save as PDF" makes the file (9.6). */
export function StudentReport() {
  const t = useT();
  const { id } = useParams();
  const q = useQuery({ queryKey: ["stats", "student", Number(id)], queryFn: () => api<StudentStatsData>(`/stats/students/${id}`) });
  if (!q.data) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  const s = q.data;
  return (
    <div className="report mx-auto max-w-4xl space-y-4 bg-white">
      <div className="flex items-center justify-between print:hidden">
        <Link to={`/students/${id}`} className="text-sm text-slate-500">← {t("Back", "Назад")}</Link>
        <button className="rounded-lg bg-brand px-4 py-2 text-sm text-white" onClick={() => window.print()}>{t("Save as PDF / print", "Сохранить в PDF / печать")}</button>
      </div>
      <div>
        <h1 className="text-2xl font-semibold">{s.student.full_name}</h1>
        <p className="text-sm text-slate-500">
          {t("Progress report as of", "Отчёт об успеваемости на")} {fmtDate(new Date().toISOString())}
          {s.student.exam_code ? ` · ${examName[s.student.exam_code] ?? s.student.exam_code}` : ""}
        </p>
      </div>
      <StatsView s={{ ...s, works: s.works.slice(0, 15), notes: [] }} />
    </div>
  );
}

export function GroupStats() {
  const t = useT();
  const { id } = useParams();
  const q = useQuery({ queryKey: ["stats", "group", id], queryFn: () => api<any>(`/stats/groups/${id}`) });
  if (q.isLoading) return <Empty>{t("Counting…", "Считаем…")}</Empty>;
  const d = q.data;
  if (!d) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  const pct = (v: number | null) => (v === null || v === undefined ? "—" : `${Math.round(v)}%`);
  // share of all the items in handed-in work
  const share = (r: any, k: string) => {
    const all = (r.items_right ?? 0) + (r.items_wrong ?? 0) + (r.items_blank ?? 0);
    return pct(all ? (100 * r[k]) / all : null);
  };
  const bots = d.students.some((r: any) => r.bot_writing_percent != null || r.bot_variant_percent != null || r.bot_practice_30 != null);
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <Link to="/groups" className="text-sm text-slate-500">← {t("Groups", "Группы")}</Link>
        <h1 className="text-xl font-semibold">{d.group.name}: {t("stats", "статистика")}</h1>
        <span className="text-sm text-slate-500">{t("average result", "средний результат")} {pct(d.avg_percent)}</span>
      </div>
      <Card title={t("Students", "Ученики")}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500">
              <tr>
                <th className="pb-2 font-normal">{t("Student", "Ученик")}</th><th className="pb-2 text-right font-normal">{t("Last 5", "5 последних")}</th>
                <th className="pb-2 text-right font-normal">{t("Wrong", "Неверно")}</th><th className="pb-2 text-right font-normal">{t("Not attempted", "Не приступал")}</th>
                <th className="pb-2 text-right font-normal">{t("Homework", "ДЗ")}</th><th className="pb-2 text-right font-normal">{t("Lessons", "Уроки")}</th>
                {Object.keys(SKILL).map((k) => <th key={k} className="pb-2 text-right font-normal">{SKILL[k]}</th>)}
                {bots && <>
                  <th className="pb-2 text-right font-normal" title={t("Average of the last 5 checks of 37/38 in the bot", "Средний результат 5 последних проверок 37/38 в боте")}>{t("Bot: writing", "Бот: письмо")}</th>
                  <th className="pb-2 text-right font-normal" title={t("Test part of the last mock exam in the bot", "Тестовая часть последнего пробника в боте")}>{t("Bot: mock", "Бот: пробник")}</th>
                  <th className="pb-2 text-right font-normal" title={t("Practice in the bot, 30 days", "Тренировки в боте за 30 дней")}>{t("Bot: practice", "Бот: трен.")}</th>
                </>}
                <th className="pb-2 text-right font-normal">{t("Last seen", "Был")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {d.students.map((r: any) => (
                <tr key={r.student_id}>
                  <td className="py-1.5">
                    <Link to={`/students/${r.student_id}`} className="hover:text-brand">{r.full_name}</Link>
                    {r.behind && <span className="ml-2 rounded-full bg-amber-50 px-2 text-xs text-amber-800">⚠ {t("behind", "отстаёт")}</span>}
                  </td>
                  <td className="text-right">{pct(r.recent_percent)}</td>
                  <td className="text-right">{share(r, "items_wrong")}</td>
                  <td className="text-right">{share(r, "items_blank")}</td>
                  <td className="text-right">{r.homework_done}/{r.homework_total}</td>
                  <td className="text-right">{r.lessons_attended}/{r.lessons_total}</td>
                  {Object.keys(SKILL).map((k) => <td key={k} className="text-right text-slate-600">{pct(r.skills[k])}</td>)}
                  {bots && <>
                    <td className="text-right">{pct(r.bot_writing_percent)}</td>
                    <td className="text-right">{pct(r.bot_variant_percent)}</td>
                    <td className="text-right">{r.bot_practice_30 ?? "—"}</td>
                  </>}
                  <td className="text-right text-slate-500">{r.last_activity ? fmtDate(r.last_activity) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-slate-500">{t("“Behind” — results 15+ points below the group average, or less than 60% of homework handed in.", "«Отстаёт» — результат на 15+ пунктов ниже среднего по группе или сдано меньше 60% ДЗ.")}</p>
      </Card>
      <Card title={t("Common weak topics", "Общие слабые темы")}>
        {!d.weak_topics.length ? <Empty>{t("No data.", "Нет данных.")}</Empty> : (
          <Topics topics={d.weak_topics.map((x: any) => ({ topic: `${x.topic} (${t(plural(x.students, "student"), `${x.students} уч.`)})`, percent: x.percent, items: x.students }))} />
        )}
      </Card>
    </div>
  );
}

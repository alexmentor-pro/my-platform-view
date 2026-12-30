import { useQuery } from "@tanstack/react-query";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { BLOCK_LABELS } from "../blocks/Editors";
import { BlockView } from "../blocks/Views";
import { api, errorText } from "../lib/api";
import {
  answered, fmtClock, handState, liveView, markEvidence, recordingUrl, TYPING_MS, useCountdown, useSocket,
  type Ans, type AudioSync, type LiveBlock, type LiveState, type LiveStudent, type LiveView,
} from "../lib/live";

/** The teacher's verdicts that still apply after the student saved again: only for unchanged quotes. */
function keptMarks(old: Ans | undefined, value: any): Record<string, boolean> | undefined {
  if (!old?.marks) return undefined;
  const before = old.value?.evidence ?? {};
  const now = value?.evidence ?? {};
  const kept = Object.fromEntries(Object.entries(old.marks).filter(([q]) => before[q] === now[q]));
  return Object.keys(kept).length ? kept : undefined;
}
import { actBtn, Card, Empty, ErrorLine } from "../lib/ui";
import LiveGallery from "./LiveGallery";
import LiveTask from "./LiveTask";
import { TeamSplit } from "./Teams";
import { isShared } from "../lib/shared";
import { HandBadge } from "./HandBadge";
import { TeacherAnswer } from "./TeacherAnswer";
import HomeworkPicker from "./HomeworkPicker";
import { serverText, useT } from "../lib/i18n";

interface Snapshot {
  assignment_id: number;
  lesson_title: string;
  pages: string[];
  blocks: LiveBlock[];
  extra_blocks: LiveBlock[]; // texts, pictures, audio: with `blocks` — the task itself
  layouts: Record<string, any>[];
  homework_from: number | null; // first page of the linked homework
  ended: boolean; // «Закончить урок» pressed
  students: LiveStudent[];
  state: LiveState;
  hide_scripts: boolean; // the assignment's setting
  has_scripts: boolean; // the lesson has audioscripts
  mode: "lesson" | "homework" | "exam"; // homework: the panel only shows the answers
  lesson_id: number;
  group_id: number | null;
  student_id: number | null;
  picked: number[] | null; // a homework of picked tasks
}

/** Listening on the class's page (16.12.2026): with «teacher-controlled» on, this player drives every
 *  student's — play, pause and every jump go to them, their own controls are hidden. */
function TeacherAudio({ b, sync, control }: { b: LiveBlock; sync: AudioSync | null; control: (body: any) => Promise<unknown> }) {
  const t = useT();
  const el = useRef<HTMLAudioElement>(null);
  const on = !!sync;
  const send = (playing: boolean) => {
    const a = el.current;
    if (a) void control({ action: "audio", audio: { block_id: b.id, playing, position: a.currentTime } });
  };
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-3 text-sm">
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <span className="font-medium">🎧 {b.content?.caption || t("Audio on this page", "Аудио на этой странице")}</span>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={on}
            onChange={(e) => (e.target.checked ? send(!!el.current && !el.current.paused) : void control({ action: "audio", audio: null }))} />
          <span>{t("teacher-controlled: everyone hears it together, you start, stop and rewind", "под управлением учителя: у всех играет синхронно, запускаете, останавливаете и перематываете вы")}</span>
        </label>
      </div>
      <audio ref={el} controls src={b.content?.url} className="w-full"
        onPlay={() => on && send(true)} onPause={() => on && send(false)} onSeeked={() => on && send(!el.current!.paused)} />
    </div>
  );
}

function cellClass(b: LiveBlock, a: Ans | undefined, item: string): string {
  if (!a || !answered(b, a.value, item)) return "bg-slate-100";
  return a.items[item] ? "bg-emerald-400" : "bg-red-400";
}

/** What the class answered per item: option counts for choice, most common answers for gaps (5.6). */
function Distribution({ blocks, students, page }: { blocks: LiveBlock[]; students: LiveStudent[]; page: number }) {
  const t = useT();
  const shown = blocks.filter((b) => b.page_index === page && ["choice", "gap_fill", "short_answer"].includes(b.type));
  if (!shown.length) return null;
  const rows: { key: string; label: string; bars: { text: string; n: number; ok: boolean }[]; total: number }[] = [];
  for (const b of shown) {
    for (const it of b.items) {
      const counts = new Map<string, { n: number; ok: boolean }>();
      let total = 0;
      for (const s of students) {
        const a = s.answers[b.id];
        if (!a || !answered(b, a.value, it)) continue;
        total += 1;
        const ok = !!a.items[it];
        if (b.type === "choice") {
          for (const idx of a.value.items?.[it] ?? []) {
            const text = b.content.items.find((x: any) => x.id === it)?.options?.[idx] ?? `#${idx}`;
            const c = counts.get(text) ?? { n: 0, ok: (b.answer_key.items?.[it] ?? []).includes(idx) };
            counts.set(text, { ...c, n: c.n + 1 });
          }
        } else {
          const raw = b.type === "gap_fill" ? a.value.gaps?.[it] : a.value.items?.[it];
          const text = String(raw ?? "").trim().toLowerCase();
          const c = counts.get(text) ?? { n: 0, ok };
          counts.set(text, { n: c.n + 1, ok: c.ok || ok });
        }
      }
      if (!total) continue;
      const label =
        b.type === "choice" ? b.content.items.find((x: any) => x.id === it)?.prompt ?? it
          : b.type === "gap_fill" ? t(`gap ${it}`, `пропуск ${it}`) : b.content.items?.find((x: any) => x.id === it)?.prompt ?? it;
      rows.push({
        key: `${b.id}-${it}`,
        label,
        total,
        bars: [...counts].map(([text, c]) => ({ text, ...c })).sort((x, y) => y.n - x.n).slice(0, 5),
      });
    }
  }
  if (!rows.length) return null;
  return (
    <Card title={t("What the class answered (this page)", "Что ответил класс (текущая страница)")}>
      <div className="grid gap-4 md:grid-cols-2">
        {rows.map((r) => (
          <div key={r.key} className="text-sm">
            <p className="mb-1 truncate text-slate-700" title={r.label}>{r.label}</p>
            {r.bars.map((x) => (
              <div key={x.text} className="mb-0.5 flex items-center gap-2 text-xs">
                <span className={`w-32 shrink-0 break-words ${x.ok ? "font-medium text-emerald-700" : "text-slate-600"}`} title={x.text}>
                  {x.text || "—"}
                </span>
                <span className="h-3 flex-1 rounded bg-slate-100">
                  <span className={`block h-3 rounded ${x.ok ? "bg-emerald-400" : "bg-red-300"}`}
                    style={{ width: `${(x.n * 100) / r.total}%` }} />
                </span>
                <span className="w-6 text-right tabular-nums text-slate-500">{x.n}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </Card>
  );
}

export default function LivePanel() {
  const t = useT();
  const { id } = useParams();
  const nav = useNavigate();
  const snap = useQuery({ queryKey: ["live", id], queryFn: () => api<Snapshot>(`/live/${id}/snapshot`), refetchOnWindowFocus: false });
  const [students, setStudents] = useState<LiveStudent[]>([]);
  const [state, setState] = useState<LiveState | null>(null);
  const [lastSeen, setLastSeen] = useState<Record<number, number>>({});
  const [online, setOnline] = useState<Set<number>>(new Set());
  const [pageOf, setPageOf] = useState<Record<number, number>>({}); // the page each student has open
  const [lastBlock, setLastBlock] = useState<Record<number, number>>({}); // the task each student answered last
  const [open, setOpen] = useState<number | null>(null);
  const [minutes, setMinutes] = useState("");
  // The page the teacher looks at (07.12.2026): flipping it never moves students — only «Все сюда» does.
  // null — follow the class page.
  const [viewPage, setViewPage] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [, tick] = useState(0);
  const loc = useLocation();
  const [, setParams] = useSearchParams();
  const view = liveView(loc.search);
  const setView = (v: LiveView) => {
    try {
      localStorage.setItem("live.view", v);
    } catch {
      /* private mode */
    }
    setParams((p) => {
      p.set("view", v);
      return p;
    }, { replace: true });
  };

  useEffect(() => {
    if (snap.data) {
      const list = snap.data.students;
      setStudents(list);
      setState(snap.data.state);
      setOnline(new Set(list.filter((s) => s.online).map((s) => s.id)));
      setPageOf(Object.fromEntries(list.filter((s) => s.page != null).map((s) => [s.id, s.page as number])));
    }
  }, [snap.data]);
  useEffect(() => {
    const timer = setInterval(() => tick((x) => x + 1), 1000); // refresh "typing" badges
    return () => clearInterval(timer);
  }, []);

  const refetch = useRef(snap.refetch);
  refetch.current = snap.refetch;
  // tasks handed in during the last seconds: a note over the page, whatever the teacher is looking at
  const [justIn, setJustIn] = useState<{ student: number; block: number; at: number }[]>([]);
  const onMessage = useCallback((m: any) => {
    if (m.type === "answer") {
      setStudents((list) =>
        list.map((s) =>
          s.id === m.student_id
            ? { ...s, answers: { ...s.answers, [m.block_id]: { value: m.value, items: m.items, points: m.points, max_points: m.max_points, marks: keptMarks(s.answers[m.block_id], m.value), auto: m.auto,
                rev: m.rev ?? s.answers[m.block_id]?.rev, notes: m.notes ?? s.answers[m.block_id]?.notes,
                // once handed in it stays so: a late autosave must not take the mark back
                submitted: !!m.submitted || !!s.answers[m.block_id]?.submitted } } }
            : s,
        ),
      );
      if (m.submitted) setJustIn((x) => [...x.filter((y) => y.student !== m.student_id || y.block !== m.block_id), { student: m.student_id, block: m.block_id, at: Date.now() }]);
      else setLastSeen((x) => ({ ...x, [m.student_id]: Date.now() }));
      setLastBlock((x) => ({ ...x, [m.student_id]: m.block_id }));
      setOnline((o) => (o.has(m.student_id) ? o : new Set(o).add(m.student_id)));
    } else if (m.type === "answer_text") {
      // a teacher has corrected the answer or marked words in it (this panel or another one)
      setStudents((list) =>
        list.map((s) => {
          const a = s.answers[m.block_id];
          return s.id === m.student_id && a && (a.rev ?? 0) < m.rev
            ? { ...s, answers: { ...s.answers, [m.block_id]: { ...a, value: m.value, items: m.items, points: m.points, max_points: m.max_points, rev: m.rev, notes: m.notes } } } : s;
        }),
      );
    } else if (m.type === "evidence") {
      // the verdict on a student's evidence quote (this or another teacher's panel)
      setStudents((list) =>
        list.map((s) => {
          const a = s.answers[m.block_id];
          return s.id === m.student_id && a ? { ...s, answers: { ...s.answers, [m.block_id]: { ...a, marks: m.marks } } } : s;
        }),
      );
    } else if (m.type === "submitted") {
      setStudents((list) => list.map((s) => (s.id === m.student_id ? { ...s, submitted: true } : s)));
      void refetch.current(); // the whole homework: every task of it is handed in now
    } else if (m.type === "join" || m.type === "page") {
      setOnline((o) => new Set(o).add(m.student_id));
      if (typeof m.page === "number") setPageOf((x) => ({ ...x, [m.student_id]: m.page }));
    } else if (m.type === "leave") {
      setOnline((o) => {
        const n = new Set(o);
        n.delete(m.student_id);
        return n;
      });
    } else if (m.type === "state") {
      setState(m.state);
    }
  }, []);
  const { connected } = useSocket(id ? `/live/${id}/ws` : null, onMessage, () => snap.refetch());

  const control = (body: any) =>
    api<LiveState>(`/live/${id}/control`, { method: "POST", json: body }).then(setState).catch((e) => setError(errorText(e)));
  const left = useCountdown(state?.timer_end ?? null);
  const end = (on: boolean) =>
    api<LiveState>(`/live/${id}/end`, { method: "POST", json: { on } }).then(setState).catch((e) => setError(errorText(e)));

  const d = snap.data;
  const blocks = d?.blocks ?? [];

  if (snap.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!d || !state) return <Card><ErrorLine text={errorText(snap.error)} /></Card>;
  const student = students.find((s) => s.id === open);
  const onlineStudents = students.filter((s) => online.has(s.id));
  const teacherPage = viewPage ?? state.page;
  const hw = d.mode === "homework"; // view only: answers as they are typed, handed in or not

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <button onClick={() => nav(-1)} className="text-sm text-slate-500">← {t("Back", "Назад")}</button>
        <h1 className="text-xl font-semibold">{hw ? t("Homework", "Домашка") : t("Live lesson", "Живой урок")}: {d.lesson_title}</h1>
        <span className={`rounded-full px-2 py-0.5 text-xs ${connected ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
          {connected ? t("online", "онлайн") : t("reconnecting…", "переподключение…")}
        </span>
        {hw ? (
          <span className="text-sm text-slate-500">
            {t("Handed in", "Сдали")}: {students.filter((s) => s.submitted).length} {t("of", "из")} {students.length}
          </span>
        ) : (
        <span className="text-sm text-slate-500">
          {t("In the lesson", "На уроке")}: {online.size} {t("of", "из")} {students.length}
        </span>
        )}
        {hw ? null : state.ended ? (
          <span className="flex items-center gap-2 text-sm">
            <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-slate-700">{t("Lesson ended", "Урок закончен")}</span>
            <button className={actBtn()} onClick={() => end(false)}>{t("continue the lesson", "продолжить урок")}</button>
          </span>
        ) : (
          <button className="rounded-lg border border-slate-300 bg-white px-3 py-1 text-sm text-slate-700 hover:border-red-300 hover:text-red-700"
            onClick={() => confirm(t("End the lesson? Students' answers will close and the lesson will leave the home page. Everything done is saved, and you can continue at any time.",
              "Закончить урок? Ответы учеников закроются, урок уйдёт с главной. Всё сделанное сохранится, продолжить можно в любой момент.")) && end(true)}>
            {t("End lesson", "Закончить урок")}
          </button>
        )}
        {!hw && <div className="ml-auto inline-flex rounded-lg border border-slate-300 bg-white p-0.5 text-sm" role="tablist">
          {(["table", "gallery"] as const).map((v) => (
            <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}
              className={`rounded-md px-3 py-1 ${view === v ? "bg-brand text-white" : "text-slate-600 hover:bg-slate-100"}`}>
              {v === "table" ? t("Table", "Таблица") : t("Gallery", "Галерея")}
            </button>
          ))}
        </div>}
      </div>

      {hw && (
        <p className="rounded-xl border border-slate-200 bg-white p-3 text-sm text-slate-600">
          {t("Answers are saved as students type them: you see them here before the homework is handed in.",
            "Ответы сохраняются по ходу: здесь они видны и до того, как ученик сдаст домашку.")}
        </p>
      )}
      {!hw && <HomeworkPicker snap={d} />}

      {/* controls */}
      {!hw && <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 text-sm">
        <button className={`rounded-lg border px-3 py-1 ${state.locked ? "border-red-300 bg-red-50 text-red-700" : "border-slate-300"}`}
          onClick={() => control({ action: "lock", on: !state.locked })}>
          {state.locked ? t("🔒 Answers locked", "🔒 Ответы заблокированы") : t("Lock answers", "Заблокировать ответы")}
        </button>
        <button className={`rounded-lg border px-3 py-1 ${state.reveal ? "border-emerald-300 bg-emerald-50 text-emerald-700" : "border-slate-300"}`}
          onClick={() => control({ action: "reveal", on: !state.reveal })}>
          {state.reveal ? t("✓ Answers shown to students", "✓ Ответы показаны ученикам") : t("Show the right answers", "Показать правильные ответы")}
        </button>
        {d.has_scripts && (() => {
          const hidden = state.scripts_hidden ?? d.hide_scripts;
          return (
            <button className={`rounded-lg border px-3 py-1 ${hidden ? "border-amber-300 bg-amber-50 text-amber-800" : "border-slate-300"}`}
              onClick={() => control({ action: "scripts", on: !hidden })}>
              {hidden ? t("Audioscripts hidden — show", "Аудиоскрипты скрыты — показать") : t("Hide audioscripts", "Скрыть аудиоскрипты")}
            </button>
          );
        })()}
        <div className="ml-2 flex flex-wrap items-center gap-1">
          {t("Timer", "Таймер")}:
          {left !== null ? (
            <>
              <b className="tabular-nums">{fmtClock(left)}</b>
              <button className={`ml-1 ${actBtn("muted", "sm")}`} onClick={() => control({ action: "timer", minutes: 0 })}>{t("stop", "стоп")}</button>
            </>
          ) : (
            <>{[3, 5].map((m) => (
              <button key={m} className="rounded border border-slate-300 px-2 py-0.5 text-xs" onClick={() => control({ action: "timer", minutes: m })}>
                {m} {t("min", "мин")}
              </button>
            ))}
            <form className="flex items-center gap-1" onSubmit={(e) => {
              e.preventDefault();
              control({ action: "timer", minutes: Number(minutes) });
            }}>
              <input aria-label={t("Timer in minutes", "Таймер в минутах")} placeholder={t("min", "мин")}
                type="number" min={1} max={180} step={1} required value={minutes}
                onChange={(e) => setMinutes(e.target.value)} className="w-16 rounded border border-slate-300 px-2 py-1" />
              <button className={actBtn("brand", "sm")}>{t("Start", "Старт")}</button>
            </form></>
          )}
        </div>
        {state.spotlight && (
          <button className="ml-auto rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1 text-indigo-700"
            onClick={() => control({ action: "spotlight", spotlight: null })}>
            {t("Stop showing the answer", "Убрать показ ответа")}
          </button>
        )}
      </div>}
      {!hw && (d.extra_blocks ?? []).filter((b) => b.type === "audio" && b.page_index === state.page).map((b) => (
        <TeacherAudio key={b.id} b={b} sync={state.audio?.block_id === b.id ? state.audio : null} control={control} />
      ))}
      <ErrorLine text={error} />

      {!hw && <TeamSplit aid={id!} state={state} students={students} online={online} onState={setState} />}
      {!hw && <LiveTask aid={id!} pages={d.pages} blocks={blocks} extra={d.extra_blocks ?? []} layouts={d.layouts ?? []}
        homeworkFrom={d.homework_from ?? null} state={state} students={students} online={online} pageOf={pageOf}
        control={control} pin={viewPage} setPin={setViewPage} />}

      {view === "gallery" && !hw ? (
        onlineStudents.length ? <LiveGallery aid={id!} blocks={blocks} pages={d.pages} students={onlineStudents} state={state} online={online}
          lastSeen={lastSeen} lastBlock={lastBlock} pageOf={pageOf} control={control} teacherPage={teacherPage} />
          : <Empty>{t("No students online.", "Сейчас на уроке никого нет.")}</Empty>
      ) : (
      // homework (README 5.37): the answers go under the table at full width; on a live lesson they stay beside it
      <div className={`grid grid-cols-[minmax(0,1fr)] gap-4 ${student && !hw ? "xl:grid-cols-[minmax(0,1fr)_420px]" : ""}`}>
        <Card title={t("Students × tasks", "Ученики × задания")}>
          {!students.length ? (
            <Empty>{t("No students in the group.", "В группе нет учеников.")}</Empty>
          ) : !blocks.length ? (
            <Empty>{t("The lesson has no auto-checked tasks.", "В уроке нет заданий с проверкой.")}</Empty>
          ) : (
            <div className="overflow-x-auto">
              <table className="text-xs">
                <thead>
                  <tr>
                    <th />
                    {blocks.map((b) => {
                      const handed = students.filter((s) => handState(b, s.answers[b.id]) === "handed").length;
                      return (
                        <th key={b.id} colSpan={b.items.length + 1} className={`whitespace-nowrap border-l border-slate-200 px-1 pb-1 text-left font-normal ${b.page_index === teacherPage ? "text-brand" : "text-slate-500"}`}
                          title={`${serverText(b.page_title)} · ${BLOCK_LABELS[b.type]} · ${t("handed in", "сдали")} ${handed} ${t("of", "из")} ${students.length}`}>
                          {t("P", "С")}{b.page_index + 1}{b.type === "writing" ? " ✎" : b.type === "speaking" ? " 🎤" : ""}
                          <span className={`ml-1 tabular-nums ${handed === students.length ? "font-semibold text-brand" : ""}`}>✓{handed}/{students.length}</span>
                        </th>
                      );
                    })}
                    <th className="pl-3 text-left font-normal text-slate-500">{t("Total", "Итог")}</th>
                  </tr>
                </thead>
                <tbody>
                  {students.map((s) => {
                    const typing = Date.now() - (lastSeen[s.id] ?? 0) < TYPING_MS;
                    let pts = 0;
                    let max = 0;
                    blocks.forEach((b) => {
                      const a = s.answers[b.id];
                      max += b.items.length;
                      if (a) pts += a.points;
                    });
                    return (
                      <tr key={s.id} className={open === s.id ? "bg-brand/5" : ""}>
                        <td className="whitespace-nowrap py-1 pr-3">
                          <button className="flex items-center gap-1.5 text-left text-sm hover:text-brand" onClick={() => setOpen(open === s.id ? null : s.id)}>
                            <span className={`inline-block h-2 w-2 rounded-full ${online.has(s.id) ? "bg-emerald-500" : "bg-slate-300"}`} />
                            {s.full_name}
                            {typing && <span className="text-[10px] text-brand">{t("typing…", "печатает…")}</span>}
                            <span className={`text-[11px] tabular-nums ${s.submitted ? "font-semibold text-brand" : "text-slate-500"}`}>
                              {s.submitted ? t("handed in", "сдал") : `✓ ${blocks.filter((b) => handState(b, s.answers[b.id]) === "handed").length}/${blocks.length}`}
                            </span>
                          </button>
                        </td>
                        {blocks.map((b) => {
                          const a = s.answers[b.id];
                          return (
                            <Fragment key={b.id}>
                              <td className="border-l border-slate-200 py-0.5 pl-1 pr-0.5">
                                <HandBadge compact state={handState(b, a)} label={serverText(b.page_title)} />
                              </td>
                              {b.items.map((it) => (
                                <td key={it} className="p-0.5">
                                  {a?.value?.doubts?.[it] ? (
                                    // «?»: the student is not sure (16.12.2026)
                                    <div className={`flex h-5 w-5 items-center justify-center rounded text-[11px] font-bold text-amber-950 ring-2 ring-amber-400 ${cellClass(b, a, it)}`}
                                      title={`${serverText(b.page_title)}: ${it} · ${t("not sure", "сомневается")}`}>?</div>
                                  ) : (
                                    <div className={`h-5 w-5 rounded ${cellClass(b, a, it)}`} title={`${serverText(b.page_title)}: ${it}`} />
                                  )}
                                </td>
                              ))}
                            </Fragment>
                          );
                        })}
                        <td className="pl-3 tabular-nums text-slate-700">{max ? `${pts}/${max}` : "—"}</td>
                      </tr>
                    );
                  })}
                  {/* share of correct answers per item */}
                  <tr className="border-t border-slate-200 text-[10px] text-slate-500">
                    <td className="py-1">{t("right, %", "верно, %")}</td>
                    {blocks.map((b) => (
                      <Fragment key={b.id}>
                        <td className="border-l border-slate-200" />
                        {b.items.map((it) => {
                          const done = students.filter((s) => answered(b, s.answers[b.id]?.value, it));
                          const ok = done.filter((s) => s.answers[b.id]?.items[it]).length;
                          return <td key={it} className="text-center">{done.length ? Math.round((ok * 100) / done.length) : ""}</td>;
                        })}
                      </Fragment>
                    ))}
                  </tr>
                </tbody>
              </table>
              <p className="mt-3 text-xs text-slate-500">
                <span className="mb-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="flex items-center gap-1"><HandBadge compact state="handed" /> {t("handed in", "сдано")}</span>
                  <span className="flex items-center gap-1"><HandBadge compact state="answered" /> {t("answered, not handed in yet", "отвечает, ещё не сдано")}</span>
                  <span className="flex items-center gap-1"><HandBadge compact state="none" /> {t("no answer", "ответа нет")}</span>
                </span>
                {t("Grey — no answer yet, green — right, red — wrong, «?» — the student is not sure. Click a name to see that student's answers.",
                  "Серый — ещё не ответил, зелёный — верно, красный — неверно, «?» — ученик сомневается. Нажмите на имя, чтобы увидеть ответы ученика.")}
              </p>
            </div>
          )}
        </Card>

        {student && (
          <Card title={student.full_name} actions={<button className={actBtn("muted", "md")} onClick={() => setOpen(null)}>✕</button>}>
            <div className="space-y-4">
              {blocks.map((b) => {
                const a = student.answers[b.id];
                return (
                  <div key={b.id} className="rounded-lg border border-slate-200 p-3">
                    <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
                      <span className="flex flex-wrap items-center gap-2">{t("P", "С")}{b.page_index + 1}. {serverText(b.page_title)} · {BLOCK_LABELS[b.type]} <HandBadge state={handState(b, a)} /></span>
                      {a && !hw && (
                        <span className="flex gap-2">
                          <button className={actBtn("brand", "sm")} onClick={() => control({ action: "spotlight", spotlight: { block_id: b.id, value: a.value, label: "", students: [student.id] } })}>
                            {t("show to everyone", "показать всем")}
                          </button>
                          <button className={actBtn("brand", "sm")} onClick={() => control({ action: "spotlight", spotlight: { block_id: b.id, value: a.value, label: student.full_name, students: [student.id] } })}>
                            {t("with the name", "с именем")}
                          </button>
                        </span>
                      )}
                    </div>
                    {a && !hw && isShared(b.type) ? (
                      <TeacherAnswer key={student.id} aid={id!} studentId={student.id} b={b} a={a}
                        result={{ points: a.points, max_points: a.max_points, solution: b.answer_key,
                          items: Object.fromEntries(Object.entries(a.items).filter(([it]) => answered(b, a.value, it))) }} />
                    ) : a ? (
                      <BlockView id={b.id} type={b.type} content={b.content} value={a.value} notes={a.notes} readOnly
                        audioUrl={recordingUrl(id!, student.id, b, a)}
                        // only what the student answered is red or green; untouched fields stay neutral
                        result={{ points: a.points, max_points: a.max_points, solution: b.answer_key,
                          items: Object.fromEntries(Object.entries(a.items).filter(([it]) => answered(b, a.value, it))) }}
                        evidenceMarks={a.marks} evidenceAuto={a.auto}
                        onMarkEvidence={hw ? undefined : (item, ok) => markEvidence(id!, student.id, b.id, item, ok).catch(() => {})} />
                    ) : (
                      <p className="text-sm text-slate-400">{t("No answer yet.", "Ответа пока нет.")}</p>
                    )}
                  </div>
                );
              })}
            </div>
          </Card>
        )}
      </div>
      )}
      <Distribution blocks={blocks} students={students} page={teacherPage} />
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-40 space-y-2">
        {justIn.filter((x) => Date.now() - x.at < 7000).slice(-4).map((x) => {
          const who = students.find((s) => s.id === x.student);
          const b = blocks.find((y) => y.id === x.block);
          return who && b && (
            <p key={`${x.student}-${x.block}`} className="flex items-center gap-2 rounded-xl border border-brand bg-white px-3 py-2 text-sm shadow-lg">
              <HandBadge state="handed" /> <b>{who.full_name}</b> <span className="text-slate-600">{t("P", "С")}{b.page_index + 1}. {serverText(b.page_title)}</span>
            </p>
          );
        })}
      </div>
    </div>
  );
}

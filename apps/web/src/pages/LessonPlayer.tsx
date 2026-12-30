import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Timer } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { cardClass, PageGrid, PASSAGE_CHARS, themeStyle } from "../blocks/layout";
import { BlockView, GAP_MARK, MATERIAL, ResultLine } from "../blocks/Views";
import { HOMEWORK_TASKS, isComplete } from "../blocks/formats";
import { FadeSwitch } from "../lib/motion";
import { fmtDate } from "../lib/access";
import { api, errorText, type StudentLesson } from "../lib/api";
import { fmtClock, useCountdown, useSocket, type LiveState } from "../lib/live";
import { BlockView as SpotView } from "../blocks/Views";
import { FeedbackView } from "../blocks/Feedback";
import { CheckTask, focusEmpty, HandInDialog, unfinishedTasks } from "./HandIn";
import { Button, Card, Empty, ErrorLine } from "../lib/ui";
import { serverText, useT } from "../lib/i18n";
import { quizRuns } from "../lib/quiz";
import { shortName } from "../lib/quiz";
import { showTask } from "../lib/showTask";
import { Said } from "../lib/text";
import TeamWriting from "../blocks/TeamWriting";
import type { MyTeam } from "../lib/team";
import { heard, isShared, newerWord, typed, type Notes, type Word } from "../lib/shared";
import { NotesKey } from "../blocks/SharedText";
import QuizPlay from "./QuizPlay";

type SaveState = "idle" | "saving" | "saved" | "error";
interface Hint {
  key: number;
  text: string;
  block_id: number | null;
  page: number | null;
}

export default function LessonPlayer() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["my-assignment", id],
    queryFn: () => api<StudentLesson>(`/my/assignments/${id}`),
    // AI reviews arrive in a minute or two: poll while any is pending.
    refetchInterval: (query) =>
      Object.values(query.state.data?.reviews ?? {}).some((r) => r.status === "pending") ? 10_000 : false,
  });
  const [answers, setAnswers] = useState<Record<string, any>>({});
  const [pageIdx, setPageIdx] = useState(0);
  const [save, setSave] = useState<SaveState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [live, setLive] = useState<LiveState | null>(null);
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const pending = useRef<Record<string, any>>({});
  const drafts = useRef<Record<string, any>>({});
  const saving = useRef(new Map<string, Promise<void>>());
  const [handingIn, setHandingIn] = useState<number | null>(null);
  const [mediaBusy, setMediaBusy] = useState<Record<number, boolean>>({});
  const markBusy = (blockId: number, busy: boolean) =>
    setMediaBusy((state) => ({ ...state, [blockId]: busy }));

  // Answers in words the teacher may be writing in too (30.12.2026, lib/shared.ts): the last one of the
  // server each was made from, and what came while a save was on its way.
  const known = useRef<Record<string, Word>>({});
  const waiting = useRef<Record<string, Word>>({});
  const [notes, setNotes] = useState<Record<string, Notes>>({});
  const notesNow = useRef(notes);
  const answersNow = useRef(answers);
  answersNow.current = answers;
  const putNotes = (k: string, x: Notes) => {
    notesNow.current = { ...notesNow.current, [k]: x };
    setNotes(notesNow.current);
  };
  const taskOf = (k: string) => q.data?.pages.flatMap((p) => p.blocks).find((b) => String(b.id) === k);
  /** The answer as the server has it now: my unsaved letters are put into it. */
  const hear = (k: string, w: Word) => {
    const b = taskOf(k);
    const was = known.current[k];
    if (!b || !was || w.rev <= was.rev) return;
    if (saving.current.has(k)) { waiting.current[k] = w; return; } // what I am saving may be in it already
    const mine = drafts.current[k] ?? answersNow.current[k] ?? {};
    const r = heard(b.type, b.content, was.value, mine, w, "theirs");
    known.current[k] = w;
    if (k in drafts.current) drafts.current[k] = r.value;
    if (k in pending.current) pending.current[k] = r.value;
    setAnswers((a) => ({ ...a, [k]: r.value }));
    putNotes(k, r.notes);
  };

  useEffect(() => {
    drafts.current = {};
    pending.current = {};
    known.current = {};
    waiting.current = {};
    saving.current = new Map();
    return () => {
      Object.values(timers.current).forEach(clearTimeout);
      for (const key of Object.keys(pending.current)) void flush(key).catch(() => {});
    };
  }, [id]);

  useEffect(() => {
    if (q.data) {
      for (const bid of q.data.submitted_blocks) delete drafts.current[bid];
      const fresh = { ...q.data.answers };
      for (const [k, w] of Object.entries(known.current)) // this page was asked for before the teacher's last change
        if (w.rev > (q.data.revs?.[k] ?? 0) && answersNow.current[k]) fresh[k] = answersNow.current[k];
      setAnswers({ ...fresh, ...drafts.current });
      for (const b of q.data.pages.flatMap((p) => p.blocks)) {
        const k = String(b.id);
        if (!isShared(b.type)) continue;
        const w: Word = { rev: q.data.revs?.[k] ?? 0, value: q.data.answers[k] ?? {}, notes: q.data.notes?.[k] };
        if (known.current[k]) hear(k, w);
        else { known.current[k] = w; putNotes(k, w.notes ?? {}); }
      }
      if (q.data.live) setLive(q.data.live as LiveState);
    }
  }, [q.data]);

  // Live lesson: follow the teacher (page, lock, reveal, timer, spotlight),
  // tell the teacher which page is open, receive private hints.
  const isLive = q.data?.mode === "lesson" && !q.data?.submitted;
  const [hints, setHints] = useState<Hint[]>([]);
  const [jump, setJump] = useState<{ block: number; line?: number | null } | null>(null); // a task to bring into view
  const [asking, setAsking] = useState(false); // homework: the list of unfinished tasks is open
  const [toEmpty, setToEmpty] = useState<number | null>(null); // go to the first empty field of this task
  useEffect(() => {
    if (toEmpty === null) return;
    // the page may still be fading in: wait until its task is there
    let tries = 0;
    const timer = setInterval(() => {
      if (focusEmpty(toEmpty) || ++tries > 20) { clearInterval(timer); setToEmpty(null); }
    }, 100);
    return () => clearInterval(timer);
  }, [toEmpty]);
  const joined = useRef(false);
  const sock = useSocket(isLive ? `/my/live/${id}/ws` : null, (m) => {
    if (m.type === "state") setLive(m.state);
    else if (m.type === "answer_text") { // the teacher corrects my answer or marks words in it
      const k = String(m.block_id);
      const before = Object.values(notesNow.current[k] ?? {}).flat().filter((x) => x[2] === "mark").length;
      hear(k, { rev: m.rev, value: m.value, notes: m.notes });
      if (Object.values((m.notes ?? {}) as Notes).flat().filter((x) => x[2] === "mark").length > before) showNote(k);
    }
    else if (m.type === "goto" && typeof m.page === "number") {
      // the teacher moved this student to a task (finished early → the next one, the homework)
      setPageIdx(m.page);
      if (m.block_id) setJump({ block: m.block_id });
      else window.scrollTo({ top: 0 });
    } else if (m.type === "hint")
      setHints((h) => [...h.slice(-2), { key: Date.now() + Math.random(), text: m.text, block_id: m.block_id ?? null, page: m.page ?? null }]);
    else if (m.type === "team") // a teammate is writing their part of our essay
      qc.setQueryData<MyTeam>(["my-team", id, String(m.block_id)], (x) => x && { ...x, parts: { ...x.parts, [m.part]: { text: m.text, by: m.by, rev: m.rev, notes: m.notes } } });
    else if (m.type === "evidence") qc.invalidateQueries({ queryKey: ["my-assignment", id] }); // the teacher's verdict
  }, () => {
    // back after a lost connection: what the teacher has done meanwhile
    if (joined.current) qc.invalidateQueries({ queryKey: ["my-assignment", id] });
    joined.current = true;
  });
  // Evidence in reading tasks (10.12.2026): the question a quote is being picked for
  const [picking, setPicking] = useState<{ blockId: number; qid: string } | null>(null);
  useEffect(() => setPicking(null), [id, pageIdx]);
  const nPages = q.data?.pages.length ?? 0;
  const openPage = Math.max(0, Math.min(pageIdx, nPages - 1));
  const goPage = (i: number) => setPageIdx(Math.max(0, Math.min(i, nPages - 1)));
  const { connected, send } = sock;
  useEffect(() => {
    if (isLive && connected && nPages) send({ type: "page", page: openPage });
  }, [isLive, connected, nPages, openPage, send]);
  useEffect(() => {
    if (jump === null) return;
    if (!showTask(jump.block, jump.line)) window.scrollTo({ top: 0 });
    setJump(null);
  }, [jump, pageIdx]);
  // «Your feedback is ready →» and Progress link to one task: open its page and scroll to it
  const [search, setSearch] = useSearchParams();
  const wanted = Number(search.get("block")) || null;
  useEffect(() => {
    if (!wanted || !q.data) return;
    const i = q.data.pages.findIndex((p) => p.blocks.some((b) => b.id === wanted));
    if (i >= 0 && !(isLive && live?.page !== undefined)) setPageIdx(i);
    setJump({ block: wanted });
    setSearch((x) => { x.delete("block"); return x; }, { replace: true });
  }, [wanted, q.data, isLive, live?.page, setSearch]);
  const livePage = live?.page;
  const livePageSeq = live?.page_seq;
  const liveReveal = live?.reveal;
  const liveScripts = live?.scripts_hidden;
  const liveCards = live?.cards_open?.join(",");
  const teamsSeq = live?.teams_seq;
  useEffect(() => {
    if (!isLive || teamsSeq === undefined) return; // a new split: other materials, another essay
    qc.invalidateQueries({ queryKey: ["my-assignment", id] });
    qc.invalidateQueries({ queryKey: ["my-team", id] });
  }, [isLive, teamsSeq, qc, id]);
  useEffect(() => {
    if (isLive && livePage !== undefined) {
      setPageIdx(livePage);
      // «Все сюда» at a task: the page opens at it
      if (live?.task) setJump({ block: live.task.block_id, line: live.task.line });
      else window.scrollTo({ top: 0 });
    }
  }, [isLive, livePage, livePageSeq]);
  useEffect(() => {
    if (isLive && (liveReveal !== undefined || liveScripts !== undefined || liveCards !== undefined))
      qc.invalidateQueries({ queryKey: ["my-assignment", id] });
  }, [isLive, liveReveal, liveScripts, liveCards, qc, id]);
  // the teacher marked a place in the shown script: bring the newest mark into view at once
  const liveMarks = JSON.stringify(live?.marks ?? {});
  const marksSeen = useRef(liveMarks);
  useEffect(() => {
    if (!isLive || liveMarks === marksSeen.current) return;
    const grew = liveMarks.length > marksSeen.current.length;
    marksSeen.current = liveMarks;
    if (!grew) return;
    requestAnimationFrame(() => {
      const all = document.querySelectorAll("[data-teacher-mark]");
      all[all.length - 1]?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  }, [isLive, liveMarks]);
  const left = useCountdown(live?.timer_end ?? null);
  // the quiz takes the whole lesson while it runs, then shows the result until the student closes it
  const quizOn = !!isLive && quizRuns(live?.quiz);
  const [quizSeen, setQuizSeen] = useState(false);
  useEffect(() => {
    if (quizOn) setQuizSeen(true);
    else if (quizSeen) qc.invalidateQueries({ queryKey: ["my-assignment", id] });
  }, [quizOn, quizSeen, qc, id]);

  const flush = async (blockId: string) => {
    const value = pending.current[blockId];
    if (value === undefined) return;
    delete pending.current[blockId];
    setSave("saving");
    const queue = saving.current;
    const previous = queue.get(blockId);
    const write = (previous ?? Promise.resolve()).catch(() => {}).then(() => put(blockId, () => value));
    queue.set(blockId, write);
    try {
      await write;
      setSave(Object.keys(pending.current).length ? "saving" : "saved");
    } catch (e) {
      if (queue === saving.current && drafts.current[blockId] === value) pending.current[blockId] = value;
      setSave("error");
      setError(errorText(e));
      throw e;
    } finally {
      if (queue.get(blockId) === write) queue.delete(blockId);
      settle(blockId);
    }
  };

  /** What the teacher has written while my save was on its way. */
  const settle = (k: string) => {
    const late = waiting.current[k];
    if (!late || saving.current.has(k)) return;
    delete waiting.current[k];
    hear(k, late);
  };

  /** Saves an answer. If the teacher has changed it meanwhile, the two are put together and saved again. */
  const put = async (k: string, first: () => any, extra: object = {}) => {
    let value = first();
    for (let tries = 0; ; tries++) {
      const from = known.current[k];
      try {
        const r = await api<{ rev: number; notes: Notes } | undefined>(`/my/assignments/${id}/answers`, {
          method: "PUT", json: { block_id: Number(k), value, ...extra, ...(from ? { rev: from.rev } : {}) },
        });
        if (from && r) known.current[k] = { rev: r.rev, value, notes: r.notes };
        return;
      } catch (e) {
        const w = newerWord(e);
        const b = taskOf(k);
        if (!w || !b || !from || tries > 10) throw e;
        const mine = drafts.current[k] ?? value; // with the letters typed since
        const r = heard(b.type, b.content, from.value, mine, w, "theirs");
        known.current[k] = w;
        value = r.value;
        if (k in drafts.current) drafts.current[k] = value;
        if (k in pending.current) pending.current[k] = value;
        setAnswers((a) => ({ ...a, [k]: value }));
        putNotes(k, r.notes);
      }
    }
  };

  const change = (blockId: number, value: any) => {
    const k = String(blockId);
    const b = Object.keys(notesNow.current[k] ?? {}).length ? taskOf(k) : undefined;
    if (b) putNotes(k, typed(b.type, b.content, notesNow.current[k], drafts.current[k] ?? answersNow.current[k], value));
    setAnswers((a) => ({ ...a, [k]: value }));
    pending.current[k] = value;
    drafts.current[k] = value;
    clearTimeout(timers.current[k]);
    timers.current[k] = setTimeout(() => { void flush(k).catch(() => {}); }, isLive ? 300 : 600);
  };

  const practice = useMutation({
    mutationFn: async (target: PlayerPage) => {
      setError(null);
      const keys = target.blocks.map(b => String(b.id));
      await Promise.all(keys.map(flush));
      await Promise.all(keys.map(k => saving.current.get(k)));
      return api('/my/assignments/' + id + '/submit?practice_page=' + target.id, { method: "POST" });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["my-assignment", id] }),
    onError: (e) => setError(errorText(e)),
  });

  const submit = useMutation({
    mutationFn: async (unfinished: boolean) => {
      await Promise.all(Object.keys(pending.current).map(flush));
      await Promise.all(saving.current.values());
      return api(`/my/assignments/${id}/submit`, { method: "POST", json: { unfinished } });
    },
    onSuccess: () => {
      setAsking(false);
      qc.invalidateQueries({ queryKey: ["my-assignment", id] });
      qc.invalidateQueries({ queryKey: ["my-home"] });
      window.scrollTo({ top: 0 });
    },
    onError: (e) => { setAsking(false); setError(errorText(e)); },
  });

  async function handInBlock(blockId: number, unfinished = false) {
    if (handingIn !== null) return;
    setHandingIn(blockId);
    setError(null);
    const key = String(blockId);
    clearTimeout(timers.current[key]);
    try {
      await saving.current.get(key)?.catch(() => {});
      delete pending.current[key];
      const write = put(key, () => drafts.current[key] ?? answersNow.current[key] ?? {}, { hand_in: true, unfinished });
      saving.current.set(key, write);
      try {
        await write;
      } finally {
        saving.current.delete(key);
        settle(key);
      }
      delete drafts.current[key];
      await qc.invalidateQueries({ queryKey: ["my-assignment", id] });
      if (!isLive) qc.invalidateQueries({ queryKey: ["my-home"] }); // the last task hands the homework in
    } catch (e) {
      setError(errorText(e));
    } finally {
      setHandingIn(null);
    }
  }

  const uploadSpeaking = async (blockId: number, blob: Blob) => {
    const fd = new FormData();
    fd.append("block_id", String(blockId));
    fd.append("file", blob, blob.type.includes("ogg") ? "answer.ogg" : blob.type.includes("mp4") ? "answer.m4a" : "answer.webm");
    const r = await fetch(`/api/my/assignments/${id}/speaking`, { method: "POST", body: fd, credentials: "include" });
    if (!r.ok) throw new Error(String(r.status));
    await qc.invalidateQueries({ queryKey: ["my-assignment", id] });
  };

  // Explanations of checked choice questions (10.12.2026): ready ones come with the results (tasks 30–36),
  // for the rest AI writes them once per block — asked for here, one request per block.
  const [aiWhy, setAiWhy] = useState<Record<string, Record<string, string> | "error">>({});
  const askedWhy = useRef(new Set<string>());
  useEffect(() => {
    askedWhy.current = new Set();
    setAiWhy({});
  }, [id]);
  useEffect(() => {
    const data = q.data;
    if (!data) return;
    const byId = new Map(data.pages.flatMap((p) => p.blocks.map((b) => [String(b.id), b] as const)));
    for (const [bid, r] of Object.entries(data.results)) {
      const b = byId.get(bid);
      if (!b || b.type !== "choice" || !Object.keys(r.items).length || askedWhy.current.has(bid)) continue;
      const ready = r.solution?.explanations ?? {};
      if ((b.content?.items ?? []).every((it: any) => it.id in ready)) continue;
      askedWhy.current.add(bid);
      api<{ items: Record<string, string> }>(`/my/assignments/${id}/blocks/${bid}/explanations`, { method: "POST" })
        .then((x) => setAiWhy((s) => ({ ...s, [bid]: x.items })))
        .catch(() => setAiWhy((s) => ({ ...s, [bid]: "error" })));
    }
  }, [q.data, id]);

  const d = q.data;
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!d) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  if (live?.quiz && (quizOn || (isLive && quizSeen && live.quiz.phase === "final")))
    return <QuizPlay aid={id!} run={live.quiz} onClose={() => setQuizSeen(false)} />;
  const page = d.pages[Math.min(pageIdx, d.pages.length - 1)];
  const isPractice = (p: PlayerPage) => d.mode !== "exam" && !!p.layout.optional_practice;
  const optional = isPractice(page);
  const readOnly = (d.submitted && !optional) || !!live?.locked || !!live?.ended;
  const tasksHere = page.blocks.filter(b => HOMEWORK_TASKS.includes(b.type));
  const checked = tasksHere.every(b => d.submitted_blocks.includes(b.id));
  const complete = tasksHere.every(b => isComplete(b.type, b.content, answers[b.id]));
  const marks = tasksHere.map(b => d.results[b.id]);
  const earned = marks.reduce((n, r) => n + (r?.points ?? 0), 0);
  const possible = marks.reduce((n, r) => n + (r?.max_points ?? 0), 0);
  const todo = unfinishedTasks(d, answers);
  const results = withExplanations(d, aiWhy);

  return (
    <div className="space-y-4" style={themeStyle(d.theme)}>
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/" className="text-sm text-slate-500">← {t("My tasks", "Мои задания")}</Link>
        <h1 className="text-2xl font-semibold text-ink">{d.lesson_title}</h1>
        <span className="text-sm text-slate-500">{d.course_title}{d.due_at ? ` · ${t("due", "срок")} ${fmtDate(d.due_at)}` : ""}</span>
        <span className={`ml-auto flex items-center gap-1 text-xs ${save === "error" ? "text-red-600" : save === "saved" ? "text-emerald-700" : "text-slate-500"}`}>
          {!readOnly && save === "saved" && <Check size={14} />}
          {readOnly ? "" : save === "saving" ? t("Saving…", "Сохраняем…") : save === "saved" ? t("Answers saved", "Ответы сохранены")
            : save === "error" ? t("Not saved", "Не сохранено") : ""}
        </span>
      </div>

      {!!d.materials?.length && (
        // materials of the bank the teacher attached to this homework (16.12.2026)
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm">
          <span className="font-medium text-slate-700">📎 {t("Materials for this work:", "Материалы к этой работе:")}</span>
          {d.materials.map((m) => (
            <Link key={m.id} to={`/materials/${m.id}`} className="rounded-full bg-brand/10 px-3 py-0.5 font-medium text-brand hover:bg-brand/20">{m.title}</Link>
          ))}
        </div>
      )}

      {isLive && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl bg-ink px-4 py-2.5 text-sm text-white">
          {live?.ended ? (
            <span className="font-medium">{t("The lesson is over — your answers are saved", "Урок закончен — ответы сохранены")}</span>
          ) : (
            <>
              <span className="flex items-center gap-2 font-medium">
                <span className="h-2 w-2 animate-pulse rounded-full bg-accent" /> {t("Lesson in progress", "Урок идёт")}
              </span>
              <span className="hidden text-[#c9d2ec] sm:inline">{t("your teacher can see your answers", "учитель видит ваши ответы")}</span>
            </>
          )}
          {live?.locked && !live?.ended && <span className="rounded-full bg-red-100 px-2 py-0.5 text-red-700">{t("your teacher has paused answers", "учитель приостановил ответы")}</span>}
          {live?.reveal && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-emerald-700">{t("the right answers are shown", "правильные ответы показаны")}</span>}
          {left !== null && (
            <span className="ml-auto flex items-center gap-1.5 rounded-lg bg-accent px-2.5 py-0.5 text-lg font-semibold tabular-nums">
              <Timer size={18} /> {fmtClock(left)}
            </span>
          )}
        </div>
      )}
      {isLive && d.team && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm">
          <b>{t(`Team ${d.team.n}`, `Команда ${d.team.n}`)}</b>
          <span className="rounded-full bg-accent px-2.5 py-0.5 text-xs font-semibold text-white">{t("You are Student", "Вы — ученик")} {d.team.role}</span>
          <span className="text-slate-600">{d.team.members.filter((m) => !m.me).map((m) => `${m.role} · ${shortName(m.name)}`).join(", ")}</span>
        </p>
      )}
      {isLive && live?.spotlight && (
        <div className="rounded-xl border-2 border-indigo-300 bg-indigo-50 p-4">
          <p className="mb-2 text-sm font-medium text-indigo-800">
            {live.spotlight.label ? `${t("Looking at the answer of", "Разбираем ответ")}: ${live.spotlight.label}` : t("Looking at one student's answer", "Разбираем ответ одного из учеников")}
          </p>
          <SpotView id={live.spotlight.block_id} type={live.spotlight.type as any} content={live.spotlight.content}
            value={live.spotlight.value} notes={live.spotlight.notes} readOnly />
          <NotesKey notes={live.spotlight.notes} />
        </div>
      )}

      {d.submitted && (
        <div className={`rounded-xl p-4 text-sm ${d.show_results ? "bg-brand/10" : "bg-slate-100"}`}>
          {d.show_results && !d.max_score ? (
            <b>{t("Work handed in.", "Работа сдана.")}</b>
          ) : d.show_results ? (
            t(<><b>Work handed in. Result: {d.score} out of {d.max_score}.</b> Mistakes are red, the right answer is green next to them.</>,
              <><b>Работа сдана. Результат: {d.score} из {d.max_score}.</b> Ошибки подсвечены красным, правильный ответ — зелёным рядом.</>)
          ) : (
            <b>{t("Work handed in. You'll see the result after your teacher checks it.", "Работа сдана. Результат появится после проверки учителем.")}</b>
          )}
        </div>
      )}

      {d.pages.length > 1 && (
        // pages as one dropdown with ◀ ▶, like the teacher's panel (10.12.2026): no row of tiles to mis-click
        <div className="flex items-center gap-1.5">
          <button type="button" disabled={openPage === 0} onClick={() => goPage(openPage - 1)}
            aria-label={t("Previous page", "Предыдущая страница")}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-600 disabled:opacity-40">◀</button>
          <select value={openPage} onChange={(e) => goPage(Number(e.target.value))} aria-label={t("Lesson page", "Страница урока")}
            className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm sm:max-w-md sm:flex-none">
            {d.pages.map((p, i) => (
              <option key={p.id} value={i}>
                {i + 1}. {p.title ? serverText(p.title) : t(`Part ${i + 1}`, `Часть ${i + 1}`)}
              </option>
            ))}
          </select>
          <button type="button" disabled={openPage >= d.pages.length - 1} onClick={() => goPage(openPage + 1)}
            aria-label={t("Next page", "Следующая страница")}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-600 disabled:opacity-40">▶</button>
          <span className="shrink-0 text-xs text-slate-500">{openPage + 1} / {d.pages.length}</span>
        </div>
      )}

      <FadeSwitch id={String(page.id)} value={page} render={(page) => {
        const paired = passagePairs(page);
        return !page.blocks.length ? (
        <Card><Empty>{t("Nothing here yet.", "Здесь пока пусто.")}</Empty></Card>
      ) : (
        <PageGrid layout={page.layout} blocks={page.blocks.filter((b) => !paired.hidden.has(b.id))} adjustable
          render={(b, part) => {
            const handedIn = d.submitted_blocks.includes(b.id);
            const ref = b.content.clinic?.ref ?? b.content.read_ref;
            const source = ref && d.pages.flatMap(p=>p.blocks).find(x=>x.content.draft_ref===ref);
            const saved = source && (!isLive || d.submitted_blocks.includes(source.id)) ? answers[source.id] : undefined;
            const original = saved?.text;
            if (part === "prompt") // the writing task itself, beside its answer
              return (
                <div key={`${b.id}-prompt`} className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
                  <BlockView id={b.id} type={b.type} content={b.content} part="prompt" original={original} readOnly />
                </div>
              );
            const blockLocked = readOnly || handedIn || handingIn === b.id || practice.isPending;
            return (
              <div key={b.id} id={`block-${b.id}`} data-type={b.type}
                // reading texts in the book font (Literata), tasks in the interface font
                className={`space-y-3 ${cardClass(b, "p-4 sm:p-5")} ${b.type === "text" ? "text-[1.0625rem]" : ""} ${hints.some((h) => h.block_id === b.id) ? "border-amber-300 ring-2 ring-amber-200" : "border-slate-200"}`}>
                {b.type === "team_writing" && d.mode === "lesson" ? (
                  <TeamWriting aid={id!} id={b.id} content={b.content} readOnly={readOnly} />
                ) : <BlockView id={b.id} type={b.type} content={b.content} part={part} original={original} originalParts={saved?.parts} value={answers[String(b.id)]}
                  onChange={(v) => change(b.id, v)} readOnly={blockLocked} result={results[String(b.id)]}
                  highlight={blockLocked ? d.reviews[String(b.id)]?.errors : undefined}
                  audioUrl={answers[String(b.id)]?.media ? `/api/my/assignments/${id}/audio/${b.id}?v=${answers[String(b.id)].media}` : null}
                  upload={(blob) => uploadSpeaking(b.id, blob)} onRecordingBusy={(busy) => markBusy(b.id, busy)}
                  evidenceMarks={d.evidence_marks?.[String(b.id)]} evidenceAuto={d.evidence_auto?.[String(b.id)]}
                  onPickEvidence={isLive && b.type === "choice" && hasPassage(page) && !blockLocked
                    ? (qid) => setPicking((p) => (p?.blockId === b.id && p.qid === qid ? null : { blockId: b.id, qid }))
                    : undefined}
                  pickingEvidence={picking?.blockId === b.id ? picking.qid : null}
                  passage={paired.passage.get(b.id)}
                  audioSync={isLive && live?.audio?.block_id === b.id ? live.audio : null}
                  teacherMarks={isLive ? live?.marks?.[String(b.id)] : undefined}
                  shared={isLive && isShared(b.type)} notes={notes[b.id]}
                  // reading and listening on a live lesson: «?» for the options the student hesitates between
                  doubtful={isLive && !blockLocked && (b.type === "choice" || b.type === "matching")
                    && (hasPassage(page) || page.blocks.some((x) => x.type === "audio"))} />}
                <NotesKey notes={notes[b.id]} />
                <ResultLine result={results[String(b.id)]} />
                {b.type === "writing" && !b.content.clinic && !b.content.draft_fields?.length && !blockLocked && (
                  <PhotoToText aid={id!} blockId={b.id} onBusy={(busy) => markBusy(b.id, busy)}
                    onText={(text) => change(b.id, { text: (answers[String(b.id)]?.text ? answers[String(b.id)].text + "\n\n" : "") + text })} />
                )}
                {d.reviews[String(b.id)] && <FeedbackView f={d.reviews[String(b.id)]} />}
                {isLive && !isPractice(page) && !MATERIAL.includes(b.type) && b.type !== "quiz" && b.type !== "team_writing" && !b.content.hidden && (handedIn
                  ? <p className="text-sm font-medium text-emerald-700">{t("Handed in", "Задание сдано")}</p>
                  : <Button disabled={blockLocked || (b.content.clinic && !original) || ((b.content.clinic || b.content.draft_ref || b.content.draft_fields?.length) && !isComplete(b.type,b.content,answers[b.id])) || handingIn !== null || mediaBusy[b.id] || (b.type === "speaking" && !answers[b.id]?.media)}
                      onClick={() => handInBlock(b.id)}>{t("Hand in", "Сдать задание")}</Button>)}
                {d.check_tasks && !isPractice(page) && HOMEWORK_TASKS.includes(b.type) && !b.content.hidden && (
                  <CheckTask b={b} value={answers[b.id]} checked={handedIn} busy={handingIn === b.id}
                    disabled={blockLocked || handingIn !== null || submit.isPending || !!mediaBusy[b.id] || (b.content.clinic && !original)}
                    onCheck={(unfinished) => handInBlock(b.id, unfinished)} />
                )}
                {/* «Почему неверно?» by AI for other auto-checked tasks; choice questions carry their own */}
                {results[String(b.id)] && b.type !== "choice" && <Explain aid={id!} blockId={b.id} items={results[String(b.id)].items} />}
              </div>
            );
          }} />
      );
      }} />

      {picking && (
        <EvidencePicker
          label={questionLabel(page, picking.blockId, picking.qid)}
          onPick={(quote) => {
            const k = String(picking.blockId);
            const v = answers[k] ?? {};
            change(picking.blockId, { ...v, items: v.items ?? {}, evidence: { ...(v.evidence ?? {}), [picking.qid]: quote } });
            setPicking(null);
          }}
          onCancel={() => setPicking(null)} />
      )}

      {hints.length > 0 && (
        <div className="fixed bottom-4 right-4 z-50 w-80 max-w-[calc(100vw-2rem)] space-y-2">
          {hints.map((h) => (
            <div key={h.key} role="status" className="rounded-xl border-2 border-amber-300 bg-amber-50 p-3 text-sm shadow-lg">
              <p className="mb-1 font-medium text-amber-900">💡 {t("Hint from your teacher", "Подсказка учителя")}</p>
              <p className="whitespace-pre-wrap text-slate-800">{h.text}</p>
              <div className="mt-2 flex gap-3 text-xs">
                {h.block_id !== null && (
                  <button className="text-brand underline"
                    onClick={() => { if (h.page !== null) setPageIdx(h.page); setJump(h.block_id === null ? null : { block: h.block_id }); }}>
                    {t("Go to the task", "К заданию")}
                  </button>
                )}
                <button className="ml-auto rounded border border-amber-300 px-2 py-0.5 text-amber-900"
                  onClick={() => setHints((x) => x.filter((y) => y.key !== h.key))}>
                  {t("Got it", "Понятно")}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <ErrorLine text={error} />
      {asking && todo.list.length > 0 && !d.submitted && !readOnly && (
        <HandInDialog list={todo.list} busy={submit.isPending || Object.values(mediaBusy).some(Boolean)}
          onGo={(u) => { setAsking(false); setPageIdx(u.page); setToEmpty(u.id); }}
          onLater={() => setAsking(false)} onHandIn={() => submit.mutate(true)} />
      )}
      {optional && tasksHere.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-brand/20 bg-white p-4">
          <div className="text-sm">
            <b>{t("Optional C1", "Дополнительно · C1")}</b>
            <p>{t("Your main lesson score stays the same.", "Баллы за основной урок не изменятся.")}</p>
          </div>
          {checked ? <strong aria-live="polite">{possible
            ? t('C1 score: ' + earned + ' / ' + possible, 'Баллы C1: ' + earned + ' / ' + possible)
            : t("Submitted for review", "Отправлено на проверку")}</strong> :
            <div className="space-y-1">
              <Button disabled={!complete || practice.isPending || readOnly || submit.isPending}
                onClick={() => practice.mutate(page)}>{t("Submit C1", "Сдать C1")}</Button>
              {!complete && <p className="text-xs">{t("Answer all C1 questions first.", "Ответьте на все вопросы C1.")}</p>}
            </div>}
        </div>
      )}
      {!optional && d.submitted && d.show_results && <Summary aid={id!} />}
      {!readOnly && (
        <div className="flex items-center justify-between gap-3">
          {pageIdx < d.pages.length - 1 ? (
            <Button variant="outline" onClick={() => { setPageIdx(pageIdx + 1); window.scrollTo({ top: 0 }); }}>{t("Next →", "Дальше →")}</Button>
          ) : (
            <span />
          )}
          {!d.submitted && !isLive && d.mode === "homework" && (
            <div className="flex flex-wrap items-center justify-end gap-3">
              {todo.tasks > 0 && todo.list.length === 0 && (
                <span className="rounded-lg bg-amber-50 px-3 py-1.5 text-right text-sm font-medium text-amber-900" role="status">
                  {t("All done. Now hand it in: your teacher doesn't see it yet.", "Всё сделано. Осталось сдать: преподаватель работу ещё не получил.")}
                </span>
              )}
              {todo.list.length > 0 && (
                <button type="button" className="text-right text-sm text-brand underline" onClick={() => setAsking(true)}>
                  {t(`Done ${todo.tasks - todo.list.length} of ${todo.tasks} — what is left?`,
                    `Сделано ${todo.tasks - todo.list.length} из ${todo.tasks} — что осталось?`)}
                </button>
              )}
              <Button disabled={submit.isPending || Object.values(mediaBusy).some(Boolean)}
                onClick={() => todo.list.length ? setAsking(true)
                  : confirm(d.pages.some(isPractice)
                    ? t("Submit the required work? Your answers to those tasks will be final.", "Сдать обязательные задания? После этого ответы на них изменить нельзя.")
                    : t("Hand in the whole homework? You won't be able to change your answers after that.", "Сдать всю домашку? После этого ответы изменить нельзя.")) && submit.mutate(false)}>
                {d.pages.some(isPractice) ? t("Submit core homework", "Сдать основную часть") : t("Hand in the homework", "Сдать всю домашку")}
              </Button>
            </div>
          )}
          {!isLive && d.mode !== "homework" && <Button disabled={submit.isPending}
            onClick={() => confirm(t("Hand in your work? You won't be able to change your answers after that.", "Сдать работу? После этого ответы изменить нельзя.")) && submit.mutate(false)}>
            {t("Hand in", "Сдать работу")}
          </Button>}
        </div>
      )}
    </div>
  );
}

/** Words the teacher has just marked in my answer: bring them into view if they are off the screen. */
function showNote(blockId: string) {
  setTimeout(() => {
    const all = [...document.querySelectorAll(`#block-${blockId} [data-note]`)];
    const seen = all.some((el) => { const r = el.getBoundingClientRect(); return r.top > 60 && r.bottom < window.innerHeight - 20; });
    if (!seen) all[all.length - 1]?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, 50);
}

/** Results with `solution.explanations` for every question of every checked choice block: the ready note,
 *  else the AI one, `undefined` while it is being written, "" when there is none. */
type PlayerPage = StudentLesson["pages"][number];

/** A page with a text to read (a passage): only there questions take evidence quotes. */
/** Sentence parts (ЕГЭ task 11) come as a text with «**A ____**» gaps and a matching task «Gap A … Gap F»
 *  on the same page: the student sees one text with the parts picked right in the gaps (12.12.2026).
 *  Nothing changes in the lesson itself — the answers are the matching task's pairs. */
function passagePairs(page: StudentLesson["pages"][number]): { hidden: Set<number>; passage: Map<number, string> } {
  const hidden = new Set<number>();
  const passage = new Map<number, string>();
  for (const m of page.blocks) {
    if (m.type !== "matching") continue;
    const gaps = (m.content?.left ?? []) as { id: string; text: string }[];
    if (!gaps.length || !gaps.every((g) => /^gap\s+[A-Z]$/i.test(g.text.trim()) && /^[A-Z]$/.test(g.id))) continue;
    const text = page.blocks.find((b) => {
      if (b.type !== "text" || hidden.has(b.id) || b.content?.hidden) return false;
      const marks = new Set([...String(b.content?.text ?? "").matchAll(new RegExp(GAP_MARK.source, "g"))].map((x) => x[1]));
      return gaps.every((g) => marks.has(g.id));
    });
    if (!text) continue;
    hidden.add(text.id);
    passage.set(m.id, String(text.content.text));
  }
  return { hidden, passage };
}

function hasPassage(page: PlayerPage): boolean {
  return page.blocks.some(
    (b) => b.type === "text" && !b.content?.teacher_only && !b.content?.script && (b.content?.text ?? "").length >= PASSAGE_CHARS,
  );
}

/** «вопрос 13» — the question's number as the student sees it. */
function questionLabel(page: PlayerPage, blockId: number, qid: string): string {
  const items: any[] = page.blocks.find((b) => b.id === blockId)?.content?.items ?? [];
  const i = items.findIndex((it) => it.id === qid);
  const prompt = String(items[i]?.prompt ?? "").trim();
  return /^\d+$/.test(prompt) ? prompt : /^\d+$/.test(qid) ? qid : String(i + 1);
}

/** Picking an evidence quote: the student selects words in the reading text, then «Прикрепить».
 *  While it is open, «В словарь» stays quiet (body[data-evidence-pick]). */
function EvidencePicker({ label, onPick, onCancel }: { label: string; onPick: (quote: string) => void; onCancel: () => void }) {
  const t = useT();
  const [quote, setQuote] = useState<{ text: string; x: number; y: number } | null>(null);
  const cancel = useRef(onCancel);
  cancel.current = onCancel;
  useEffect(() => {
    document.body.dataset.evidencePick = "1";
    let timer: ReturnType<typeof setTimeout> | undefined;
    const onChange = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        const sel = window.getSelection();
        const text = sel && !sel.isCollapsed ? sel.toString().replace(/\s+/g, " ").trim() : "";
        const node = sel?.rangeCount ? sel.getRangeAt(0).commonAncestorContainer : null;
        const el = node instanceof Element ? node : node?.parentElement;
        if (!text || text.length < 3 || !el?.closest('[data-type="text"]')) return setQuote(null);
        const r = sel!.getRangeAt(0).getBoundingClientRect();
        setQuote({ text: text.slice(0, 400), x: r.left + r.width / 2, y: r.bottom });
      }, 250);
    };
    document.addEventListener("selectionchange", onChange);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && cancel.current();
    window.addEventListener("keydown", esc);
    return () => {
      delete document.body.dataset.evidencePick;
      clearTimeout(timer);
      document.removeEventListener("selectionchange", onChange);
      window.removeEventListener("keydown", esc);
    };
  }, []);
  return (
    <>
      <div role="status" className="fixed inset-x-0 top-0 z-50 flex items-center justify-center gap-3 bg-brand px-4 py-2 text-sm text-white shadow">
        <span>{t(`Question ${label}: select the words in the text that prove your answer`, `Вопрос ${label}: выделите в тексте слова, которые доказывают ответ`)}</span>
        <button type="button" onClick={onCancel} className="rounded border border-white/60 px-2 py-0.5 text-xs">{t("Cancel", "Отмена")}</button>
      </div>
      {quote && (
        <button type="button" data-no-vocab
          style={{ left: Math.min(Math.max(quote.x, 90), window.innerWidth - 90), top: Math.min(quote.y + 8, window.innerHeight - 48) }}
          className="fixed z-50 -translate-x-1/2 rounded-full bg-brand px-3 py-1.5 text-sm font-medium text-white shadow-lg hover:opacity-90"
          onPointerDown={(e) => e.preventDefault()}
          onClick={() => {
            onPick(quote.text);
            window.getSelection()?.removeAllRanges();
          }}>
          📎 {t(`Attach to question ${label}`, `Прикрепить к вопросу ${label}`)}
        </button>
      )}
    </>
  );
}

function withExplanations(d: StudentLesson, ai: Record<string, Record<string, string> | "error">): StudentLesson["results"] {
  const byId = new Map(d.pages.flatMap((p) => p.blocks.map((b) => [String(b.id), b] as const)));
  const out: StudentLesson["results"] = {};
  for (const [bid, r] of Object.entries(d.results)) {
    const b = byId.get(bid);
    if (!b || b.type !== "choice" || !Object.keys(r.items).length) {
      out[bid] = r;
      continue;
    }
    const ready: Record<string, string> = r.solution?.explanations ?? {};
    const got = ai[bid];
    const explanations: Record<string, string | undefined> = {};
    for (const it of b.content?.items ?? []) {
      explanations[it.id] = ready[it.id] ?? (got === "error" ? "" : got ? (got[it.id] ?? "") : undefined);
    }
    out[bid] = { ...r, solution: { ...(r.solution ?? {}), explanations } };
  }
  return out;
}

/** Photo of a handwritten answer → recognised text, added to the answer (8.9). */
function PhotoToText({ aid, blockId, onText, onBusy }: {
  aid: string; blockId: number; onText: (text: string) => void; onBusy: (busy: boolean) => void;
}) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function pick(file: File) {
    setBusy(true);
    onBusy(true);
    setErr(null);
    const fd = new FormData();
    fd.append("block_id", String(blockId));
    fd.append("file", file);
    try {
      const r = await api<{ text: string }>(`/my/assignments/${aid}/ocr`, { method: "POST", body: fd });
      onText(r.text);
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
      onBusy(false);
    }
  }
  return (
    <div className="text-sm">
      <label className="cursor-pointer text-brand underline">
        {busy ? t("Reading the photo…", "Распознаём фото…") : t("Wrote it by hand? Upload a photo — the text will appear in the box", "Написали от руки? Загрузите фото — текст появится в поле")}
        {/* no `capture`: the phone offers both the camera and photos already taken */}
        <input type="file" accept="image/jpeg,image/png,image/webp" className="hidden" disabled={busy}
          onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
      </label>
      <p className="text-xs text-slate-500">{t("Check the text: fix reading errors, but leave your own mistakes.", "Проверьте распознанный текст: ошибки распознавания исправьте, свои ошибки — оставьте.")}</p>
      <ErrorLine text={err} />
    </div>
  );
}

/** "Почему ошибка?" for wrong auto-checked items (8.6). */
function Explain({ aid, blockId, items }: { aid: string; blockId: number; items: Record<string, boolean> }) {
  const t = useT();
  const wrong = Object.entries(items).filter(([, ok]) => !ok).map(([k]) => k);
  const [open, setOpen] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  if (!wrong.length) return null;
  async function ask(item: string) {
    setBusy(item);
    try {
      const r = await api<{ text: string }>(`/my/assignments/${aid}/explain`, { method: "POST", json: { block_id: blockId, item } });
      setOpen((o) => ({ ...o, [item]: r.text }));
    } catch (e) {
      setOpen((o) => ({ ...o, [item]: errorText(e) }));
    } finally {
      setBusy(null);
    }
  }
  return (
    <div className="space-y-1 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-slate-500">{t("Why is it wrong?", "Почему ошибка?")}</span>
        {wrong.map((it) => (
          <button key={it} className="rounded border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-50" disabled={busy === it}
            onClick={() => ask(it)}>
            {busy === it ? "…" : it}
          </button>
        ))}
      </div>
      {Object.entries(open).map(([it, text]) => (
        <p key={it} className="rounded-lg bg-amber-50 p-2"><b>{it}:</b> <Said text={text} /></p>
      ))}
    </div>
  );
}

function Summary({ aid }: { aid: string }) {
  const t = useT();
  const [text, setText] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 text-sm">
      {text ? (
        <><p className="mb-1 font-medium">{t("Summary of your work", "Итог по работе")}</p><p className="whitespace-pre-wrap"><Said text={text} /></p></>
      ) : (
        <button className="text-brand underline" disabled={busy}
          onClick={() => {
            setBusy(true);
            api<{ text: string }>(`/my/assignments/${aid}/summary`, { method: "POST" })
              .then((r) => setText(r.text)).catch((e) => setText(errorText(e))).finally(() => setBusy(false));
          }}>
          {busy ? t("Preparing the summary…", "Готовим сводку…") : t("Summary: what went well, what to review, 3 steps", "Сводка: что получилось, что повторить, 3 шага")}
        </button>
      )}
    </div>
  );
}

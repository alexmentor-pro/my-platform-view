import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Maximize, Users } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api, errorText } from "../lib/api";
import { useT } from "../lib/i18n";
import { useSocket, type LiveStudent } from "../lib/live";
import { shortName, TILES, useQuizClock, type QuizRow, type TeacherQuiz } from "../lib/quiz";
import { Inline } from "../lib/text";

/** The teacher's screen of a quiz: opened in its own tab and shared over the video call, so it
 *  never shows an answer before the question is closed. */

const BAR = "rounded-xl px-5 py-2.5 text-base font-semibold disabled:opacity-40";
const ROW = 52; // px, a line of the leaderboard

export default function QuizHost() {
  const t = useT();
  const { id, block } = useParams();
  const qc = useQueryClient();
  const key = ["quiz", id];
  const q = useQuery({ queryKey: key, queryFn: () => api<TeacherQuiz>(`/live/${id}/quiz`), refetchInterval: 10_000 });
  const snap = useQuery({
    queryKey: ["quiz-class", id],
    queryFn: () => api<{ lesson_title: string; students: LiveStudent[] }>(`/live/${id}/snapshot`),
    refetchInterval: 20_000, // who is here: students whose phones fell asleep must not hold the question
  });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const later = useRef<ReturnType<typeof setTimeout>>(undefined);
  const { connected } = useSocket(id ? `/live/${id}/ws` : null, useCallback((m: any) => {
    if (m.type === "quiz_answer" || m.type === "state") {
      clearTimeout(later.current);
      later.current = setTimeout(() => qc.invalidateQueries({ queryKey: ["quiz", id] }), 120);
    } else if (m.type === "join" || m.type === "leave") void qc.invalidateQueries({ queryKey: ["quiz-class", id] });
  }, [qc, id]), () => { void qc.invalidateQueries({ queryKey: ["quiz", id] }); });

  const act = useCallback(async (body: Record<string, unknown>) => {
    setBusy(true);
    setError(null);
    try {
      const fresh = await api<TeacherQuiz>(`/live/${id}/quiz`, { method: "POST", json: body });
      await qc.cancelQueries({ queryKey: ["quiz", id] });
      qc.setQueryData(["quiz", id], fresh);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }, [qc, id]);

  const d = q.data;
  const { lead, left, share } = useQuizClock(d, q.dataUpdatedAt);
  const online = (snap.data?.students ?? []).filter((s) => s.online);
  const answered = d?.answered ?? [];
  const everyone = online.length > 0 && online.every((s) => answered.includes(s.id));
  const mine = d?.block_id === Number(block);
  const phase = mine ? d?.phase ?? "" : "";
  const index = d?.index ?? -1;

  // the question closes by itself: the time is over or everybody in the lesson has answered
  const over = phase === "question" && lead <= 0 && (left <= 0 || everyone);
  useEffect(() => {
    if (!over) return;
    const timer = setTimeout(() => void act({ action: "close", index }), left <= 0 ? 900 : 500);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [over, index, act]);

  const last = !!d && index + 1 >= d.total;
  const forward = phase === "lobby" || phase === "board" || (phase === "answer" && last)
    ? () => act({ action: "next", index })
    : phase === "answer" ? () => act({ action: "board", index }) : null;
  const go = useRef(forward);
  go.current = busy ? null : forward;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.key === " " || e.key === "ArrowRight") && !(e.target instanceof HTMLButtonElement)) {
        e.preventDefault();
        void go.current?.();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!d) return <div className="flex min-h-screen items-center justify-center bg-[#14204a] text-white">{q.isError ? errorText(q.error) : t("Loading…", "Загрузка…")}</div>;
  const question = mine ? d.question : null;
  const start = (again: boolean) => {
    if (again && !confirm(t("Play again? The points and answers of the last game will be erased.", "Сыграть ещё раз? Очки и ответы прошлой игры сотрутся."))) return;
    void act({ action: "start", block_id: Number(block) });
  };

  return (
    <div className="flex min-h-screen flex-col bg-[#14204a] text-white">
      <header className="flex flex-wrap items-center gap-x-4 gap-y-1 px-6 pt-4 text-[#c9d2ec]">
        <span className="font-semibold">{question?.round || snap.data?.lesson_title || t("Quiz", "Квиз")}</span>
        {question && <span className="tabular-nums">{t("Question", "Вопрос")} {index + 1} {t("of", "из")} {d.total}</span>}
        <span className="ml-auto flex items-center gap-1.5"><Users size={18} /> {online.length}</span>
        {!connected && <span className="rounded-full bg-amber-200 px-2 text-sm text-amber-950">{t("reconnecting…", "переподключение…")}</span>}
        <button type="button" aria-label={t("Full screen", "На весь экран")} title={t("Full screen", "На весь экран")}
          onClick={() => void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())}><Maximize size={18} /></button>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col justify-center gap-6 px-6 py-6">
        {(phase === "" || phase === "lobby") && (
          <div className="space-y-6 text-center">
            <h1 className="font-serif text-4xl font-semibold sm:text-6xl">{t("Quiz", "Квиз")}</h1>
            {phase === "" ? (
              <>
                <p className="text-xl text-[#c9d2ec]">{t("When you press the button, the quiz opens on every student's screen.", "Нажмите кнопку, и квиз откроется на экранах у всех учеников.")}</p>
                <button className={`${BAR} bg-[#f07a14] !px-8 !py-4 !text-2xl`} disabled={busy} onClick={() => start(false)}>{t("Open the quiz", "Открыть квиз")}</button>
              </>
            ) : (
              <>
                <p className="text-xl text-[#c9d2ec]">{t(`Questions: ${d.total}. In the lesson now:`, `Вопросов: ${d.total}. Сейчас на уроке:`)}</p>
                <div className="flex flex-wrap justify-center gap-2.5">
                  {online.map((s) => <span key={s.id} className="rounded-full bg-white/15 px-4 py-1.5 text-xl font-medium">{shortName(s.full_name)}</span>)}
                  {!online.length && <span className="text-[#c9d2ec]">{t("nobody yet", "пока никого")}</span>}
                </div>
              </>
            )}
          </div>
        )}

        {question && (phase === "question" || phase === "answer") && (
          <>
            <h1 className="text-center font-sans text-3xl font-semibold leading-snug sm:text-4xl lg:text-5xl"><Inline text={question.prompt} /></h1>
            {phase === "question" && (lead > 0 ? (
              <p className="text-center text-8xl font-bold tabular-nums">{Math.ceil(lead)}</p>
            ) : (
              <div className="flex items-center gap-5">
                <span className="w-24 text-center text-6xl font-bold tabular-nums">{Math.ceil(left)}</span>
                <div className="h-4 flex-1 overflow-hidden rounded-full bg-white/20"><div className="h-full rounded-full bg-[#f07a14]" style={{ width: `${share * 100}%` }} /></div>
                <span className="text-xl tabular-nums">{t("Answered", "Ответили")}: <b>{answered.length}</b> {t("of", "из")} {Math.max(online.length, answered.length)}</span>
              </div>
            ))}
            {!!question.options.length && (phase === "answer" || lead <= 0) && (
              <div className="grid gap-3 sm:grid-cols-2">
                {question.options.map((o, i) => {
                  const right = d.correct?.options.includes(i);
                  return (
                    <div key={i} className={`flex min-h-20 items-center gap-4 rounded-2xl px-6 py-4 text-2xl font-semibold ${d.correct && !right ? "opacity-40" : ""} ${right ? "ring-4 ring-white" : ""}`}
                      style={{ background: TILES[i % TILES.length]!.color }}>
                      <span aria-hidden>{TILES[i % TILES.length]!.shape}</span>
                      <span className="flex-1"><Inline text={o} /></span>
                      {right && <Check size={32} aria-label={t("right", "верно")} />}
                      {d.correct && <span className="tabular-nums">{d.counts[String(i)] ?? 0}</span>}
                    </div>
                  );
                })}
              </div>
            )}
            {!question.options.length && phase === "question" && lead <= 0 && (
              <p className="text-center text-2xl text-[#c9d2ec]">{t("Type the answer on your screen", "Впишите ответ на своём экране")}</p>
            )}
            {phase === "answer" && d.correct && (
              <div className="space-y-2 text-center">
                {!question.options.length && <p className="mx-auto w-fit rounded-2xl px-8 py-4 text-4xl font-bold" style={{ background: "#047857" }}>{d.correct.texts[0]}</p>}
                <p className="text-xl text-[#c9d2ec]">{t("Right answers", "Верно ответили")}: <b className="text-white">{d.rows.filter((r) => r.gained > 0).length}</b> {t("of", "из")} {Math.max(online.length, answered.length)}</p>
                {d.correct.explanation && <p className="text-xl"><Inline text={d.correct.explanation} /></p>}
              </div>
            )}
          </>
        )}

        {(phase === "board" || phase === "final") && (
          <>
            <h1 className="text-center font-serif text-4xl font-semibold">{phase === "final" ? t("Final results", "Итоги квиза") : t("Leaderboard", "Таблица лидеров")}</h1>
            <Leaderboard key={`${phase}-${index}`} rows={d.rows} total={d.total} final={phase === "final"} />
          </>
        )}
      </main>

      <footer className="flex flex-wrap items-center gap-3 border-t border-white/15 px-6 py-4">
        {phase === "question" && (
          <>
            <button className={`${BAR} bg-white/15`} disabled={busy} onClick={() => act({ action: "extend", index, seconds: 10 })}>{t("+10 seconds", "+10 секунд")}</button>
            <button className={`${BAR} bg-white/15`} disabled={busy || lead > 0} onClick={() => act({ action: "close", index })}>{t("Show the answer", "Показать ответ")}</button>
          </>
        )}
        {phase === "final" && <button className={`${BAR} bg-white/15`} disabled={busy} onClick={() => start(true)}>{t("Play again", "Сыграть ещё раз")}</button>}
        {phase !== "" && phase !== "final" && (
          <button className="text-sm text-[#c9d2ec] underline" disabled={busy}
            onClick={() => confirm(t("Finish the quiz now? The results so far are kept.", "Закончить квиз сейчас? Набранные очки сохранятся.")) && void act({ action: "stop" })}>
            {t("finish the quiz", "закончить квиз")}
          </button>
        )}
        {error && <span className="rounded-lg bg-red-100 px-3 py-1 text-red-800">{error}</span>}
        {forward && (
          <button className={`${BAR} ml-auto bg-[#f07a14] !px-8 !text-xl`} disabled={busy} onClick={() => void forward()}>
            {phase === "lobby" ? t("First question", "Первый вопрос") : last ? t("Final results", "Итоги")
              : phase === "answer" ? t("Leaderboard", "Таблица лидеров") : t("Next question", "Следующий вопрос")} →
          </button>
        )}
      </footer>
    </div>
  );
}

/** Lines start in the order before the question and slide to the new one. */
function Leaderboard({ rows, total, final }: { rows: QuizRow[]; total: number; final: boolean }) {
  const t = useT();
  const [moved, setMoved] = useState(final);
  useEffect(() => {
    const timer = setTimeout(() => setMoved(true), 700);
    return () => clearTimeout(timer);
  }, []);
  const before = [...rows].sort((a, b) => a.was - b.was || a.name.localeCompare(b.name)).map((r) => r.student_id);
  const top = Math.max(1, ...rows.map((r) => r.points));
  return (
    <ol className="relative mx-auto w-full max-w-4xl" style={{ height: rows.length * ROW }}>
      {rows.map((r, i) => {
        const up = r.was - r.place;
        return (
          <li key={r.student_id} className="absolute inset-x-0 flex items-center gap-4 overflow-hidden rounded-xl bg-white/10 px-4 text-xl transition-[top] duration-700 motion-reduce:transition-none"
            style={{ top: (moved ? i : before.indexOf(r.student_id)) * ROW, height: ROW - 8 }}>
            <span className="absolute inset-y-0 left-0 -z-0 bg-white/10" style={{ width: `${(r.points / top) * 100}%` }} />
            <span className="relative w-10 text-right font-bold tabular-nums">{final && r.points && r.place <= 3 ? ["🥇", "🥈", "🥉"][r.place - 1] : r.place}</span>
            <span className="relative flex-1 truncate font-semibold">{shortName(r.name)}</span>
            {!final && up > 0 && <span className="relative text-base text-emerald-300">▲{up}</span>}
            {!final && r.gained > 0 && <span className="relative text-base text-emerald-300 tabular-nums">+{r.gained}</span>}
            <span className="relative text-base text-[#c9d2ec] tabular-nums" title={t("right answers", "верных ответов")}>✓ {r.right}{final ? ` ${t("of", "из")} ${total}` : ""}</span>
            <span className="relative w-20 text-right font-bold tabular-nums">{r.points}</span>
          </li>
        );
      })}
    </ol>
  );
}

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Check, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api";
import { useT } from "../lib/i18n";
import { TILES, useQuizClock, type QuizRun, type StudentQuiz } from "../lib/quiz";
import { Inline } from "../lib/text";
import { Button, ErrorLine } from "../lib/ui";

/** The quiz on the student's screen: it takes the place of the lesson pages while it runs. */
export default function QuizPlay({ aid, run, onClose }: { aid: string; run: QuizRun; onClose: () => void }) {
  const t = useT();
  const q = useQuery({
    queryKey: ["my-quiz", aid, run.seq],
    queryFn: () => api<StudentQuiz>(`/my/live/${aid}/quiz`),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000, // a phone that missed a message catches up
  });
  const d = q.data;
  const { lead, left, share } = useQuizClock(d, q.dataUpdatedAt);
  const [sent, setSent] = useState<{ id: string; value: number[] | string } | null>(null);
  const [chosen, setChosen] = useState<number[]>([]);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const qid = d?.question?.id;
  useEffect(() => {
    setChosen([]);
    setTyped("");
    setError(null);
    setSent(null);
    window.scrollTo({ top: 0 });
  }, [qid, run.index]);

  if (!d) return <div className="rounded-2xl bg-ink p-8 text-center text-white">{q.isError ? errorText(q.error) : t("Loading…", "Загрузка…")}</div>;
  const question = d.question;
  const given = sent && sent.id === qid ? sent.value : d.given;

  const answer = async (value: number[] | string) => {
    if (!question || given !== null) return;
    setSent({ id: question.id, value }); // at once: the clock is running
    setError(null);
    try {
      await api(`/my/live/${aid}/quiz/answer`, { method: "PUT", json: { question: question.id, value } });
    } catch (e) {
      const text = errorText(e);
      await q.refetch();
      setSent(null);
      setError(text);
    }
  };

  const head = d.phase !== "lobby" && d.phase !== "final" && (
    <div className="flex items-center justify-between gap-3 text-sm text-[#c9d2ec]">
      <span>{question?.round || t("Quiz", "Квиз")}</span>
      <span className="tabular-nums">{d.index + 1} / {d.total}</span>
    </div>
  );
  const score = (
    <p className="text-center text-[#c9d2ec]">
      {t("Your points", "Ваши очки")}: <b className="text-white tabular-nums">{d.points}</b>
      {d.place && <> · {t("place", "место")} <b className="text-white tabular-nums">{d.place}</b> {t("of", "из")} {d.players}</>}
    </p>
  );

  return (
    <section className="space-y-4 rounded-2xl bg-[#14204a] p-4 text-white sm:p-6" aria-live="polite">
      {head}
      {d.phase === "lobby" && (
        <div className="space-y-2 py-10 text-center">
          <p className="font-serif text-2xl font-semibold">{t("The quiz is about to start", "Сейчас начнётся квиз")}</p>
          <p className="text-[#c9d2ec]">{t(`Questions: ${d.total}. The faster you give the right answer, the more points you get.`, `Вопросов: ${d.total}. Чем быстрее верный ответ, тем больше очков.`)}</p>
        </div>
      )}

      {question && d.phase !== "final" && (
        <p className="text-xl font-semibold leading-snug sm:text-2xl"><Inline text={question.prompt} /></p>
      )}

      {d.phase === "question" && question && (lead > 0 ? (
        <p className="py-8 text-center text-6xl font-bold tabular-nums">{Math.ceil(lead)}</p>
      ) : (
        <>
          <div className="flex items-center gap-3">
            <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-white/20">
              <div className="h-full rounded-full bg-[#f07a14]" style={{ width: `${share * 100}%` }} />
            </div>
            <span className="w-8 text-right text-lg font-bold tabular-nums">{Math.ceil(left)}</span>
          </div>
          {given !== null ? (
            <p className="py-8 text-center text-lg font-medium">✓ {t("Answer sent. Waiting for the others…", "Ответ принят. Ждём остальных…")}</p>
          ) : left <= 0 ? (
            <p className="py-8 text-center text-lg font-medium">{t("Time is up", "Время вышло")}</p>
          ) : question.options.length ? (
            <>
              {question.multi && <p className="text-sm text-[#c9d2ec]">{t("Choose all the right answers", "Выберите все верные ответы")}</p>}
              <div className="grid gap-2.5 sm:grid-cols-2">
                {question.options.map((o, i) => (
                  <button key={i} type="button" aria-pressed={question.multi ? chosen.includes(i) : undefined}
                    className={`flex min-h-16 items-center gap-3 rounded-xl px-4 py-3 text-left text-lg font-semibold text-white active:scale-[0.98] ${chosen.includes(i) ? "ring-4 ring-white" : ""}`}
                    style={{ background: TILES[i % TILES.length]!.color }}
                    onClick={() => question.multi
                      ? setChosen((c) => (c.includes(i) ? c.filter((x) => x !== i) : [...c, i]))
                      : void answer([i])}>
                    <span aria-hidden>{TILES[i % TILES.length]!.shape}</span> <span><Inline text={o} /></span>
                  </button>
                ))}
              </div>
              {question.multi && <Button variant="accent" disabled={!chosen.length} onClick={() => void answer(chosen)}>{t("Answer", "Ответить")}</Button>}
            </>
          ) : (
            <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (typed.trim()) void answer(typed.trim()); }}>
              <input autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} maxLength={200}
                aria-label={t("Your answer", "Ваш ответ")} placeholder={t("Your answer", "Ваш ответ")}
                autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false}
                className="min-w-0 flex-1 rounded-xl border-0 px-4 py-3 text-lg outline-none" style={{ background: "#fff", color: "#14204a" }} />
              <Button variant="accent" className="!px-6 !text-base" disabled={!typed.trim()}>{t("Answer", "Ответить")}</Button>
            </form>
          )}
        </>
      ))}

      {(d.phase === "answer" || d.phase === "board") && d.correct && question && (
        <>
          <div className="rounded-xl p-4 text-center" style={{ background: d.gained ? "#047857" : "#9f1239" }}>
            <p className="flex items-center justify-center gap-2 text-xl font-bold">
              {d.gained ? <Check size={24} /> : <X size={24} />}
              {d.gained ? `${t("Right!", "Верно!")} +${d.gained}` : d.given === null ? t("No answer in time", "Не успели ответить") : t("Not this time", "Неверно")}
            </p>
            {!d.gained && (
              <p className="mt-1">{t("Right answer", "Верный ответ")}: <b>{question.options.length
                ? d.correct.options.map((i) => question.options[i]).join(", ") : d.correct.texts[0]}</b></p>
            )}
          </div>
          {d.correct.explanation && <p className="text-sm text-[#c9d2ec]"><Inline text={d.correct.explanation} /></p>}
          {score}
        </>
      )}

      {d.phase === "final" && (
        <div className="space-y-3 py-6 text-center">
          <p className="text-5xl">{d.place === 1 ? "🥇" : d.place === 2 ? "🥈" : d.place === 3 ? "🥉" : "🎉"}</p>
          <p className="font-serif text-2xl font-semibold">{t("The quiz is over", "Квиз закончен")}</p>
          {score}
          <p className="text-[#c9d2ec]">{t("Right answers", "Верных ответов")}: <b className="text-white">{d.right}</b> {t("of", "из")} {d.total}</p>
          <Button variant="accent" onClick={onClose}>{t("Back to the lesson", "Вернуться к уроку")}</Button>
        </div>
      )}
      {error && <div className="rounded-lg bg-white px-3 py-2"><ErrorLine text={error} /></div>}
    </section>
  );
}

import { useEffect, useState } from "react";
import { firstName } from "./names";

/** The timed quiz of a live lesson (26.12.2026, apps/api/app/live/quiz.py). */

export type QuizPhase = "" | "lobby" | "question" | "answer" | "board" | "final";

/** What the shared live state says about the quiz; the question itself is fetched. */
export interface QuizRun {
  block_id: number;
  phase: QuizPhase;
  index: number;
  seq: number; // grows with every step of the quiz
}

export interface QuizQuestion {
  id: string;
  prompt: string;
  options: string[]; // none — the answer is typed
  seconds: number;
  round?: string;
  multi?: boolean; // several right options
}

export interface QuizSolution {
  options: number[];
  texts: string[];
  explanation: string;
}

interface QuizBase {
  now: string; // the server's clock
  phase: QuizPhase;
  block_id: number | null;
  index: number;
  total: number;
  question: QuizQuestion | null;
  starts_at: string | null;
  ends_at: string | null;
  correct: QuizSolution | null;
}

export interface QuizRow {
  student_id: number;
  name: string;
  points: number;
  gained: number;
  right: number;
  place: number;
  was: number;
}

export interface TeacherQuiz extends QuizBase {
  counts: Record<string, number>;
  answered: number[];
  rows: QuizRow[];
}

export interface StudentQuiz extends QuizBase {
  given: number[] | string | null;
  gained: number;
  points: number;
  right: number;
  place: number | null;
  players: number;
}

export const quizRuns = (run?: QuizRun | null) => !!run && ["lobby", "question", "answer", "board"].includes(run.phase);

/** Answer buttons: a colour and a shape each, the same on the teacher's screen and the phones. */
export const TILES = [
  { color: "#1d4ed8", shape: "▲" },
  { color: "#b45309", shape: "◆" },
  { color: "#0f766e", shape: "●" },
  { color: "#9d174d", shape: "■" },
  { color: "#6d28d9", shape: "★" },
  { color: "#475569", shape: "✚" },
];

/** Seconds to the start and to the end of the question by the server's clock: a phone whose own
 *  clock is wrong counts down the same. `at` — when this answer of the server came. */
export function useQuizClock(d: QuizBase | undefined, at: number) {
  const [now, setNow] = useState(() => Date.now());
  const on = d?.phase === "question";
  useEffect(() => {
    setNow(Date.now());
    if (!on) return;
    const timer = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(timer);
  }, [on, at]);
  if (!d?.starts_at || !d.ends_at) return { lead: 0, left: 0, share: 0 };
  const server = Math.max(now, at) + (Date.parse(d.now) - at);
  const start = Date.parse(d.starts_at);
  const end = Date.parse(d.ends_at);
  return {
    lead: Math.max(0, (start - server) / 1000),
    left: Math.max(0, (end - server) / 1000),
    share: Math.max(0, Math.min(1, (end - server) / (end - start))),
  };
}

/** «Ксения П.»: the leaderboard is shown to the whole class. */
export function shortName(full: string): string {
  const first = firstName(full);
  const other = full.trim().split(/\s+/).find((w) => w !== first);
  return other ? `${first} ${other[0]!.toUpperCase()}.` : first || full;
}

// Personal vocabulary (stage 13): types and helpers shared by the student and teacher pages.
import { ApiError, type BlockType } from "./api";
import { locale, tr, trTable } from "./i18n";
import { daysFromToday, TZ } from "./time";

export type WordStatus = "suggested" | "new" | "learning" | "check" | "learned";

export interface VocabEntry {
  id: number;
  word_id: number;
  term: string;
  translation: string;
  definition: string;
  example: string;
  pos: string;
  ipa: string;
  word_state: "pending" | "ready" | "failed";
  note: string;
  status: WordStatus;
  stage: number;
  due_at: string | null;
  due: boolean;
  source: string;
  source_ref: Record<string, any>;
  added_at: string;
  reviewed_at: string | null;
  correct: number;
  wrong: number;
  lapses: number;
}

export interface VocabSummary {
  total: number;
  due: number;
  new: number;
  learning: number;
  learned: number;
  suggested: number;
  overdue: number;
  streak: number;
  ai_limit: number;
  ai_left: number;
  open_session: number | null;
}

export interface RoundItem {
  id: string;
  kind: string;
  label: string;
  type: BlockType;
  content: any;
  open: boolean;
}

export interface WordChange {
  id: number;
  term: string;
  ok: boolean;
  from: number;
  to: number;
  status: WordStatus;
  was: WordStatus;
}

export interface RoundResult {
  items: Record<string, boolean>;
  solution: any;
  feedback?: { ok?: boolean; better?: string; comment?: string; model?: string; pending?: boolean };
}

export interface Round {
  id: number;
  kind: "quick" | "ai";
  status: "queued" | "processing" | "ready" | "failed" | "done";
  items: RoundItem[];
  answers: Record<string, any>;
  created_at: string;
  finished_at: string | null;
  error: string;
  results?: Record<string, RoundResult>;
  changes?: WordChange[];
  check_failed?: boolean;
  score?: number | null;
  max_score?: number | null;
}

export interface WordList {
  id: number;
  title: string;
  exam_code: string | null;
  course_id: number | null;
  unit_id: number | null;
  in_library: boolean;
  owner_id: number;
  count: number;
}

export interface WordListDetail extends WordList {
  words: { id: number; term: string; translation: string; definition: string; example: string; pos: string; state: string }[];
}

/** Practice task headings by kind (the API sends them in Russian as `label`). */
export const ROUND_LABEL: Record<string, string> = trTable({
  cards: ["Cards", "Карточки"],
  match: ["Word — translation", "Слово — перевод"],
  meaning: ["Choose the translation", "Выберите перевод"],
  gap_hint: ["Fill in the word", "Вставьте слово"],
  type_en: ["How do you say it in English?", "Как это по-английски?"],
  gap: ["Fill in the word", "Вставьте слово"],
  choice: ["Choose the word", "Выберите слово"],
  collocation: ["Word combinations", "Сочетания слов"],
  cloze: ["Text with gaps", "Текст с пропусками"],
  word_formation: ["Form the word", "Образуйте слово"],
  translate: ["Translate into English", "Переведите на английский"],
  sentence: ["Your own sentence", "Своё предложение"],
  paraphrase: ["Paraphrase", "Перефразируйте"],
});

export const SOURCE: Record<string, string> = trTable({
  student: ["own", "сам(а)"],
  teacher: ["teacher", "учитель"],
  list: ["list", "список"],
  notes: ["lesson", "урок"],
  mistake: ["mistake", "ошибка"],
  cards: ["cards", "карточки"],
});

export const STATUS = trTable<WordStatus>({
  suggested: ["suggested", "предложено"],
  new: ["in the queue", "ждёт очереди"],
  learning: ["learning", "учу"],
  check: ["“I know it” check", "проверка «знаю»"],
  learned: ["learned", "выучено"],
});

const VOCAB_ERRORS: Record<string, string> = trTable({
  vocab_limit: ["No AI practice left this week — you can still review your words for free.", "AI-тренировки на этой неделе закончились — можно повторять слова бесплатно."],
  nothing_due: ["Nothing to review right now: every word is waiting for its day.", "Сейчас нечего повторять: все слова ждут своего дня."],
  teacher_word: ["Your teacher added this word: you can mark it “I know it”, but you can't delete it.", "Это слово добавил учитель — его можно отметить «Знаю», но не удалить."],
  not_ready: ["The exercises are still being prepared.", "Задания ещё готовятся."],
  no_words: ["No words found. Write one per line: word = translation | example.", "Не нашлось ни одного слова. Пишите по одному на строке: слово = перевод | пример."],
  too_many_words: ["Too many words at once (500 max).", "Слишком много слов за раз (до 500)."],
  empty_term: ["Enter a word.", "Введите слово."],
  wrong_status: ["You can't do this with this word.", "Для этого слова это действие недоступно."],
  no_students: ["Choose a student or a group.", "Выберите ученика или группу."],
  unknown_exam: ["Unknown exam.", "Неизвестный экзамен."],
});

export function vocabError(e: unknown): string | null {
  if (e instanceof ApiError && typeof e.detail === "string" && VOCAB_ERRORS[e.detail]) return VOCAB_ERRORS[e.detail];
  return null;
}

export function fmtDay(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const days = daysFromToday(iso); // Moscow days
  if (days <= 0) return tr("today", "сегодня");
  if (days === 1) return tr("tomorrow", "завтра");
  if (days < 7) return tr(`in ${days} days`, `через ${days} дн.`);
  return d.toLocaleDateString(locale(), { day: "numeric", month: "short", timeZone: TZ });
}

/** Today's words first, then the ones being learnt by their day, the queue, the learned ones. */
export function byPractice(a: VocabEntry, b: VocabEntry): number {
  const rank = (w: VocabEntry) =>
    w.status === "suggested" ? 4 : w.due ? 0 : w.status === "learning" || w.status === "check" ? 1 : w.status === "new" ? 2 : 3;
  return rank(a) - rank(b) || (a.due_at ?? "").localeCompare(b.due_at ?? "");
}

/** The translation, or a note that AI is still filling the entry. */
export function meaning(w: Pick<VocabEntry, "translation" | "word_state">): string {
  return w.translation || (w.word_state === "pending" ? tr("filling in…", "заполняется…") : w.word_state === "failed" ? tr("no translation", "нет перевода") : "");
}

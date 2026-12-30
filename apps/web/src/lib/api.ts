import { tr, trTable } from "./i18n";
import type { Outcome } from "./outcome";
import type { Notes } from "./shared";
export type Role = "master" | "teacher" | "student";

// open: the exam is open to everyone whatever the payment (master's setting; IELTS by default)
export type AccessState = "open" | "active" | "grace" | "expired" | "none";

export interface Access {
  state: AccessState;
  product: string | null;
  valid_until: string | null;
  days_left: number | null;
}

export interface Me {
  id: number;
  email: string | null;
  full_name: string;
  role: Role;
  totp_enabled: boolean;
  avatar_url?: string | null; // staff photo shown to their students
  access: Access | null;
  has_password?: boolean; // can sign in with e-mail + password
  telegram_id?: number | null; // students: the linked Telegram
  call_name?: string | null; // students: how to address them («Как обращаться» in the card)
  can_author?: boolean; // staff: may make and copy courses of their own (hired teachers may not)
}

/** The term of access is the master's: a teacher gets nulls in state, valid_until and the rest. */
export interface AccessRow extends Access {
  student_id: number;
  full_name: string;
  teacher_id: number;
  last_login_at: string | null;
  source: string | null; // manual | bot_ege | bot_ielts
  bot_until: string | null; // the bots' date for the student's exam (stage 11)
  bot: string | null; // the bot that can send this student an invite / sign-in link
  bot_invite: { status: "queued" | "sending" | "sent" | "failed"; bot: string; at: string; error: string } | null;
}

export interface BotSyncStatus {
  enabled: boolean;
  last_at: string | null;
  age_minutes: number | null;
  stale: boolean;
  tables: Record<string, { rows: number; at: string }>;
  errors: string[];
  auto: boolean;
  linked: number;
  waiting: { telegram_id: number; full_name: string; bot: string; until: string | null; since: string | null }[];
  hidden: number;
  unmatched: { id: number; full_name: string; telegram_id: number | null }[];
}

export interface Invite {
  student_id: number;
  full_name: string;
  url: string;
  expires_at: string;
}

export interface Student {
  id: number;
  full_name: string;
  email: string | null;
  exam_code: string | null;
  telegram_id: number | null;
  teacher_id: number;
  notes: string;
  call_url: string | null;
  recording_consent: boolean;
  exam_date: string | null; // the student sees "до экзамена N дней"
  call_name: string | null; // «Как обращаться»; null — guessed from full_name
  gender: "f" | "m" | null; // feedback: «сделала» / «сделал»; null — written without gender
  archived: boolean;
}

export interface Group {
  id: number;
  name: string;
  exam_code: string | null;
  call_url: string | null;
  teacher_id: number;
  member_ids: number[];
}

export interface Teacher {
  id: number;
  email: string | null;
  full_name: string;
  role: Role;
  is_active: boolean;
  students: number;
  totp_enabled: boolean;
  has_password: boolean;
  last_login_at: string | null;
  invite_url: string | null;
  can_author?: boolean;
  courses?: number; // opened to them by the master
  materials?: number;
}

export interface TeacherSummary {
  teacher_id: number;
  full_name: string;
  is_active: boolean;
  last_login_at: string | null;
  students: number;
  groups: number;
  lessons_30d: number;
  homework_30d: number;
  submitted_30d: number;
  avg_percent_30d: number | null;
  upcoming_7d: number;
}

export interface AuditRow {
  id: number;
  at: string;
  user_id: number | null;
  user_name: string | null;
  action: string;
  object_type: string;
  object_id: number | null;
  details: Record<string, unknown>;
}

export interface HistoryRow {
  teacher_id: number;
  teacher_name: string;
  from_at: string;
  to_at: string | null;
}

export interface Slot {
  id: number;
  teacher_id: number;
  teacher_name: string;
  group_id: number | null;
  student_id: number | null;
  target: string;
  starts_at: string;
  minutes: number;
  title: string;
  lesson_id: number | null;
  lesson_title: string | null;
  assignment_id: number | null;
  series: string | null;
  call_url: string | null;
  ended: boolean; // ended by hand; time never ends a class (08.12.2026)
  outcome?: "held" | "no_show" | "cancelled" | null; // of an ended class; only a held one costs money
  attendees?: number[] | null; // staff: who was in the group
  locked?: boolean; // staff: settled by the master, cannot be changed
  auto?: boolean; // staff: marked held by the platform itself
  together?: number; // staff: minutes the teacher and a student were together in the live lesson
  homework?: SlotHomework[]; // staff: homework due by this class (13.12.2026)
  extra_lessons?: { id: number; title: string }[]; // more lessons in the same class, in order
}

/** Homework of the same group / student due by a class: what to check at it, who handed it in. */
export interface SlotHomework {
  assignment_id: number;
  lesson_title: string;
  due_at: string | null;
  submitted: number;
  total: number;
}

export interface Dashboard {
  students: number;
  groups: number;
  upcoming: Slot[];
  recent: {
    assignment_id: number;
    lesson_id: number;
    lesson_title: string;
    mode: Mode;
    student_id: number;
    student_name: string;
    score: number | null;
    max_score: number | null;
    outcome?: Outcome | null; // right / wrong / not attempted
    submitted_at: string;
  }[];
  open_live: { assignment_id: number; lesson_title: string; created_at: string }[];
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: unknown,
  ) {
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const res = await fetch(`/api${path}`, {
    credentials: "include",
    ...rest,
    headers: { ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...rest.headers },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? data);
  return data as T;
}

const messages: Record<string, string> = trTable({
  invalid_credentials: ["Wrong e-mail or password", "Неверный e-mail или пароль"],
  email_taken: ["This e-mail is already taken", "Этот e-mail уже занят"],
  duplicate_email_or_telegram: ["A student with this e-mail or Telegram ID already exists", "Ученик с таким e-mail или Telegram ID уже есть"],
  student_of_other_teacher: ["This student belongs to another teacher", "Этот ученик закреплён за другим учителем"],
  unknown_teacher: ["Teacher not found", "Учитель не найден"],
  unit_nothing_to_add: ["This unit has nothing more to add to the class", "В этом юните больше нечего добавить к занятию"],
  too_many_lessons: ["Too many lessons for one class: 21 at most", "Слишком много уроков на одно занятие: не больше 21"],
  forbidden: ["You don't have access to this", "Недостаточно прав"],
  not_found: ["Not found", "Не найдено"],
  courses_by_master: ["Courses are opened by the admin", "Курсы открывает мастер"],
  class_already_paid: ["The teacher has been paid for this class: undo the payout first", "За это занятие преподавателю уже заплатили: сначала отмените выплату"],
  class_locked: ["This class is closed for changes. Write to the admin.", "Это занятие закрыто для изменений. Напишите мастеру."],
  ask_the_master: ["Only the admin can delete this group: it has held classes", "Эту группу может удалить только мастер: в ней были занятия"],
  unpaid_classes: ["There are lessons the teacher has not been paid for yet", "Есть уроки, за которые преподавателю ещё не заплатили"],
  future_class: ["This class has not taken place yet", "Это занятие ещё не прошло"],
  reminders_off: ["Telegram reminders are switched off", "Напоминания в Telegram пока выключены"],
  no_finished_quiz: ["No quiz has been played in this class", "На этом занятии квиз ещё не играли"],
  no_telegram: ["The bots don't know this student: no message can be sent", "Ученика нет в ботах: сообщение не отправить"],
  reminded_recently: ["Already reminded within the last day", "Сегодня уже напоминали"],
  bridge_old: ["Update the script on the bots' server first", "Сначала обновите скрипт на сервере ботов"],
  rate_before_payout: ["Lessons since that date are already paid out: choose a later date", "Уроки с этой даты уже выплачены: выберите дату позже"],
  amount_changed: ["The sum has changed: check it again", "Сумма изменилась: проверьте ещё раз"],
  nothing_to_pay: ["Nothing to pay out", "Выплачивать нечего"],
  not_an_image: ["This isn't a photo: use JPG, PNG or WebP", "Это не фото: подойдут JPG, PNG или WebP"],
  link_invalid: ["This link doesn't work. Ask your teacher for a new one", "Ссылка недействительна. Попросите новую у учителя"],
  link_used: ["This link has already been used. Sign in by e-mail or ask for a new one", "Эта ссылка уже использована. Войдите по e-mail или попросите новую"],
  link_expired: ["This link has expired. Ask for a new one", "Срок действия ссылки истёк. Запросите новую"],
  access_expired: ["Access is paused", "Доступ приостановлен"],
  quiz_closed: ["Time is up: the question is closed", "Время вышло: вопрос закрыт"],
  already_answered: ["Your answer is already in", "Ваш ответ уже принят"],
  part_taken: ["A teammate is already writing this part", "Эту часть уже пишет другой участник команды"],
  bad_teams: ["A student can be in one team only, six in a team at most", "Ученик может быть только в одной команде, в команде — не больше шести"],
  quiz_not_running: ["The quiz is not running", "Квиз сейчас не идёт"],
  lesson_ended: ["The lesson has ended: press “continue the lesson” first", "Урок закончен: сначала нажмите «продолжить урок»"],
  already_submitted: ["This work has already been handed in", "Работа уже сдана"],
  not_complete: ["Not every task is done yet", "Ещё не все задания сделаны"],
  whole_work_only: ["This task is checked with the whole work", "Это задание проверяется вместе со всей работой"],
  locked: ["Your teacher has paused answers — your last answer wasn't saved", "Учитель приостановил ответы — ваш последний ответ не сохранён"],
  not_a_live_lesson: ["This isn't a live lesson", "Это не живой урок"],
  read_only_library_course: ["Courses from the shared library are view-only", "Курс из общей библиотеки можно только просматривать"],
  only_master_publishes: ["Only the admin can publish to the library", "Публиковать в библиотеку может только мастер"],
  group_or_student: ["Choose a group or a student", "Выберите группу или ученика"],
  last_page: ["You can't delete the only page", "Нельзя удалить единственную страницу"],
  otp_invalid: ["Wrong code from the app", "Неверный код из приложения"],
  otp_required: ["Enter the code from your authenticator app", "Введите код из приложения-аутентификатора"],
  too_many_attempts: ["Too many attempts. Wait 15 minutes", "Слишком много попыток. Подождите 15 минут"],
  wrong_password: ["The current password is wrong", "Текущий пароль указан неверно"],
  password_too_short: ["The password is too short: 8 characters or more (10 for teachers)", "Пароль слишком короткий: нужно от 8 символов (учителям — от 10)"],
  password_required: ["Choose a new password", "Придумайте новый пароль"],
  telegram_invalid: ["Telegram didn't confirm the sign-in. Try again", "Telegram не подтвердил вход. Попробуйте ещё раз"],
  telegram_expired: ["The Telegram confirmation is out of date. Try again", "Подтверждение Telegram устарело. Попробуйте ещё раз"],
  telegram_unknown: ["This Telegram isn't linked to an account yet. Sign in by e-mail and link it in “Profile”, or message your teacher", "Этот Telegram ещё не привязан к аккаунту. Войдите по e-mail и привяжите его в «Профиле» или напишите учителю"],
  telegram_taken: ["This Telegram is already linked to another account. Message your teacher", "Этот Telegram уже привязан к другому аккаунту. Напишите учителю"],
  telegram_widget_off: ["Signing in with Telegram isn't on yet", "Вход через Telegram пока не включён"],
  try_again: ["Something got in the way. Try again", "Что-то помешало. Попробуйте ещё раз"],
  only_master_reassigns: ["Only the admin can reassign students", "Переназначать может только мастер"],
  "2fa_already_enabled": ["Two-factor protection is already on", "Двухфакторная защита уже включена"],
  file_too_large: ["The file is too large", "Файл слишком большой"],
  file_type_not_allowed: ["This file type isn't supported", "Такой тип файла не поддерживается"],
  notes_not_ready: ["The notes aren't ready yet", "Конспект ещё не готов"],
  ai_limit: ["No AI checks left this week", "Лимит AI-проверок на эту неделю исчерпан"],
  ai_failed: ["AI didn't answer. Try again", "Не удалось получить ответ AI. Попробуйте ещё раз"],
  recording_too_long: ["The recording is longer than the task allows", "Запись длиннее, чем разрешено в задании"],
  results_hidden: ["Results are hidden for now", "Результаты пока скрыты"],
  busy: ["Already in progress", "Уже обрабатывается"],
  student_archived: ["This student is in the archive. Bring them back first (on the student's page).", "Ученик в архиве. Сначала верните его из архива (карточка ученика)."],
  archive_first: ["Only an archived student can be deleted", "Удалить можно только ученика из архива"],
  consent_required: ["Please tick the consent box", "Нужно отметить согласие"],
  legal_edition_changed: ["The document has just been updated. Read the new version and confirm again", "Текст документа только что обновился. Прочитайте новую редакцию и подтвердите ещё раз"],
  legal_doc_missing: ["The document is unavailable right now. Try again later", "Документ временно недоступен. Попробуйте позже"],
  legal_text_empty: ["The document text is empty", "Текст документа пуст"],
  legal_text_unchanged: ["The text is the same as the current version", "Текст не отличается от действующей редакции"],
  reconsent_choice_required: ["Choose whether to ask for consent again", "Выберите, нужно ли просить согласие заново"],
  legal_edition_conflict: ["This version has already been published. Reload the page", "Редакция уже опубликована. Обновите страницу"],
});

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (typeof e.detail === "string") {
      if (e.detail.startsWith("invalid_block: ")) return tr("Error in the task: ", "Ошибка в задании: ") + e.detail.slice(15);
      if (e.detail.startsWith("not_complete:"))
        return tr(`Not done yet: ${e.detail.slice(13)} tasks`, `Ещё не сделано заданий: ${e.detail.slice(13)}`);
      return messages[e.detail] ?? e.detail;
    }
    if (e.detail && typeof e.detail === "object" && (e.detail as any).code === "no_recording_consent")
      return tr(
        `No consent to recording: ${(e.detail as any).students.join(", ")}. Tick it on the student's page.`,
        `Нет согласия на запись: ${(e.detail as any).students.join(", ")}. Отметьте его в карточке ученика.`,
      );
    if (e.status === 422) return tr("Check the fields", "Проверьте заполнение полей");
    return tr(`Error ${e.status}`, `Ошибка ${e.status}`);
  }
  return tr("The server is not responding", "Сервер недоступен");
}

// ── content (stage 3) ──────────────────────────────────────────────────

export type BlockType =
  | "text" | "table" | "image" | "audio" | "video"
  | "gap_fill" | "choice" | "matching" | "short_answer" | "writing" | "speaking" | "cards" | "quiz" | "team_writing";

export interface Block {
  id: number;
  type: BlockType;
  position: number;
  content: any;
  answer_key: any;
}

export interface PageLayout {
  optional_practice?: boolean;
  preset?: "single" | "reading";
  columns?: Record<string, "left" | "right">;
}

export interface LessonPage {
  id: number;
  title: string;
  position: number;
  layout: PageLayout;
  blocks: Block[];
}

export interface Lesson {
  id: number;
  title: string;
  unit_id: number;
  course_id: number;
  course_title: string;
  editable: boolean;
  theme: { accent?: string };
  pages: LessonPage[];
  source: ImportSource;
  homework_id?: number | null; // its pages follow the lesson's on a live lesson
}

export interface ImportSource {
  beginner_intro?: string; // exact title of the optional, ungraded first page
  guided_listening?: boolean;
  protected_paper?: boolean;
  teacher_reference?: boolean;
  file_name?: string;
  part?: string;
  sha256?: string;
  reviewed?: boolean;
  flags?: Record<string, string[]>;
  pages?: Record<string, string[]>;
}

export interface Unit {
  id: number;
  title: string;
  position: number;
  section: string; // heading that groups units on the course page; "" — none
  lessons: {
    id: number; title: string; position: number; imported: boolean; reviewed: boolean; flags: number;
    homework_id?: number | null; // the lesson's own homework: its pages follow on a live lesson
  }[];
}

export interface Course {
  id: number;
  title: string;
  exam_code: string | null;
  owner_id: number;
  in_library: boolean;
  theme: { accent?: string };
  editable: boolean;
  units: Unit[] | null;
}

export type Mode = "lesson" | "homework" | "exam";

export interface Assignment {
  id: number;
  lesson_id: number;
  mode: Mode;
  group_id: number | null;
  student_id: number | null;
  target: string;
  due_at: string | null;
  show_results: "immediately" | "after_review";
  hide_scripts: boolean;
  created_at: string;
  submitted: number;
  total: number;
}

export interface StudentResult {
  student_id: number;
  full_name: string;
  status: "not_started" | "in_progress" | "submitted";
  score: number | null;
  max_score: number | null;
  submitted_at: string | null;
  outcome?: Outcome | null;
}

export interface MyAssignment {
  id: number;
  lesson_id: number;
  lesson_title: string;
  course_title: string;
  mode: Mode;
  due_at: string | null;
  status: "not_started" | "in_progress" | "submitted";
  score: number | null;
  max_score: number | null;
  practice?: boolean; // «работа над ошибками», made by the platform
  done?: number; // started, not handed in: tasks complete of `total`
  total?: number;
}

/** The student's week as a checklist (app/learn/week.py). */
export interface MyWeek {
  start: string;
  end: string;
  classes: {
    slot_id: number; starts_at: string; title: string; assignment_id: number | null;
    state: "attended" | "missed" | "cancelled" | "held" | "unmarked" | "upcoming";
  }[];
  homework: { assignment_id: number; due_at: string | null; done: boolean; late: boolean }[];
  bot: { grammar: number; vocab: number; stale: boolean } | null;
  vocab: { rounds: number; waiting: number };
  done: number;
  total: number;
}

/** A review the student can read now: a note on the home page (12.12.2026). */
export interface FeedbackNote {
  review_id: number;
  assignment_id: number;
  block_id: number;
  lesson_title: string;
  kind: string;
  spoken: boolean;
  by_teacher: boolean;
  at: string;
}

/** One work in Progress: a lesson or homework on the platform, or a task checked in a bot. */
export interface HistoryRow {
  key: string;
  source: "platform" | "telegram";
  kind: "classwork" | "homework" | "writing" | "mock_test";
  task: string;
  title: string;
  course: string;
  at: string | null;
  status: "submitted" | "in_progress";
  score: number | null;
  max_score: number | null;
  band: number | null;
  feedback: "ai" | "teacher" | "pending" | null;
  assignment_id: number | null;
  block_id: number | null;
  prompt: string;
  text: string;
}

export interface BlockResult {
  points: number | null;
  max_points: number | null;
  items: Record<string, boolean>;
  solution: any | null;
}

export interface StudentLesson {
  assignment_id: number;
  lesson_title: string;
  course_title: string;
  theme: { accent?: string };
  mode: Mode;
  due_at: string | null;
  submitted: boolean;
  show_results: boolean;
  score: number | null;
  max_score: number | null;
  pages: { id: number; title: string; layout: PageLayout; blocks: { id: number; type: BlockType; content: any }[] }[];
  answers: Record<string, any>;
  submitted_blocks: number[];
  check_tasks?: boolean; // a homework whose tasks can be checked one by one
  evidence_marks?: Record<string, Record<string, boolean>>; // the teacher's verdicts on evidence quotes
  revs?: Record<string, number>; // the last change of each answer and the teacher's notes in it (lib/shared.ts)
  notes?: Record<string, Notes>;
  evidence_auto?: Record<string, Record<string, boolean>>; // the platform.s check of the quotes, after results
  results: Record<string, BlockResult>;
  live: Record<string, any> | null;
  reviews: Record<string, Feedback>;
  materials?: { id: number; title: string; kind: string }[]; // attached to the homework (16.12.2026)
  team?: { n: number; role: string; members: { name: string; role: string; me: boolean }[] } | null; // on a live lesson (26.12.2026)
}

// ── stage 7–8 ───────────────────────────────────────────────────────────

export interface FeedbackError {
  quote: string;
  correction: string;
  type: string;
  explanation: string;
}

export interface Feedback {
  status: "pending" | "waiting_teacher" | "ready" | "skipped";
  reason?: string;
  approved?: boolean;
  returned?: boolean;
  format?: "ege" | "structured";
  text?: string;
  criteria?: { code: string; name: string; score: number | null; max: number | null; comment: string }[];
  score?: number | null;
  max_score?: number | null;
  band?: number | null;
  errors?: FeedbackError[];
  strengths?: string;
  recommendations?: string[];
  summary?: string;
  word_count?: number;
  transcript?: string;
  notice?: string;
  teacher_comment?: string;
}

export interface LessonNotes {
  topic: string;
  summary: string;
  covered: string[];
  vocabulary: { item: string; meaning: string; example: string }[];
  grammar: { point: string; example: string }[];
  homework: string;
  review_next: string[];
  students?: { student_id: number; name: string; did_well: string; mistakes: { said: string; better: string; why: string }[] }[];
  teacher?: { stuck_on: string[]; needs_support: string[]; next_lesson_ideas: string[] };
  mine?: { did_well: string; mistakes: { said: string; better: string; why: string }[] } | null;
}

export interface Recording {
  id: number;
  teacher_id: number;
  group_id: number | null;
  student_id: number | null;
  target: string;
  slot_id: number | null;
  title: string;
  held_at: string;
  file_name: string;
  kind: "audio" | "video";
  size: number;
  duration: number | null;
  status: "queued" | "processing" | "ready" | "failed";
  error: string;
  published_at: string | null;
  media_available: boolean;
  transcript: { start: number; end: number; text: string }[] | null;
  notes: LessonNotes | null;
}

export interface ReviewRow {
  id: number;
  assignment_id: number;
  lesson_id: number;
  lesson_title: string;
  student_id: number;
  student_name: string;
  kind: string;
  status: "queued" | "processing" | "ready" | "failed" | "skipped";
  score: number | null;
  max_score: number | null;
  approved: boolean;
  returned: boolean;
  created_at: string;
}

export interface ReviewFull extends ReviewRow {
  context_notes?: string[];
  figures?: string[];
  tables?: {caption: string; rows: string[][]}[];
  block: { id: number; type: BlockType; content: any; answer_key: any };
  answer: any;
  ai: Feedback;
  final: Feedback;
  error: string;
  show_results: "immediately" | "after_review";
}

export interface Costs {
  days: number;
  total_usd: number;
  calls: number;
  by_day: { day: string; usd: number }[];
  by_kind: { kind: string; calls: number; usd: number }[];
  by_student: { student_id: number; name: string; calls: number; usd: number }[];
  weekly_limit: number;
}

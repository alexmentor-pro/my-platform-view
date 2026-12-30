import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ChevronDown, CircleHelp, LogOut, UserRound } from "lucide-react";
import { Link, NavLink, Route, Routes, useLocation, useParams, type Location } from "react-router-dom";
import { fmtDate, fmtDateTime } from "../lib/access";
import { api, errorText, type FeedbackNote, type LessonNotes, type MyAssignment, type Slot } from "../lib/api";
import { NotesView } from "./Recordings";
import { LegalLinks } from "../lib/legal";
import { StudentConsent } from "./Consent";
import Help from "./Help";
import LessonPlayer from "./LessonPlayer";
import { MyVocab, VocabRound } from "./Vocab";
import VocabSelect from "../blocks/VocabSelect";
import { MyTutorPage } from "./About";
import { MaterialLinks, MaterialView, MyMaterials, WebinarNotes, useMyMaterials } from "./Materials";
import { MyProgress } from "./MyProgress";
import { WeekPanel } from "./WeekPanel";
import { SignInSetupBanner, StudentProfile } from "./SignIn";
import { useLogout, useMe } from "../lib/auth";
import { useCourseBot } from "../lib/bots";
import { Avatar, Brand, Card, Empty, ErrorLine, examName } from "../lib/ui";
import { SnowButton } from "../lib/snow";
import { TextSizeButton } from "../lib/textSize";
import { ThemeButton } from "../lib/theme";
import { FadeSwitch } from "../lib/motion";
import { LangSwitch, locale, plural, ruPlural, serverText, tr, trTable, useT } from "../lib/i18n";
import { mskDay, TZ } from "../lib/time";
import { firstName, translit } from "../lib/names";

/* Student cabinet (12.12.2026, the approved mock-up «alexmentor-student-home»): six orange buttons
   always in view — Weekly plan · Homework · Vocabulary · Materials · Progress · Open Telegram bot —
   the next lesson with «Join call» and «Open lesson activities», ready feedback as notes, and the
   sections switching with a soft fade. Blue background and surfaces (`.student` in index.css). */

const modeName = trTable({ homework: ["homework", "ДЗ"], lesson: ["lesson", "урок"], exam: ["test", "контрольная"] });

interface MyHome {
  assignments: MyAssignment[];
  teacher: { id: number; full_name: string; avatar_url: string | null } | null;
  exam_date: string | null;
  feedback: FeedbackNote[];
}

const DAY = 86_400_000;
const shortDate = (iso: string) => new Date(iso).toLocaleDateString(locale(), { day: "numeric", month: "short", timeZone: TZ });
const weekday = (iso: string) => new Date(iso).toLocaleDateString(locale(), { weekday: "short", timeZone: TZ });
const clock = (iso: string) => new Date(iso).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", timeZone: TZ });
const num = (x: number) => (Number.isInteger(x) ? String(x) : x.toFixed(1));

/** The five sections of the cabinet: the greeting, the lesson card and the notes stay above them. */
const SECTIONS = ["/", "/homework", "/vocab", "/materials", "/progress"];
const inHub = (path: string) => SECTIONS.includes(path);

function useHome(enabled: boolean) {
  return useQuery({ queryKey: ["my-home"], queryFn: () => api<MyHome>("/my/home"), enabled });
}

function useSchedule() {
  return useQuery({ queryKey: ["my-schedule"], queryFn: () => api<Slot[]>("/my/schedule"), refetchInterval: 60_000 });
}

/** Classes still to come: one that is on (or ran over by up to 3 hours) and the later ones. The
 *  schedule keeps a class until the teacher ends it, so an old one left open is not «the next lesson». */
function current(slots: Slot[] | undefined, now = Date.now()): Slot[] {
  return (slots ?? []).filter((s) => new Date(s.starts_at).getTime() + s.minutes * 60_000 + 3 * 3600_000 > now);
}

// ── the menu ──────────────────────────────────────────────────────────────

function HubNav({ product }: { product: string | null | undefined }) {
  const t = useT();
  const bot = useCourseBot(product);
  const items: [string, string][] = [
    ["/", t("Weekly plan", "План недели")],
    ["/homework", t("Homework", "Домашние задания")],
    ["/vocab", t("Vocabulary", "Словарь")],
    ["/materials", t("Materials", "Материалы")],
    ["/progress", t("Progress", "Прогресс")],
  ];
  return (
    <nav className="hub-menu" aria-label={t("Student navigation", "Разделы ученика")}>
      {items.map(([to, label]) => (
        <NavLink key={to} to={to} end={to === "/"} className="hub-button">
          {label}
        </NavLink>
      ))}
      {bot ? (
        <a href={bot} target="_blank" rel="noopener noreferrer" className="hub-button">
          <span className="hidden sm:inline">{t("Open Telegram bot ↗", "Открыть Telegram-бота ↗")}</span>
          <span className="sm:hidden">{t("Telegram bot ↗", "Telegram-бот ↗")}</span>
        </a>
      ) : <span />}
    </nav>
  );
}

/** «Profile ▾» (13.12.2026): only the profile and «Sign out»; help, the tutor and the theme
 *  have their own places in the header. */
function ProfileMenu({ onLogout }: { onLogout: () => void }) {
  const t = useT();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const active = pathname === "/profile";
  const item = "flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-100";
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="menu"
        className={`flex items-center gap-1.5 rounded-lg px-1.5 py-1.5 sm:px-2 ${active || open ? "bg-brand/10 text-brand" : "text-slate-600 hover:bg-slate-100 hover:text-ink"}`}>
        <UserRound size={16} /><span className="hidden sm:inline">{t("Profile", "Профиль")}</span>
        <ChevronDown size={14} className={`transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div role="menu" className="menu-pop absolute right-0 z-40 mt-1 w-48 rounded-xl border border-slate-200 bg-white p-1.5 shadow-lg">
          <Link to="/profile" role="menuitem" className={item}><UserRound size={16} />{t("My profile", "Мой профиль")}</Link>
          <div className="my-1 border-t border-slate-100" />
          <button type="button" role="menuitem" onClick={onLogout} className={`${item} text-red-700 hover:bg-red-50`}>
            <LogOut size={16} />{t("Sign out", "Выйти")}
          </button>
        </div>
      )}
    </div>
  );
}

// ── above the sections: greeting, the lesson, ready feedback ─────────────

function Greeting({ name, callName, accessText }: { name: string; callName: string | null; accessText: string }) {
  const t = useT();
  // «Как обращаться» from the card, else the first name only, in Latin letters in English
  const fn = callName?.trim() || firstName(name) || name;
  const first = t(translit(fn), fn);
  const today = new Date().toLocaleDateString(locale(), { weekday: "long", day: "numeric", month: "long", timeZone: TZ });
  return (
    <div>
      <p className="text-sm text-slate-600 first-letter:uppercase">{today}</p>
      <h1 className="text-[28px] font-semibold tracking-tight text-ink sm:text-[36px]">{t(`Hi, ${first}!`, `Привет, ${first}!`)}</h1>
      <p className="mt-0.5 text-sm text-slate-500">{accessText}</p>
    </div>
  );
}

/** The next lesson: «Join call» opens the video meeting, «Open lesson activities» the lesson here. */
function LessonCard({ available }: { available: Set<number> }) {
  const t = useT();
  const q = useSchedule();
  const next = current(q.data)[0];
  if (!next) return null;
  const now = Date.now();
  const begins = new Date(next.starts_at).getTime();
  const ends = begins + next.minutes * 60_000;
  const mins = Math.ceil((begins - now) / 60_000);
  const kicker = begins <= now && now < ends ? t("Your lesson is on now", "Урок идёт")
    : mins <= 60 ? t(`Your lesson starts in ${plural(Math.max(1, mins), "minute")}`, `Урок начнётся через ${ruPlural(Math.max(1, mins), "минуту", "минуты", "минут")}`)
      : mskDay(next.starts_at) === mskDay() ? t(`Today at ${clock(next.starts_at)}`, `Сегодня в ${clock(next.starts_at)}`)
        : `${t("Next lesson", "Ближайший урок")} · ${fmtDateTime(next.starts_at)}`;
  const open = next.assignment_id !== null && available.has(next.assignment_id);
  return (
    <aside className="hub-alert">
      <div className="min-w-0">
        <small>{kicker}</small>
        <strong>{next.title || next.lesson_title || serverText(next.target)}</strong>
      </div>
      <div className="flex flex-wrap gap-2">
        {next.call_url && (
          <a href={next.call_url} target="_blank" rel="noopener noreferrer" className="hub-button">{t("Join call ↗", "Войти в звонок ↗")}</a>
        )}
        {open ? (
          <Link to={`/a/${next.assignment_id}`} className="hub-button">{t("Open lesson activities →", "Задания урока →")}</Link>
        ) : next.assignment_id !== null ? (
          <span className="self-center text-xs text-[#d7e4ff]">{t("Lesson activities open when your teacher shares them", "Задания урока откроются, когда учитель их выдаст")}</span>
        ) : null}
      </div>
    </aside>
  );
}

const SEEN_KEY = "feedback.seen";
function readSeen(): string[] {
  try {
    return JSON.parse(localStorage.getItem(SEEN_KEY) || "[]");
  } catch {
    return [];
  }
}
const seenId = (f: FeedbackNote) => `${f.review_id}@${f.at}`;

/** Ready feedback as notes linking to the work; a note goes away once opened (a newer edit by the teacher brings it back). */
function FeedbackNotes({ items }: { items: FeedbackNote[] }) {
  const t = useT();
  const [seen, setSeen] = useState<string[]>(readSeen);
  const fresh = items.filter((f) => !seen.includes(seenId(f)));
  if (!fresh.length) return null;
  const open = (f: FeedbackNote) => {
    const next = [...seen, seenId(f)].slice(-100);
    setSeen(next);
    try {
      localStorage.setItem(SEEN_KEY, JSON.stringify(next));
    } catch { /* private window: the note just stays */ }
  };
  return (
    <div className="space-y-1.5">
      {fresh.slice(0, 2).map((f) => (
        <Link key={f.review_id} to={`/a/${f.assignment_id}?block=${f.block_id}`} onClick={() => open(f)} className="hub-line hub-note">
          <span className="font-semibold">
            {f.spoken ? t("Your speaking feedback is ready →", "Разбор устного ответа готов →") : t("Your writing feedback is ready →", "Разбор письменной работы готов →")}
          </span>
          <small>{f.lesson_title} · {f.by_teacher ? t("Reviewed by your teacher", "Проверено учителем") : t("AI feedback", "Разбор AI")}</small>
        </Link>
      ))}
    </div>
  );
}

// ── sections ─────────────────────────────────────────────────────────────

type Pill = { text: string; cls: string };
const PILL = {
  done: "bg-emerald-50 text-emerald-800",
  late: "bg-red-50 text-red-700",
  soon: "bg-accent-50 text-accent-800",
  fresh: "bg-brand/10 text-brand",
  started: "bg-slate-100 text-slate-700",
};

/** Every task is answered, only «Сдать» was not pressed (25.12.2026). */
const isFilled = (a: MyAssignment) => a.status === "in_progress" && !!a.total && a.done === a.total;

function FilledNote({ items }: { items: MyAssignment[] }) {
  const t = useT();
  const list = items.filter(isFilled);
  if (!list.length) return null;
  return (
    <div className="space-y-1 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
      <p className="font-semibold">{t("Everything is done, but not handed in yet", "Всё сделано, но ещё не сдано")}</p>
      <p>{t("Your teacher will see the work after you press “Hand in”.", "Преподаватель получит работу, когда вы нажмёте «Сдать».")}</p>
      {list.map((a) => <Link key={a.id} to={`/a/${a.id}`} className="block font-medium underline">{serverText(a.lesson_title)} →</Link>)}
    </div>
  );
}

function pillOf(a: MyAssignment): Pill {
  if (a.status === "submitted")
    return { text: a.score !== null && a.max_score ? `${num(a.score)} / ${num(a.max_score)}` : tr("handed in", "сдано"), cls: PILL.done };
  if (isFilled(a)) return { text: tr("not handed in", "не сдано"), cls: PILL.late };
  if (a.due_at) {
    const left = new Date(a.due_at).getTime() - Date.now();
    if (left < 0) return { text: tr("overdue", "срок прошёл"), cls: PILL.late };
    if (left < 3 * DAY) return { text: tr(`by ${weekday(a.due_at)}`, `до ${weekday(a.due_at)}`), cls: PILL.soon };
  }
  return a.status === "in_progress" ? { text: tr("started", "начато"), cls: PILL.started } : { text: tr("new", "новое"), cls: PILL.fresh };
}

function AssignmentRow({ a }: { a: MyAssignment }) {
  const t = useT();
  const p = pillOf(a);
  return (
    <li>
      <Link to={`/a/${a.id}`} className="hub-line flex items-center justify-between gap-3">
        <span className="min-w-0">
          <span className="font-semibold text-ink">{serverText(a.lesson_title)}</span>
          <small className="block truncate">
            {a.practice ? t("only the questions you got wrong", "только вопросы, где были ошибки") : `${a.course_title} · ${modeName[a.mode]}`}{a.due_at ? ` · ${t("due", "срок")} ${shortDate(a.due_at)}` : ""}
            {a.status === "submitted" ? ` · ${t("open feedback →", "открыть разбор →")}` : " →"}
          </small>
        </span>
        <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium tabular-nums ${p.cls}`}>{p.text}</span>
      </Link>
    </li>
  );
}

function HomeworkSection({ items, loading }: { items: MyAssignment[]; loading: boolean }) {
  const t = useT();
  const hw = items.filter((a) => a.mode !== "lesson");
  const classwork = items.filter((a) => a.mode === "lesson");
  const todo = hw.filter((a) => a.status !== "submitted");
  const done = hw.filter((a) => a.status === "submitted");
  return (
    <section className="space-y-3">
      <h2 className="hub-title">{t("Homework", "Домашние задания")}</h2>
      <FilledNote items={hw} />
      {loading ? <Empty>{t("Loading…", "Загрузка…")}</Empty>
        : !hw.length ? <Empty>{t("No homework yet — your teacher will set it.", "Пока заданий нет — учитель их назначит.")}</Empty>
          : (
            <>
              {todo.length ? <ul>{todo.map((a) => <AssignmentRow key={a.id} a={a} />)}</ul>
                : <p className="text-sm text-slate-600">{t("Everything is handed in — great work.", "Всё сдано — отличная работа.")}</p>}
              {done.length > 0 && (
                <details open={todo.length < 3}>
                  <summary className="cursor-pointer text-sm font-semibold text-slate-600">{t("Submitted work", "Сданные работы")} · {done.length}</summary>
                  <ul className="mt-1">{done.map((a) => <AssignmentRow key={a.id} a={a} />)}</ul>
                </details>
              )}
            </>
          )}
      {classwork.length > 0 && (
        // lessons with the teacher: also reachable here, not only from the lesson card
        <details>
          <summary className="cursor-pointer text-sm font-semibold text-slate-600">{t("Classwork", "Классные работы")} · {classwork.length}</summary>
          <ul className="mt-1">{classwork.map((a) => <AssignmentRow key={a.id} a={a} />)}</ul>
        </details>
      )}
    </section>
  );
}

/** «Weekly plan» (25.12.2026): the week as a checklist on the left, the progress on the right. */
function WeeklyPlan({ items, product, examDate }: { items: MyAssignment[]; product: string | null | undefined; examDate: string | null }) {
  const sched = useSchedule();
  return (
    <section className="space-y-4">
      <FilledNote items={items} />
      <WeekPanel items={items} slots={current(sched.data)} product={product} examDate={examDate} />
    </section>
  );
}

interface MyNote {
  id: number;
  title: string;
  held_at: string;
  notes: LessonNotes | null;
}

function NotePage() {
  const t = useT();
  const { id } = useParams();
  const q = useQuery({ queryKey: ["my-note", id], queryFn: () => api<MyNote>(`/my/notes/${id}`) });
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!q.data?.notes) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  return (
    <div className="space-y-3">
      <Link to="/materials" className="text-sm text-slate-600">← {t("Materials", "Материалы")}</Link>
      <Card title={`${q.data.notes.topic || q.data.title} · ${fmtDate(q.data.held_at)}`}>
        <NotesView n={q.data.notes} />
      </Card>
    </div>
  );
}

/** No paid period: a free account (signed up through the bot or Telegram) or the period ran out.
 *  Lessons, homework and AI stay closed (the server checks it); the free materials are open. */
function FreeHome({ state, until }: { state: string | undefined; until: string | null }) {
  const t = useT();
  const free = useMyMaterials();
  const items = free.data?.items ?? [];
  const never = state === "none";
  return (
    <div className="max-w-3xl space-y-4">
      <Card title={never ? t("Free access", "Бесплатный доступ") : t("Access is paused", "Доступ приостановлен")}>
        <div className="space-y-3 text-sm text-slate-700">
          {never ? (
            <p>
              {t("The free materials are open to you — they are below. Lessons with a teacher, homework and AI checks open after payment: tap «💳 Оплата обучения» in the bot or message your teacher.",
                "Вам открыты бесплатные материалы — они ниже. Уроки с преподавателем, домашние задания и AI-проверка работ открываются после оплаты: кнопка «💳 Оплата обучения» в боте или напишите преподавателю.")}
            </p>
          ) : (
            <p>
              {until ? t(`Your paid period ended on ${fmtDate(until)}.`, `Оплаченный период закончился ${fmtDate(until)}.`)
                : t("Lessons aren't open yet.", "Доступ к урокам ещё не открыт.")}{" "}
              {t("To go on with your lessons, renew the payment in the bot or message your teacher. The free materials stay open.",
                "Чтобы продолжить занятия, продлите оплату в боте или напишите своему учителю. Бесплатные материалы остаются открыты.")}
            </p>
          )}
          <p className="text-slate-500">{t("After payment, access opens by itself — just reload the page.", "После оплаты доступ откроется автоматически — просто обновите страницу.")}</p>
        </div>
      </Card>
      {(free.isLoading || items.length > 0) && (
        <Card title={t("Free materials", "Бесплатные материалы")}>
          {free.isLoading ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : <MaterialLinks items={items} />}
        </Card>
      )}
    </div>
  );
}

// ── the page ─────────────────────────────────────────────────────────────

export default function StudentHome() {
  const t = useT();
  const { data: me } = useMe();
  const logout = useLogout();
  const location = useLocation();
  const { pathname } = location;
  const a = me?.access;
  const allowed = a?.state === "open" || a?.state === "active" || a?.state === "grace";
  const consent = useQuery({
    queryKey: ["my-consent"],
    queryFn: () => api<{ needed: boolean; version: string; renewal: boolean }>("/my/consent"),
  });
  const needsConsent = consent.data?.needed === true;
  const home = useHome(allowed && consent.data?.needed === false);
  const accessText = a?.state === "open" ? t("access open", "доступ открыт") : t(`access until ${fmtDate(a?.valid_until ?? null)}`, `доступ до ${fmtDate(a?.valid_until ?? null)}`);
  const assignments = home.data?.assignments ?? [];
  const available = new Set(assignments.map((x) => x.id));
  const teacher = home.data?.teacher;
  const cabinet = allowed && !needsConsent && !consent.isLoading;

  const sections = (loc: Location) => (
    <Routes location={loc}>
      <Route path="/a/:id" element={<LessonPlayer />} />
      <Route path="/notes/:id" element={<NotePage />} />
      <Route path="/homework" element={<HomeworkSection items={assignments} loading={home.isLoading} />} />
      <Route path="/progress" element={<MyProgress />} />
      <Route path="/vocab" element={<MyVocab />} />
      <Route path="/materials" element={<MyMaterials />} />
      <Route path="/materials/webinars" element={<WebinarNotes />} />
      <Route path="/materials/:id" element={<MaterialView />} />
      <Route path="/tutor" element={<MyTutorPage teacherId={teacher?.id} />} />
      <Route path="/vocab/r/:id" element={<VocabRound />} />
      <Route path="/help" element={<Help />} />
      <Route path="*" element={<WeeklyPlan items={assignments} product={a?.product} examDate={home.data?.exam_date ?? null} />} />
    </Routes>
  );

  return (
    <div className="student min-h-screen">
      <header className="hub-head">
        <div className="mx-auto flex max-w-6xl items-center gap-2 px-4 py-2.5">
          <Link to="/" aria-label={t("AlexMentor — home", "AlexMentor — на главную")} className="flex items-center gap-2">
            <Brand showName={false} />
            <span className="hidden font-serif text-lg font-semibold tracking-tight text-ink sm:inline">AlexMentor</span>
          </Link>
          {a?.product && <span className="hidden text-sm text-slate-600 sm:inline">· {t(`${examName[a.product] ?? a.product} English`, `Английский · ${examName[a.product] ?? a.product}`)}</span>}
          {teacher && allowed && (
            // «About the tutor» next to the brand (13.12.2026): the teacher's photo and the words
            <Link to="/tutor" title={t("About the tutor", "О преподавателе")}
              className={`group ml-1 flex items-center gap-1.5 rounded-full py-0.5 pl-0.5 pr-2 text-sm transition ${pathname === "/tutor" ? "bg-brand/10 text-brand" : "text-slate-600 hover:bg-slate-100 hover:text-ink"}`}>
              <span className="rounded-full ring-2 ring-transparent transition group-hover:ring-brand/40">
                <Avatar name={teacher.full_name} url={teacher.avatar_url} size={30} />
              </span>
              <span className="hidden md:inline">{t("About the tutor", "О преподавателе")}</span>
            </Link>
          )}
          <div className="ml-auto flex items-center gap-1 whitespace-nowrap text-sm sm:gap-2">
            <NavLink to="/help" aria-label={t("Help", "Помощь")}
              className={({ isActive }) => `flex items-center gap-1.5 rounded-lg px-1.5 py-1.5 sm:px-2 ${isActive ? "bg-brand/10 text-brand" : "text-slate-600 hover:bg-slate-100 hover:text-ink"}`}>
              <CircleHelp size={16} /><span className="hidden sm:inline">{t("Help", "Помощь")}</span>
            </NavLink>
            <ProfileMenu onLogout={logout} />
            <LangSwitch collapse />
            <TextSizeButton />
            <ThemeButton className="h-[30px] w-[30px]" />
            <SnowButton className="hidden h-[30px] w-[30px] sm:inline-flex" />
          </div>
        </div>
      </header>
      {cabinet && <HubNav product={a?.product} />}
      <main className="mx-auto max-w-6xl space-y-4 px-4 py-5 sm:px-6">
        {me && !needsConsent && pathname !== "/profile" && <SignInSetupBanner me={me} />}
        {consent.isLoading ? (
          <Empty>{t("Loading…", "Загрузка…")}</Empty>
        ) : needsConsent ? (
          // everyone, free accounts included, agrees to personal data processing first
          <StudentConsent renewal={consent.data?.renewal} />
        ) : pathname === "/profile" && me ? (
          // free accounts too: sign-in settings don't depend on a paid period
          <StudentProfile me={me} />
        ) : !allowed ? (
          <Routes>
            <Route path="/materials" element={<MyMaterials />} />
            <Route path="/materials/webinars" element={<WebinarNotes />} />
            <Route path="/materials/:id" element={<MaterialView />} />
            <Route path="*" element={<FreeHome state={a?.state} until={a?.valid_until ?? null} />} />
          </Routes>
        ) : (
          <>
            {a?.state === "grace" && (
              <div className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
                {t(`Your paid period ended on ${fmtDate(a.valid_until)}. Access stays for a few more days — don't forget to renew.`,
                  `Оплаченный период закончился ${fmtDate(a.valid_until)}. Доступ сохранится ещё несколько дней — не забудьте продлить.`)}
              </div>
            )}
            {inHub(pathname) && (
              <div className="space-y-3">
                <Greeting name={me?.full_name ?? ""} callName={me?.call_name ?? null} accessText={accessText} />
                <LessonCard available={available} />
                <FeedbackNotes items={home.data?.feedback ?? []} />
              </div>
            )}
            <FadeSwitch id={pathname} value={location} render={sections} className="pt-1" />
            <VocabSelect />
          </>
        )}
      </main>
      <footer className="mx-auto max-w-6xl px-4 pb-6">
        {/* on a phone the header is full: the snow switch is here */}
        <p className="mb-2 text-center sm:hidden"><SnowButton text /></p>
        <LegalLinks />
      </footer>
    </div>
  );
}


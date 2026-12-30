import { useQuery } from "@tanstack/react-query";
import { BookOpen, CalendarDays, ChartColumn, CircleHelp, ClipboardCheck, FileText, GraduationCap, House, Languages, Library, LogOut, Menu, Mic, NotebookPen, Sparkles, UserRound, Users, Wallet, X, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api } from "./lib/api";
import { roleName, useLogout, useMe } from "./lib/auth";
import { Avatar, Brand } from "./lib/ui";
import { LegalLinks, LegalPage } from "./lib/legal";
import { LangSwitch, useT } from "./lib/i18n";
import { SnowButton } from "./lib/snow";
import { TextSizeButton } from "./lib/textSize";
import { ThemeButton } from "./lib/theme";
import { HandinsBell } from "./pages/Handins";
import { liveView } from "./lib/live";
import { ParentConsentPage } from "./pages/Consent";
import Account from "./pages/Account";
import { CourseList, CoursePage } from "./pages/Courses";
import Groups from "./pages/Groups";
import Help from "./pages/Help";
import Home from "./pages/Home";
import LegalDocs from "./pages/LegalDocs";
import LessonEditor from "./pages/LessonEditor";
import QuizHost from "./pages/QuizHost";
import LivePanel from "./pages/LivePanel";
import { EmailLinkPage, InvitePage, TelegramLinkPage } from "./pages/LinkPages";
import { MaterialView, MaterialsAdmin, MyMaterials, WebinarNotes } from "./pages/Materials";
import Login from "./pages/Login";
import TeacherHomework from "./pages/TeacherHomework";
import { RecordingList, RecordingPage } from "./pages/Recordings";
import { AiCosts, ReviewList, ReviewPage } from "./pages/Reviews";
import ParentReports from "./pages/ParentReports";
import Pay from "./pages/Pay";
import Schedule from "./pages/Schedule";
import School from "./pages/School";
import { GroupStats, StudentReport, StudentStats } from "./pages/Stats";
import { SeasonPage } from "./pages/Season";
import StudentHome from "./pages/StudentHome";
import StudentPage from "./pages/StudentPage";
import Students from "./pages/Students";
import TeacherMemo from "./pages/TeacherMemo";
import Teachers from "./pages/Teachers";
import { GroupVocab, StudentVocab, VocabSettingsCard, WordLists } from "./pages/VocabTeacher";

const NAV: { to: string; label: [en: string, ru: string]; icon: LucideIcon; master?: boolean; end?: boolean }[] = [
  { to: "/", label: ["Home", "Главная"], icon: House, end: true },
  { to: "/schedule", label: ["Schedule", "Расписание"], icon: CalendarDays },
  { to: "/homework", label: ["Homework", "Домашки"], icon: NotebookPen },
  { to: "/reviews", label: ["Reviews", "Проверка"], icon: ClipboardCheck },
  { to: "/recordings", label: ["Recordings", "Записи"], icon: Mic },
  { to: "/courses", label: ["Courses", "Курсы"], icon: BookOpen },
  { to: "/students", label: ["Students", "Ученики"], icon: UserRound },
  { to: "/groups", label: ["Groups", "Группы"], icon: Users },
  { to: "/vocab-lists", label: ["Words", "Слова"], icon: Languages },
  { to: "/materials", label: ["Materials", "Материалы"], icon: Library },
  { to: "/teachers", label: ["Teachers", "Учителя"], icon: GraduationCap, master: true },
  { to: "/school", label: ["School", "Школа"], icon: ChartColumn, master: true },
  { to: "/pay", label: ["Lessons and money", "Уроки и оплата"], icon: Wallet, master: true },
  { to: "/ai", label: ["AI", "AI"], icon: Sparkles, master: true },
  { to: "/documents", label: ["Documents", "Документы"], icon: FileText, master: true },
];

/** Staff layout: a navy side menu (README 12, design 06.12.2026). On phones it opens from the top bar;
 *  in the live-lesson gallery it shrinks to icons, so the tiles get the screen width. */
function Shell({ children }: { children: React.ReactNode }) {
  const t = useT();
  const { data: me } = useMe();
  const logout = useLogout();
  const { pathname, search } = useLocation();
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [pathname]);
  // the live-lesson gallery uses the whole screen width (5 students in a row on a 16:9 monitor)
  const wide = pathname.startsWith("/live/") && liveView(search) === "gallery";
  const reviews = useQuery({
    queryKey: ["reviews", true],
    queryFn: () => api<unknown[]>("/reviews?pending=true"),
    refetchInterval: 60_000,
  });
  const waiting = reviews.data?.length ?? 0;
  const narrow = wide && !open; // icons only
  const item = (isActive: boolean) =>
    `relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition ${
      isActive ? "bg-white/12 text-white" : "text-[#c9d2ec] hover:bg-white/6 hover:text-white"} ${narrow ? "lg:justify-center lg:px-0" : ""}`;
  return (
    <div className={`min-h-screen print:pl-0 ${narrow ? "lg:pl-16" : "lg:pl-56"}`}>
      {/* phone / tablet: a top bar with the menu button */}
      {/* one line down to 320 px: on a phone the name hides under 400 px and EN/RU is one small toggle */}
      <div className="sticky top-0 z-30 flex items-center gap-2 border-b border-slate-200 bg-white px-4 py-2.5 sm:gap-3 lg:hidden">
        <button aria-label={t("Menu", "Меню")} onClick={() => setOpen(true)} className="-ml-1 shrink-0 rounded-lg p-1.5 text-ink hover:bg-slate-100">
          <Menu size={22} />
        </button>
        <Link to="/" className="shrink-0"><Brand nameClass="hidden min-[400px]:inline" /></Link>
        <span className="ml-auto"><HandinsBell /></span>
        <TextSizeButton />
        <ThemeButton />
        <LangSwitch collapse />
      </div>
      {open && <div className="fixed inset-0 z-40 bg-ink/40 lg:hidden" onClick={() => setOpen(false)} />}
      <aside className={`fixed inset-y-0 left-0 z-50 flex flex-col bg-ink py-4 transition-transform lg:translate-x-0 ${
        open ? "translate-x-0" : "-translate-x-full"} ${narrow ? "w-56 lg:w-16" : "w-56"}`}>
        <div className={`mb-5 flex items-center justify-between px-4 ${narrow ? "lg:justify-center lg:px-0" : ""}`}>
          <Link to="/" title="AlexMentor"><Brand dark showName={!narrow} /></Link>
          <button aria-label={t("Close menu", "Закрыть меню")} onClick={() => setOpen(false)} className="rounded p-1 text-[#c9d2ec] lg:hidden"><X size={20} /></button>
        </div>
        {/* homework handed in (11.12.2026): outside the scrolling menu, so its list is not cut off */}
        <div className="mb-1 hidden px-2 lg:block"><HandinsBell dark narrow={narrow} /></div>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-2">
          {NAV.filter((n) => (!n.master || me?.role === "master")).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} title={t(...n.label)} className={({ isActive }) => item(isActive)}>
              <n.icon size={18} strokeWidth={1.8} className="shrink-0" />
              <span className={narrow ? "lg:hidden" : ""}>{t(...n.label)}</span>
              {n.to === "/reviews" && waiting > 0 && (
                <span className={`ml-auto rounded-full bg-accent px-1.5 text-[11px] font-semibold leading-5 text-white ${narrow ? "lg:absolute lg:right-1 lg:top-0" : ""}`}>
                  {waiting}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="space-y-0.5 border-t border-white/10 px-2 pt-3">
          <div className={`flex items-center gap-2 px-3 pb-2 ${narrow ? "lg:flex-col lg:justify-center lg:px-0" : ""}`}>
            <LangSwitch dark vertical={narrow} />
            <TextSizeButton dark />
            <ThemeButton dark />
            <SnowButton dark />
          </div>
          <NavLink to="/help" title={t("Help", "Помощь")} className={({ isActive }) => item(isActive)}>
            <CircleHelp size={18} strokeWidth={1.8} className="shrink-0" /><span className={narrow ? "lg:hidden" : ""}>{t("Help", "Помощь")}</span>
          </NavLink>
          <NavLink to="/account" title={t("Profile", "Профиль")} className={({ isActive }) => item(isActive)}>
            <Avatar name={me?.full_name ?? ""} url={me?.avatar_url} size={22} />
            <span className={`min-w-0 ${narrow ? "lg:hidden" : ""}`}>
              <span className="block truncate">{me?.full_name}</span>
              <span className="block text-xs text-[#8f9bc4]">{me ? roleName[me.role] : ""}</span>
            </span>
          </NavLink>
          <button onClick={logout} title={t("Sign out", "Выйти")} className={`${item(false)} w-full`}>
            <LogOut size={18} strokeWidth={1.8} className="shrink-0" /><span className={narrow ? "lg:hidden" : ""}>{t("Sign out", "Выйти")}</span>
          </button>
        </div>
      </aside>
      <main key={pathname} className={`page-in mx-auto px-4 py-6 lg:px-8 ${wide ? "max-w-none" : "max-w-7xl"}`}>{children}</main>
      {!wide && (
        <footer className="mx-auto max-w-7xl px-4 pb-6 lg:px-8">
          <LegalLinks />
        </footer>
      )}
    </div>
  );
}

export default function App() {
  const t = useT(); // App re-renders on a language switch, and the whole tree with it
  const { pathname } = useLocation();
  const { data: me, isLoading, isError } = useMe();

  // Legal documents and the parent's consent page are public: no session needed or created.
  if (pathname.startsWith("/legal/") || pathname.startsWith("/parent/"))
    return (
      <Routes>
        <Route path="/legal/:doc" element={<LegalPage />} />
        <Route path="/parent/:token" element={<ParentConsentPage />} />
      </Routes>
    );

  // Link pages work with or without a session: they create one.
  if (pathname.startsWith("/invite/") || pathname.startsWith("/login/link/") || pathname.startsWith("/tg/"))
    return (
      <Routes>
        <Route path="/invite/:token" element={<InvitePage />} />
        <Route path="/login/link/:token" element={<EmailLinkPage />} />
        <Route path="/tg/:token" element={<TelegramLinkPage />} />
      </Routes>
    );

  if (isLoading) return <div className="p-8 text-center text-slate-500">{t("Loading…", "Загрузка…")}</div>;
  if (isError) return <div className="p-8 text-center text-red-600">{t("The server is not responding. Is the API running?", "Сервер недоступен. Запущен ли API?")}</div>;
  // the guide opens without signing in: a teacher can send the link to a student who cannot log in yet
  if (!me && pathname === "/help")
    return (
      <main className="mx-auto max-w-3xl px-4 py-6">
        <Help standalone />
      </main>
    );
  // the one-page memo for a new teacher: sent together with the invite
  if (!me && pathname === "/help/teacher")
    return (
      <main className="mx-auto max-w-3xl px-4 py-6">
        <TeacherMemo />
      </main>
    );
  if (!me) return <Login />;
  if (me.role === "student") return <StudentHome />;
  // the quiz screen is shared over the video call: no menu around it
  if (/^\/live\/\d+\/quiz\/\d+$/.test(pathname))
    return <Routes><Route path="/live/:id/quiz/:block" element={<QuizHost />} /></Routes>;
  return (
    <Shell>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/schedule" element={<Schedule />} />
        <Route path="/homework" element={<TeacherHomework />} />
        <Route path="/account" element={<Account />} />
        <Route path="/help" element={<Help />} />
        <Route path="/help/teacher" element={<TeacherMemo />} />
        <Route path="/reviews" element={<ReviewList />} />
        <Route path="/reviews/:id" element={<ReviewPage />} />
        <Route path="/recordings" element={<RecordingList />} />
        <Route path="/recordings/:id" element={<RecordingPage />} />
        {me.role === "master" && <Route path="/ai" element={<div className="space-y-6"><AiCosts /><VocabSettingsCard /></div>} />}
        <Route path="/students/:id" element={<StudentPage extra={(s) => <div className="space-y-6"><StudentStats id={s.id} /><StudentVocab id={s.id} /></div>} />} />
        <Route path="/students/:id/report" element={<StudentReport />} />
        <Route path="/groups/:id/stats" element={<div className="space-y-4"><GroupStats /><GroupVocab /></div>} />
        <Route path="/vocab-lists" element={<WordLists />} />
        <Route path="/courses" element={<CourseList />} />
        <Route path="/courses/:id" element={<CoursePage />} />
        <Route path="/lessons/:id" element={<LessonEditor />} />
        <Route path="/live/:id" element={<LivePanel />} />
        <Route path="/students" element={<Students />} />
        <Route path="/groups/:id/season" element={<SeasonPage />} />
        <Route path="/groups" element={<Groups />} />
        {me.role === "master" && <Route path="/teachers" element={<Teachers />} />}
        {me.role === "master" && <Route path="/school" element={<School />} />}
        {me.role === "master" && <Route path="/pay" element={<Pay />} />}
        <Route path="/parent-reports" element={<ParentReports />} />
        {me.role === "master" && <Route path="/documents" element={<LegalDocs />} />}
        <Route path="/materials" element={me.role === "master" ? <MaterialsAdmin /> : <MyMaterials staff />} />
        <Route path="/materials/webinars" element={<WebinarNotes staff />} />
        <Route path="/materials/:id" element={<MaterialView staff={me.role === "master"} />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Shell>
  );
}

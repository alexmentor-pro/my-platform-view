import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useMe } from "../lib/auth";
import { LangSwitch, useT } from "../lib/i18n";
import { actBtn } from "../lib/ui";

/** /help/teacher — one page for a new hired teacher (25.12.2026). Opens without signing in, so the
 *  master can send the link with the invite. Keep in sync with the UI labels. */

function B({ children }: { children: ReactNode }) {
  const t = useT();
  return <b className="font-medium text-ink">{t("“", "«")}{children}{t("”", "»")}</b>;
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="break-inside-avoid">
      <h2 className="mb-1 text-base font-semibold text-ink">{title}</h2>
      <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-slate-700">{children}</ul>
    </section>
  );
}

function Ru() {
  return (
    <>
      <Part title="1. Вход">
        <li>Откройте ссылку-приглашение и придумайте пароль. Она срабатывает один раз.</li>
        <li>Дальше входите на app.alexmentor.ru по e-mail и паролю.</li>
        <li>Нажмите на своё имя внизу меню и включите <B>Двухфакторная защита</B>.</li>
      </Part>
      <Part title="2. До урока">
        <li><B>Расписание</B> → <B>Новое занятие</B>: ученик, дни и время. Время везде московское.</li>
        <li>У занятия нажмите <B>привязать урок</B> и выберите урок курса.</li>
        <li>Ссылку на звонок добавьте один раз: <B>Ученики</B> → имя → <B>Ссылка на комнату звонка</B>.</li>
        <li>Изменилось время — нажмите <B>перенести</B>. Ученик увидит новое время на главной, но лучше ещё и написать ему.</li>
      </Part>
      <Part title="3. На уроке">
        <li>Нажмите у занятия <B>Начать урок</B>: откроются звонок и панель живого урока.</li>
        <li>Попросите ученика открыть на главной <B>Задания урока</B> и не закрывать их до конца.</li>
        <li>Панель тоже держите открытой. Другие страницы платформы открывайте в новой вкладке.</li>
        <li>Домашку можно задать прямо из панели: блок <B>Домашка из урока</B>.</li>
        <li>В конце нажмите <B>Закончить урок</B>.</li>
      </Part>
      <Part title="4. Как урок засчитывается">
        <li>Вы и ученик были вместе на живом уроке 20 минут и дольше: платформа отметит его сама, даже если вы забыли его закончить.</li>
        <li>Урок прошёл без живого урока на платформе: нажмите <B>как прошло</B> → проведено.</li>
        <li>Ученик не пришёл или отменил: <B>как прошло</B> → не пришёл или отменено.</li>
        <li>В группе отметьте, кто был.</li>
      </Part>
      <Part title="5. Домашка и проверка">
        <li>На главной в блоке <B>Не сдали домашку</B> видно, кто опаздывает.</li>
        <li>Тесты проверяются сами. Письма и устные ответы ждут вас в разделе <B>Проверка</B>.</li>
      </Part>
      <Part title="Что делает мастер">
        <li>Мастер — руководитель школы. Он открывает вам курсы и материалы.</li>
        <li>Менять уроки в курсах нельзя. Нашли ошибку в задании — пришлите мастеру скриншот.</li>
      </Part>
    </>
  );
}

function En() {
  return (
    <>
      <Part title="1. Signing in">
        <li>Open the invite link and choose a password. The link works once.</li>
        <li>After that, sign in at app.alexmentor.ru with your e-mail and password.</li>
        <li>Click your name at the bottom of the menu and turn on two-factor protection.</li>
      </Part>
      <Part title="2. Before the lesson">
        <li><B>Schedule</B> → <B>New lesson</B>: the student, days and time. All times are Moscow time.</li>
        <li>On the class, press <B>attach a lesson</B> and pick a lesson of the course.</li>
        <li>Add the call link once: <B>Students</B> → the name → <B>Call room link</B>.</li>
        <li>If the time changes, press <B>move</B>. The student sees the new time on the home page, but it is better to write to them too.</li>
      </Part>
      <Part title="3. During the lesson">
        <li>Press <B>Start lesson</B> on the class: the call and the live lesson panel open.</li>
        <li>Ask the student to open <B>Open lesson activities</B> on their home page and keep it open to the end.</li>
        <li>Keep the panel open too. Open other pages of the platform in a new tab.</li>
        <li>You can give homework from the panel: <B>Homework from this lesson</B>.</li>
        <li>At the end, end the lesson in the panel.</li>
      </Part>
      <Part title="4. How a lesson is counted">
        <li>You and the student were together in the live lesson for 20 minutes or more: the platform marks it by itself, even if you forgot to end it.</li>
        <li>The lesson went on without the live lesson: press <B>how it went</B> → held.</li>
        <li>The student didn't come or cancelled: <B>how it went</B> → didn't come or cancelled.</li>
        <li>For a group, tick who was there.</li>
      </Part>
      <Part title="5. Homework and reviews">
        <li>The home page shows who is late with homework.</li>
        <li>Tests are checked by themselves. Writing and speaking wait for you in <B>Reviews</B>.</li>
      </Part>
      <Part title="What the admin does">
        <li>The admin runs the school and opens courses and materials for you.</li>
        <li>You cannot change the lessons of a course. If a task has a mistake, send the admin a screenshot.</li>
      </Part>
    </>
  );
}

export default function TeacherMemo() {
  const t = useT();
  const { data: me } = useMe();
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div className="flex items-center justify-between gap-3 print:hidden">
        <Link to={me ? "/help" : "/"} className="text-sm text-slate-500">← {me ? t("Full guide", "Полная справка") : t("To sign-in", "Ко входу")}</Link>
        <span className="flex items-center gap-2">
          <button className={actBtn("muted", "sm")} onClick={() => print()}>{t("Print or save as PDF", "Печать или PDF")}</button>
          {!me && <LangSwitch />}
        </span>
      </div>
      <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 print:space-y-2 print:border-0 print:p-0">
        <h1 className="text-xl font-semibold text-ink">{t("For a new teacher", "Памятка преподавателю")}</h1>
        {t(<En />, <Ru />)}
      </div>
    </div>
  );
}

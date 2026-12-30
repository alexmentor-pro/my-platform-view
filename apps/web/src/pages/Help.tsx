import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useEmailLogin, useLoginOptions, useMe } from "../lib/auth";
import { LegalLinks } from "../lib/legal";
import { LangSwitch, useT } from "../lib/i18n";

/** /help — short guides (README 10.5). Opens without signing in, so a teacher can send the link
 *  to a student who cannot log in yet. Students see only their guide. Keep in sync with the UI labels. */

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <h2 className="mb-2 text-lg font-semibold">{title}</h2>
      <div className="space-y-2 text-sm leading-relaxed text-slate-700">{children}</div>
    </section>
  );
}

function Steps({ children }: { children: ReactNode }) {
  return <ol className="list-decimal space-y-1 pl-5">{children}</ol>;
}

function Points({ children }: { children: ReactNode }) {
  return <ul className="list-disc space-y-1 pl-5">{children}</ul>;
}

/** Name of a button or section exactly as it appears on screen. */
function B({ children }: { children: ReactNode }) {
  const t = useT();
  return <b className="font-medium text-slate-900">{t("“", "«")}{children}{t("”", "»")}</b>;
}

function Contents({ items }: { items: [string, string][] }) {
  return (
    <nav className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {items.map(([id, title]) => (
        <a key={id} href={`#${id}`} className="text-brand underline">{title}</a>
      ))}
    </nav>
  );
}

function StudentGuideRu({ money }: { money: boolean }) {
  const emailLogin = useEmailLogin();
  return (
    <div className="space-y-4">
      <Contents items={[["login", "Вход"], ["home", "Главная"], ["tasks", "Задания"], ["results", "Результаты"], ["words", "Мои слова"], ["live", "Урок онлайн"], ...(money ? [["access", "Доступ"] as [string, string]] : [])]} />

      <Section id="login" title="Как войти">
        <p><b>Первый раз.</b> Откройте личную ссылку-приглашение от учителя, укажите свой e-mail и придумайте пароль — вы сразу попадёте в кабинет. Приглашение действует 14 дней и срабатывает один раз. Если вы занимаетесь в нашем Telegram-боте ЕГЭ или IELTS, можно войти и через него: кнопка <B>🎓 Открыть платформу</B> в боте.</p>
        <p>Перед началом занятий платформа попросит прочитать и подтвердить <B>согласие на обработку персональных данных</B> — один раз. Если вам нет 18 лет, учитель пришлёт ссылку для согласия вашему родителю.</p>
        <p><b>Дальше.</b> На этом телефоне или компьютере вы остаётесь в кабинете 90 дней, пока сами не нажмёте <B>Выйти</B>. На другом устройстве или после выхода:</p>
        <Steps>
          <li>На странице входа введите e-mail и пароль и нажмите <B>Войти</B>. Браузер предложит запомнить пароль — согласитесь, и в следующий раз он подставит его сам.</li>
          <li>Или нажмите <B>Войти через Telegram</B>, если ваш Telegram привязан к кабинету.</li>
        </Steps>
        <p>Почту, пароль и Telegram можно посмотреть и поменять в <B>Профиле</B> (вверху страницы). Если чего-то не хватает, на главной будет подсказка.</p>
        {emailLogin === false ? (
          <p className="text-slate-500"><b>Забыли пароль?</b> Напишите учителю: он пришлёт новую ссылку. Откройте её, укажите тот же e-mail и придумайте новый пароль — вы вернётесь в свой кабинет со всеми заданиями и результатами.</p>
        ) : (
          <p className="text-slate-500"><b>Забыли пароль?</b> На странице входа нажмите <B>Забыли пароль?</B> и введите e-mail. Ссылка придёт в чат с ботом ЕГЭ или IELTS, если вы там занимаетесь, или письмом на почту (проверьте «Спам»). Она действует 20 минут и срабатывает один раз: откройте её и придумайте новый пароль. Не получается — напишите учителю.</p>
        )}
      </Section>

      <Section id="home" title="Главная страница">
        <Points>
          <li><B>Ближайшие занятия</B> — время урока, кнопка <B>Войти в звонок</B> (за 15 минут до начала она становится оранжевой) и <B>материалы урока</B>.</li>
          <li>Ваши задания: <i>новое</i>, <i>начато</i> или <i>сдано</i> с баллами. Рядом — срок сдачи.</li>
          <li><B>Конспекты уроков</B> — что прошли, новые слова, грамматика и ваши личные ошибки с уроков.</li>
          <li><B>Мой прогресс</B> (вверху) — результаты работ, навыки, слабые и сильные темы, календарь занятий.</li>
        </Points>
      </Section>

      <Section id="tasks" title="Как выполнять задания">
        <Points>
          <li>Задание разбито на части — кнопки с названиями вверху (на телефоне их можно листать вбок). Следующая часть — кнопка <B>Дальше →</B> внизу.</li>
          <li><b>Ответы сохраняются сами</b> — вверху появляется <B>Ответы сохранены</B>. Можно закрыть страницу и вернуться позже, в том числе с другого устройства.</li>
          <li><b>Письмо:</b> пишите прямо в поле, под ним — счётчик слов и нужный объём. Написали от руки? Нажмите <B>Загрузите фото</B> — текст появится в поле. Проверьте его: ошибки распознавания исправьте, а свои ошибки оставьте.</li>
          <li><b>Устный ответ:</b> нажмите <B>Записать ответ</B> и разрешите доступ к микрофону, в конце — <B>Остановить</B>. Запись можно прослушать и перезаписать.</li>
          <li>У некоторых аудиозаписей ограничено число прослушиваний — оно написано под плеером.</li>
          <li>В чтении и письме на компьютере можно выбрать, где стоит текст или задание: <B>слева</B> или <B>сверху</B> — кнопки справа над заданием. Границу между колонками в чтении можно потянуть. Сайт запомнит ваш выбор.</li>
          <li>В домашке можно проверить каждое задание отдельно, не дожидаясь остальных: <B>Проверить задание</B> под ответом. Сразу появятся правильные ответы и объяснения. Письмо и запись отправьте кнопкой <B>Отправить на проверку</B>: разбор AI придёт через пару минут. Изменить проверенный ответ нельзя, остальные задания можно делать дальше. Если учитель сначала смотрит работу сам, этих кнопок нет.</li>
          <li>Когда всё готово, нажмите <B>Сдать работу</B>. <b>После сдачи ответы изменить нельзя.</b> Если в домашке что-то не закончено, сайт покажет список: можно доделать сейчас, позже или сдать как есть — тогда пустые поля засчитаются как ошибки.</li>
        </Points>
      </Section>

      <Section id="results" title="Результаты и разбор">
        <Points>
          <li>Если учитель открыл результат сразу, после сдачи вы увидите баллы: ошибки подсвечены красным, правильный ответ — зелёным рядом. Иначе результат появится после проверки учителем.</li>
          <li><B>Почему ошибка?</B> — короткое объяснение к каждой ошибке. <B>Сводка</B> — что получилось, что повторить и 3 шага, что делать дальше.</li>
          <li>Письмо и устные ответы проверяет AI, обычно за пару минут: баллы по критериям, ошибки подчёркнуты прямо в тексте, а ниже — список исправлений с объяснениями и что делать дальше. Баллы AI ориентировочные: учитель может их изменить и добавить комментарий.</li>
          <li>Если работа <i>на доработке</i>, учитель вернул её: исправьте ответы и сдайте снова.</li>
        </Points>
      </Section>

      <Section id="words" title="Мои слова">
        <Points>
          <li><B>Мои слова</B> (вверху) — ваш личный словарь. Слова туда добавляет учитель, конспект урока, карточки с отметкой <B>Ещё учу</B> — и вы сами: впишите слово, перевод и пример заполнит AI.</li>
          <li>Каждый день на главной — <B>Слова на сегодня</B>. Повторы идут через 1, 3, 7, 14, 30 и 60 дней: верный ответ поднимает слово на ступень, ошибка опускает, и слово вернётся завтра. Новые слова приходят понемногу.</li>
          <li><B>Тренировка с AI</B> — задания на ваши слова: текст с пропусками, сочетания слов, словообразование, перевод и своё предложение (его проверит AI). Их несколько в неделю. <B>Быстрое повторение</B> без AI — сколько угодно.</li>
          <li>Знаете слово? Откройте его и нажмите <B>Я его знаю</B> — оно один раз проверится в тренировке. <B>Предложено из ваших ошибок</B> — слова из разбора ваших работ: добавьте нужные.</li>
        </Points>
      </Section>

      <Section id="live" title="Урок онлайн">
        <Steps>
          <li>На главной нажмите <B>Войти в звонок</B> — звонок откроется в отдельной вкладке.</li>
          <li>Откройте <B>материалы урока</B> (можно на другом устройстве, например звонок на ноутбуке, задания на телефоне).</li>
        </Steps>
        <Points>
          <li>Учитель видит ваши ответы, пока вы их вводите, и переключает страницы — у вас откроется та же. Учитель может приостановить ответы, показать правильные, поставить таймер и вывести на экран чей-то ответ для разбора (обычно без имени).</li>
          <li>Нажмите <B>Сдать задание</B> под готовым ответом. Если задание с автопроверкой, вы сразу увидите правильные ответы. Остальные задания можно продолжать.</li>
          <li>Жёлтое окно <B>Подсказка учителя</B> видите только вы. <B>К заданию</B> — перейти к заданию, о котором подсказка.</li>
        </Points>
      </Section>

      {money && <Section id="access" title="Если доступ приостановлен">
        <p>Закончился оплаченный период. Продлите оплату в боте или напишите учителю. После продления просто обновите страницу.</p>
      </Section>}
    </div>
  );
}

function TeacherGuideRu({ master }: { master: boolean }) {
  const mail = useLoginOptions()?.mail;
  return (
    <div className="space-y-4">
      <Contents items={[["t-login", "Вход"], ["t-students", "Ученики и группы"], ["t-consents", "Согласия"], ["t-archive", "Архив"], ["t-lessons", "Уроки и ДЗ"], ["t-live", "Живой урок"], ["t-records", "Записи"], ["t-review", "Проверка"], ["t-stats", "Статистика"], ["t-words", "Слова"], ["t-docs", "Документы"]]} />

      <Section id="t-login" title="Вход и защита">
        <Points>
          <li>Первый раз — по ссылке-приглашению от мастера: придумайте пароль (от 10 символов). Эта же ссылка служит для сброса пароля.</li>
          <li>Дальше — на странице входа e-mail и пароль. Сессия держится 30 дней.</li>
          {mail && !master && <li>Забыли пароль — нажмите <B>Забыли пароль?</B> на странице входа и введите e-mail: придёт письмо со ссылкой (проверьте «Спам»). Она действует 20 минут.</li>}
          <li>В профиле (ваше имя внизу меню) включите <B>Двухфакторная защита</B>: добавьте в приложение-аутентификатор аккаунт по показанному ключу (на телефоне — по ссылке), введите код из приложения и нажмите <B>Подтвердить и включить</B>. Там же — <B>Сменить пароль</B>.</li>
          <li>После 10 неверных попыток за 15 минут вход временно блокируется.</li>
        </Points>
      </Section>

      <Section id="t-students" title="Ученики и группы">
        <Steps>
          <li><B>Ученики</B> → <B>Новый ученик</B>: имя и фамилия, экзамен, <B>Добавить</B>.</li>
          <li>В списке у ученика нажмите <B>пригласить</B> — появится <B>Ссылка-приглашение</B>. Отправьте её ученику в мессенджер: она действует 14 дней, новая ссылка отменяет старую. Кнопка <B>Ссылки всем, кто не входил</B> выдаёт ссылки сразу всем новым.</li>
          <li>Если ученик есть в боте ЕГЭ или IELTS (указан его <B>Telegram ID</B>), приглашение может отправить сам бот: <B>пригласить в боте</B> у ученика или <B>Пригласить через бота</B> для всех, кто не входил. Бот пришлёт ссылку в течение минуты, в таблице видно: отправлено или не доставлено (например, если ученик заблокировал бота). Ссылки для повторного входа ученики потом получают в этом же боте сами.</li>
          <li>Ученику можно переслать и эту памятку: адрес страницы — <code className="rounded bg-slate-100 px-1">/help</code>, она открывается без входа.</li>
          <li><B>Группы</B> → <B>Новая группа</B>: добавьте учеников и <B>Ссылка на комнату звонка</B> — по ней ученики входят в звонок из ближайших занятий на главной.</li>
          {master && <>
          <li>Срок доступа («оплачено до») выставляет мастер. Истекающие сроки видны в блоке <B>Требуют внимания</B>.</li>
          <li>
            Ученикам IELTS доступ открыт без срока и без оплаты: у них статус <B>открыт</B>. Это галочка в карточке
            <B> Доступ без оплаты</B> на странице <B>Ученики</B>. Если её снять, у учеников IELTS снова будет действовать
            срок «доступ до».
          </li>
          <li>
            Если у ученика указан <B>Telegram ID</B>, платформа видит его данные из ботов ЕГЭ и IELTS: историю (проверки,
            пробники и тренировки появляются в его статистике), а у учеников ЕГЭ — ещё и дату оплаты из бота (рядом с
            ручной: <B>в боте: …</B>, кнопка <B>взять</B>). Оплаты IELTS из бота не берутся. Мастер видит карточку
            <B> Боты ЕГЭ и IELTS</B> на странице <B>Ученики</B>: там список <B>Ждут приглашения</B> (ученики ботов, которых
            ещё нет на платформе) и переключатель, который ставит срок доступа ЕГЭ из бота автоматически.
          </li>
          </>}
        </Steps>
      </Section>

      <Section id="t-consents" title="Согласия на обработку данных">
        <Points>
          <li>Ученик даёт своё согласие сам — платформа попросит его при первом входе. Статус виден в карточке ученика, блок <B>Согласия</B>.</li>
          <li><b>Если ученику нет 18:</b> в блоке <B>Согласия</B> нажмите <B>Ссылка для родителя</B> и отправьте её родителю. Родитель открывает её без входа, читает согласие, указывает ФИО и подтверждает. Ссылка действует 30 дней и срабатывает один раз.</li>
          <li>Там же родитель может согласиться на <b>запись занятий</b> — тогда в карточке сама появится отметка <B>Есть согласие на запись уроков</B>. Без этой отметки запись урока с учеником не загрузится. Взрослому ученику отметку ставите вы, по его согласию.</li>
          <li>Отзыв согласия приходит письмом на e-mail из Политики. Запись можно отключить снятием отметки в карточке; полностью удалить данные — через архив (ниже).</li>
          <li>Если мастер опубликовал новую редакцию согласия и попросил подтвердить её заново, ученик увидит её при следующем входе, а в карточке у родителя появится <B>нет для новой редакции</B> — отправьте родителю новую ссылку.</li>
        </Points>
      </Section>

      <Section id="t-archive" title="Ученик закончил заниматься">
        <Points>
          <li>В карточке ученика, блок <B>Архив и удаление</B> → <B>Отправить в архив</B>. Ученик больше не может войти, выходит из групп, его будущие индивидуальные занятия удаляются из расписания. Работы и статистика сохраняются.</li>
          <li>Архив — ссылка <B>Архив</B> над списком учеников. Оттуда ученика можно <B>Вернуть из архива</B>: он вернётся в прежние группы, ссылку для входа выдайте новую.</li>
          <li><B>Удалить навсегда</B> (только мастер, только из архива): стираются все данные ученика, файлы и его часть в конспектах. Для ошибочно созданных учеников и по запросу на удаление данных.</li>
        </Points>
      </Section>

      <Section id="t-lessons" title="Уроки и домашние задания">
        <Points>
          <li><B>Курсы</B> → курс → тема → урок. Курсы из библиотеки можно назначать как есть или <B>Скопировать себе и править</B>.</li>
          <li>В уроке нажмите <B>Назначить</B>: кому (ученик или группа), как (<i>Домашнее задание</i>, <i>На уроке</i>, <i>Контрольная</i>), срок. Галочка <B>Показать результат ученику только после моей проверки</B> скрывает баллы до проверки.</li>
          <li><B>Расписание</B> → <B>Новое занятие</B>: с кем, время, повтор раз в неделю, урок. Кнопка <B>Начать урок</B> у занятия открывает звонок в новой вкладке и панель живого урока (без урока кнопка называется <B>Позвонить</B>).</li>
          <li>Перенести одно занятие: <B>Расписание</B> → день → <B>перенести</B> у занятия, новая дата и время по Москве. Остальные недели не меняются.</li>
          <li>Если учитель и ученик были вместе на живом уроке 20 минут и дольше, занятие отметится проведённым само через полчаса после окончания. Для этого прикрепите к занятию урок курса, начните его кнопкой <B>Начать урок</B> и держите живой урок открытым. Ученик тоже должен открыть урок.</li>
          <li>Если урок шёл без живого урока на платформе, после занятия нажмите <B>закончить</B> (засчитается как проведённое) или <B>как прошло</B>: проведено, не пришёл, отменено; в группе отметьте, кто был.{master && " В оплату и выплату идут только проведённые занятия."}</li>
          <li>На главной блок <B>Не сдали домашку</B>: сверху работы, где всё сделано, но ученик не нажал «Сдать». <B>напомнить</B> отправляет сообщение от бота в Telegram, если мастер включил напоминания.</li>
          <li><B>Работа над ошибками</B> приходит ученику сама через три дня после ошибки: только вопросы, где он ошибся, минут на пять. Если мастер включил напоминания, бот напишет о ней в Telegram. Кто сделал, а кто нет — на главной, в блоке с тем же названием.</li>
          <li><B>Ученики</B> → <B>отчёты родителям</B>: 1-го числа готов текст за прошлый месяц. Прочитайте, поправьте, скопируйте и отправьте родителям сами.</li>
        </Points>
      </Section>

      <Section id="t-live" title="Живой урок">
        <p>Панель открывается из расписания (<B>Начать урок</B>), с главной (<B>панель урока</B>) или из урока (<B>Открыть панель живого урока</B>).</p>
        <Points>
          <li>Можно заблокировать ответы, показать правильные и запустить таймер на 3 или 5 минут. Для другого времени введите от 1 до 180 минут и нажмите <B>Старт</B>.</li>
          <li>Галерея показывает учеников, которые сейчас на уроке. Чтобы изменить высоту панели заданий над ней, потяните за нижнюю границу панели.</li>
          <li>В блоке <B>Задание</B> страницы листаются стрелками ◀ ▶ или списком — это видите только вы, ученики остаются где были. Чтобы перевести к этой странице всех, нажмите <B>Все сюда</B>; одного ученика — нажмите на его имя в строке «перевести сюда».</li>
          <li>Если на странице много заданий, нажмите <B>Все сюда</B> прямо у нужного: у всех учеников страница прокрутится к нему и ненадолго подсветится. У обычной строки текста кнопка появляется при наведении мыши.</li>
          <li><B>Таблица</B> — ученики × задания: серый — нет ответа, зелёный — верно, красный — ошибка; нажмите на имя, чтобы увидеть ответы ученика.</li>
          <li><B>Галерея</B> — по плитке на ученика: та страница, на которой он сейчас, и его ответы в реальном времени. Жёлтая метка <i>стр. N</i> — ученик ушёл на другую страницу. <B>В ряд</B> — сколько плиток в строке.</li>
          <li>Нажмите на плитку — ученик откроется крупно, остальные останутся сбоку. У каждого задания: <B>показать всем</B> (без имени), <B>с именем</B>, <B>подсказка</B> — сообщение только этому ученику. <kbd className="rounded border border-slate-300 px-1 text-xs">Esc</kbd> — назад ко всем.</li>
          <li><B>Письменный ответ ученика можно править прямо на уроке.</B> Откройте ученика крупно (плитка или имя в таблице) и печатайте в его ответе: он видит это сразу, ваши правки у него зелёные. Выделите слова мышкой — рядом появится кнопка <B>Выделить у ученика</B>, место станет жёлтым. Снять выделение — нажать на слово под ответом. Печатать можно одновременно с учеником, ничьи слова не пропадут. Если ответ показан всем, правки и выделения видит весь класс. Домашку так править нельзя, только смотреть.</li>
          <li><b>Устный ответ</b> можно послушать там же, как только ученик его записал: в галерее откройте ученика крупно, в таблице нажмите на имя. В домашке — так же: колокольчик <B>Сданные домашки</B> или <B>Ответы учеников (и несданные)</B> под уроком.</li>
          <li><B>Убрать показ ответа</B> снимает разбираемый ответ с экранов учеников.</li>
          <li><B>Квиз на время</B> — отдельный вид блока в уроке: вопросы с вариантами или со вписанным ответом, у каждого своё время. На уроке откройте страницу квиза в блоке <B>Задание</B>, нажмите <B>Открыть экран квиза</B> и покажите эту вкладку в звонке. Кнопка <B>Открыть квиз</B> выводит его на экраны всех учеников, дальше ведёте вы: вопрос, верный ответ, таблица лидеров. Листать можно пробелом. Вопрос закрывается сам, когда вышло время или ответили все, кто на уроке.</li>
          <li>За верный ответ квиз даёт до 1000 очков: чем быстрее, тем больше. В баллы урока они не входят. После квиза ученик видит в уроке все вопросы, свои ответы и верные. <B>Сыграть ещё раз</B> стирает прошлые результаты.</li>
          <li><B>Сезон квизов</B> — таблица мест группы за весь сезон: «Группы» → <B>сезон квизов</B>. Туда сам попадает первый квиз, который закончился на занятии из расписания; повторная игра и проба до начала занятия таблицу не меняют. За места с 1 по 7 даётся 10, 8, 7, 6, 5, 4, 3 балла, остальным, кто играл, — 2. Нажмите на результат, чтобы исправить место, или на дату, чтобы пересчитать день, стереть его или отметить, что квиза нет. Ученики видят таблицу на странице «Прогресс».</li>
          <li><B>Команды.</B> На живом уроке нажмите <B>Разделить на тройки</B> или <B>На пары</B>: делятся те, кто сейчас на уроке. Буква у имени — роль: материалы с пометкой A, B или C видит только ученик с этой буквой. Нажмите на ученика, потом на другого, чтобы поменять их местами. Ученик без команды видит все материалы.</li>
          <li><B>Командное эссе</B> — вид блока: команда видит весь текст, а каждый пишет свои абзацы. Чтобы взять свободный абзац, достаточно начать писать. Вы видите эссе всех команд под заданием и можете править абзацы и выделять слова, как в обычном ответе; кнопка <B>показать всем</B> выводит эссе на экраны учеников.</li>
        </Points>
      </Section>

      <Section id="t-records" title="Записи и конспекты">
        <Steps>
          <li>Запишите урок в сервисе звонков. <B>Записи</B> → <B>Загрузить запись урока</B>: занятие из расписания (или группа / ученик) и файл аудио или видео до 1,5 ГБ.</li>
          <li>Через 5–15 минут готов конспект: что прошли, новые слова, грамматика, ошибки каждого ученика (каждый видит только свои) и блок <B>Только для учителя</B>.</li>
          <li>Поправьте текст и нажмите <B>Отправить ученикам</B> — конспект появится у них на главной. Видео удаляется через 90 дней, конспект остаётся.</li>
        </Steps>
      </Section>

      <Section id="t-review" title="Проверка работ">
        <Points>
          <li><B>Проверка</B> — письма и устные ответы с разбором AI. Откройте работу: баллы по критериям, ошибки, рекомендации.</li>
          <li><B>Одобрить и показать ученику</B>, поправить балл и <B>Комментарий ученику</B>, <B>Вернуть на доработку</B> (ученик исправит и сдаст снова) или <B>Проверить ещё раз</B>.</li>
          <li>У каждого ученика есть недельный лимит AI-проверок; сверх лимита работа ждёт вашей проверки.</li>
        </Points>
      </Section>

      <Section id="t-stats" title="Статистика">
        <Points>
          <li>Карточка ученика — прогресс, письмо по критериям, темы от слабых к сильным, календарь занятий, <B>Отчёт для родителей (PDF)</B>.</li>
          <li>Страница группы — сравнение учеников и общие слабые темы.</li>
          <li>Блоки главной можно включать, выключать и переставлять: <B>настроить главную</B>.</li>
        </Points>
      </Section>

      <Section id="t-words" title="Личные словари учеников">
        <Points>
          <li>У каждого ученика свой словарь с расписанием повторов. Слова попадают туда из списков, из конспекта урока (галочка <B>лексику — в словари</B> рядом с <B>Отправить ученикам</B>), из карточек слов с отметкой <B>Ещё учу</B>, от самого ученика и от вас. Лексические ошибки из AI-разбора письма и речи приходят ученику как предложения.</li>
          <li><B>Слова</B> в верхнем меню — списки: библиотека (Outcomes Intermediate и Upper-Intermediate по юнитам, темы ЕГЭ, глаголы ЕГЭ) и ваши. <B>Новый список</B> — по одному слову на строке: <code className="rounded bg-slate-100 px-1">слово = перевод | пример</code> (перевод и пример можно не писать — заполнит AI). <B>Дать слова</B> — ученику или группе; новые слова приходят им понемногу каждый день.</li>
          <li>Карточка ученика, блок <B>Словарь ученика</B>: сколько слов на сегодня, просрочено и выучено, трудные слова, тренировки за 2 недели, все слова со ступенями. Там же — добавить слова или дать список. Исправить перевод можно в списке (<B>исправить</B>) — он поменяется у всех, кто учит слово.</li>
          <li>Страница статистики группы, блок <B>Слова</B> — кто тренируется, у кого копятся просроченные слова; оттуда же список даётся всей группе.</li>
          <li>Мастер на странице <B>AI</B> задаёт, сколько AI-тренировок в неделю у ученика и сколько новых слов в день.</li>
        </Points>
      </Section>

      {master && <Section id="t-pay" title="Преподаватели, уроки и оплата">
        <Points>
          <li>Мастер открывает курсы: <B>Учителя</B> → строка под именем преподавателя → галочки у курсов и материалов. Преподаватель ведёт по ним уроки и задаёт домашку, но не меняет и не копирует их.</li>
          <li>Ставки: <B>Уроки и оплата</B> → <B>Ставки за урок</B>: сколько платит ученик, сколько получает преподаватель, с какой даты. Для группы — цена с каждого, кто был на уроке, и сумма преподавателю за занятие.</li>
          <li><B>Школа</B>: вся школа за месяц. Кто сколько оплатил и сколько было уроков, доход, начисления преподавателям, долги, кто давно не занимался, сравнение с прошлыми месяцами.</li>
          <li><B>Уроки и оплата</B> по неделям: сколько уроков провёл каждый, сколько ему осталось выплатить, оплаты и остаток каждого ученика. Оплаты приходят из ботов, остальные добавьте в <B>оплаты</B> у ученика. Остаток считается с 01.01.2027; предоплату или долг на эту дату внесите там же как <B>начальный остаток</B>.</li>
          <li>Перевели деньги преподавателю — нажмите <B>отметить выплату</B>. Сами переводы платформа не делает.</li>
          <li>Преподаватели не видят ничего о деньгах: ни своих ставок и выплат, ни оплат и сроков доступа учеников.</li>
        </Points>
      </Section>}

      <Section id="t-docs" title="Документы: оферта, политика, согласия (мастер)">
        <Steps>
          <li><B>Документы</B> в верхнем меню → выберите документ. Слева текст, справа — как он будет выглядеть на сайте.</li>
          <li>Оформление: пустая строка — новый абзац, строки с «- » — список, <code className="rounded bg-slate-100 px-1">**жирный**</code>. Строку «Редакция от …» не пишите — дата ставится сама.</li>
          <li><B>Сохранить черновик</B> — правка видна только вам, на сайте пока прежний текст. Вернуться к черновику можно в любой день.</li>
          <li><B>Опубликовать новую редакцию</B> — текст становится действующим с сегодняшней датой. Для согласий платформа спросит, <b>просить ли согласие заново</b>: «Да» — если изменилась суть (что обрабатываем, кому передаём); «Нет» — для опечаток и реквизитов. Правка оферты и политики согласия не сбрасывает.</li>
          <li>Внизу — <B>История редакций</B>: любую прежнюю можно открыть, а через <B>В редактор</B> взять её текст за основу. Опубликованные редакции не меняются и не удаляются: согласия ссылаются на них.</li>
        </Steps>
      </Section>
    </div>
  );
}

// ── English guides: the same sections as the Russian ones above, with the English button names ──

function StudentGuideEn({ money }: { money: boolean }) {
  const emailLogin = useEmailLogin();
  return (
    <div className="space-y-4">
      <Contents items={[["login", "Signing in"], ["home", "Home"], ["tasks", "Tasks"], ["results", "Results"], ["words", "My words"], ["live", "Online lesson"], ...(money ? [["access", "Access"] as [string, string]] : [])]} />

      <Section id="login" title="How to sign in">
        <p><b>First time.</b> Open the personal invite link from your teacher, enter your e-mail and choose a password — you go straight to your account. The invite is valid for 14 days and works once. If you study with our EGE or IELTS Telegram bot, you can also come in through it: the <B>🎓 Open Platform</B> button in the bot.</p>
        <p>Before your lessons start, the platform asks you to read and confirm the <B>consent to personal data processing</B> — once. The consent itself is in Russian, as it is a legal document. If you are under 18, your teacher will send a consent link to your parent.</p>
        <p><b>After that.</b> You stay signed in on this phone or computer for 90 days, until you tap <B>Sign out</B> yourself. On another device or after signing out:</p>
        <Steps>
          <li>On the sign-in page, enter your e-mail and password and tap <B>Sign in</B>. Your browser offers to remember the password — say yes, and next time it fills it in for you.</li>
          <li>Or tap <B>Sign in with Telegram</B> if your Telegram is linked to your account.</li>
        </Steps>
        <p>You can see and change your e-mail, password and Telegram in <B>Profile</B> (at the top of the page). If something is missing, the home page reminds you.</p>
        {emailLogin === false ? (
          <p className="text-slate-500"><b>Forgot your password?</b> Message your teacher: they will send you a new link. Open it, enter the same e-mail and choose a new password — you get back to your account with all your tasks and results.</p>
        ) : (
          <p className="text-slate-500"><b>Forgot your password?</b> On the sign-in page, tap <B>Forgot your password?</B> and enter your e-mail. The link comes to the chat with the EGE or IELTS bot if you study there, or by e-mail (check spam). It is valid for 20 minutes and works once: open it and choose a new password. Still stuck? Message your teacher.</p>
        )}
      </Section>

      <Section id="home" title="Home page">
        <Points>
          <li><B>Next lesson</B> — the lesson time, the <B>Join the call</B> button (it turns orange 15 minutes before the start) and <B>lesson materials</B>.</li>
          <li>Your tasks: <i>new</i>, <i>started</i> or <i>handed in</i> with points. Next to them — the due date.</li>
          <li><B>Lesson notes</B> — what you covered, new words, grammar and your own mistakes from the lessons.</li>
          <li><B>My progress</B> (at the top) — your results, skills, weak and strong topics, activity calendar.</li>
        </Points>
      </Section>

      <Section id="tasks" title="How to do tasks">
        <Points>
          <li>A task is split into parts — the buttons with titles at the top (on a phone you can scroll them sideways). The <B>Next →</B> button at the bottom takes you to the next part.</li>
          <li><b>Your answers save themselves</b> — <B>Answers saved</B> appears at the top. You can close the page and come back later, from another device too.</li>
          <li><b>Writing:</b> type right in the box; under it you see a word counter and the required length. Wrote it by hand? Tap <B>Upload a photo</B> — the text appears in the box. Check it: fix reading errors, but leave your own mistakes.</li>
          <li><b>Speaking:</b> tap <B>Record your answer</B> and allow access to the microphone; at the end tap <B>Stop</B>. You can listen to the recording and record it again.</li>
          <li>Some audio recordings can be played only a few times — the number is under the player.</li>
          <li>In reading and writing, on a computer, you choose where the text or the task goes: <B>on the left</B> or <B>on top</B> — the buttons are above the task on the right. In reading you can also drag the line between the columns. The site remembers your choice.</li>
          <li>In a homework you can check each task on its own, without waiting for the rest: <B>Check this task</B> under your answer. The right answers and explanations appear straight away. Send writing and recordings with <B>Send for checking</B>: the AI feedback comes in a couple of minutes. You can't change an answer after it is checked, but you can go on with the other tasks. If your teacher looks at the work first, these buttons aren't there.</li>
          <li>When everything is ready, tap <B>Hand in</B>. <b>After that you can't change your answers.</b> If something in a homework is unfinished, you'll see a list: finish now, later, or hand in as it is — then empty fields count as mistakes.</li>
        </Points>
      </Section>

      <Section id="results" title="Results and feedback">
        <Points>
          <li>If your teacher shows results straight away, you see your points after handing in: mistakes are red, the right answer is green next to them. Otherwise the result appears after your teacher checks the work.</li>
          <li><B>Why is it wrong?</B> — a short explanation of each mistake. <B>Summary</B> — what went well, what to review and 3 next steps.</li>
          <li>AI checks writing and speaking, usually within a couple of minutes: points by criteria, mistakes underlined right in the text, and below — a list of corrections with explanations and what to do next. AI points are a guide: your teacher can change them and add a comment.</li>
          <li>If your work is <i>sent back for rework</i>, your teacher has returned it: fix your answers and hand it in again.</li>
        </Points>
      </Section>

      <Section id="words" title="My words">
        <Points>
          <li><B>My words</B> (at the top) — your personal dictionary. Words get there from your teacher, from lesson notes, from cards you marked <B>Still learning</B> — and from you: type a word, and AI fills in the translation and an example.</li>
          <li>Every day the home page shows <B>Words for today</B>. Reviews come after 1, 3, 7, 14, 30 and 60 days: a right answer moves a word one stage up, a mistake moves it down, and the word comes back tomorrow. New words come a few at a time.</li>
          <li><B>AI practice</B> — tasks for your words: a text with gaps, word combinations, word formation, translation and your own sentence (AI checks it). You get a few a week. <B>Quick review</B> without AI — as often as you like.</li>
          <li>Already know a word? Open it and tap <B>I know it</B> — it will be checked once in practice. <B>Suggested from your mistakes</B> — words from the feedback on your work: add the ones you need.</li>
        </Points>
      </Section>

      <Section id="live" title="Online lesson">
        <Steps>
          <li>On the home page, tap <B>Join the call</B> — the call opens in a new tab.</li>
          <li>Open the <B>lesson materials</B> (you can use another device, for example the call on a laptop and the tasks on a phone).</li>
        </Steps>
        <Points>
          <li>Your teacher sees your answers as you type and switches pages — the same page opens for you. Your teacher can pause answers, show the right ones, set a timer and put someone's answer on screen to discuss it (usually without the name).</li>
          <li>Choose <B>Hand in</B> under a task when you're ready. For auto-checked tasks, the correct answers appear straight away. You can keep working on the other tasks.</li>
          <li>Only you see the yellow <B>Hint from your teacher</B> box. <B>Go to the task</B> takes you to the task the hint is about.</li>
        </Points>
      </Section>

      {money && <Section id="access" title="If access is paused">
        <p>Your paid period has ended. Renew the payment in the bot or message your teacher. After renewing, just reload the page.</p>
      </Section>}
    </div>
  );
}

function TeacherGuideEn({ master }: { master: boolean }) {
  const mail = useLoginOptions()?.mail;
  return (
    <div className="space-y-4">
      <Contents items={[["t-login", "Signing in"], ["t-students", "Students and groups"], ["t-consents", "Consents"], ["t-archive", "Archive"], ["t-lessons", "Lessons and homework"], ["t-live", "Live lesson"], ["t-records", "Recordings"], ["t-review", "Reviews"], ["t-stats", "Stats"], ["t-words", "Words"], ["t-docs", "Documents"]]} />

      <Section id="t-login" title="Signing in and security">
        <Points>
          <li>The first time — with the invite link from the admin: choose a password (10 characters or more). The same link is used to reset the password.</li>
          <li>After that — on the sign-in page, your e-mail and password. The session lasts 30 days.</li>
          {mail && !master && <li>Forgot your password? Click <B>Forgot your password?</B> on the sign-in page and enter your e-mail: a letter with a link will come (check spam). It works for 20 minutes.</li>}
          <li>In your profile (your name at the bottom of the menu), turn on <B>Two-factor protection</B>: add an account to your authenticator app with the key shown (on a phone — with the link), enter the code from the app and click <B>Confirm and turn on</B>. <B>Change password</B> is there too.</li>
          <li>After 10 wrong attempts in 15 minutes, signing in is blocked for a while.</li>
        </Points>
      </Section>

      <Section id="t-students" title="Students and groups">
        <Steps>
          <li><B>Students</B> → <B>New student</B>: first and last name, exam, <B>Add</B>.</li>
          <li>In the list, click <B>invite</B> next to the student — an <B>Invite link</B> appears. Send it to the student in a messenger: it is valid for 14 days, and a new link cancels the old one. <B>Links for everyone who hasn't signed in</B> gives links to all new students at once.</li>
          <li>If the student is in the EGE or IELTS bot (their <B>Telegram ID</B> is set), the bot can send the invite itself: <B>invite via the bot</B> next to the student, or <B>Invite through the bot</B> for everyone who hasn't signed in. The bot sends the link within a minute; the table shows whether it was sent or not delivered (for example, if the student blocked the bot). Later, students get links to sign in again in the same bot themselves.</li>
          <li>You can also send the student this guide: the page address is <code className="rounded bg-slate-100 px-1">/help</code>, and it opens without signing in.</li>
          <li><B>Groups</B> → <B>New group</B>: add students and a <B>Call room link</B> — students join the call with it from the next lesson on their home page.</li>
          {master && <>
          <li>The admin sets the access term (“paid until”). Terms that are running out show in the <B>Needs attention: access</B> block.</li>
          <li>
            IELTS students have access with no term and no payment: their status is <B>open</B>. This is the tick in the
            <B> Access without payment</B> card on the <B>Students</B> page. Untick it, and IELTS students get the
            “access until” term again.
          </li>
          <li>
            If a student's <B>Telegram ID</B> is set, the platform sees their data from the EGE and IELTS bots: the history
            (checks, mock exams and practice appear in their stats), and for EGE students also the payment date from the bot
            (next to the manual one: <B>in the bot: …</B>, the <B>use it</B> button). IELTS payments aren't taken from the bot.
            The admin sees the <B>EGE and IELTS bots</B> card on the <B>Students</B> page: it has the <B>Waiting for an invite</B>
            list (bot students who aren't on the platform yet) and a switch that sets the EGE access term from the bot automatically.
          </li>
          </>}
        </Steps>
      </Section>

      <Section id="t-consents" title="Consents to data processing">
        <Points>
          <li>The student gives their own consent — the platform asks for it at the first sign-in. You see the status on the student's page, in the <B>Consents</B> block.</li>
          <li><b>If the student is under 18:</b> in the <B>Consents</B> block, click <B>Link for the parent</B> and send it to the parent. The parent opens it without signing in, reads the consent, enters their full name and confirms. The link is valid for 30 days and works once. The parent's page is in Russian.</li>
          <li>There the parent can also agree to <b>lesson recording</b> — then the <B>Has consent to lesson recording</B> tick appears on the student's page by itself. Without this tick, a lesson recording with the student won't upload. For an adult student you tick it yourself, with their consent.</li>
          <li>Consent withdrawals come by e-mail to the address in the Policy. You can stop recording by unticking it on the student's page; to delete the data completely, use the archive (below).</li>
          <li>If the admin publishes a new version of a consent and asks to confirm it again, the student sees it at the next sign-in, and the parent line on the student's page says <B>missing for the new version</B> — send the parent a new link.</li>
        </Points>
      </Section>

      <Section id="t-archive" title="A student has finished">
        <Points>
          <li>On the student's page, in the <B>Archive and deletion</B> block → <B>Move to the archive</B>. The student can no longer sign in and leaves their groups, and their future one-to-one lessons are removed from the schedule. Their work and stats are kept.</li>
          <li>The archive is the <B>Archive</B> link above the list of students. From there you can <B>Bring back from the archive</B>: the student rejoins their old groups; give them a new sign-in link.</li>
          <li><B>Delete for good</B> (admin only, only from the archive) erases all the student's data, files and their part in lesson notes. Use it for students added by mistake and for data deletion requests.</li>
        </Points>
      </Section>

      <Section id="t-lessons" title="Lessons and homework">
        <Points>
          <li><B>Courses</B> → course → unit → lesson. Library courses can be assigned as they are, or use <B>Copy to my courses and edit</B>.</li>
          <li>In a lesson, click <B>Assign</B>: to whom (a student or a group), how (<i>Homework</i>, <i>In class</i>, <i>Test</i>), due date. The <B>Show the student the result only after I check it</B> tick hides the points until you check the work.</li>
          <li><B>Schedule</B> → <B>New lesson</B>: who with, the time, weekly repeat, the lesson. The <B>Start lesson</B> button next to a lesson opens the call in a new tab and the live lesson panel here (without a lesson the button says <B>Call</B>).</li>
          <li>To move one class: <B>Schedule</B> → the day → <B>move</B> next to the class, a new date and Moscow time. The other weeks stay as they are.</li>
          <li>If the teacher and a student were together in the live lesson for 20 minutes or more, the class is marked as held by itself half an hour after its end. For this, tie a course lesson to the class, start it with <B>Start lesson</B> and keep the live lesson open. The student has to open the lesson too.</li>
          <li>If there was no live lesson on the platform, press <B>end</B> afterwards (it counts as held) or <B>how it went</B>: held, didn't come, cancelled; for a group tick who was there.{master && " Only held classes count for payment."}</li>
          <li>The home block <B>Homework not handed in</B>: on top, work where all is done but “Hand in” was not pressed. <B>remind</B> sends a message from the bot in Telegram, if the admin has switched reminders on.</li>
          <li><B>Going over mistakes</B> comes to the student by itself three days after a mistake: only the questions they got wrong, about five minutes. If the admin has switched reminders on, the bot writes about it in Telegram. The home block with the same name shows who has done it.</li>
          <li><B>Students</B> → <B>reports for parents</B>: on the 1st the text for the past month is ready. Read it, edit, copy and send it to the parents yourself.</li>
        </Points>
      </Section>

      <Section id="t-live" title="Live lesson">
        <p>The panel opens from the schedule (<B>Start lesson</B>), from the home page (<B>lesson panel</B>) or from the lesson (<B>Open the live lesson panel</B>).</p>
        <Points>
          <li>You can lock answers, show the correct answers and start a 3- or 5-minute timer. For another duration, enter 1 to 180 minutes and click <B>Start</B>.</li>
          <li>The gallery shows students who are in the lesson now. Drag the bottom edge of the task panel above it to change its height.</li>
          <li>In the <B>Task</B> block you flip pages with the ◀ ▶ arrows or the list — only you see this, students stay where they are. To bring everyone to this page, press <B>Everyone here</B>; for one student, press their name in the “move here” line.</li>
          <li>When a page has many tasks, press <B>Everyone here</B> right by the one you need: every student's page scrolls to it and lights it up for a moment. By an ordinary line of text the button appears when the mouse is on it.</li>
          <li><B>Table</B> — students × tasks: grey — no answer, green — right, red — wrong; click a name to see that student's answers.</li>
          <li><B>Gallery</B> — a tile for each student: the page they are on now and their answers in real time. The yellow <i>p. N</i> label means the student went to another page. <B>Per row</B> — how many tiles in a row.</li>
          <li>Click a tile — the student opens large, and the others stay on the side. Each task has <B>show to everyone</B> (without the name), <B>with the name</B> and <B>hint</B> — a message to this student only. <kbd className="rounded border border-slate-300 px-1 text-xs">Esc</kbd> — back to everyone.</li>
          <li><B>You can correct a student's written answer during the lesson.</B> Open the student large (the tile or the name in the table) and type right in the answer: the student sees it at once, your corrections are green. Select words with the mouse and press <B>Mark for the student</B> next to them: the place turns yellow. To take a mark away, click the word under the answer. You and the student can type at the same time, nobody's words are lost. If the answer is shown to everyone, the whole class sees the corrections and marks. Homework can't be edited this way, only viewed.</li>
          <li>A <b>spoken answer</b> can be played there as soon as it is recorded: open the student large in the gallery or click the name in the table. Homework works the same way: the bell with <B>Homework handed in</B>, or <B>Students' answers (also unfinished)</B> under the lesson.</li>
          <li><B>Stop showing the answer</B> takes the answer you are discussing off the students' screens.</li>
          <li><B>Timed quiz</B> is a kind of block in a lesson: questions with options or a typed answer, each with its own time. In the lesson open the quiz page in the <B>Task</B> block, press <B>Open the quiz screen</B> and share that tab in the call. <B>Open the quiz</B> brings it to every student's screen; then you lead: the question, the right answer, the leaderboard. The space bar goes on. A question closes by itself when the time is over or everyone in the lesson has answered.</li>
          <li>A right answer brings up to 1000 points: the quicker, the more. They don't count in the lesson's score. After the quiz students find all the questions, their answers and the right ones in the lesson. <B>Play again</B> erases the last results.</li>
          <li><B>Quiz season</B> is the table of places of a group for the whole season: “Groups” → <B>quiz season</B>. The first quiz that ends in a class from the schedule gets there by itself; playing again or a trial before the class changes nothing. Places 1 to 7 bring 10, 8, 7, 6, 5, 4, 3 points, everyone else who played gets 2. Press a result to change the place, or a date to count the day again, erase it or mark it as a day without a quiz. Students see the table on “Progress”.</li>
          <li><B>Teams.</B> In a live lesson press <B>Split into threes</B> or <B>Into pairs</B>: those who are in the lesson now are split. The letter by the name is the role: materials marked A, B or C are shown only to the student with that letter. Press a student, then another one to swap them. A student without a team sees all the materials.</li>
          <li><B>Team essay</B> is a kind of block: the team sees the whole text, and each student writes their own paragraphs. To take a free one, just start typing. You see every team's essay under the task and can correct it and mark words, as in any written answer; <B>show everyone</B> brings an essay to the students' screens.</li>
        </Points>
      </Section>

      <Section id="t-records" title="Recordings and notes">
        <Steps>
          <li>Record the lesson in your call service. <B>Recordings</B> → <B>Upload a lesson recording</B>: the lesson from the schedule (or a group / student) and an audio or video file up to 1.5 GB.</li>
          <li>In 5–15 minutes the notes are ready: what you covered, new words, grammar, each student's mistakes (each student sees only their own) and a <B>Teacher only</B> block.</li>
          <li>Fix the text and click <B>Send to students</B> — the notes appear on their home page. The video is deleted after 90 days; the notes stay.</li>
        </Steps>
      </Section>

      <Section id="t-review" title="Reviews">
        <Points>
          <li><B>Reviews</B> — writing and speaking with AI feedback. Open a piece of work: points by criteria, mistakes, recommendations.</li>
          <li><B>Approve and show the student</B>, adjust the score and the <B>Comment for the student</B>, <B>Send back for rework</B> (the student fixes it and hands it in again) or <B>Check again</B>.</li>
          <li>Each student has a weekly limit of AI checks; over the limit, the work waits for your check.</li>
        </Points>
      </Section>

      <Section id="t-stats" title="Stats">
        <Points>
          <li>The student's page — progress, writing by criteria, topics from weakest to strongest, activity calendar, <B>Report for parents (PDF)</B>. The report follows the interface language: switch to RU to print it in Russian.</li>
          <li>The group page — students compared side by side and common weak topics.</li>
          <li>You can turn home page blocks on and off and reorder them: <B>customise this page</B>.</li>
        </Points>
      </Section>

      <Section id="t-words" title="Students' personal dictionaries">
        <Points>
          <li>Each student has their own dictionary with a review schedule. Words get there from lists, from lesson notes (the <B>vocabulary to dictionaries</B> tick next to <B>Send to students</B>), from word cards marked <B>Still learning</B>, from the student and from you. Vocabulary mistakes from the AI feedback on writing and speaking come to the student as suggestions.</li>
          <li><B>Words</B> in the menu — word lists: the library (Outcomes Intermediate and Upper-Intermediate by unit, EGE topics, EGE verbs) and your own. <B>New list</B> — one word per line: <code className="rounded bg-slate-100 px-1">word = translation | example</code> (the translation and example are optional — AI fills them in). <B>Give the words</B> — to a student or a group; new words come to them a few at a time every day.</li>
          <li>The student's page, the <B>Student's dictionary</B> block: how many words are due today, overdue and learned, difficult words, practice over the last 2 weeks, all words with their stages. You can add words or give a list there too. You can fix a translation in the list (<B>fix</B>) — it changes for everyone learning the word.</li>
          <li>The group stats page, the <B>Words</B> block — who practises and who has overdue words piling up; you can give a list to the whole group from there.</li>
          <li>On the <B>AI</B> page, the admin sets how many AI practices a student gets per week and how many new words per day.</li>
        </Points>
      </Section>

      {master && <Section id="t-pay" title="Teachers, lessons and money">
        <Points>
          <li>The admin opens courses: <B>Teachers</B> → the line under the teacher's name → tick courses and materials. The teacher runs lessons and sets homework from them but cannot change or copy them.</li>
          <li>Rates: <B>Lessons and money</B> → <B>Rates for a lesson</B>: what the student pays, what the teacher gets, from which date. For a group: the price for each student who was there and the teacher's sum per class.</li>
          <li><B>School</B>: the whole school for a month. Who paid how much and how many lessons they had, income, teachers' pay, debts, who has gone quiet, past months for comparison.</li>
          <li><B>Lessons and money</B> by week: lessons held by each teacher, what is left to pay out, every student's payments and balance. Payments come from the bots; add the others in <B>payments</B> next to the student. Balances count from 01/01/2027; enter what was prepaid or owed by then as the <B>opening balance</B> in the same place.</li>
          <li>Once you have sent the money, press <B>mark as paid</B>. The platform makes no transfers itself.</li>
          <li>Teachers see nothing about money: neither their own rates and payouts nor students' payments and access terms.</li>
        </Points>
      </Section>}

      <Section id="t-docs" title="Documents: offer, policy, consents (admin)">
        <Steps>
          <li><B>Documents</B> in the menu → choose a document. The text is on the left; on the right you see how it will look on the site. The documents are legal texts and stay in Russian.</li>
          <li>Formatting: an empty line starts a new paragraph, lines starting with “- ” make a list, <code className="rounded bg-slate-100 px-1">**bold**</code>. Don't write the “Редакция от …” line — the date is added by itself.</li>
          <li><B>Save draft</B> — only you see the edit; the site still shows the old text. You can come back to the draft any day.</li>
          <li><B>Publish a new version</B> — the text becomes current with today's date. For consents, the platform asks <b>whether to ask for consent again</b>: “Yes” if the substance has changed (what we process, who we share it with); “No” for typos and company details. Edits to the offer and the policy don't reset consents.</li>
          <li>At the bottom is the <B>Version history</B>: you can open any earlier version, and <B>To the editor</B> takes its text as a starting point. Published versions don't change and aren't deleted: consents refer to them.</li>
        </Steps>
      </Section>
    </div>
  );
}

export default function Help({ standalone = false }: { standalone?: boolean }) {
  const t = useT();
  const { data: me } = useMe();
  const student = me?.role === "student";
  // a hired teacher reads nothing about money, not even in the guide
  const master = me?.role === "master";
  const [who, setWho] = useState<"student" | "teacher">(me && !student ? "teacher" : "student");
  const tab = (w: typeof who, label: string) => (
    <button onClick={() => setWho(w)}
      className={`flex-1 rounded-md py-1.5 text-sm ${who === w ? "bg-white font-medium shadow-sm" : "text-slate-600"}`}>
      {label}
    </button>
  );
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      {standalone && (
        <div className="flex items-center justify-between">
          <Link to="/" className="text-sm text-slate-500">← {t("To sign-in", "Ко входу")}</Link>
          <LangSwitch />
        </div>
      )}
      <h1 className="text-xl font-semibold">{t("How to use the platform", "Как пользоваться платформой")}</h1>
      {!student && (
        <div className="flex max-w-xs gap-1 rounded-lg bg-slate-200/70 p-1">
          {tab("student", t("For students", "Ученику"))}
          {tab("teacher", t("For teachers", "Учителю"))}
        </div>
      )}
      {who === "teacher" && !student && (
        <Link to="/help/teacher" className="block rounded-xl border border-brand/30 bg-brand/5 p-4 text-sm font-medium text-brand">
          {t("New here? Start with the one-page memo →", "Впервые здесь? Начните с памятки на одну страницу →")}
        </Link>
      )}
      {who === "teacher" && !student ? t(<TeacherGuideEn master={master} />, <TeacherGuideRu master={master} />) : t(<StudentGuideEn money={me?.role !== "teacher"} />, <StudentGuideRu money={me?.role !== "teacher"} />)}
      <Section id="docs" title={t("Documents", "Документы")}>
        <p>{t("The terms of study and how we handle your data (in Russian). Questions and consent withdrawal — by e-mail to the address in the Policy.",
          "Условия обучения и то, как мы обращаемся с вашими данными. Вопросы и отзыв согласия — на e-mail, указанный в Политике.")}</p>
        <LegalLinks className="!justify-start !text-sm" />
      </Section>
    </div>
  );
}

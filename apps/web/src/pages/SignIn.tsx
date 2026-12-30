import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, errorText, type Me } from "../lib/api";
import { useLoginOptions, type TelegramWidgetBot } from "../lib/auth";
import { Button, Card, ErrorLine, Field } from "../lib/ui";
import { useLang, useT } from "../lib/i18n";

/** What Telegram's Login Widget hands over; the API checks the signature (app/auth/telegram.py). */
export type TelegramUser = Record<string, string | number> & { id: number; auth_date: number; hash: string };

type AuthWindow = Window & Record<string, ((u: TelegramUser) => void) | undefined>;

/** Telegram Login Widget (core.telegram.org/widgets/login) of the ЕГЭ or IELTS bot. Works only on
 *  the domain set for that bot in BotFather (docs/telegram-login.md). */
export function TelegramWidget({ bot, username, onAuth }: { bot: string; username: string; onAuth: (u: TelegramUser) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const cb = useRef(onAuth);
  cb.current = onAuth;
  const { lang } = useLang();
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const w = window as unknown as AuthWindow;
    const fn = `amTelegramAuth_${bot}`; // one callback per bot: two buttons can share the page
    w[fn] = (u) => cb.current(u);
    const s = document.createElement("script");
    s.src = "https://telegram.org/js/telegram-widget.js?22";
    s.async = true;
    s.setAttribute("data-telegram-login", username);
    s.setAttribute("data-size", "large");
    s.setAttribute("data-radius", "8");
    s.setAttribute("data-lang", lang);
    s.setAttribute("data-onauth", `window.${fn} && window.${fn}(user)`);
    el.appendChild(s);
    return () => {
      el.innerHTML = "";
      delete w[fn];
    };
  }, [bot, username, lang]);
  return <div ref={box} className="flex min-h-10 justify-center" data-testid={`telegram-widget-${bot}`} />;
}

/** The ЕГЭ and IELTS bots' buttons, each under its bot's name. Telegram ID is one for both bots,
 *  so either button opens the same account. */
export function TelegramButtons({ bots, onAuth, linking = false }: {
  bots: TelegramWidgetBot[];
  onAuth: (bot: string, u: TelegramUser) => void;
  linking?: boolean; // in «Профиль»: the button links Telegram instead of signing in
}) {
  const t = useT();
  const label = { ege: t("via the EGE bot", "через ЕГЭ-бот"), ielts: t("via the IELTS bot", "через IELTS-бот") };
  return (
    <div className="space-y-2">
      {bots.map((b) => (
        <div key={b.bot} className="flex flex-col items-center gap-1">
          <span className="text-xs text-slate-500">{label[b.bot]} <span className="text-slate-400">@{b.username}</span></span>
          <TelegramWidget bot={b.bot} username={b.username} onAuth={(u) => onAuth(b.bot, u)} />
        </div>
      ))}
      {/* Private windows and Safari block Telegram's cookies inside our site: the button then does nothing */}
      <p className="text-center text-xs text-slate-500">
        {t("Nothing happens? Find the small Telegram window and tap “Accept”. In a private window or Safari the button may not work",
          "Ничего не происходит? Найдите маленькое окно Telegram и нажмите «Принять». В режиме инкогнито и в Safari кнопка может не работать")}
        {linking
          ? t(" — open “Profile” in Chrome, or ask your teacher to add your Telegram.", " — откройте «Профиль» в Chrome или попросите учителя добавить ваш Telegram.")
          : t(" — sign in with your e-mail and password, or with «🎓 Открыть платформу» in the bot.", " — войдите по почте и паролю или кнопкой «🎓 Открыть платформу» в боте.")}
      </p>
    </div>
  );
}

/** Shown on the student's pages until e-mail, password (and Telegram, when it can be linked here) are set. */
export function SignInSetupBanner({ me }: { me: Me }) {
  const t = useT();
  const opts = useLoginOptions();
  const missing: string[] = [];
  if (!me.email) missing.push(t("e-mail", "e-mail"));
  if (!me.has_password) missing.push(t("password", "пароль"));
  if (!me.telegram_id && opts?.telegram_widgets?.length) missing.push("Telegram");
  if (!missing.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-sky-50 p-3 text-sm text-sky-900">
      <span>
        {t("Set up your sign-in so you can come back from any device: add ",
          "Настройте вход, чтобы заходить с любого устройства: добавьте ")}
        <b>{missing.join(", ")}</b>.
      </span>
      <Link to="/profile" className="font-medium text-brand underline">{t("Open Profile →", "Открыть профиль →")}</Link>
    </div>
  );
}

function useSave() {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function run(p: () => Promise<Me>, done: string) {
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      qc.setQueryData(["me"], await p());
      setMsg(done);
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { error, setError, msg, busy, run };
}

function EmailBlock({ me }: { me: Me }) {
  const t = useT();
  const [edit, setEdit] = useState(!me.email);
  const [email, setEmail] = useState(me.email ?? "");
  const [password, setPassword] = useState("");
  const s = useSave();
  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await s.run(() => api<Me>("/auth/email", { method: "POST", json: { email, password: password || null } }),
      t("E-mail saved.", "E-mail сохранён."));
    if (ok) {
      setEdit(false);
      setPassword("");
    }
  }
  return (
    <section className="space-y-2">
      <h3 className="font-medium">E-mail</h3>
      {!edit ? (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span>{me.email}</span>
          <button className="text-brand underline" onClick={() => setEdit(true)}>{t("Change", "Изменить")}</button>
          {s.msg && <span className="text-emerald-700">{s.msg}</span>}
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          <p className="text-sm text-slate-600">
            {t("Your e-mail is your login. Sign-in and new-password links come to it too.",
              "E-mail — это ваш логин. На него же приходят ссылки для входа и смены пароля.")}
          </p>
          <Field label={t("E-mail", "E-mail")} type="email" name="email" autoComplete="email" required value={email}
            onChange={(e) => setEmail(e.target.value)} />
          {me.has_password && (
            <Field label={t("Your password (to confirm)", "Ваш пароль (для подтверждения)")} type="password" name="password"
              autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          )}
          <ErrorLine text={s.error} />
          <div className="flex gap-3">
            <Button type="submit" disabled={s.busy}>{t("Save", "Сохранить")}</Button>
            {me.email && <Button type="button" variant="outline" onClick={() => setEdit(false)}>{t("Cancel", "Отмена")}</Button>}
          </div>
        </form>
      )}
    </section>
  );
}

function PasswordBlock({ me }: { me: Me }) {
  const t = useT();
  const [form, setForm] = useState({ old: "", next: "", again: "" });
  const [open, setOpen] = useState(!me.has_password);
  const s = useSave();
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (form.next !== form.again) return s.setError(t("The passwords don't match", "Пароли не совпадают"));
    const ok = await s.run(
      () => api<Me>("/auth/password", { method: "POST", json: { old_password: form.old || null, new_password: form.next } }),
      me.has_password
        ? t("Password changed. Other devices are signed out.", "Пароль изменён. На других устройствах нужно войти заново.")
        : t("Password saved. Now you can sign in with your e-mail and this password — your browser can remember them.",
          "Пароль сохранён. Теперь можно входить по e-mail и этому паролю — браузер может их запомнить."),
    );
    if (ok) {
      setForm({ old: "", next: "", again: "" });
      setOpen(false);
    }
  }
  return (
    <section className="space-y-2">
      <h3 className="font-medium">{t("Password", "Пароль")}</h3>
      {!open ? (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span>{me.has_password ? t("Set", "Задан") : t("Not set", "Не задан")}</span>
          <button className="text-brand underline" onClick={() => setOpen(true)}>{t("Change", "Изменить")}</button>
          {s.msg && <span className="text-emerald-700">{s.msg}</span>}
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-3">
          {!me.has_password && (
            <p className="text-sm text-slate-600">
              {t("With a password you can sign in from any browser without Telegram or links.",
                "С паролем можно входить из любого браузера без Telegram и ссылок.")}
            </p>
          )}
          {/* lets the browser save the password under the right login */}
          <input type="email" name="username" autoComplete="username" value={me.email ?? ""} readOnly hidden />
          {me.has_password && (
            <Field label={t("Current password", "Текущий пароль")} type="password" name="current-password"
              autoComplete="current-password" required value={form.old} onChange={(e) => setForm({ ...form, old: e.target.value })} />
          )}
          <Field label={t("New password (8 characters or more)", "Новый пароль (от 8 символов)")} type="password" name="new-password"
            autoComplete="new-password" minLength={8} required value={form.next} onChange={(e) => setForm({ ...form, next: e.target.value })} />
          <Field label={t("New password again", "Новый пароль ещё раз")} type="password" name="new-password-again"
            autoComplete="new-password" minLength={8} required value={form.again} onChange={(e) => setForm({ ...form, again: e.target.value })} />
          <ErrorLine text={s.error} />
          {!me.email && <p className="text-sm text-amber-700">{t("Add your e-mail too: it is the login for the password.", "Добавьте и e-mail: это логин для пароля.")}</p>}
          <div className="flex gap-3">
            <Button type="submit" disabled={s.busy}>{me.has_password ? t("Change password", "Сменить пароль") : t("Save the password", "Сохранить пароль")}</Button>
            {me.has_password && <Button type="button" variant="outline" onClick={() => setOpen(false)}>{t("Cancel", "Отмена")}</Button>}
          </div>
        </form>
      )}
    </section>
  );
}

function TelegramBlock({ me }: { me: Me }) {
  const t = useT();
  const opts = useLoginOptions();
  const [change, setChange] = useState(false);
  const s = useSave();
  const bots = opts?.telegram_widgets ?? [];
  const bot = bots.length > 0;
  const link = (b: string, u: TelegramUser) =>
    s.run(() => api<Me>(`/auth/telegram/widget/${b}/link`, { method: "POST", json: u }), t("Telegram linked.", "Telegram привязан.")).then(
      (ok) => ok && setChange(false),
    );
  return (
    <section className="space-y-2">
      <h3 className="font-medium">Telegram</h3>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span>
          {me.telegram_id
            ? t(<>Linked: ID <code>{me.telegram_id}</code></>, <>Привязан: ID <code>{me.telegram_id}</code></>)
            : t("Not linked", "Не привязан")}
        </span>
        {me.telegram_id && bot && !change && (
          <button className="text-brand underline" onClick={() => setChange(true)}>{t("Change", "Изменить")}</button>
        )}
        {s.msg && <span className="text-emerald-700">{s.msg}</span>}
      </div>
      <p className="text-sm text-slate-600">
        {t("Your EGE / IELTS bot results come to the platform by this Telegram account, and you can sign in with it.",
          "По этому Telegram на платформу попадают ваши результаты из ботов ЕГЭ и IELTS, и через него можно входить.")}
      </p>
      {bot && (!me.telegram_id || change) ? (
        <div className="space-y-2">
          <TelegramButtons bots={bots} onAuth={link} linking />
          {change && (
            <button className="text-sm text-slate-500 underline" onClick={() => setChange(false)}>{t("Cancel", "Отмена")}</button>
          )}
        </div>
      ) : (
        !me.telegram_id && (
          <p className="text-sm text-slate-500">
            {t("To link your Telegram, message your teacher.", "Чтобы привязать Telegram, напишите учителю.")}
          </p>
        )
      )}
      <ErrorLine text={s.error} />
    </section>
  );
}

/** /profile for students: how they sign in — e-mail, password, Telegram. */
export function StudentProfile({ me }: { me: Me }) {
  const t = useT();
  return (
    <div className="mx-auto max-w-xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">{me.full_name}</h1>
        <p className="text-sm text-slate-500">{t("Profile", "Профиль")}</p>
      </div>
      <Card title={t("How you sign in", "Как вы входите")}>
        <div className="space-y-6">
          <EmailBlock me={me} />
          <PasswordBlock me={me} />
          <TelegramBlock me={me} />
        </div>
      </Card>
    </div>
  );
}

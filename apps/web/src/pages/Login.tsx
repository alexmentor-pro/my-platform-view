import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, ApiError, errorText, type Me } from "../lib/api";
import { useLoginOptions } from "../lib/auth";
import { LegalLinks } from "../lib/legal";
import { Brand, Button, Card, ErrorLine, Field } from "../lib/ui";
import { LangSwitch, useT } from "../lib/i18n";
import { SnowButton } from "../lib/snow";
import { TextSizeButton } from "../lib/textSize";
import { TelegramButtons, type TelegramUser } from "./SignIn";

type Mode = "password" | "reset" | "link";

/** E-mail + password: one form for students and teachers. The names and autocomplete values
 *  let the browser offer to save the login and fill it in next time. */
function PasswordForm({ onMode, email, setEmail }: { onMode: (m: Mode) => void; email: string; setEmail: (v: string) => void }) {
  const t = useT();
  const qc = useQueryClient();
  const opts = useLoginOptions();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const me = await api<Me>("/auth/login", { method: "POST", json: { email, password, code: code || null } });
      qc.setQueryData(["me"], me);
    } catch (err) {
      if (err instanceof ApiError && err.detail === "otp_required") setNeedCode(true);
      else setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} method="post" action="/" className="space-y-4">
      <Field label="E-mail" type="email" name="email" id="email" autoComplete="username" required value={email}
        onChange={(e) => setEmail(e.target.value)} />
      <Field label={t("Password", "Пароль")} type="password" name="password" id="password" autoComplete="current-password" required
        value={password} onChange={(e) => setPassword(e.target.value)} />
      {needCode && (
        <Field label={t("Code from your authenticator app", "Код из приложения-аутентификатора")} name="otp" inputMode="numeric"
          autoComplete="one-time-code" required autoFocus maxLength={8} value={code} onChange={(e) => setCode(e.target.value)} />
      )}
      <ErrorLine text={error} />
      <Button type="submit" disabled={busy} className="w-full">
        {busy ? t("Signing in…", "Входим…") : t("Sign in", "Войти")}
      </Button>
      <div className="flex flex-wrap justify-between gap-2 text-sm">
        <button type="button" className="text-brand underline" onClick={() => onMode("reset")}>
          {t("Forgot your password?", "Забыли пароль?")}
        </button>
        {opts?.email_login && (
          <button type="button" className="text-slate-600 underline" onClick={() => onMode("link")}>
            {t("No password yet?", "Ещё нет пароля?")}
          </button>
        )}
      </div>
    </form>
  );
}

/** A one-time link to the e-mail and to the student's bot: to sign in, or to choose a new password. */
function LinkForm({ reset, onMode, email, setEmail }: { reset: boolean; onMode: (m: Mode) => void; email: string; setEmail: (v: string) => void }) {
  const t = useT();
  const opts = useLoginOptions();
  const [sent, setSent] = useState(false);
  const [devLink, setDevLink] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const back = (
    <button type="button" className="text-sm text-brand underline" onClick={() => onMode("password")}>
      {t("← Back to sign-in", "← Назад ко входу")}
    </button>
  );

  if (opts === undefined) return <p className="text-sm text-slate-500">{t("Loading…", "Загрузка…")}</p>;
  if (!opts.email_login)
    // no mail service and no bots on this server: the teacher sends a new invite link
    return (
      <div className="space-y-3 text-sm">
        <p>
          {t("Message your teacher: they will send you a new personal link. Open it, enter the same e-mail and choose a new password — you will get back to your account with all your work.",
            "Напишите учителю — он пришлёт новую личную ссылку. Откройте её, укажите тот же e-mail и придумайте новый пароль — вы вернётесь в свой кабинет со всеми заданиями.")}
        </p>
        {back}
      </div>
    );

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ sent: boolean; dev_link: string | null }>("/auth/email-link", {
        method: "POST",
        json: { email, reset },
      });
      setSent(true);
      setDevLink(r.dev_link);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const where = opts.bot
    ? opts.mail
      ? t("to Telegram (the EGE or IELTS bot you study with) and by e-mail", "в Telegram (в бот ЕГЭ или IELTS, где вы занимаетесь) и на почту")
      : t("to Telegram, to the EGE or IELTS bot you study with", "в Telegram, в бот ЕГЭ или IELTS, где вы занимаетесь")
    : t("by e-mail", "на почту");

  if (sent)
    return (
      <div className="space-y-3 text-sm">
        <p>
          {reset
            ? t(<>If <b>{email}</b> is registered, a link to choose a new password will come {where}, usually within a minute. It works once.</>,
              <>Если <b>{email}</b> зарегистрирован, ссылка для нового пароля придёт {where}, обычно в течение минуты. Она сработает один раз.</>)
            : t(<>If <b>{email}</b> is registered, a sign-in link will come {where}, usually within a minute. It works once.</>,
              <>Если <b>{email}</b> зарегистрирован, ссылка для входа придёт {where}, обычно в течение минуты. Она сработает один раз.</>)}
        </p>
        <p className="text-slate-500">
          {t("Nothing came? Check spam or try again in a minute. Or message your teacher.",
            "Не пришло? Проверьте «Спам» или попробуйте через минуту. Или напишите учителю.")}
        </p>
        {devLink && (
          <p className="rounded-lg bg-amber-50 p-3 text-amber-800">
            {t("Dev mode, e-mail is not set up:", "Режим разработки, почта не настроена:")}{" "}
            <a className="underline" href={devLink.replace(/^https?:\/\/[^/]+/, "")}>{t("open the link", "открыть ссылку")}</a>
          </p>
        )}
        {back}
      </div>
    );

  return (
    <form onSubmit={submit} className="space-y-4">
      <p className="text-sm">
        {reset
          ? t(<>Enter your e-mail: we will send a link {where} to choose a new password.</>,
            <>Укажите e-mail: пришлём ссылку {where}, по ней вы зададите новый пароль.</>)
          : t(<>Enter your e-mail: we will send a sign-in link {where}. After signing in, set a password in “Profile”.</>,
            <>Укажите e-mail: пришлём ссылку для входа {where}. После входа задайте пароль в «Профиле».</>)}
      </p>
      <Field label="E-mail" type="email" name="email" autoComplete="username" required value={email}
        onChange={(e) => setEmail(e.target.value)} />
      <ErrorLine text={error} />
      <Button type="submit" disabled={busy} className="w-full">
        {busy ? t("Sending…", "Отправляем…") : reset ? t("Send the link", "Прислать ссылку") : t("Send me a sign-in link", "Прислать ссылку для входа")}
      </Button>
      {back}
    </form>
  );
}

/** «Войти через Telegram»: the ЕГЭ / IELTS bots' Login Widgets when set up (docs/telegram-login.md),
 *  otherwise how to come in through the button in the EGE / IELTS bot. */
function TelegramOption() {
  const t = useT();
  const qc = useQueryClient();
  const opts = useLoginOptions();
  const [error, setError] = useState<string | null>(null);
  const [hint, setHint] = useState(false);
  const bots = opts?.telegram_widgets ?? [];
  if (!bots.length && !opts?.telegram_link) return null;

  async function auth(bot: string, u: TelegramUser) {
    setError(null);
    try {
      qc.setQueryData(["me"], await api<Me>(`/auth/telegram/widget/${bot}`, { method: "POST", json: u }));
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3 text-xs uppercase tracking-wide text-slate-400">
        <span className="h-px flex-1 bg-slate-200" />{t("or", "или")}<span className="h-px flex-1 bg-slate-200" />
      </div>
      {bots.length ? (
        <TelegramButtons bots={bots} onAuth={auth} />
      ) : (
        <Button type="button" variant="outline" className="w-full" onClick={() => setHint(!hint)}>
          {t("Sign in with Telegram", "Войти через Telegram")}
        </Button>
      )}
      {hint && (
        <p className="text-sm text-slate-600">
          {t(<>Open the EGE or IELTS bot you study with and tap <b>«🎓 Открыть платформу»</b> (<b>«🎓 Open Platform»</b>).
            The bot sends a button that opens the platform already signed in.</>,
          <>Откройте бот ЕГЭ или IELTS, где вы занимаетесь, и нажмите <b>«🎓 Открыть платформу»</b> (<b>«🎓 Open Platform»</b>).
            Бот пришлёт кнопку, которая откроет платформу уже с входом.</>)}
        </p>
      )}
      <ErrorLine text={error} />
    </div>
  );
}

export default function Login() {
  const t = useT();
  const [mode, setMode] = useState<Mode>("password");
  const [email, setEmail] = useState("");
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <div className="fixed right-4 top-4 flex items-center gap-2">
        <SnowButton />
        <TextSizeButton />
        <LangSwitch />
      </div>
      <div className="w-full max-w-sm">
        <h1 className="flex justify-center" aria-label="AlexMentor"><Brand size="lg" /></h1>
        <p className="mb-6 mt-2 text-center text-sm text-slate-500">
          {mode === "reset" ? t("New password", "Новый пароль") : t("Sign in to your account", "Вход в личный кабинет")}
        </p>
        <Card>
          <div className="space-y-4">
            {mode === "password" ? (
              <PasswordForm onMode={setMode} email={email} setEmail={setEmail} />
            ) : (
              <LinkForm key={mode} reset={mode === "reset"} onMode={setMode} email={email} setEmail={setEmail} />
            )}
            {mode === "password" && <TelegramOption />}
          </div>
        </Card>
        <p className="mt-4 text-center text-sm text-slate-600">
          {t("First time? Open the personal invite link from your teacher.", "Первый раз? Откройте личную ссылку-приглашение от учителя.")}
        </p>
        <p className="mt-2 text-center text-sm">
          <a href="/help" className="text-brand underline">{t("How to sign in and how it all works", "Как войти и как всё устроено")}</a>
        </p>
        <LegalLinks className="mt-6" />
      </div>
    </div>
  );
}

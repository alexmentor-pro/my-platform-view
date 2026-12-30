import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, errorText, type Me } from "../lib/api";
import { Button, Card, ErrorLine, Field } from "../lib/ui";
import { LangSwitch, trTable, useT } from "../lib/i18n";

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <LangSwitch className="fixed right-4 top-4" />
      <div className="w-full max-w-sm">{children}</div>
    </div>
  );
}

/** /invite/:token — first visit: the student confirms an e-mail and is signed in. */
export function InvitePage() {
  const t = useT();
  const { token = "" } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const info = useQuery({
    queryKey: ["invite", token],
    queryFn: () => api<{ full_name: string; email: string | null; kind: "student" | "teacher" }>(`/auth/invite/${token}`),
    retry: false,
  });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const teacher = info.data?.kind === "teacher";

  useEffect(() => {
    if (info.data?.email) setEmail(info.data.email);
  }, [info.data]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (password !== password2) {
      setError(t("The passwords don't match", "Пароли не совпадают"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const me = teacher
        ? await api<Me>("/auth/teacher-invite/accept", { method: "POST", json: { token, password } })
        : await api<Me>("/auth/invite/accept", { method: "POST", json: { token, email, password } });
      qc.setQueryData(["me"], me);
      nav("/", { replace: true });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Centered>
      <h1 className="mb-6 text-center text-2xl font-semibold">{t("Welcome!", "Добро пожаловать!")}</h1>
      <Card>
        {info.isLoading ? (
          <p className="text-sm text-slate-500">{t("Checking the link…", "Проверяем ссылку…")}</p>
        ) : info.isError ? (
          <div className="space-y-3 text-sm">
            <ErrorLine text={errorText(info.error)} />
            <a href="/" className="text-brand underline">{t("Go to the sign-in page", "На страницу входа")}</a>
          </div>
        ) : teacher ? (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm">
              {t(<>{info.data?.full_name}, choose a password. Your login is <b>{info.data?.email}</b>. After you sign
                in, turn on two-factor protection in “Profile”.</>,
              <>{info.data?.full_name}, придумайте пароль для входа. Логин — <b>{info.data?.email}</b>. После входа
                включите двухфакторную защиту в разделе «Профиль».</>)}
            </p>
            <input type="email" name="username" autoComplete="username" value={info.data?.email ?? ""} readOnly hidden />
            <Field label={t("Password (10 characters or more)", "Пароль (от 10 символов)")} type="password" autoComplete="new-password" minLength={10} required
              value={password} onChange={(e) => setPassword(e.target.value)} />
            <Field label={t("Password again", "Пароль ещё раз")} type="password" autoComplete="new-password" minLength={10} required
              value={password2} onChange={(e) => setPassword2(e.target.value)} />
            <ErrorLine text={error} />
            <Button type="submit" disabled={busy} className="w-full">
              {busy ? t("Saving…", "Сохраняем…") : t("Save the password and sign in", "Сохранить пароль и войти")}
            </Button>
          </form>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm">
              {t(<>{info.data?.full_name}, enter your e-mail and choose a password. Next time sign in with them on the
                sign-in page — your browser can remember them, so you won't need links or the bot.</>,
              <>{info.data?.full_name}, укажите e-mail и придумайте пароль. В следующий раз входите с ними на странице
                входа — браузер может их запомнить, и ссылки или бот не понадобятся.</>)}
            </p>
            <Field label="E-mail" type="email" name="email" autoComplete="username" required value={email}
              onChange={(e) => setEmail(e.target.value)} />
            <Field label={t("Password (8 characters or more)", "Пароль (от 8 символов)")} type="password" name="new-password"
              autoComplete="new-password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} />
            <Field label={t("Password again", "Пароль ещё раз")} type="password" name="new-password-again"
              autoComplete="new-password" minLength={8} required value={password2} onChange={(e) => setPassword2(e.target.value)} />
            <ErrorLine text={error} />
            <Button type="submit" disabled={busy} className="w-full">
              {busy ? t("Signing in…", "Входим…") : t("Sign in to the platform", "Войти на платформу")}
            </Button>
          </form>
        )}
      </Card>
    </Centered>
  );
}

/** /login/link/:token — a link from the e-mail or the bot: signs in, or (a «Забыли пароль?» link)
 *  asks for a new password first. The link is used up only by the POST, not by opening the page. */
export function EmailLinkPage() {
  const t = useT();
  const { token = "" } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [code, setCode] = useState(""); // a teacher's two-factor code
  const [busy, setBusy] = useState(false);
  const started = useRef(false); // StrictMode runs effects twice in dev; the link works once
  const info = useQuery({
    queryKey: ["email-link", token],
    queryFn: () => api<{ kind: "email" | "reset"; full_name: string; email: string | null; min_password: number; needs_code: boolean }>(
      `/auth/email-link/${token}`),
    retry: false,
  });

  async function consume(pw?: string) {
    setBusy(true);
    setError(null);
    try {
      const me = await api<Me>("/auth/email-link/consume", { method: "POST", json: { token, password: pw ?? null, code: code || null } });
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" }); // nothing of a previous user
      qc.setQueryData(["me"], me);
      nav("/", { replace: true });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (info.data?.kind !== "email" || started.current) return;
    started.current = true;
    consume();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [info.data]);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (password !== password2) return setError(t("The passwords don't match", "Пароли не совпадают"));
    consume(password);
  }

  const min = info.data?.min_password ?? 8; // 10 for teachers
  const failed = info.isError ? errorText(info.error) : info.data?.kind === "email" ? error : null;
  return (
    <Centered>
      <Card>
        {failed ? (
          <div className="space-y-3 text-sm">
            <ErrorLine text={failed} />
            <a href="/" className="text-brand underline">{t("Go to the sign-in page", "На страницу входа")}</a>
          </div>
        ) : info.data?.kind === "reset" ? (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm">
              {t(<>{info.data.full_name}, choose a new password. After that you are signed in, and other devices are signed out.</>,
                <>{info.data.full_name}, придумайте новый пароль. После этого вы войдёте, а на других устройствах выход произойдёт сам.</>)}
            </p>
            <input type="email" name="username" autoComplete="username" value={info.data.email ?? ""} readOnly hidden />
            <Field label={t(`New password (${min} characters or more)`, `Новый пароль (от ${min} символов)`)} type="password" name="new-password"
              autoComplete="new-password" minLength={min} required autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
            <Field label={t("New password again", "Новый пароль ещё раз")} type="password" name="new-password-again"
              autoComplete="new-password" minLength={min} required value={password2} onChange={(e) => setPassword2(e.target.value)} />
            {info.data.needs_code && (
              <Field label={t("Code from your authenticator app", "Код из приложения-аутентификатора")} name="otp" inputMode="numeric"
                autoComplete="one-time-code" required maxLength={8} value={code} onChange={(e) => setCode(e.target.value)} />
            )}
            <ErrorLine text={error} />
            <Button type="submit" disabled={busy} className="w-full">
              {busy ? t("Saving…", "Сохраняем…") : t("Save and sign in", "Сохранить и войти")}
            </Button>
          </form>
        ) : (
          <p className="text-sm text-slate-500">{t("Signing in…", "Входим…")}</p>
        )}
      </Card>
    </Centered>
  );
}

const tgErrors: Record<string, string> = trTable({
  link_expired: ["The link is out of date: it works for 10 minutes.", "Ссылка устарела: она работает 10 минут."],
  link_used: ["This link has already been used.", "Эта ссылка уже использована."],
  link_invalid: ["The link is broken.", "Ссылка повреждена."],
  account_disabled: ["Your account is switched off. Message your teacher.", "Ваш аккаунт отключён. Напишите преподавателю."],
  telegram_link_off: ["Signing in through the bot isn't on yet.", "Вход через бота пока не включён."],
});

/** /tg/:token — «🎓 Открыть платформу» in the ЕГЭ / IELTS bot (docs/bot-platform-button.md).
 *  The token is used up by this POST, not by opening the page: Telegram's link preview cannot spend it.
 *  Works with someone else signed in on this device: the session switches to the bot's student. */
export function TelegramLinkPage() {
  const t = useT();
  const { token = "" } = useParams();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false); // StrictMode runs effects twice in dev; the link works once

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api<Me>("/auth/telegram/link", { method: "POST", json: { token } })
      .then((me) => {
        qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" }); // nothing of a previous user
        qc.setQueryData(["me"], me);
        nav("/", { replace: true });
      })
      .catch((e) => {
        const code = e instanceof ApiError && typeof e.detail === "string" ? e.detail : "";
        setError(tgErrors[code] ?? errorText(e));
      });
  }, [token, qc, nav]);

  return (
    <Centered>
      <Card>
        {error ? (
          <div className="space-y-3 text-sm">
            <ErrorLine text={error} />
            <p className="text-slate-600">
              {t("Tap «🎓 Открыть платформу» in the bot again — it will send you a new link.",
                "Нажмите «🎓 Открыть платформу» в боте ещё раз — он пришлёт новую ссылку.")}
            </p>
            <a href="/" className="text-brand underline">{t("Go to the sign-in page", "На страницу входа")}</a>
          </div>
        ) : (
          <p className="text-sm text-slate-500">{t("Signing in through Telegram…", "Входим через Telegram…")}</p>
        )}
      </Card>
    </Centered>
  );
}

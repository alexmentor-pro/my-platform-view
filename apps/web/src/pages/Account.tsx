import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, errorText, type Me } from "../lib/api";
import { useMe } from "../lib/auth";
import { CopyButton } from "../lib/copy";
import { actBtn, Avatar, Button, Card, ErrorLine, Field } from "../lib/ui";
import { useT } from "../lib/i18n";
import { AboutEditor } from "./About";

/** The photo the teacher's students see next to "Ваш учитель" (design 06.12.2026). */
function PhotoCard({ me }: { me: Me }) {
  const t = useT();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run(p: Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await p;
      await qc.invalidateQueries({ queryKey: ["me"] });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  const pick = (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    run(api("/auth/avatar", { method: "POST", body: fd }));
  };
  return (
    <Card title={t("Photo for students", "Фото для учеников")}>
      <div className="flex items-center gap-4">
        <Avatar name={me.full_name} url={me.avatar_url} size={72} />
        <div className="space-y-2 text-sm">
          <p className="text-slate-600">{t("Your students see it on their home page next to “Your teacher”.", "Ваши ученики видят его на главной рядом со словами «Ваш учитель».")}</p>
          <div className="flex items-center gap-3">
            <label className={`cursor-pointer rounded-lg border border-brand px-3 py-1.5 font-medium text-brand hover:bg-brand/5 ${busy ? "opacity-50" : ""}`}>
              {busy ? t("Uploading…", "Загружаем…") : me.avatar_url ? t("Replace", "Заменить") : t("Upload a photo", "Загрузить фото")}
              <input type="file" accept="image/jpeg,image/png,image/webp" className="hidden" disabled={busy}
                onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
            </label>
            {me.avatar_url && (
              <button className={actBtn("danger")} disabled={busy}
                onClick={() => run(api("/auth/avatar", { method: "DELETE" }))}>
                {t("Remove", "Убрать")}
              </button>
            )}
          </div>
          <p className="text-xs text-slate-500">{t("JPG, PNG or WebP, up to 3 MB. Square works best, with the face in the middle.", "JPG, PNG или WebP, до 3 МБ. Лучше квадратное, лицо по центру.")}</p>
          <ErrorLine text={error} />
        </div>
      </div>
    </Card>
  );
}

function PasswordCard() {
  const t = useT();
  const [form, setForm] = useState({ old_password: "", new_password: "", again: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    if (form.new_password !== form.again) return setError(t("The passwords don't match", "Пароли не совпадают"));
    try {
      await api("/auth/password", { method: "POST", json: { old_password: form.old_password, new_password: form.new_password } });
      setError(null);
      setMsg(t("Password changed. You will need to sign in again on other devices.", "Пароль изменён. На других устройствах нужно войти заново."));
      setForm({ old_password: "", new_password: "", again: "" });
    } catch (err) {
      setError(errorText(err));
    }
  }
  return (
    <Card title={t("Password", "Пароль")}>
      <form onSubmit={submit} className="space-y-3">
        <Field label={t("Current password", "Текущий пароль")} type="password" autoComplete="current-password" required value={form.old_password}
          onChange={(e) => setForm({ ...form, old_password: e.target.value })} />
        <Field label={t("New password (10 characters or more)", "Новый пароль (от 10 символов)")} type="password" autoComplete="new-password" minLength={10} required
          value={form.new_password} onChange={(e) => setForm({ ...form, new_password: e.target.value })} />
        <Field label={t("New password again", "Новый пароль ещё раз")} type="password" autoComplete="new-password" minLength={10} required
          value={form.again} onChange={(e) => setForm({ ...form, again: e.target.value })} />
        <ErrorLine text={error} />
        {msg && <p className="text-sm text-emerald-700">{msg}</p>}
        <Button type="submit">{t("Change password", "Сменить пароль")}</Button>
      </form>
    </Card>
  );
}

function TwoFactorCard({ me }: { me: Me }) {
  const t = useT();
  const qc = useQueryClient();
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<Me | void>) => {
    try {
      const r = await fn();
      if (r) qc.setQueryData(["me"], r);
      setError(null);
      setCode("");
      setPassword("");
    } catch (err) {
      setError(errorText(err));
    }
  };

  if (me.totp_enabled)
    return (
      <Card title={t("Two-factor protection", "Двухфакторная защита")}>
        <p className="mb-3 text-sm text-emerald-700">{t("On: signing in needs a code from the app.", "Включена: при входе нужен код из приложения.")}</p>
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault();
          run(() => api<Me>("/auth/2fa/disable", { method: "POST", json: { password, code } }));
        }}>
          <p className="text-sm text-slate-600">{t("To turn it off, enter your password and the current code.", "Чтобы отключить, введите пароль и текущий код.")}</p>
          <Field label={t("Password", "Пароль")} type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          <Field label={t("Code", "Код")} inputMode="numeric" required value={code} onChange={(e) => setCode(e.target.value)} />
          <ErrorLine text={error} />
          <Button type="submit" className="bg-slate-600">{t("Turn off", "Отключить")}</Button>
        </form>
      </Card>
    );

  return (
    <Card title={t("Two-factor protection", "Двухфакторная защита")}>
      {!setup ? (
        <div className="space-y-3 text-sm">
          <p>
            {t("Besides the password, signing in will need a six-digit code from an app on your phone (Google Authenticator, Yandex Key, 1Password and so on). Then nobody can open your account even if the password leaks.",
              "Кроме пароля при входе будет нужен шестизначный код из приложения на телефоне (Google Authenticator, Яндекс Ключ, 1Password и т.п.). Так аккаунт не откроют, даже если пароль утечёт.")}
          </p>
          <ErrorLine text={error} />
          <Button onClick={() => run(async () => setSetup(await api("/auth/2fa/setup", { method: "POST" })))}>
            {t("Turn on", "Включить")}
          </Button>
        </div>
      ) : (
        <form className="space-y-3 text-sm" onSubmit={(e) => {
          e.preventDefault();
          run(() => api<Me>("/auth/2fa/enable", { method: "POST", json: { code } }));
        }}>
          <p>{t("1. In the authenticator app, add an account “with a key” and enter this key:", "1. В приложении-аутентификаторе добавьте аккаунт «по ключу» и введите ключ:")}</p>
          <div className="flex items-center gap-2">
            <code className="rounded bg-slate-100 px-2 py-1 font-mono text-sm tracking-wider">
              {setup.secret.match(/.{1,4}/g)?.join(" ")}
            </code>
            <CopyButton text={setup.secret} />
          </div>
          <p className="text-slate-500">
            {t(<>On a phone you can just open <a className="text-brand underline" href={setup.uri}>this link</a> — it adds
              the account to the app.</>,
            <>На телефоне можно просто открыть <a className="text-brand underline" href={setup.uri}>эту ссылку</a> — она
              добавит аккаунт в приложение.</>)}
          </p>
          <p>{t("2. Enter the code the app shows:", "2. Введите код, который показало приложение:")}</p>
          <Field label={t("Code", "Код")} inputMode="numeric" autoComplete="one-time-code" required autoFocus value={code}
            onChange={(e) => setCode(e.target.value)} />
          <ErrorLine text={error} />
          <Button type="submit">{t("Confirm and turn on", "Подтвердить и включить")}</Button>
        </form>
      )}
    </Card>
  );
}

export default function Account() {
  const { data: me } = useMe();
  if (!me) return null;
  return (
    <div className="grid max-w-4xl gap-6 md:grid-cols-2">
      <div className="md:col-span-2">
        <h1 className="text-xl font-semibold">{me.full_name}</h1>
        <p className="text-sm text-slate-500">{me.email}</p>
      </div>
      <div className="md:col-span-2"><PhotoCard me={me} /></div>
      <div className="md:col-span-2"><AboutEditor meId={me.id} /></div>
      <PasswordCard />
      <TwoFactorCard me={me} />
    </div>
  );
}

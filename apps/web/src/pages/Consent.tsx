import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import { api, ApiError, errorText } from "../lib/api";
import { LegalLinks, LegalText, useLegalDoc } from "../lib/legal";
import { Button, ErrorLine, Field } from "../lib/ui";
import { useT } from "../lib/i18n";

/** The edition changed while the page was open: show the new text and ask to read it. */
function editionChanged(e: unknown): boolean {
  return e instanceof ApiError && e.detail === "legal_edition_changed";
}

/** The student's own consent: shown once before the cabinet (and again after a new edition).
 *  The heading and the explanation follow the interface language; the consent itself, the tick and the
 *  button stay Russian (a legal document). The parent's page below is all Russian. */
export function StudentConsent({ renewal = false }: { renewal?: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const doc = useLegalDoc("consent");
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const give = useMutation({
    mutationFn: () =>
      api("/my/consent", { method: "POST", json: { accept: true, version: doc.edition?.version } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["my-consent"] }),
    onError: (e) => {
      setError(errorText(e));
      if (editionChanged(e)) {
        setChecked(false);
        doc.refetch();
      }
    },
  });
  return (
    <div className="mx-auto max-w-2xl space-y-4 rounded-xl border border-slate-200 bg-white p-5">
      <h1 className="text-lg font-semibold">{renewal ? t("The consent to data processing has been updated", "Обновлено согласие на обработку данных") : t("Before you start", "Перед началом занятий")}</h1>
      {renewal ? (
        <p className="text-sm text-slate-600">
          {t("We have updated the consent to personal data processing. Read the new version and confirm it to go on with your lessons.",
            "Мы обновили текст согласия на обработку персональных данных. Прочитайте новую редакцию и подтвердите её, чтобы продолжить занятия.")}
        </p>
      ) : (
        <p className="text-sm text-slate-600">
          {t("The platform keeps your answers and written work and checks them, with the help of AI too. For this we need your consent to personal data processing. If you are under 18, your teacher will also ask a parent for consent.",
            "Платформа хранит ваши ответы и работы и проверяет их, в том числе с помощью искусственного интеллекта. Для этого нужно ваше согласие на обработку персональных данных. Если вам нет 18 лет, учитель также попросит согласие у родителя.")}
        </p>
      )}
      {t(<p className="text-sm text-slate-600">The consent is a legal document, so it is in Russian.</p>, null)}
      <div className="max-h-80 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm">
        {doc.edition ? <LegalText text={doc.edition.text} version={doc.edition.version} /> : t("Loading…", "Загрузка…")}
      </div>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
        <span>
          Я ознакомился(ась) с{" "}
          <a href="/legal/privacy" target="_blank" rel="noreferrer" className="text-brand underline">Политикой обработки персональных данных</a>{" "}
          и даю согласие на обработку моих персональных данных на условиях, изложенных выше.
        </span>
      </label>
      <ErrorLine text={error} />
      <Button disabled={!checked || !doc.edition || give.isPending} onClick={() => give.mutate()}>
        Согласен(на), продолжить
      </Button>
      <LegalLinks className="!justify-start" />
    </div>
  );
}

/** Public page /parent/:token — a parent of a minor gives consent without an account. */
export function ParentConsentPage() {
  const { token = "" } = useParams();
  const doc = useLegalDoc("parent-consent");
  const info = useQuery({
    queryKey: ["parent-consent", token],
    queryFn: () => api<{ student_name: string; version: string }>(`/parent-consent/${token}`),
    retry: false,
  });
  const [name, setName] = useState("");
  const [accept, setAccept] = useState(false);
  const [recording, setRecording] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const send = useMutation({
    mutationFn: () =>
      api(`/parent-consent/${token}`, {
        method: "POST",
        json: { parent_name: name, accept, recording, version: doc.edition?.version },
      }),
    onSuccess: () => setDone(true),
    onError: (e) => {
      setError(errorText(e));
      if (editionChanged(e)) {
        setAccept(false);
        doc.refetch();
      }
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    send.mutate();
  };

  return (
    <main className="mx-auto max-w-2xl px-4 py-8">
      <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5">
        <h1 className="text-lg font-semibold">Согласие родителя</h1>
        {done ? (
          <p className="text-sm text-emerald-700">
            Спасибо! Согласие сохранено. Эту страницу можно закрыть.
          </p>
        ) : info.isLoading ? (
          <p className="text-sm text-slate-500">Загрузка…</p>
        ) : info.isError ? (
          <p className="text-sm text-red-600">
            {(info.error as { detail?: unknown })?.detail === "link_used"
              ? "Согласие по этой ссылке уже дано. Если нужно что-то изменить, напишите учителю."
              : "Ссылка недействительна или устарела. Попросите учителя прислать новую."}
          </p>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm text-slate-600">
              Ученик: <b>{info.data?.student_name}</b>. Прочитайте согласие и подтвердите его, если вы родитель или другой
              законный представитель.
            </p>
            <div className="max-h-96 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm">
              {doc.edition ? <LegalText text={doc.edition.text} version={doc.edition.version} /> : "Загрузка…"}
            </div>
            <Field label="Ваши фамилия, имя и отчество" required minLength={5} value={name}
              onChange={(e) => setName(e.target.value)} />
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={accept} onChange={(e) => setAccept(e.target.checked)} />
              <span>
                Я законный представитель ученика, ознакомился(ась) с{" "}
                <a href="/legal/privacy" target="_blank" rel="noreferrer" className="text-brand underline">Политикой обработки персональных данных</a>{" "}
                и даю согласие на обработку персональных данных на условиях, изложенных выше.
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={recording} onChange={(e) => setRecording(e.target.checked)} />
              <span>
                Согласен(на) на запись занятий и составление по ней конспекта (пункт 5). Без этой отметки занятия не
                записываются.
              </span>
            </label>
            <ErrorLine text={error} />
            <Button type="submit" disabled={!accept || name.trim().length < 5 || !doc.edition || send.isPending}>
              Подтвердить
            </Button>
          </form>
        )}
      </div>
      <LegalLinks className="mt-4" />
    </main>
  );
}

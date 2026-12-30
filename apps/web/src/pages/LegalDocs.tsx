import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { fmtDate, fmtDateTime } from "../lib/access";
import { api, errorText } from "../lib/api";
import { editionDate, isLegalDoc, LEGAL_TITLES, LegalText, type LegalDocKey, type LegalEdition } from "../lib/legal";
import { actBtn, Button, Card, Empty, ErrorLine } from "../lib/ui";
import { tr, useT } from "../lib/i18n";

/** Master: the texts of the offer, the policy and the consents, edited on the site (README 10.3).
 *  Publishing makes a new edition dated today; earlier editions stay as they were. */

interface DocSummary {
  doc: LegalDocKey;
  title: string;
  version: string | null;
  published_at: string | null;
  editions: number;
  draft: boolean;
  consent_kind: "student" | "parent" | null;
}

interface EditionMeta {
  version: string;
  published_at: string;
  published_by: string;
  reconsent: boolean;
  current: boolean;
}

interface DocAdmin {
  doc: LegalDocKey;
  title: string;
  consent_kind: "student" | "parent" | null;
  consent_version: string | null;
  text: string;
  version: string | null;
  next_version: string;
  editions: EditionMeta[];
  draft: { text: string; updated_at: string } | null;
}

const norm = (s: string) => s.replace(/\r/g, "").trim();
/** An edition's date: "4 декабря 2026 г." in Russian, "04/12/2026" in English (the documents stay Russian). */
const edn = (v: string) => tr(`${fmtDate(v.slice(0, 10))}${v.includes(".") ? ` (${v.split(".")[1]})` : ""}`, editionDate(v));

export default function LegalDocs() {
  const t = useT();
  const [params, setParams] = useSearchParams();
  const doc: LegalDocKey = isLegalDoc(params.get("doc") ?? "") ? (params.get("doc") as LegalDocKey) : "offer";
  const [dirty, setDirty] = useState(false);
  const list = useQuery({ queryKey: ["legal-docs"], queryFn: () => api<DocSummary[]>("/legal-docs") });
  const docs = (Object.keys(LEGAL_TITLES) as LegalDocKey[]).map((k) => ({
    doc: k,
    title: LEGAL_TITLES[k],
    version: list.data?.find((x) => x.doc === k)?.version ?? null,
    draft: list.data?.find((x) => x.doc === k)?.draft ?? false,
  }));

  const open = (d: LegalDocKey) => {
    if (d === doc) return;
    if (dirty && !confirm(t("Unsaved edits will be lost. Go to another document?", "Несохранённые правки пропадут. Перейти к другому документу?"))) return;
    setDirty(false);
    setParams({ doc: d });
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">{t("Documents", "Документы")}</h1>
        <p className="mt-1 max-w-3xl text-sm text-slate-600">
          {t(<>The offer, the policy and the consents that students and parents see. An edit is saved as a draft; the{" "}
            <b>Publish a new version</b> button makes it current from today. Earlier versions stay in the history, and
            each consent remembers which version it was given to. The documents themselves are in Russian.</>,
          <>Оферта, политика и согласия, которые видят ученики и родители. Правка сохраняется как черновик; кнопка{" "}
            <b>Опубликовать новую редакцию</b> делает её действующей с сегодняшней датой. Прежние редакции остаются в
            истории, а каждое согласие помнит, к какой редакции оно дано.</>)}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {docs.map((s) => (
          <button key={s.doc} type="button" onClick={() => open(s.doc)}
            className={`rounded-lg border px-3 py-2 text-left text-sm ${s.doc === doc ? "border-brand bg-brand/5" : "border-slate-200 bg-white hover:bg-slate-50"}`}>
            <span className="block font-medium">{s.title}</span>
            <span className="block text-xs text-slate-500">
              {s.version ? t(`version of ${edn(s.version)}`, `ред. от ${edn(s.version)}`) : "…"}
              {s.draft && <span className="ml-2 rounded bg-amber-100 px-1.5 text-amber-800">{t("draft", "черновик")}</span>}
            </span>
          </button>
        ))}
      </div>
      <Editor key={doc} doc={doc} onDirty={setDirty} />
    </div>
  );
}

function Editor({ doc, onDirty }: { doc: LegalDocKey; onDirty: (d: boolean) => void }) {
  const t = useT();
  const qc = useQueryClient();
  const key = ["legal-doc-admin", doc];
  const q = useQuery({ queryKey: key, queryFn: () => api<DocAdmin>(`/legal-docs/${doc}`) });
  const [edited, setEdited] = useState<string | null>(null); // null: show the saved draft or the current text
  const [confirming, setConfirming] = useState(false);
  const [reconsent, setReconsent] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const d = q.data;
  const saved = d ? (d.draft?.text ?? d.text) : "";
  const text = edited ?? saved;
  const dirty = !!d && text !== saved;
  const changed = !!d && norm(text) !== norm(d.text) && norm(text) !== "";
  const isConsent = d?.consent_kind != null;

  useEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const refresh = (fresh?: DocAdmin) => {
    if (fresh) qc.setQueryData(key, fresh);
    else qc.invalidateQueries({ queryKey: key });
    qc.invalidateQueries({ queryKey: ["legal-docs"] });
    qc.invalidateQueries({ queryKey: ["legal", doc] });
  };
  const fail = (e: unknown) => {
    setError(errorText(e));
    setMsg(null);
  };

  const saveDraft = useMutation({
    mutationFn: () => api(`/legal-docs/${doc}/draft`, { method: "PUT", json: { text } }),
    onSuccess: () => {
      setEdited(null);
      setError(null);
      setMsg(t("Draft saved. The site still shows the current version.", "Черновик сохранён. На сайте пока действует прежняя редакция."));
      refresh();
    },
    onError: fail,
  });
  const dropDraft = useMutation({
    mutationFn: () => api(`/legal-docs/${doc}/draft`, { method: "DELETE" }),
    onSuccess: () => {
      setEdited(null);
      setError(null);
      setMsg(t("Draft deleted.", "Черновик удалён."));
      refresh();
    },
    onError: fail,
  });
  const publish = useMutation({
    mutationFn: () =>
      api<DocAdmin>(`/legal-docs/${doc}/publish`, {
        method: "POST",
        json: { text, reconsent: isConsent ? reconsent : null },
      }),
    onSuccess: (fresh) => {
      setEdited(null);
      setConfirming(false);
      setReconsent(null);
      setError(null);
      setMsg(
        t(`Published the version of ${edn(fresh.version ?? "")}.`, `Опубликована редакция от ${edn(fresh.version ?? "")}.`) +
          (fresh.editions[0]?.reconsent
            ? fresh.consent_kind === "student"
              ? t(" Students will confirm it at their next sign-in.", " Ученики подтвердят её при следующем входе.")
              : t(" Teachers will see that parents have no consent to the new version.", " Учителя увидят, что у родителей нет согласия к новой редакции.")
            : ""),
      );
      refresh(fresh);
    },
    onError: fail,
  });

  const takeEdition = async (version: string) => {
    if (dirty && !confirm(t("Replace the text in the editor with this version's text?", "Заменить текст в редакторе текстом этой редакции?"))) return;
    try {
      const ed = await api<LegalEdition>(`/legal/${doc}?version=${encodeURIComponent(version)}`);
      setEdited(ed.text);
      setMsg(t(`The editor has the text of the version of ${edn(version)}. Publish it to make it current.`, `В редакторе текст редакции от ${edn(version)}. Чтобы он стал действующим, опубликуйте его.`));
    } catch (e) {
      fail(e);
    }
  };

  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!d) return <ErrorLine text={errorText(q.error)} />;

  const handTypedEdition = /^\s*\**\s*Редакция от/im.test(text);
  const reasked = d.editions.findIndex((e) => e.version === d.consent_version);

  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title={t("Text", "Текст")}>
          <textarea value={text} onChange={(e) => { setEdited(e.target.value); setMsg(null); }} spellCheck
            className="h-[60vh] w-full resize-y rounded-lg border border-slate-300 p-3 font-mono text-[13px] leading-relaxed outline-none focus:border-brand focus:ring-2 focus:ring-brand/20" />
          <p className="mt-2 text-xs text-slate-500">
            {t(<>An empty line starts a new paragraph. Lines starting with “- ” make a list. <b>**bold**</b>, <i>_italic_</i>.
              Don't write the “Редакция от …” line: the date is added by itself when you publish.</>,
            <>Пустая строка — новый абзац. Строки, начинающиеся с «- », — список. <b>**жирный**</b>, <i>_курсив_</i>.
              Строку «Редакция от …» писать не нужно: дата ставится сама при публикации.</>)}
          </p>
          {handTypedEdition && (
            <p className="mt-2 rounded-lg bg-amber-50 p-2 text-xs text-amber-800">
              {t("The text has a “Редакция от …” line. Remove it, or the date will show twice.", "В тексте есть строка «Редакция от …». Уберите её — иначе дата будет показана дважды.")}
            </p>
          )}
          {d.draft && !dirty && (
            <p className="mt-2 text-xs text-amber-700">
              {t(`This is a draft from ${fmtDateTime(d.draft.updated_at, false)}. The site shows the version of ${d.version ? edn(d.version) : "—"}.`,
                `Это черновик от ${fmtDateTime(d.draft.updated_at, false)}. На сайте действует редакция от ${d.version ? edn(d.version) : "—"}.`)}
            </p>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button type="button" disabled={!dirty || saveDraft.isPending} onClick={() => saveDraft.mutate()}
              className="!bg-white !text-slate-700 border border-slate-300">
              {t("Save draft", "Сохранить черновик")}
            </Button>
            {d.draft ? (
              <button type="button" disabled={dropDraft.isPending}
                onClick={() => confirm(t("Delete the draft and go back to the current version's text?", "Удалить черновик и вернуть текст действующей редакции?")) && dropDraft.mutate()}
                className={actBtn("muted", "md")}>
                {t("Delete draft", "Удалить черновик")}
              </button>
            ) : (
              dirty && (
                <button type="button" onClick={() => setEdited(null)}
                  className={actBtn("muted", "md")}>
                  {t("Undo edits", "Отменить правки")}
                </button>
              )
            )}
            <Button type="button" className="ml-auto" disabled={!changed || publish.isPending}
              onClick={() => { setConfirming(true); setReconsent(null); setError(null); }}>
              {t("Publish a new version", "Опубликовать новую редакцию")}
            </Button>
          </div>
          {confirming && (
            <div className="mt-3 space-y-3 rounded-lg border border-brand/30 bg-brand/5 p-3 text-sm">
              <p>
                {t(<><b>New version of {edn(d.next_version)}.</b> Everyone on the site sees it at once; the previous version
                  stays in the history.</>,
                <><b>Новая редакция от {edn(d.next_version)}.</b> Её сразу увидят все на сайте; прежняя редакция
                  останется в истории.</>)}
                {!isConsent && t(" Students' and parents' consents don't change.", " Согласия учеников и родителей не меняются.")}
              </p>
              {isConsent && (
                <fieldset className="space-y-2">
                  <legend className="mb-1 font-medium">{t("Ask for consent again?", "Попросить согласие заново?")}</legend>
                  <label className="flex items-start gap-2">
                    <input type="radio" name="reconsent" className="mt-1" checked={reconsent === true}
                      onChange={() => setReconsent(true)} />
                    <span>
                      <b>{t("Yes", "Да")}</b> —{" "}
                      {d.consent_kind === "student"
                        ? t("every student confirms the new version at their next sign-in.", "каждый ученик подтвердит новую редакцию при следующем входе на платформу.")
                        : t("every student's parent consent becomes “none”: teachers will need to send parents new links.", "у всех учеников статус согласия родителя станет «нет»: учителям нужно будет отправить родителям новые ссылки.")}
                    </span>
                  </label>
                  <label className="flex items-start gap-2">
                    <input type="radio" name="reconsent" className="mt-1" checked={reconsent === false}
                      onChange={() => setReconsent(false)} />
                    <span>
                      {t(<><b>No</b> — the substance hasn't changed (a typo, company details): consents given earlier stay valid,
                        new ones are given to the new version.</>,
                      <><b>Нет</b> — суть не изменилась (опечатка, реквизиты): данные ранее согласия остаются в силе, новые
                        будут даваться к новой редакции.</>)}
                    </span>
                  </label>
                </fieldset>
              )}
              <div className="flex gap-2">
                <Button type="button" disabled={publish.isPending || (isConsent && reconsent === null)}
                  onClick={() => publish.mutate()}>
                  {t("Publish", "Опубликовать")}
                </Button>
                <button type="button" onClick={() => setConfirming(false)}
                  className={actBtn("muted", "md")}>
                  {t("Cancel", "Отмена")}
                </button>
              </div>
            </div>
          )}
          <ErrorLine text={error} />
          {msg && <p className="mt-2 text-sm text-emerald-700">{msg}</p>}
        </Card>
        <Card title={changed ? t("Preview of the new version", "Предпросмотр новой редакции") : t("How it looks on the site", "Как выглядит на сайте")}>
          <div className="h-[60vh] overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm">
            <LegalText text={text} version={changed ? d.next_version : (d.version ?? d.next_version)} />
          </div>
        </Card>
      </div>

      <Card title={t("Version history", "История редакций")}>
        {isConsent && d.consent_version && (
          <p className="mb-3 text-sm text-slate-600">
            {d.consent_kind === "student"
              ? t(`Students' consents are valid if given to the version of ${edn(d.consent_version)} or later.`,
                `Согласия учеников действуют, если даны к редакции от ${edn(d.consent_version)} или более поздней.`)
              : t(`Parents' consents are valid if given to the version of ${edn(d.consent_version)} or later.`,
                `Согласия родителей действуют, если даны к редакции от ${edn(d.consent_version)} или более поздней.`)}
          </p>
        )}
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-slate-500">
              <tr>
                <th className="pb-2 font-medium">{t("Version", "Редакция")}</th>
                <th className="pb-2 font-medium">{t("Published", "Опубликована")}</th>
                <th className="pb-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {d.editions.map((e, i) => (
                <tr key={e.version}>
                  <td className="py-2 pr-3">
                    {t("of", "от")} {edn(e.version)}
                    {e.current && <span className="ml-2 rounded bg-emerald-100 px-1.5 text-xs text-emerald-800">{t("current", "действующая")}</span>}
                    {isConsent && e.reconsent && (
                      <span className="ml-2 rounded bg-slate-100 px-1.5 text-xs text-slate-600">
                        {i === d.editions.length - 1 ? t("first", "первая") : t("consent again", "согласие заново")}
                      </span>
                    )}
                    {isConsent && reasked >= 0 && i > reasked && (
                      <span className="ml-2 text-xs text-slate-400">{t("consents to it are no longer valid", "согласия к ней больше не действуют")}</span>
                    )}
                  </td>
                  <td className="py-2 pr-3 text-slate-600">
                    {fmtDateTime(e.published_at, false)}
                    {e.published_by && <span className="text-slate-400"> · {e.published_by}</span>}
                  </td>
                  <td className="whitespace-nowrap py-2 text-right">
                    <a href={`/legal/${doc}?version=${encodeURIComponent(e.version)}`} target="_blank" rel="noreferrer"
                      className="text-brand underline">{t("Open", "Открыть")}</a>
                    {!e.current && (
                      <button type="button" onClick={() => takeEdition(e.version)}
                        className={`ml-3 ${actBtn("muted")}`}>{t("To the editor", "В редактор")}</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

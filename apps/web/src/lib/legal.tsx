import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";
import consent from "../legal/consent.md?raw";
import offer from "../legal/offer.md?raw";
import parentConsent from "../legal/parent-consent.md?raw";
import privacy from "../legal/privacy.md?raw";
import { api } from "./api";
import { RichText } from "./text";

/** Legal documents (README 10.3). The texts live on the server as editions the master publishes
 *  on the «Документы» page; every edition stays available as /legal/:doc?version=… */

export type LegalDocKey = "offer" | "privacy" | "consent" | "parent-consent";

export const LEGAL_TITLES: Record<LegalDocKey, string> = {
  offer: "Договор-оферта",
  privacy: "Политика обработки персональных данных",
  consent: "Согласие на обработку персональных данных",
  "parent-consent": "Согласие законного представителя",
};

export function isLegalDoc(doc: string): doc is LegalDocKey {
  return doc in LEGAL_TITLES;
}

/** Copies of the first edition bundled into the app: shown only when the server cannot be reached. */
const BUNDLED: Record<LegalDocKey, string> = { offer, privacy, consent, "parent-consent": parentConsent };
const BUNDLED_VERSION = "2026-12-04";

export interface LegalEdition {
  doc: string;
  title: string;
  version: string;
  text: string;
  published_at: string;
  current: boolean;
}

const MONTHS = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];

/** "2026-12-04" → "4 декабря 2026 г."; a second edition that day "2026-12-04.2" → "4 декабря 2026 г. (2)". */
export function editionDate(version: string): string {
  const [date, n] = version.split(".");
  const [y, m, d] = date.split("-").map(Number);
  if (!y || !m || !d) return version;
  return `${d} ${MONTHS[m - 1]} ${y} г.${n ? ` (${n})` : ""}`;
}

/** The edition line goes right after the heading (the first paragraph): it is never typed by hand. */
export function withEdition(text: string, version: string): string {
  const t = text.replace(/\r/g, "").trim();
  const line = `Редакция от ${editionDate(version)}`;
  const i = t.indexOf("\n\n");
  return i < 0 ? `${t}\n\n${line}` : `${t.slice(0, i)}\n\n${line}${t.slice(i)}`;
}

export function LegalText({ text, version }: { text: string; version: string }) {
  return <RichText text={withEdition(text, version)} />;
}

/** The current edition (or `version`) from the server. If the server cannot be reached, the current
 *  edition falls back to the bundled copy, labelled with its own edition date. */
export function useLegalDoc(doc: LegalDocKey, version?: string, enabled = true) {
  const q = useQuery({
    queryKey: ["legal", doc, version ?? ""],
    queryFn: () => api<LegalEdition>(`/legal/${doc}${version ? `?version=${encodeURIComponent(version)}` : ""}`),
    enabled,
    retry: 1,
    staleTime: 60_000,
  });
  const fallback = q.isError && !version;
  const edition: LegalEdition | undefined =
    q.data ??
    (fallback
      ? { doc, title: LEGAL_TITLES[doc], version: BUNDLED_VERSION, text: BUNDLED[doc], published_at: "", current: true }
      : undefined);
  return { edition, loading: q.isLoading, fallback, refetch: q.refetch };
}

/** Links shown under login forms and in the help page. */
export function LegalLinks({ className = "" }: { className?: string }) {
  const link = "underline hover:text-slate-700";
  return (
    <div className={`flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs text-slate-500 ${className}`}>
      <a href="/legal/offer" target="_blank" rel="noreferrer" className={link}>Договор-оферта</a>
      <a href="/legal/privacy" target="_blank" rel="noreferrer" className={link}>Политика обработки данных</a>
      <a href="/legal/consent" target="_blank" rel="noreferrer" className={link}>Согласие на обработку данных</a>
    </div>
  );
}

/** Public page: /legal/:doc (and ?version= for an earlier edition) — opens without signing in. */
export function LegalPage() {
  const { doc = "" } = useParams();
  const [params] = useSearchParams();
  const version = params.get("version") ?? undefined;
  const known = isLegalDoc(doc);
  const { edition, loading, fallback } = useLegalDoc(known ? doc : "offer", version, known);
  return (
    <main className="mx-auto max-w-3xl px-4 py-8">
      <div className="mb-4 flex flex-wrap gap-x-4 gap-y-1 text-sm">
        <Link to="/" className="text-slate-500 hover:text-slate-800">← На платформу</Link>
        {Object.entries(LEGAL_TITLES)
          .filter(([k]) => k !== doc || version)
          .map(([k, title]) => (
            <Link key={k} to={`/legal/${k}`} className="text-brand underline">{title}</Link>
          ))}
      </div>
      {edition && !edition.current && (
        <p className="mb-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-800">
          Это прежняя редакция документа.{" "}
          <Link to={`/legal/${doc}`} className="underline">Открыть действующую</Link>
        </p>
      )}
      <article className="rounded-xl border border-slate-200 bg-white p-6 text-sm">
        {!known ? (
          <p>Документ не найден.</p>
        ) : loading ? (
          <p className="text-slate-500">Загрузка…</p>
        ) : edition ? (
          <LegalText text={edition.text} version={edition.version} />
        ) : (
          <p>Такой редакции нет.</p>
        )}
      </article>
      {fallback && (
        <p className="mt-2 text-xs text-slate-400">Сервер недоступен: показана копия, сохранённая в приложении.</p>
      )}
    </main>
  );
}

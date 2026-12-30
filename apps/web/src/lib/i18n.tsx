import { createContext, useContext, useState, type ReactNode } from "react";

/** Interface language: English by default (students learn English), Russian on request.
 *  Texts sit next to the code as pairs: t("Save", "Сохранить") — English first.
 *  Not translated: legal documents and links to them, learning materials (course and lesson
 *  titles, task texts), AI feedback. The choice is kept in this browser only. */
export type Lang = "en" | "ru";

const KEY = "am.lang";

function stored(): Lang {
  try {
    return localStorage.getItem(KEY) === "ru" ? "ru" : "en";
  } catch {
    return "en"; // storage blocked (private mode, site data off)
  }
}

let current: Lang = stored();
if (typeof document !== "undefined") document.documentElement.lang = current;

/** t(en, ru) — works for plain strings and for JSX: t(<>Hi, <b>{name}</b></>, <>Привет, <b>{name}</b></>). */
export type T = <V>(en: V, ru: V) => V;
const pickEn: T = (en) => en;
const pickRu: T = (_en, ru) => ru;

/** The text in the current language, for code outside components (error messages, dates).
 *  In a component use useT(): the component then re-renders when the language changes. */
export const tr: T = (en, ru) => (current === "ru" ? ru : en);

/** A lookup table whose values follow the language: names = trTable({ ok: ["Done", "Готово"] });
 *  names.ok is read at render time, so it changes with the switch. */
export function trTable<K extends string>(pairs: Record<K, [en: string, ru: string]>): Record<K, string> {
  const out = {} as Record<K, string>;
  for (const k of Object.keys(pairs) as K[])
    Object.defineProperty(out, k, { enumerable: true, get: () => tr(pairs[k][0], pairs[k][1]) });
  return out;
}

/** "ru-RU" or "en-GB", for toLocaleDateString. */
export const locale = () => (current === "ru" ? "ru-RU" : "en-GB");

/** English plural: plural(3, "day") → "3 days"; plural(1, "child", "children") → "1 child". */
export function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** Russian plural: ruPlural(3, "день", "дня", "дней") → "3 дня". */
export function ruPlural(n: number, one: string, few: string, many: string) {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  const word = a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many;
  return `${n} ${word}`;
}

/** Short Russian labels the API puts into data (slot targets, page titles), in the interface language.
 *  Learning content (course, lesson and page titles typed by a teacher) passes through unchanged. */
export function serverText(s: string): string {
  if (current === "ru" || !s) return s;
  if (s === "Индивидуальное занятие") return "One-to-one lesson";
  if (s === "Работа над ошибками") return "Going over mistakes";
  let m = /^группа «(.*)»$/.exec(s);
  if (m) return `group “${m[1]}”`;
  m = /^Страница (\d+)$/.exec(s);
  if (m) return `Page ${m[1]}`;
  if (s.startsWith("ДЗ · ")) return `Homework · ${s.slice(5)}`;
  return s;
}

const LangContext = createContext<{ lang: Lang; setLang: (l: Lang) => void }>({ lang: current, setLang: () => {} });

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setState] = useState<Lang>(current);
  const setLang = (l: Lang) => {
    current = l;
    try {
      localStorage.setItem(KEY, l);
    } catch {
      // storage blocked: the choice lasts until the page is reloaded
    }
    document.documentElement.lang = l;
    setState(l);
  };
  return <LangContext.Provider value={{ lang, setLang }}>{children}</LangContext.Provider>;
}

export function useLang() {
  return useContext(LangContext);
}

/** const t = useT(); t("Save", "Сохранить") */
export function useT(): T {
  return useContext(LangContext).lang === "ru" ? pickRu : pickEn;
}

/** The EN / RU switch. `dark` — on the navy teacher menu; `vertical` — in the icon-only menu;
 *  `collapse` — on a phone it is one small toggle, so a crowded header keeps one line. */
export function LangSwitch({ dark = false, vertical = false, collapse = false, className = "" }: {
  dark?: boolean; vertical?: boolean; collapse?: boolean; className?: string;
}) {
  const { lang, setLang } = useLang();
  return (
    <>
    {collapse && (
      <button type="button" onClick={() => setLang(lang === "en" ? "ru" : "en")}
        title={lang === "en" ? "Русский" : "English"} aria-label="Language / Язык"
        className={`shrink-0 rounded-lg border border-slate-300 bg-white px-1.5 py-0.5 text-xs text-slate-500 sm:hidden ${className}`}>
        <b className="text-brand">{lang.toUpperCase()}</b>/{lang === "en" ? "RU" : "EN"}
      </button>
    )}
    <div
      role="group"
      aria-label="Language / Язык"
      className={`${collapse ? "hidden sm:inline-flex" : "inline-flex"} shrink-0 gap-0.5 rounded-lg border p-0.5 text-xs font-medium ${vertical ? "flex-col" : ""} ${
        dark ? "border-white/20" : "border-slate-300 bg-white"} ${className}`}
    >
      {(["en", "ru"] as const).map((l) => (
        <button
          key={l}
          type="button"
          aria-pressed={lang === l}
          title={l === "en" ? "English" : "Русский"}
          onClick={() => setLang(l)}
          className={`rounded-md px-2 py-0.5 transition ${
            lang === l
              ? dark ? "bg-white/15 text-white" : "bg-brand text-white"
              : dark ? "text-[#c9d2ec] hover:text-white" : "text-slate-600 hover:text-ink"}`}
        >
          {l.toUpperCase()}
        </button>
      ))}
    </div>
    </>
  );
}

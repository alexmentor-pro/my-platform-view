import { Moon, Sun } from "lucide-react";
import { useState } from "react";
import { useT } from "./i18n";

/** Light or dark theme (11.12.2026). The dark one is a set of colour variables in index.css under
 *  html.dark, so every page follows without its own dark classes. Kept per device (localStorage),
 *  applied in main.tsx before the first paint. Light is the default. */

const KEY = "ui.theme";
export type Theme = "light" | "dark";

export function readTheme(): Theme {
  try {
    return localStorage.getItem(KEY) === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

export function applyTheme(theme: Theme = readTheme()) {
  document.documentElement.classList.toggle("dark", theme === "dark");
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#0f131b" : "#1f4fd8");
}

function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(readTheme);
  const toggle = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    setTheme(next);
    applyTheme(next);
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // storage blocked: the theme lasts until the page is reloaded
    }
  };
  return [theme, toggle];
}

/** A row in a menu: «Тёмная тема» / «Светлая тема». */
export function ThemeMenuItem({ className = "" }: { className?: string }) {
  const t = useT();
  const [theme, toggle] = useTheme();
  return (
    <button type="button" role="menuitem" onClick={toggle} className={className}>
      {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
      {theme === "dark" ? t("Light theme", "Светлая тема") : t("Dark theme", "Тёмная тема")}
    </button>
  );
}

/** A small round button for headers (teachers' menu). */
export function ThemeButton({ dark = false, className = "" }: { dark?: boolean; className?: string }) {
  const t = useT();
  const [theme, toggle] = useTheme();
  const label = theme === "dark" ? t("Light theme", "Светлая тема") : t("Dark theme", "Тёмная тема");
  return (
    <button type="button" onClick={toggle} title={label} aria-label={label}
      className={`inline-flex shrink-0 items-center justify-center rounded-lg border p-1 ${
        dark ? "border-white/20 text-[#c9d2ec] hover:border-white/40 hover:text-white" : "border-slate-300 bg-white text-slate-600 hover:border-brand hover:text-brand"} ${className}`}>
      {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
    </button>
  );
}

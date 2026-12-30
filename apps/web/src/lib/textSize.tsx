import { useState } from "react";
import { useT } from "./i18n";

/** Text size for the whole site (07.12.2026): one button cycles 100% → 115% → 130%.
 *  It changes the root font size, and the interface is built in rem, so text, buttons and
 *  spacing grow together. Kept per device (localStorage); applied in main.tsx before the first paint. */

const KEY = "ui.textSize";
const STEPS = [100, 115, 130];

function read(): number {
  try {
    const v = Number(localStorage.getItem(KEY));
    return STEPS.includes(v) ? v : 100;
  } catch {
    return 100;
  }
}

export function applyTextSize(v: number = read()) {
  document.documentElement.style.fontSize = v === 100 ? "" : `${v}%`;
}

export function TextSizeButton({ dark = false, className = "" }: { dark?: boolean; className?: string }) {
  const t = useT();
  const [size, setSize] = useState(read);
  const next = STEPS[(STEPS.indexOf(size) + 1) % STEPS.length];
  const click = () => {
    setSize(next);
    applyTextSize(next);
    try {
      localStorage.setItem(KEY, String(next));
    } catch {
      // storage blocked: the size lasts until the page is reloaded
    }
  };
  const label = next === 100
    ? t(`Text size ${size}% — back to normal`, `Размер текста ${size}% — вернуть обычный`)
    : t(`Text size ${size}% — make it ${next}%`, `Размер текста ${size}% — сделать ${next}%`);
  return (
    <button type="button" onClick={click} title={label} aria-label={label}
      className={`inline-flex shrink-0 items-baseline gap-px rounded-lg border px-1.5 py-0.5 font-semibold leading-none ${
        dark ? "border-white/20 text-[#c9d2ec] hover:border-white/40 hover:text-white" : "border-slate-300 bg-white text-slate-600 hover:border-brand hover:text-brand"} ${className}`}>
      <span className="text-[0.7rem]">A</span>
      <span className="text-[1rem]">A</span>
      {size !== 100 && <span className={`ml-0.5 text-[0.65rem] font-medium ${dark ? "text-accent" : "text-brand"}`}>{size}%</span>}
    </button>
  );
}

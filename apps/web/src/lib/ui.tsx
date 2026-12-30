import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";
import { trTable } from "./i18n";

export function Card({ title, children, actions }: { title?: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(20,32,74,0.04)]">
      {(title || actions) && (
        <div className="mb-4 flex items-center justify-between gap-4">
          {title && <h2 className="text-lg font-semibold text-ink">{title}</h2>}
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

/** primary — blue, the main action; accent — orange, actions tied to time (join the call, start the lesson);
 *  outline — a second action next to a primary one. */
export const buttonClass = {
  primary: "bg-brand text-white hover:opacity-90",
  accent: "bg-accent text-white hover:opacity-90",
  outline: "border border-brand bg-white text-brand hover:bg-brand/5",
} as const;

export function Button({
  className = "",
  variant = "primary",
  ...p
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof buttonClass }) {
  return (
    <button
      data-variant={variant}
      className={`rounded-lg px-4 py-2 text-sm font-medium disabled:opacity-50 ${buttonClass[variant]} ${className}`}
      {...p}
    />
  );
}

/** Small action buttons on the teacher's pages (07.12.2026): they look like buttons, not text links,
 *  and their text is 20% larger than the old links.
 *  tone: brand — do something; muted — cancel / close / hide; danger — delete; hint — the live-lesson hint.
 *  size: sm — the old link was 12px (now 0.9rem); md — it was 14px (now 1.05rem);
 *  rel — it took the surrounding size (now 1.2em of it). Rem / em, so the text-size button scales them too. */
export function actBtn(tone: "brand" | "muted" | "danger" | "hint" = "brand", size: "sm" | "md" | "rel" = "rel") {
  const tones = {
    brand: "border-brand/40 text-brand hover:border-brand hover:bg-brand/5",
    muted: "border-slate-300 text-slate-600 hover:border-slate-400 hover:bg-slate-50",
    danger: "border-red-200 text-red-700 hover:border-red-400 hover:bg-red-50",
    hint: "border-amber-300 text-amber-800 hover:border-amber-400 hover:bg-amber-50",
  };
  const sizes = { sm: "text-[0.9rem]", md: "text-[1.05rem]", rel: "text-[1.2em]" };
  return `inline-flex items-center justify-center gap-1 whitespace-nowrap rounded-lg border bg-white px-2.5 py-1 font-medium leading-tight disabled:opacity-50 ${sizes[size]} ${tones[tone]}`;
}

/** AlexMentor mark: "AM" monogram + the name. `dark` — on the navy teacher menu. */
export function Brand({ dark = false, size = "md", showName = true, nameClass = "" }: {
  dark?: boolean; size?: "md" | "lg"; showName?: boolean; nameClass?: string;
}) {
  const box = size === "lg" ? "h-11 w-11 rounded-xl text-base" : "h-7 w-7 rounded-lg text-[11px]";
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`flex shrink-0 items-center justify-center font-semibold tracking-tight text-white ${box} ${dark ? "bg-accent" : "bg-brand"}`}>
        AM
      </span>
      {showName && (
        <span className={`font-serif font-semibold tracking-tight ${size === "lg" ? "text-2xl" : "text-base"} ${dark ? "text-white" : "text-ink"} ${nameClass}`}>
          AlexMentor
        </span>
      )}
    </span>
  );
}

/** A person's photo, or initials in a ring when there is none. */
export function Avatar({ name, url, size = 40 }: { name: string; url?: string | null; size?: number }) {
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("");
  return url ? (
    <img src={url} alt={name} width={size} height={size} className="shrink-0 rounded-full border-2 border-brand bg-white object-cover"
      style={{ width: size, height: size }} />
  ) : (
    <span className="flex shrink-0 items-center justify-center rounded-full border-2 border-brand bg-white font-medium text-brand"
      style={{ width: size, height: size, fontSize: size * 0.36 }}>
      {initials}
    </span>
  );
}

export function Field({ label, ...p }: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-slate-600">{label}</span>
      <input
        className="w-full rounded-lg border border-slate-300 px-3 py-2 outline-none focus:border-brand focus:ring-2 focus:ring-brand/20"
        {...p}
      />
    </label>
  );
}

export function Select({
  label,
  children,
  ...p
}: SelectHTMLAttributes<HTMLSelectElement> & { label: string; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-slate-600">{label}</span>
      <select className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2" {...p}>
        {children}
      </select>
    </label>
  );
}

export function ErrorLine({ text }: { text: string | null }) {
  return text ? <p className="text-sm text-red-600">{text}</p> : null;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-sm text-slate-500">{children}</p>;
}

export const examName: Record<string, string> = trTable({ ege: ["EGE", "ЕГЭ"], ielts: ["IELTS", "IELTS"] });

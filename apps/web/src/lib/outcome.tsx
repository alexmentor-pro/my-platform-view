import { useT } from "./i18n";

/** «Неверно» and «не приступал» apart (20.12.2026): what stands behind a handed-in score. */
export interface Outcome {
  right: number;
  wrong: number; // answered, but not correct
  blank: number; // not attempted
}

export function OutcomeLine({ o, className = "" }: { o?: Outcome | null; className?: string }) {
  const t = useT();
  if (!o || !(o.right + o.wrong + o.blank)) return null;
  return (
    <span className={`inline-flex flex-wrap gap-x-2.5 text-xs tabular-nums ${className}`}>
      <span className="text-emerald-700">{t("right", "верно")} {o.right}</span>
      <span className={o.wrong ? "font-medium text-red-700" : "text-slate-400"}>{t("wrong", "неверно")} {o.wrong}</span>
      <span className={o.blank ? "font-medium text-slate-700" : "text-slate-400"}>{t("not attempted", "не приступал")} {o.blank}</span>
    </span>
  );
}

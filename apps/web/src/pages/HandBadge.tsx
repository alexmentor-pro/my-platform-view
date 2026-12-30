import { Check, PenLine } from "lucide-react";
import { useT } from "../lib/i18n";
import type { HandState } from "../lib/live";

/** «Сдано» per task on the teacher's panel (README 5.33). Blue on purpose: green and red already
 *  mean right and wrong, and a handed-in task can be either. */
export function HandBadge({ state, compact = false, label }: { state: HandState; compact?: boolean; label?: string }) {
  const t = useT();
  const text = state === "handed" ? t("Handed in", "Сдано")
    : state === "answered" ? t("Not handed in yet", "Ещё не сдано") : t("No answer yet", "Ответа нет");
  const look = state === "handed" ? "border-brand bg-brand text-white"
    : state === "answered" ? "border-dashed border-amber-500 bg-amber-50 text-amber-800" : "border-slate-200 text-slate-400";
  const icon = state === "handed" ? <Check size={14} strokeWidth={3} /> : state === "answered" ? <PenLine size={12} /> : null;
  if (compact)
    return (
      <span role="img" aria-label={label ? `${label}: ${text}` : text} title={label ? `${label}: ${text}` : text}
        className={`flex h-5 w-5 items-center justify-center rounded-full border ${look}`}>{icon ?? "–"}</span>
    );
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-semibold ${look}`}>
      {icon}{text}
    </span>
  );
}

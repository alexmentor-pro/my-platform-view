import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { fmtDateTime } from "../lib/access";
import { api } from "../lib/api";
import { OutcomeLine, type Outcome } from "../lib/outcome";
import { serverText, useT } from "../lib/i18n";

/** «Сдано» (11.12.2026): the teacher's bell — homework handed in since it was last opened. */

interface HandIn {
  attempt_id: number;
  assignment_id: number;
  student_id: number;
  student_name: string;
  lesson_title: string;
  submitted_at: string;
  score: number | null;
  max_score: number | null;
  outcome?: Outcome | null;
  new: boolean;
}

export function HandinsBell({ dark = false, narrow = false }: { dark?: boolean; narrow?: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const q = useQuery({
    queryKey: ["handins"],
    queryFn: () => api<{ unseen: number; items: HandIn[] }>("/handins"),
    refetchInterval: 60_000,
  });
  const unseen = q.data?.unseen ?? 0;
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  const toggle = () => {
    const next = !open;
    setOpen(next);
    // opening marks them seen; the dots stay until the menu closes, so the teacher sees which are new
    if (next && unseen) api("/handins/seen", { method: "POST" }).then(() => qc.invalidateQueries({ queryKey: ["handins"] }));
  };
  const items = q.data?.items ?? [];
  const label = t("Handed in", "Сдано");
  return (
    <div ref={box} className="relative">
      <button type="button" onClick={toggle} title={label} aria-label={unseen ? `${label}: ${unseen}` : label} aria-expanded={open}
        className={`relative flex items-center gap-3 rounded-lg px-3 py-2 text-sm ${narrow ? "lg:justify-center lg:px-0" : ""} ${
          dark ? "w-full text-[#c9d2ec] hover:bg-white/10 hover:text-white" : "text-ink hover:bg-slate-100"}`}>
        <Bell size={18} strokeWidth={1.8} className="shrink-0" />
        {dark && <span className={narrow ? "lg:hidden" : ""}>{label}</span>}
        {unseen > 0 && (
          <span className={`rounded-full bg-accent px-1.5 text-[11px] font-semibold leading-5 text-white ${dark ? `ml-auto ${narrow ? "lg:absolute lg:right-1 lg:top-0" : ""}` : "absolute -right-1 -top-1"}`}>
            {unseen}
          </span>
        )}
      </button>
      {open && (
        <div className={`menu-pop absolute z-50 mt-1 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 text-sm text-slate-700 shadow-xl ${dark ? "left-0" : "right-0"}`}>
          <p className="px-2 pb-1.5 pt-1 font-semibold text-ink">{t("Homework handed in", "Сданные домашки")}</p>
          {!items.length ? (
            <p className="px-2 py-3 text-slate-500">{t("Nothing in the last two weeks.", "За две недели ничего не сдано.")}</p>
          ) : (
            <ul className="max-h-96 overflow-y-auto">
              {items.map((h) => (
                <li key={h.attempt_id}>
                  <Link to={`/live/${h.assignment_id}`} className="flex items-start gap-2 rounded-lg px-2 py-2 hover:bg-slate-100">
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${h.new ? "bg-accent" : "bg-transparent"}`} />
                    <span className="min-w-0 flex-1">
                      <span className="block font-medium text-ink">{h.student_name}</span>
                      <span className="block truncate text-slate-600">{serverText(h.lesson_title)}</span>
                      <span className="block text-xs text-slate-500">
                        {fmtDateTime(h.submitted_at)}
                        {h.max_score ? ` · ${h.score ?? 0} ${t("of", "из")} ${h.max_score}` : ""}
                      </span>
                      <OutcomeLine o={h.outcome} />
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

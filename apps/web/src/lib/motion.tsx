import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

/** The system setting «reduce motion» (Windows: Animation effects off; iPhone: Reduce Motion). */
export function useReducedMotion(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [reduce, setReduce] = useState(() => typeof window !== "undefined" && window.matchMedia?.(query).matches);
  useEffect(() => {
    const m = window.matchMedia?.(query);
    if (!m) return;
    const on = () => setReduce(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return !!reduce;
}

const LEAVE_MS = 240; // as long as the CSS fade-out (index.css, section-out)

/** Switches sections softly (12.12.2026, like the approved mock-up): the previous section fades out
 *  on top while the new one fades in. A quick second switch drops the one still fading out, so
 *  sections never pile up. With «reduce motion» the new section simply replaces the old one.
 *  `id` names the section; `value` is what `render` draws (for routes, the location it was opened at),
 *  so the fading copy keeps showing the old section rather than the new one. */
export function FadeSwitch<V>({ id, value, render, className = "" }: {
  id: string;
  value: V;
  render: (v: V) => ReactNode;
  className?: string;
}) {
  const reduce = useReducedMotion();
  const shown = useRef<{ id: string; value: V }>({ id, value });
  const [leaving, setLeaving] = useState<{ id: string; value: V } | null>(null);
  const [moved, setMoved] = useState(false); // nothing fades in on the first visit
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useLayoutEffect(() => {
    const prev = shown.current;
    shown.current = { id, value };
    if (prev.id === id) return;
    clearTimeout(timer.current);
    setMoved(true);
    if (reduce) {
      setLeaving(null);
      return;
    }
    setLeaving(prev);
    timer.current = setTimeout(() => setLeaving(null), LEAVE_MS);
  }, [id, value, reduce]);
  useEffect(() => () => clearTimeout(timer.current), []);

  const out = leaving && leaving.id !== id ? leaving : null;
  return (
    <div className={`relative isolate ${className}`}>
      {out && (
        <div key={out.id} className="section-leaving" inert aria-hidden="true">
          {render(out.value)}
        </div>
      )}
      <div key={id} className={moved && !reduce ? "section-entering" : ""}>
        {render(value)}
      </div>
    </div>
  );
}

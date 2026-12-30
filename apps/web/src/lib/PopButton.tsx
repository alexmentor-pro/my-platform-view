import { useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

/** A button right by the selected words: under them, or above if there is no room. It follows the
 *  selection while the page scrolls and never leaves the visible part of `within`. */
export function PopButton({ range, within, buttonRef, onClick, children }: {
  range: Range; within?: RefObject<HTMLElement | null>; buttonRef?: RefObject<HTMLButtonElement | null>; onClick: () => void; children: ReactNode;
}) {
  const own = useRef<HTMLButtonElement>(null);
  const button = buttonRef ?? own;
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  useLayoutEffect(() => {
    const place = () => {
      const el = button.current;
      const box = within ? within.current?.getBoundingClientRect() : { top: 0, bottom: window.innerHeight };
      if (!el || !box) return;
      const r = range.getBoundingClientRect();
      const { offsetWidth: w, offsetHeight: h } = el;
      const low = Math.max(box.top, 0) + 6;
      const high = Math.min(box.bottom, window.innerHeight) - h - 6;
      const below = r.bottom + 6;
      const above = r.top - h - 6;
      const top = below <= high ? below : above >= low ? above : high; // a selection taller than the panel
      setAt({
        left: Math.max(8, Math.min(r.left + r.width / 2 - w / 2, window.innerWidth - w - 8)),
        top: Math.max(low, Math.min(top, high)),
      });
    };
    place();
    window.addEventListener("scroll", place, true); // the panel's own scroll too
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [range, within, button]);
  return createPortal(
    <button ref={button} type="button" style={{ left: at?.left ?? 0, top: at?.top ?? 0, visibility: at ? "visible" : "hidden" }}
      className="fixed z-50 whitespace-nowrap rounded-lg border border-yellow-500 bg-yellow-300 px-3 py-1.5 text-sm font-semibold text-[#14204a] shadow-lg hover:bg-yellow-400"
      onMouseDown={(e) => e.preventDefault()} // keep the selection
      onClick={onClick}>
      {children}
    </button>,
    document.body,
  );
}

import { useEffect, useRef, useState, type RefObject } from "react";
import { useT } from "../lib/i18n";
import { PopButton } from "../lib/PopButton";

/** «Выделить у учеников» right by the selected words (README 5.32). Follows the selection while the
 *  text scrolls and never leaves the visible part of the task panel. A text is markable when it sits in
 *  an element with data-mark-block={block id}. */
export function MarkButton({ panel, onMark }: { panel: RefObject<HTMLElement | null>; onMark: (m: { block_id: number; quote: string }) => void }) {
  const t = useT();
  const [pick, setPick] = useState<{ block_id: number; quote: string; range: Range } | null>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let dragging = false; // while the mouse is down the selection still grows: wait for its end
    const read = () => {
      const sel = window.getSelection();
      const quote = sel?.toString().trim() ?? "";
      const start = sel?.anchorNode;
      const box = (start instanceof Element ? start : start?.parentElement)?.closest<HTMLElement>("[data-mark-block]");
      if (!sel || !sel.rangeCount || quote.length < 2 || !box || !panel.current?.contains(box)) return setPick(null);
      setPick({ block_id: Number(box.dataset.markBlock), quote: quote.slice(0, 500), range: sel.getRangeAt(0).cloneRange() });
    };
    const change = () => {
      if (window.getSelection()?.isCollapsed) setPick(null);
      else if (!dragging) read();
    };
    const down = (e: PointerEvent) => { dragging = !button.current?.contains(e.target as Node); };
    const up = () => { dragging = false; setTimeout(read, 0); }; // after the browser settles the selection
    const key = (e: KeyboardEvent) => e.key === "Escape" && setPick(null);
    document.addEventListener("selectionchange", change);
    document.addEventListener("pointerdown", down);
    document.addEventListener("pointerup", up);
    document.addEventListener("pointercancel", up);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("selectionchange", change);
      document.removeEventListener("pointerdown", down);
      document.removeEventListener("pointerup", up);
      document.removeEventListener("pointercancel", up);
      document.removeEventListener("keydown", key);
    };
  }, [panel]);

  if (!pick) return null;
  return (
    <PopButton range={pick.range} within={panel} buttonRef={button} onClick={() => {
      onMark({ block_id: pick.block_id, quote: pick.quote });
      setPick(null);
    }}>
      {t("Mark for students", "Выделить у учеников")}
    </PopButton>
  );
}

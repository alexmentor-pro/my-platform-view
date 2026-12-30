let stop: (() => void) | null = null;

/** Brings a task of the open page to the top of the screen and lights it up for a moment (30.12.2026).
 *  `line` is the line of a text block (data-line, lib/text.tsx): one text often holds several tasks.
 *  After a page change the pictures above are still loading and push the task down, so for a few seconds
 *  it is put back in place — until the student scrolls or presses anything.
 *  Returns false when the student has no such task on the page (another role in the team, a merged text). */
export function showTask(blockId: number, line?: number | null): boolean {
  stop?.();
  const block = document.getElementById(`block-${blockId}`);
  const el = (line != null ? block?.querySelector<HTMLElement>(`[data-line="${line}"]`) : null) ?? block;
  if (!el) return false;
  const calm = document.hidden || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const put = (behavior: ScrollBehavior) => el.scrollIntoView({ behavior, block: "start" });
  // the student's menu stays on top of the screen (two rows on a phone): the task goes under it
  const menu = document.querySelector(".hub-menu");
  el.style.scrollMarginTop = `${(menu?.getBoundingClientRect().height ?? 56) + 16}px`;
  put(calm ? "auto" : "smooth");
  el.animate(
    [{ backgroundColor: "rgba(250, 204, 21, .45)", offset: 0 }, { backgroundColor: "rgba(250, 204, 21, .45)", offset: 0.6 }, { offset: 1 }],
    { duration: 3500, easing: "ease-out" },
  );

  const loaded = (e: Event) => {
    if (e.target instanceof HTMLImageElement && el.isConnected) put("auto");
  };
  const mine = ["wheel", "touchstart", "pointerdown", "keydown"];
  const end = () => {
    document.removeEventListener("load", loaded, true);
    mine.forEach((x) => window.removeEventListener(x, end));
    clearTimeout(timer);
    stop = null;
  };
  document.addEventListener("load", loaded, true); // «load» doesn't bubble: caught on the way down
  mine.forEach((x) => window.addEventListener(x, end, { passive: true }));
  const timer = setTimeout(end, 6000);
  stop = end;
  return true;
}

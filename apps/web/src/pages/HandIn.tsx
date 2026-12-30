import { useEffect } from "react";
import { createPortal } from "react-dom";
import { HOMEWORK_TASKS, missing } from "../blocks/formats";
import type { StudentLesson } from "../lib/api";
import { plainText } from "../lib/text";
import { serverText, useT } from "../lib/i18n";
import { Button } from "../lib/ui";

/** Handing in a homework with unfinished tasks (20.12.2026): the list of what is left and the
 *  choice — finish now, later, or hand in as it is (empty fields count as mistakes). */

export interface Unfinished {
  id: number;
  page: number;
  title: string;
  left: number;
  total: number;
}

export function unfinishedTasks(d: StudentLesson, answers: Record<string, any>): { tasks: number; list: Unfinished[] } {
  let tasks = 0;
  const list: Unfinished[] = [];
  d.pages.forEach((p, page) => {
    if (d.mode !== "exam" && p.layout.optional_practice) return; // handed in apart, not part of the homework
    for (const b of p.blocks) {
      if (!HOMEWORK_TASKS.includes(b.type) || b.content?.hidden) continue; // hidden: a card the teacher has not opened
      tasks += 1;
      if (d.submitted_blocks.includes(b.id)) continue; // checked on its own: nothing to finish there
      const m = missing(b.type, b.content, answers[String(b.id)]);
      if (m.left) list.push({ id: b.id, page, title: plainText(b.content?.instruction || b.content?.prompt || ""), ...m });
    }
  });
  return { tasks, list };
}

/** The first empty field of a task: a missed gap among twenty is hard to spot. */
export function focusEmpty(blockId: number): boolean {
  const el = document.getElementById(`block-${blockId}`);
  if (!el) return false;
  let target: HTMLElement | null = [
    ...el.querySelectorAll<HTMLInputElement>("input:not([type=radio]):not([type=checkbox]):not([type=file]), select, textarea"),
  ].find((x) => !x.disabled && !x.value.trim()) ?? null;
  if (!target) {
    const groups = new Map<string, HTMLInputElement[]>();
    el.querySelectorAll<HTMLInputElement>("input[type=radio], input[type=checkbox]").forEach((x) =>
      groups.set(x.name, [...(groups.get(x.name) ?? []), x]));
    target = [...groups.values()].find((g) => g[0].name && g.every((x) => !x.checked))?.[0] ?? null;
  }
  (target ?? el).scrollIntoView({ behavior: "smooth", block: "center" });
  target?.focus({ preventScroll: true });
  const ring = target?.closest<HTMLElement>("li") ?? target ?? el;
  ring.classList.add("ring-4", "ring-amber-300");
  setTimeout(() => ring.classList.remove("ring-4", "ring-amber-300"), 2500);
  return true;
}

export function HandInDialog({ list, busy, onGo, onLater, onHandIn }: {
  list: Unfinished[];
  busy: boolean;
  onGo: (u: Unfinished) => void;
  onLater: () => void;
  onHandIn: () => void;
}) {
  const t = useT();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onLater();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onLater]);
  // over the whole cabinet: inside the page the sticky menu would cover the top of the window
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onLater}>
      <div role="dialog" aria-modal="true" aria-labelledby="handin-title" onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-lg flex-col rounded-2xl bg-white p-5 shadow-xl">
        <h2 id="handin-title" className="text-lg font-semibold text-ink">{t("Some tasks are not finished", "Не все задания закончены")}</h2>
        <p className="mt-1 text-sm text-slate-600">
          {t("Tap a task to go to the empty field.", "Нажмите на задание, чтобы перейти к пустому полю.")}
        </p>
        <ul className="my-3 min-h-0 flex-1 space-y-1.5 overflow-y-auto">
          {list.map((u) => (
            <li key={u.id}>
              <button type="button" onClick={() => onGo(u)}
                className="flex w-full items-center justify-between gap-3 rounded-lg border border-slate-200 px-3 py-2 text-left text-sm hover:border-brand">
                <span className="min-w-0">
                  <span className="block text-xs text-slate-500">{t("Page", "Страница")} {u.page + 1}</span>
                  <span className="line-clamp-2 text-slate-800">{serverText(u.title) || t("Task", "Задание")}</span>
                </span>
                <span className="shrink-0 text-xs font-medium text-amber-800">
                  {u.left === u.total ? t("not started", "не начато") : t(`empty: ${u.left} of ${u.total}`, `пусто: ${u.left} из ${u.total}`)}
                </span>
              </button>
            </li>
          ))}
        </ul>
        <div className="flex flex-col gap-2 sm:flex-row">
          <Button className="flex-1" onClick={() => onGo(list[0])}>{t("Finish now", "Доделать сейчас")}</Button>
          <Button className="flex-1" variant="outline" onClick={onLater}>{t("Later", "Позже")}</Button>
        </div>
        <p className="mt-4 border-t border-slate-200 pt-3 text-sm text-slate-600">
          {t("You can hand in as it is. Empty fields will count as mistakes, and you won't be able to change your answers.",
            "Можно сдать как есть. Пустые поля засчитаются как ошибки, изменить ответы будет нельзя.")}
        </p>
        <button type="button" disabled={busy} onClick={onHandIn}
          className="mt-2 rounded-lg border border-red-300 px-4 py-2 text-sm font-medium text-red-700 hover:bg-red-50 disabled:opacity-50">
          {t("Hand in unfinished", "Сдать с невыполненными заданиями")}
        </button>
      </div>
    </div>,
    document.querySelector(".student") ?? document.body,
  );
}

/** Homework: one task is checked at once, without waiting for the rest (28.12.2026). An auto-checked task
 *  shows the right answers and the explanations, a written or spoken one goes to the AI. The answer is
 *  final after that: the right one is on the screen. */
export function CheckTask({ b, value, checked, busy, disabled, onCheck }: {
  b: StudentLesson["pages"][number]["blocks"][number];
  value: any;
  checked: boolean;
  busy: boolean;
  disabled: boolean;
  onCheck: (unfinished: boolean) => void;
}) {
  const t = useT();
  const open = b.type === "writing" || b.type === "speaking"; // checked by AI, not by the key
  // neither the AI nor the teacher checks it: it is only handed in with the whole homework
  if (open && b.content.ai_feedback === false && !b.content.teacher_feedback) return null;
  if (checked) return open ? <p className="text-sm font-medium text-emerald-700">{t("Handed in", "Задание сдано")}</p> : null; // «Верно 1 из 3» says it
  const { left, total } = missing(b.type, b.content, value);
  const empty = open ? left > 0 : left === total;
  const check = () => {
    if (left && !confirm(t(`Empty: ${left} of ${total}. Check anyway? Empty fields will count as mistakes, and you won't be able to fill them in.`,
      `Пусто: ${left} из ${total}. Всё равно проверить? Пустые поля засчитаются как ошибки, заполнить их уже не получится.`))) return;
    onCheck(left > 0);
  };
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <Button variant="outline" disabled={disabled || empty} onClick={check}>
        {busy ? t("Checking…", "Проверяем…") : open ? t("Send for checking", "Отправить на проверку") : t("Check this task", "Проверить задание")}
      </Button>
      <span className="text-xs text-slate-500">
        {empty ? t("Answer first.", "Сначала ответьте.")
          : t("You won't be able to change the answer after that.", "После этого ответ изменить нельзя.")}
      </span>
    </div>
  );
}

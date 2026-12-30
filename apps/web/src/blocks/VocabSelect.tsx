import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, errorText } from "../lib/api";
import { useT } from "../lib/i18n";

/** Select English text on a student's page → its translation (10.12.2026; sentences 22.12.2026).
 *  A word or a short phrase is translated in the meaning of its sentence and can go «В словарь», straight
 *  into practice; a sentence or a short passage is only translated. Fields the student types in are ignored. */

// the same limits as in app/vocab/enrich.py
const MAX_CHARS = 60;
const MAX_WORDS = 6;
const MAX_PASSAGE = 600;

interface Picked {
  term: string;
  context: string;
  kind: "phrase" | "passage" | "long";
  x: number;
  top: number;
  bottom: number;
}

/** A dropped connection or a restarting server: one more try before telling the student.
 *  Both requests are safe to repeat (the translation is cached, a word is added once). */
async function twice<T>(call: () => Promise<T>): Promise<T> {
  try {
    return await call();
  } catch (e) {
    if (e instanceof ApiError && e.status !== 502 && e.status !== 504) throw e;
    await new Promise((r) => setTimeout(r, 700));
    return call();
  }
}

/** The selected English text, or null (no Latin letters, a field). */
function picked(): Picked | null {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || sel.rangeCount === 0) return null;
  const all = sel.toString().replace(/\s+/g, " ").trim();
  const short = all.replace(/^[^\p{L}]+|[^\p{L}]+$/gu, "");
  const phrase = short.length <= MAX_CHARS && short.split(" ").length <= MAX_WORDS;
  const term = phrase ? short : all;
  const latin = term.match(/[A-Za-z]/g)?.length ?? 0;
  // a longer text must be mostly English: a Russian instruction with one English word is not
  if (!latin || (!phrase && latin <= (term.match(/[А-Яа-яЁё]/g)?.length ?? 0))) return null;
  const range = sel.getRangeAt(0);
  const host = range.commonAncestorContainer instanceof Element
    ? range.commonAncestorContainer : range.commonAncestorContainer.parentElement;
  if (!host || host.closest("input, textarea, select, [contenteditable=true], [data-no-vocab]")) return null;
  const rect = range.getBoundingClientRect();
  if (!rect.width && !rect.height) return null;
  return {
    term, context: phrase ? sentenceAround(host, term) : "",
    kind: phrase ? "phrase" : term.length <= MAX_PASSAGE ? "passage" : "long",
    x: rect.left + rect.width / 2, top: rect.top, bottom: rect.bottom,
  };
}

/** The sentence of the block that contains the term (at most ~300 characters). */
function sentenceAround(host: Element, term: string): string {
  const block = host.closest("p, li, td, blockquote, h1, h2, h3, h4, div") ?? host;
  const text = (block.textContent ?? "").replace(/\s+/g, " ").trim();
  const at = text.toLowerCase().indexOf(term.toLowerCase());
  if (at < 0) return "";
  const before = text.slice(0, at);
  const start = Math.max(before.search(/[^.!?]*$/), 0);
  const tail = text.slice(at + term.length);
  const endRel = tail.search(/[.!?](\s|$)/);
  const end = at + term.length + (endRel < 0 ? tail.length : endRel + 1);
  const s = text.slice(start, end).trim();
  return s.length <= 300 ? s : text.slice(Math.max(0, at - 140), Math.min(text.length, at + term.length + 140)).trim();
}

export default function VocabSelect() {
  const t = useT();
  const qc = useQueryClient();
  const [pick, setPick] = useState<Picked | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const busyRef = useRef(false);
  // instant translation (16.12.2026): the selected word in the meaning of its sentence
  const [tr, setTr] = useState<{ key: string; text: string; failed?: boolean } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const pickKey = pick ? `${pick.term}|${pick.context}` : "";
  useEffect(() => {
    if (!pick || pick.kind === "long") return;
    let alive = true;
    const key = `${pick.term}|${pick.context}`;
    setTr({ key, text: "" });
    // no extra pause here: a selection still being dragged is held back by the 250 ms below
    twice(() => api<{ translation: string }>("/my/vocab/translate", {
      method: "POST", json: { term: pick.term, context: pick.context },
    }))
      .then((r) => alive && setTr({ key, text: r.translation }))
      .catch(() => alive && setTr({ key, text: "", failed: true }));
    return () => {
      alive = false;
    };
  }, [pickKey, attempt]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    // selectionchange covers the mouse, the keyboard and a long press on a phone
    const onChange = () => {
      clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        // while a reading-task evidence quote is being picked, the selection is for that
        if (!busyRef.current) setPick(document.body.dataset.evidencePick ? null : picked());
      }, 250);
    };
    const hide = (e: Event) => {
      if (busyRef.current || (e.target instanceof Node && box.current?.contains(e.target))) return;
      setPick(null);
    };
    document.addEventListener("selectionchange", onChange);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      clearTimeout(timer.current);
      document.removeEventListener("selectionchange", onChange);
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, []);

  useEffect(() => {
    if (!done) return;
    const id = setTimeout(() => setDone(null), 4000);
    return () => clearTimeout(id);
  }, [done]);

  async function add() {
    if (!pick) return;
    busyRef.current = true;
    setBusy(true);
    try {
      // the translation on the screen goes along: the word is added at once, without asking AI again
      const translation = tr?.key === pickKey ? tr.text : "";
      const r = await twice(() => api<{ term: string; translation: string; created: boolean }>("/my/vocab/words", {
        method: "POST", json: { term: pick.term, context: pick.context, translation },
      }));
      setDone(`✓ ${r.term}${r.translation ? ` — ${r.translation}` : ""}`);
      qc.invalidateQueries({ queryKey: ["my-vocab"] });
      qc.invalidateQueries({ queryKey: ["my-vocab-summary"] });
      window.getSelection()?.removeAllRanges();
    } catch (e) {
      setDone(errorText(e));
    } finally {
      busyRef.current = false;
      setBusy(false);
      setPick(null);
    }
  }

  // under the selection (the phone's own copy menu usually sits above it); a long translation goes
  // where there is more room and scrolls inside itself if even that is not enough
  const place = (p: Picked): React.CSSProperties => {
    const w = window.innerWidth;
    const h = window.innerHeight;
    const half = p.kind === "phrase" ? Math.min(176, w * 0.45) : Math.min(224, w * 0.46);
    const left = Math.min(Math.max(p.x, half + 4), w - half - 4);
    const below = h - p.bottom - 16;
    const above = p.top - 16;
    if (below >= (p.kind === "phrase" ? 120 : 220) || below >= above) {
      const top = Math.max(8, Math.min(p.bottom + 8, h - 128));
      return { left, top, maxHeight: h - top - 8 };
    }
    const bottom = Math.max(8, h - p.top + 8);
    return { left, bottom, maxHeight: h - bottom - 8 };
  };

  return (
    <>
      {pick && (
        <div data-no-vocab ref={box} style={place(pick)}
          className={`fixed z-50 flex w-max -translate-x-1/2 flex-col items-center gap-1 ${pick.kind === "phrase" ? "max-w-[min(22rem,90vw)]" : "max-w-[min(28rem,92vw)]"}`}
          onPointerDown={(e) => e.preventDefault() /* keep the selection */}>
          <div role="status" className={`pop-note min-h-0 overflow-y-auto overscroll-contain rounded-lg px-3 py-1.5 text-sm shadow-lg ${pick.kind === "phrase" ? "text-center" : "leading-relaxed"}`}>
            {pick.kind === "phrase" && <><b>{pick.term}</b>{" — "}</>}
            {pick.kind === "long" ? (
              t(`Too long: select up to ${MAX_PASSAGE} characters.`, `Слишком длинный отрывок: выделите до ${MAX_PASSAGE} знаков.`)
            ) : tr?.key === pickKey && tr.text ? tr.text : tr?.key === pickKey && tr.failed ? (
              <>
                {t("could not translate.", "не получилось перевести.")}{" "}
                <button type="button" className="font-semibold underline" onClick={() => setAttempt((n) => n + 1)}>
                  {t("Try again", "Ещё раз")}
                </button>
              </>
            ) : <span className="opacity-70">{t("translating…", "перевожу…")}</span>}
          </div>
          {pick.kind === "phrase" && <button type="button"
            className="shrink-0 rounded-full bg-brand px-3 py-1.5 text-sm font-medium text-white shadow-lg hover:opacity-90 disabled:opacity-70"
            disabled={busy} onClick={add}>
            {busy ? t("Adding…", "Добавляю…") : t("+ To my words", "+ В словарь")}
          </button>}
        </div>
      )}
      {done && (
        <div role="status" data-no-vocab
          className="fixed bottom-4 left-1/2 z-50 max-w-[90vw] -translate-x-1/2 pop-note rounded-lg px-4 py-2 text-sm shadow-lg">
          {done}
        </div>
      )}
    </>
  );
}

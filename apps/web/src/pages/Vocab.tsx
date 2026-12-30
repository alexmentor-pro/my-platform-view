// Student: personal dictionary, today's words on the home page, practice rounds (stage 13).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { BlockView } from "../blocks/Views";
import { api, errorText } from "../lib/api";
import { Button, Card, Empty, ErrorLine } from "../lib/ui";
import {
  byPractice,
  fmtDay,
  meaning,
  SOURCE,
  STATUS,
  vocabError,
  ROUND_LABEL,
  type Round,
  type VocabEntry,
  type VocabSummary,
} from "../lib/vocab";
import { plural, useT } from "../lib/i18n";

const err = (e: unknown) => vocabError(e) ?? errorText(e);

/** Stage 0–6 as dots; a learned word is a tick. */
export function StageDots({ stage, status }: { stage: number; status: string }) {
  const t = useT();
  if (status === "learned") return <span className="text-xs font-medium text-emerald-700">{t("learned ✓", "выучено ✓")}</span>;
  if (status === "new" || status === "suggested") return <span className="text-xs text-slate-400">{STATUS[status as "new"]}</span>;
  return (
    <span className="inline-flex items-center gap-0.5" title={t(`Stage ${stage} of 6`, `Ступень ${stage} из 6`)} aria-label={t(`Stage ${stage} of 6`, `Ступень ${stage} из 6`)}>
      {[1, 2, 3, 4, 5, 6].map((i) => (
        <span key={i} className={`h-2 w-2 rounded-full ${i <= stage ? (stage >= 4 ? "bg-emerald-500" : "bg-brand") : "bg-slate-200"}`} />
      ))}
    </span>
  );
}

function useStartRound() {
  const nav = useNavigate();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (kind: "quick" | "ai") => api<Round>("/my/vocab/sessions", { method: "POST", json: { kind } }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["my-vocab"] });
      qc.invalidateQueries({ queryKey: ["my-vocab-summary"] });
      nav(`/vocab/r/${r.id}`);
    },
  });
}

function StartButtons({ s, compact = false }: { s: VocabSummary; compact?: boolean }) {
  const t = useT();
  const start = useStartRound();
  if (s.open_session)
    return (
      <Link to={`/vocab/r/${s.open_session}`} className="inline-block rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white">
        {t("Continue practice", "Продолжить тренировку")}
      </Link>
    );
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button disabled={!s.due || start.isPending || s.ai_left === 0} onClick={() => start.mutate("ai")}>
          {t("AI practice", "Тренировка с AI")}{compact ? "" : t(` · ${s.ai_left} of ${s.ai_limit} left this week`, ` · осталось ${s.ai_left} из ${s.ai_limit} на неделе`)}
        </Button>
        <button disabled={!s.due || start.isPending} onClick={() => start.mutate("quick")}
          className="rounded-lg border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
          {t("Quick review", "Быстрое повторение")}
        </button>
      </div>
      <ErrorLine text={start.error ? err(start.error) : null} />
    </div>
  );
}

/** Home page: «Слова на сегодня». */
export function VocabHomeCard() {
  const t = useT();
  const q = useQuery({ queryKey: ["my-vocab-summary"], queryFn: () => api<VocabSummary>("/my/vocab/summary") });
  const s = q.data;
  if (!s || (!s.total && !s.suggested)) return null;
  return (
    <Card title={t("Words for today", "Слова на сегодня")} actions={<Link to="/vocab" className="text-sm text-brand underline">{t("My dictionary", "Мой словарь")}</Link>}>
      <div className="mb-4 flex flex-wrap gap-x-6 gap-y-1 text-sm text-slate-700">
        <span><b className="text-lg">{s.due}</b> {t("to review", "на повтор")}</span>
        {s.new > 0 && <span><b className="text-lg">{s.new}</b> {t("new in the queue", "новых в очереди")}</span>}
        <span><b className="text-lg">{s.learned}</b> {t("learned", "выучено")}</span>
        {s.streak > 0 && <span>🔥 {t(`${plural(s.streak, "day")} in a row`, `серия ${s.streak} дн.`)}</span>}
        {s.suggested > 0 && <Link to="/vocab" className="text-amber-700 underline">{t("suggested", "предложено")}: {s.suggested}</Link>}
      </div>
      {s.due ? <StartButtons s={s} compact /> : <p className="text-sm text-slate-500">{t("All done for today. The next words will come on their day.", "На сегодня всё повторено. Следующие слова придут в свой день.")}</p>}
    </Card>
  );
}

function AddWord() {
  const t = useT();
  const qc = useQueryClient();
  const [term, setTerm] = useState("");
  const [tr, setTr] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => api<VocabEntry & { created: boolean }>("/my/vocab/words", { method: "POST", json: { term, translation: tr } }),
    onSuccess: (e) => {
      setTerm("");
      setTr("");
      setMsg(
        !e.created
          ? t(`“${e.term}” is already in your dictionary.`, `«${e.term}» уже есть в словаре.`)
          : e.word_state === "pending"
            ? t(`“${e.term}” added. The translation and an example will appear in a minute.`, `«${e.term}» добавлено. Перевод и пример появятся через минуту.`)
            : t(`“${e.term}” added.`, `«${e.term}» добавлено.`),
      );
      qc.invalidateQueries({ queryKey: ["my-vocab"] });
      qc.invalidateQueries({ queryKey: ["my-vocab-summary"] });
    },
  });
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (term.trim()) add.mutate(); }}>
      <label className="min-w-40 flex-1 text-sm">
        <span className="mb-1 block text-slate-600">{t("New word or phrase", "Новое слово или выражение")}</span>
        <input className="w-full rounded-lg border border-slate-300 px-3 py-2" value={term} maxLength={120}
          onChange={(e) => setTerm(e.target.value)} placeholder={t("e.g. take for granted", "например, take for granted")} />
      </label>
      <label className="min-w-40 flex-1 text-sm">
        <span className="mb-1 block text-slate-600">{t("Translation (can be empty — AI will fill it in)", "Перевод (можно пусто — заполнит AI)")}</span>
        <input className="w-full rounded-lg border border-slate-300 px-3 py-2" value={tr} maxLength={300}
          onChange={(e) => setTr(e.target.value)} />
      </label>
      <Button disabled={!term.trim() || add.isPending}>{t("Add", "Добавить")}</Button>
      <div className="basis-full">
        <ErrorLine text={add.error ? err(add.error) : null} />
        {msg && !add.error && <p className="text-sm text-slate-600">{msg}</p>}
      </div>
    </form>
  );
}

type Filter = "all" | "due" | "learning" | "learned" | "new";
const FILTERS: [Filter, string, string][] = [
  ["all", "All", "Все"],
  ["due", "For today", "На сегодня"],
  ["learning", "Learning", "Учу"],
  ["new", "In the queue", "В очереди"],
  ["learned", "Learned", "Выучено"],
];

function WordRow({ w, onKnown, onDelete, busy }: { w: VocabEntry; onKnown?: () => void; onDelete?: () => void; busy: boolean }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <button className="min-w-0 flex-1 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
          <span className="font-medium">{w.term}</span>
          {w.ipa && <span className="ml-2 text-xs text-slate-400">/{w.ipa}/</span>}
          <span className="block text-sm text-slate-600">
            {w.translation || <i className="text-slate-400">{meaning(w)}</i>}
            {w.note && <span className="text-slate-400"> · {w.note}</span>}
          </span>
        </button>
        <StageDots stage={w.stage} status={w.status} />
        <span className="w-24 text-right text-xs text-slate-500">
          {w.status === "learned" ? "" : w.due ? <b className="text-brand">{t("today", "сегодня")}</b> : w.due_at ? fmtDay(w.due_at) : ""}
        </span>
      </div>
      {open && (
        <div className="mt-2 space-y-1 rounded-lg bg-slate-50 p-3 text-sm">
          {w.definition && <p>📖 {w.definition}</p>}
          {w.example && <p className="italic text-slate-700">“{w.example}”</p>}
          <p className="text-xs text-slate-500">
            {t("From", "Откуда")}: {SOURCE[w.source] ?? w.source} · {STATUS[w.status]} · {t("right", "верно")} {w.correct}, {t("wrong", "ошибок")} {w.wrong}
          </p>
          <div className="flex gap-3 pt-1 text-xs">
            {onKnown && (
              <button disabled={busy} className="text-brand underline" onClick={onKnown}
                title={t("The word is checked once in practice; a right answer makes it learned", "Слово один раз проверится в тренировке; ответ верный — оно выучено")}>
                {t("I know it", "Я его знаю")}
              </button>
            )}
            {onDelete && (
              <button disabled={busy} className="text-red-600 underline" onClick={() => confirm(t(`Delete “${w.term}”?`, `Удалить «${w.term}»?`)) && onDelete()}>
                {t("Delete", "Удалить")}
              </button>
            )}
          </div>
        </div>
      )}
    </li>
  );
}

/** /vocab — the student's dictionary. */
export function MyVocab() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["my-vocab"], queryFn: () => api<{ summary: VocabSummary; words: VocabEntry[] }>("/my/vocab"),
    refetchInterval: (query) => (query.state.data?.words.some((w) => w.word_state === "pending") ? 8000 : false) });
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["my-vocab"] });
    qc.invalidateQueries({ queryKey: ["my-vocab-summary"] });
  };
  const act = useMutation({
    mutationFn: ({ id, action }: { id: number; action: "known" | "accept" | "delete" }) =>
      action === "delete"
        ? api(`/my/vocab/words/${id}`, { method: "DELETE" })
        : api(`/my/vocab/words/${id}/${action}`, { method: "POST" }),
    onSuccess: refresh,
  });
  const words = q.data?.words ?? [];
  const shown = useMemo(() => {
    const s = search.trim().toLowerCase();
    return [...words].sort(byPractice).filter((w) => {
      if (w.status === "suggested") return false;
      if (s && !`${w.term} ${w.translation}`.toLowerCase().includes(s)) return false;
      if (filter === "due") return w.due;
      if (filter === "learning") return w.status === "learning" || w.status === "check";
      if (filter === "learned") return w.status === "learned";
      if (filter === "new") return w.status === "new";
      return true;
    });
  }, [words, filter, search]);
  const suggested = words.filter((w) => w.status === "suggested");
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!q.data) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  const s = q.data.summary;
  return (
    <div className="space-y-4">
      <Link to="/" className="text-sm text-slate-500">← {t("Home", "На главную")}</Link>
      <h1 className="text-xl font-semibold">{t("My dictionary", "Мой словарь")}</h1>
      <Card>
        <div className="mb-4 grid grid-cols-2 gap-3 text-center sm:grid-cols-5">
          {[
            [s.due, t("for today", "на сегодня")],
            [s.learning, t("learning", "учу")],
            [s.new, t("in the queue", "в очереди")],
            [s.learned, t("learned", "выучено")],
            [s.streak, t("days in a row", "дней подряд")],
          ].map(([n, label]) => (
            <div key={label} className="rounded-lg bg-slate-50 p-2">
              <div className="text-2xl font-semibold tabular-nums">{n}</div>
              <div className="text-xs text-slate-500">{label}</div>
            </div>
          ))}
        </div>
        {s.due ? <StartButtons s={s} /> : <p className="text-sm text-slate-500">{t("Nothing to review now — new words and reviews will come on their day.", "Сейчас нечего повторять — новые слова и повторы придут в свой день.")}</p>}
        <details className="mt-4 text-sm text-slate-600">
          <summary className="cursor-pointer text-slate-500">{t("How it works", "Как это работает")}</summary>
          <p className="mt-2">
            {t("Each word has 6 stages. A right answer moves the word one stage up; a mistake moves it two stages down, and the word comes back tomorrow. Reviews come after 1, 3, 7, 14, 30 and 60 days. First you recognise the word, then you recall it in a sentence, then you use it yourself — from stage 4, only tasks where you write the word in your own sentence or translation move it higher. New words come a few at a time every day.",
              "У каждого слова 6 ступеней. Верный ответ поднимает слово на ступень, ошибка опускает на две, и слово вернётся завтра. Повторы идут через 1, 3, 7, 14, 30 и 60 дней. Сначала вы узнаёте слово, потом вспоминаете его в предложении, потом употребляете сами — с 4-й ступени выше поднимают только задания, где слово нужно написать в своём предложении или переводе. Новые слова приходят понемногу каждый день.")}
          </p>
          <p className="mt-2">
            {t(<><b>AI practice</b> — tasks written for your words: gaps in a text, word combinations, word formation,
              translation and your own sentence (AI checks it). <b>Quick review</b> — cards, translation and gaps without AI,
              as many times as you like.</>,
            <><b>Тренировка с AI</b> — задания, написанные под ваши слова: пропуски в связном тексте, сочетания слов,
              словообразование, перевод и своё предложение (его проверит AI). <b>Быстрое повторение</b> — карточки, перевод
              и пропуски без AI, сколько угодно раз.</>)}
          </p>
        </details>
      </Card>
      {suggested.length > 0 && (
        <Card title={t("Suggested from your mistakes", "Предложено из ваших ошибок")}>
          <ul className="divide-y divide-slate-100">
            {suggested.map((w) => (
              <li key={w.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
                <span className="flex-1">
                  <b>{w.term}</b> — {w.translation || <i className="text-slate-400">{meaning(w)}</i>}
                  {w.source_ref?.quote && <span className="block text-xs text-slate-500">{t("you wrote", "было")}: «{w.source_ref.quote}»</span>}
                </span>
                <button className="text-brand underline" disabled={act.isPending} onClick={() => act.mutate({ id: w.id, action: "accept" })}>
                  {t("Add", "Добавить")}
                </button>
                <button className="text-slate-500 underline" disabled={act.isPending} onClick={() => act.mutate({ id: w.id, action: "delete" })}>
                  {t("No, thanks", "Не нужно")}
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card title={t("Add a word", "Добавить слово")}>
        <AddWord />
      </Card>
      <Card title={`${t("Words", "Слова")} (${s.total})`}>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {FILTERS.map(([f, en, ru]) => (
            <button key={f} onClick={() => setFilter(f)}
              className={`rounded-full px-3 py-1 text-sm ${filter === f ? "bg-brand text-white" : "bg-slate-100 text-slate-600"}`}>
              {t(en, ru)}
            </button>
          ))}
          <input className="ml-auto w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:w-56" placeholder={t("Search", "Поиск")}
            value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <ErrorLine text={act.error ? err(act.error) : null} />
        {shown.length ? (
          <ul className="divide-y divide-slate-100">
            {shown.map((w) => (
              <WordRow key={w.id} w={w} busy={act.isPending}
                onKnown={w.status === "learning" || w.status === "new" ? () => act.mutate({ id: w.id, action: "known" }) : undefined}
                onDelete={w.source === "student" ? () => act.mutate({ id: w.id, action: "delete" }) : undefined} />
            ))}
          </ul>
        ) : (
          <Empty>{words.length ? t("No such words.", "Таких слов нет.") : t("Your dictionary is empty. Add the first word — or your teacher will.", "Словарь пока пуст. Добавьте первое слово — или его добавит учитель.")}</Empty>
        )}
      </Card>
    </div>
  );
}

/** /vocab/r/:id — one practice round. */
export function VocabRound() {
  const t = useT();
  const { id } = useParams();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["vocab-round", id],
    queryFn: () => api<Round>(`/my/vocab/sessions/${id}`),
    refetchInterval: (query) => (["queued", "processing"].includes(query.state.data?.status ?? "") ? 3000 : false),
  });
  const [answers, setAnswers] = useState<Record<string, any>>({});
  const [error, setError] = useState<string | null>(null);
  const loaded = useRef(false);
  const timers = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  useEffect(() => {
    if (q.data && !loaded.current) {
      setAnswers(q.data.answers);
      loaded.current = true;
    }
  }, [q.data]);
  const save = (itemId: string, value: any) => {
    setAnswers((a) => ({ ...a, [itemId]: value }));
    clearTimeout(timers.current[itemId]);
    timers.current[itemId] = setTimeout(() => {
      delete timers.current[itemId];
      api(`/my/vocab/sessions/${id}/answers`, { method: "PUT", json: { item_id: itemId, value } }).catch((e) => setError(err(e)));
    }, 600);
  };
  const finish = useMutation({
    mutationFn: () => {
      // everything on the page goes with the check: answers still waiting to be saved are not lost
      Object.values(timers.current).forEach(clearTimeout);
      timers.current = {};
      return api<Round>(`/my/vocab/sessions/${id}/finish`, { method: "POST", json: { answers } });
    },
    onSuccess: (r) => {
      qc.setQueryData(["vocab-round", id], r);
      qc.invalidateQueries({ queryKey: ["my-vocab"] });
      qc.invalidateQueries({ queryKey: ["my-vocab-summary"] });
      window.scrollTo({ top: 0 });
    },
    onError: (e) => setError(err(e)),
  });
  const r = q.data;
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!r) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  const done = r.status === "done";
  const waiting = r.status === "queued" || r.status === "processing";
  const tasks = r.items.filter((i) => i.type !== "cards");
  const answered = tasks.filter((i) => answers[i.id] && JSON.stringify(answers[i.id]) !== "{}").length;
  const up = (r.changes ?? []).filter((c) => c.ok);
  const down = (r.changes ?? []).filter((c) => !c.ok);
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <Link to="/vocab" className="text-sm text-slate-500">← {t("My dictionary", "Мой словарь")}</Link>
      <h1 className="text-xl font-semibold">{r.kind === "ai" ? t("AI practice", "Тренировка с AI") : t("Quick review", "Быстрое повторение")}</h1>

      {done && (
        <Card title={t(`Result: ${r.score ?? 0} out of ${r.max_score ?? 0}`, `Результат: ${r.score ?? 0} из ${r.max_score ?? 0}`)}>
          {r.check_failed && <p className="mb-2 text-sm text-amber-700">{t("Your own sentences couldn't be checked — those words didn't move.", "Свои предложения проверить не удалось — эти слова не сдвинулись.")}</p>}
          {up.length > 0 && (
            <p className="mb-2 text-sm">
              <b className="text-emerald-700">{t("Right", "Верно")}:</b>{" "}
              {up.map((c) => `${c.term}${c.status === "learned" && c.was !== "learned" ? t(" (learned!)", " (выучено!)") : c.to > c.from ? ` (${c.from}→${c.to})` : ""}`).join(", ")}
            </p>
          )}
          {down.length > 0 && (
            <p className="mb-2 text-sm">
              <b className="text-red-700">{t("Again tomorrow", "Повторим завтра")}:</b> {down.map((c) => c.term).join(", ")}
            </p>
          )}
          <p className="text-sm text-slate-500">{t("Below is feedback on each task: mistakes in red, the right answer in green.", "Ниже — разбор каждого задания: ошибки красным, верный ответ — зелёным.")}</p>
          <div className="mt-3 flex gap-2">
            <Link to="/vocab" className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white">{t("To my dictionary", "К словарю")}</Link>
            <Link to="/" className="rounded-lg border border-slate-300 px-4 py-2 text-sm text-slate-700">{t("Home", "На главную")}</Link>
          </div>
        </Card>
      )}
      {waiting && (
        <div role="status" className="flex items-center gap-3 rounded-xl bg-brand/10 p-3 text-sm">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-brand border-t-transparent" />
          {t("AI is preparing tasks for your words (about 20 seconds). Meanwhile, flip the cards and recall the words.", "AI готовит задания на ваши слова (около 20 секунд). Пока переверните карточки и вспомните слова.")}
        </div>
      )}
      {r.status === "failed" && (
        <p className="rounded-xl bg-amber-50 p-3 text-sm text-amber-800">
          {t("The AI tasks couldn't be prepared — this practice doesn't count towards the weekly limit. Do the tasks below or start a quick review.",
            "Не получилось подготовить AI-задания — эта тренировка не считается в недельный лимит. Выполните задания ниже или начните быстрое повторение.")}
        </p>
      )}

      {r.items.map((it, n) => {
        const res = r.results?.[it.id];
        const fb = res?.feedback;
        return (
          <section key={it.id} className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wide text-slate-400">{ROUND_LABEL[it.kind] ?? it.label}</p>
            <BlockView id={r.id * 1000 + n} type={it.type} content={it.content} value={answers[it.id]}
              onChange={(v) => save(it.id, v)} readOnly={done || finish.isPending}
              result={res ? { points: null, max_points: null, items: res.items, solution: res.solution } : undefined} />
            {fb && !fb.pending && (
              <div className={`rounded-lg p-3 text-sm ${fb.ok ? "bg-emerald-50" : "bg-red-50"}`}>
                <p>{fb.ok ? "✓ " : "✗ "}{fb.comment}</p>
                {fb.better && <p className="mt-1">{t("Better", "Лучше")}: <b>{fb.better}</b></p>}
                {fb.model && <p className="mt-1 text-xs text-slate-500">{t("Model answer", "Пример ответа")}: {fb.model}</p>}
              </div>
            )}
          </section>
        );
      })}

      <ErrorLine text={error} />
      {!done && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-sm text-slate-500">{t(`Answered ${answered} of ${tasks.length}`, `Отвечено ${answered} из ${tasks.length}`)}{waiting ? t(" · AI tasks are still being prepared", " · AI-задания ещё готовятся") : ""}</span>
          <Button className="bg-emerald-600" disabled={finish.isPending || waiting}
            onClick={() => (answered < tasks.length ? confirm(t("Some tasks have no answer — their words won't move. Check anyway?", "Есть задания без ответа — их слова не сдвинутся. Проверить?")) : true) && finish.mutate()}>
            {finish.isPending ? t("Checking…", "Проверяем…") : t("Check", "Проверить")}
          </Button>
        </div>
      )}
    </div>
  );
}

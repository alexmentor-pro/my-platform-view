import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { fmtDate, fmtDateTime } from "../lib/access";
import { api, errorText, type AccessRow, type BotSyncStatus } from "../lib/api";
import { actBtn, Card, ErrorLine, examName } from "../lib/ui";
import { trTable, useT } from "../lib/i18n";

/** «взять из бота» next to the manual date, when the bots' date differs (master only). */
export function BotDate({ a }: { a: AccessRow }) {
  const t = useT();
  const qc = useQueryClient();
  const take = useMutation({
    mutationFn: () => api("/botsync/apply", { method: "POST", json: { student_id: a.student_id } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["access"] });
      qc.invalidateQueries({ queryKey: ["botsync"] });
    },
  });
  if (a.source?.startsWith("bot") && a.bot_until === a.valid_until)
    return <span className="text-xs text-slate-400" title={t("The term comes from the bot", "Срок взят из бота")}>{t("from the bot", "из бота")}</span>;
  if (!a.bot_until || a.bot_until === a.valid_until) return null;
  return (
    <span className="text-xs text-slate-500">
      {t("in the bot", "в боте")}: {fmtDate(a.bot_until)}
      <button className={`ml-1 ${actBtn()}`} disabled={take.isPending} onClick={() => take.mutate()}>
        {t("use it", "взять")}
      </button>
    </span>
  );
}

/** Stage 11: what came from the bots, the auto-access switch, who waits for an invite. */
export function BotSyncCard({ access }: { access: AccessRow[] }) {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["botsync"], queryFn: () => api<BotSyncStatus>("/botsync/status"), refetchInterval: 60_000 });
  const [error, setError] = useState<string | null>(null);
  const refresh = () => {
    for (const k of ["botsync", "access", "students"]) qc.invalidateQueries({ queryKey: [k] });
  };
  const onError = (e: unknown) => setError(errorText(e));
  const setAuto = useMutation({
    mutationFn: (auto: boolean) => api("/botsync/settings", { method: "PUT", json: { auto } }),
    onSuccess: refresh,
    onError,
  });
  const applyAll = useMutation({
    mutationFn: () => api("/botsync/apply", { method: "POST", json: {} }),
    onSuccess: refresh,
    onError,
  });
  const add = useMutation({
    mutationFn: (w: BotSyncStatus["waiting"][number]) =>
      api("/students", { method: "POST", json: { full_name: w.full_name || `Telegram ${w.telegram_id}`, exam_code: w.bot, telegram_id: w.telegram_id } }),
    onSuccess: refresh,
    onError,
  });
  const link = useMutation({
    mutationFn: ({ id, telegram_id }: { id: number; telegram_id: number }) =>
      api(`/students/${id}`, { method: "PATCH", json: { telegram_id } }),
    onSuccess: refresh,
    onError,
  });
  const hide = useMutation({
    mutationFn: (telegram_id: number) => api("/botsync/hide", { method: "POST", json: { telegram_id } }),
    onSuccess: refresh,
    onError,
  });

  const s = q.data;
  if (!s || !s.enabled) return null;
  const differ = access.filter((a) => a.bot_until && a.bot_until !== a.valid_until).length;
  const noTelegram = s.unmatched.filter((u) => u.telegram_id === null);
  const paid = (d: string | null) => !!d && d >= new Date().toISOString().slice(0, 10);

  return (
    <Card title={t("EGE and IELTS bots", "Боты ЕГЭ и IELTS")}>
      <div className="space-y-3 text-sm">
        <p className={s.stale ? "text-amber-700" : "text-slate-600"}>
          {s.last_at
            ? <>{t("Data from the bots", "Данные из ботов")}: {fmtDateTime(s.last_at)}{s.age_minutes !== null && t(` (${s.age_minutes} min ago)`, ` (${s.age_minutes} мин назад)`)}. {t("Students linked", "Связано учеников")}: {s.linked}.</>
            : t("No data from the bots yet.", "Данные из ботов ещё не приходили.")}
          {s.stale && t(" No update for a long time — check bot-bridge on the bots' server.", " Обновления давно не было — проверьте bot-bridge на сервере ботов.")}
        </p>
        {s.errors.length > 0 && <p className="text-xs text-red-700">bot-bridge: {s.errors.join("; ")}</p>}

        <label className="flex items-start gap-2">
          <input type="checkbox" className="mt-1" checked={s.auto} disabled={setAuto.isPending}
            onChange={(e) => setAuto.mutate(e.target.checked)} />
          <span>
            {t("Set the access term from the EGE bot automatically", "Ставить срок доступа из ЕГЭ-бота автоматически")}
            <span className="block text-xs text-slate-500">
              {t("The term comes from “paid until” in the EGE bot. A manual date stays if it is later. IELTS payments aren't taken from the bot: they are per lesson and not always through the bot (IELTS access is in the “Access without payment” card).",
                "Срок берётся из «оплачено до» в ЕГЭ-боте. Ручная дата остаётся, если она позже. Оплаты IELTS из бота не берутся: оплата поурочно и не всегда через бота (доступ IELTS — в карточке «Доступ без оплаты»).")}
              {!s.auto && t(" Off for now: the bot's date is only shown next to the manual one.", " Пока выключено: дата из бота только показывается рядом с ручной.")}
            </span>
          </span>
        </label>
        {!s.auto && differ > 0 && (
          <button className="rounded-md border border-slate-300 px-3 py-1 text-xs" disabled={applyAll.isPending}
            onClick={() => applyAll.mutate()}>
            {t("Use the bots' dates for everyone", "Взять даты из ботов для всех")} ({differ})
          </button>
        )}

        {s.waiting.length > 0 && (
          <details>
            <summary className="cursor-pointer">
              {t("Waiting for an invite", "Ждут приглашения")}: {s.waiting.length}
              <span className="text-slate-500">
                {t(` (in a bot but not on the platform; paid in the EGE bot — ${s.waiting.filter((w) => paid(w.until)).length})`,
                  ` (есть в боте, нет на платформе; с оплатой в ЕГЭ-боте — ${s.waiting.filter((w) => paid(w.until)).length})`)}
              </span>
            </summary>
            <ul className="mt-2 divide-y divide-slate-100">
              {s.waiting.map((w) => (
                <li key={`${w.bot}-${w.telegram_id}`} className="flex flex-wrap items-center gap-2 py-1.5">
                  <span className="min-w-40 font-medium">{w.full_name || t("no name", "без имени")}</span>
                  <span className="text-xs text-slate-500">
                    {examName[w.bot]}
                    {w.bot === "ege" &&
                      ` · ${w.until ? `${paid(w.until) ? t("paid until", "оплачено до") : t("payment ended", "оплата закончилась")} ${fmtDate(w.until)}` : t("no payment", "оплаты нет")}`}
                  </span>
                  <span className="ml-auto flex items-center gap-2 text-xs">
                    <button className={actBtn()} disabled={add.isPending} onClick={() => add.mutate(w)}>{t("add", "добавить")}</button>
                    {noTelegram.length > 0 && (
                      <select className="rounded border border-slate-300 px-1 py-0.5" value=""
                        onChange={(e) => e.target.value && link.mutate({ id: Number(e.target.value), telegram_id: w.telegram_id })}>
                        <option value="">{t("link to…", "связать с…")}</option>
                        {noTelegram.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}
                      </select>
                    )}
                    <button className={actBtn("muted")} onClick={() => hide.mutate(w.telegram_id)}>{t("hide", "скрыть")}</button>
                  </span>
                </li>
              ))}
            </ul>
            {s.hidden > 0 && <p className="mt-1 text-xs text-slate-500">{t("Hidden", "Скрыто")}: {s.hidden}.</p>}
          </details>
        )}

        <BotMessages />

        {s.unmatched.length > 0 && (
          <p className="text-xs text-slate-600">
            {t("Not found in the bots", "Не найдены в ботах")}:{" "}
            {s.unmatched.map((u, i) => (
              <span key={u.id}>
                {i > 0 && ", "}
                <Link to={`/students/${u.id}`} className="underline">{u.full_name}</Link>
                {u.telegram_id === null && t(" (no Telegram ID)", " (нет Telegram ID)")}
              </span>
            ))}
            {t(". Check the Telegram ID on the student's page.", ". Проверьте Telegram ID в карточке ученика.")}
          </p>
        )}
        <ErrorLine text={error} />
      </div>
    </Card>
  );
}

interface BotMessageRow {
  id: number;
  kind: string;
  bot: string;
  student: string | null;
  status: string;
  error: string;
  created_at: string;
  sent_at: string | null;
}

const KIND_NAME: Record<string, string> = trTable({
  invite: ["invite", "приглашение"], login: ["sign-in link", "ссылка для входа"], test: ["test", "проверка"],
});
const STATUS_NAME: Record<string, string> = trTable({
  queued: ["in the queue", "в очереди"], sending: ["sending", "отправляется"], sent: ["sent", "отправлено"],
  failed: ["not delivered", "не доставлено"],
});

/** Invites and sign-in links the bots send for the platform; «Проверить» writes to the teacher. */
function BotMessages() {
  const t = useT();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const q = useQuery({
    queryKey: ["botsync-messages"],
    queryFn: () => api<BotMessageRow[]>("/botsync/messages?limit=15"),
    enabled: open,
    refetchInterval: (x) => (x.state.data?.some((m) => m.status === "queued" || m.status === "sending") ? 10_000 : false),
  });
  const test = useMutation({
    mutationFn: (bot: string) => api("/botsync/test", { method: "POST", json: { bot } }),
    onSuccess: () => {
      setOpen(true);
      qc.invalidateQueries({ queryKey: ["botsync-messages"] });
    },
  });
  return (
    <details open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="cursor-pointer">{t("Messages from the bots: invites and sign-in links", "Сообщения от ботов: приглашения и ссылки для входа")}</summary>
      <div className="mt-2 space-y-2">
        <p className="text-xs text-slate-500">
          {t("The bots send them within a minute. “Test” — the bot writes to you yourself (in the bot's teacher chat).",
            "Боты отправляют их в течение минуты. «Проверить» — бот напишет вам самим (в чат учителя бота).")}
        </p>
        <div className="flex gap-2">
          {(["ege", "ielts"] as const).map((b) => (
            <button key={b} className="rounded-md border border-slate-300 px-3 py-1 text-xs" disabled={test.isPending}
              onClick={() => test.mutate(b)}>
              {t(`Test the ${examName[b]} bot`, `Проверить ${examName[b]}-бот`)}
            </button>
          ))}
        </div>
        {q.data && !q.data.length && <p className="text-xs text-slate-500">{t("No messages yet.", "Сообщений ещё не было.")}</p>}
        {!!q.data?.length && (
          <ul className="divide-y divide-slate-100 text-xs">
            {q.data.map((m) => (
              <li key={m.id} className="flex flex-wrap gap-2 py-1">
                <span className="w-24 text-slate-500">{fmtDateTime(m.sent_at ?? m.created_at)}</span>
                <span>{KIND_NAME[m.kind] ?? m.kind} · {t(`${examName[m.bot]} bot`, `${examName[m.bot]}-бот`)}{m.student ? ` · ${m.student}` : ""}</span>
                <span className={m.status === "failed" ? "text-red-700" : m.status === "sent" ? "text-emerald-700" : "text-slate-500"}>
                  {STATUS_NAME[m.status] ?? m.status}{m.error && `: ${m.error}`}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </details>
  );
}

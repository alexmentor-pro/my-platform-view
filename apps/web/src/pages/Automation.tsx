import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorText } from "../lib/api";
import { useT } from "../lib/i18n";
import { Card, ErrorLine } from "../lib/ui";

interface Settings {
  reminders: boolean; practice: boolean; weekly_report: boolean; bridge_ready: boolean;
  texts: Record<string, string>;
}

/** What the platform does by itself (master only, 25.12.2026). Reminders to students are off until
 *  the master has read the texts and switched them on. */
export function AutomationCard() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["automation"], queryFn: () => api<Settings>("/automation") });
  const save = useMutation({
    mutationFn: (json: Partial<Settings>) => api<Settings>("/automation", { method: "PUT", json }),
    onSuccess: (d) => qc.setQueryData(["automation"], d),
  });
  const d = q.data;
  if (!d) return null;
  const names: Record<string, string> = {
    hw_new: t("Homework given", "Задали домашку"),
    hw_new_open: t("Homework given, no deadline", "Задали домашку без срока"),
    hw_due: t("The day before the deadline, at 15:00, if it is not handed in", "За день до срока, в 15:00, если не сдана"),
    hw_nudge: t("The “remind” button", "Кнопка «напомнить»"),
    slot_moved: t("A class was moved", "Перенесли занятие"),
    practice: t("“Going over mistakes” is ready", "Готова «Работа над ошибками»"),
  };
  const row = (key: "reminders" | "practice" | "weekly_report", title: string, note: string, disabled = false) => (
    <label className="flex items-start gap-2 text-sm">
      <input type="checkbox" className="mt-1" checked={d[key]} disabled={save.isPending || (disabled && !d[key])} onChange={(e) => save.mutate({ [key]: e.target.checked })} />
      <span><span className="font-medium">{title}</span><span className="block text-xs text-slate-500">{note}</span></span>
    </label>
  );
  return (
    <Card title={t("Done by itself", "Автоматически")}>
      <div className="space-y-3">
        {row("reminders", t("Reminders to students in Telegram", "Напоминания ученикам в Telegram"),
          d.bridge_ready ? t("From the student's bot, 10:00–21:00 Moscow time.", "От бота ученика, с 10:00 до 21:00 по Москве.")
            : t("The script on the bots' server has to be updated first.", "Сначала нужно обновить скрипт-мост на сервере ботов."), !d.bridge_ready)}
        <details className="pl-6 text-sm">
          <summary className="cursor-pointer text-brand">{t("Texts of the messages", "Тексты сообщений")}</summary>
          <ul className="mt-2 space-y-2">
            {Object.entries(d.texts).map(([k, text]) => (
              <li key={k}><p className="text-xs text-slate-500">{names[k] ?? k}</p>
                <p className="whitespace-pre-line rounded-lg bg-slate-50 p-2">{text.replace("{when}", k === "slot_moved" ? "вт 29.12, 18:00" : "29.12, 23:59").replace("{url}", k === "slot_moved" ? `${location.origin}/` : `${location.origin}/a/123`)}</p></li>
            ))}
          </ul>
        </details>
        {row("practice", t("Going over mistakes", "Работа над ошибками"),
          t("Three days after a mistake the student gets the questions they got wrong once more: about five minutes of work, each twice at most.", "Через три дня после ошибки ученик ещё раз получает вопросы, где ошибся: работы минут на пять, каждый вопрос не больше двух раз."))}
        {row("weekly_report", t("Weekly report in Telegram", "Отчёт за неделю в Telegram"),
          t("On Mondays at 9:00 to your own chat with the EGE bot: lessons and what to pay to whom.", "По понедельникам в 9:00 в ваш чат с ботом ЕГЭ: сколько уроков и кому сколько заплатить."))}
      </div>
      {save.error && <ErrorLine text={errorText(save.error)} />}
    </Card>
  );
}

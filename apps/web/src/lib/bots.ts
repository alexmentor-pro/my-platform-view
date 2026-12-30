import { useLoginOptions } from "./auth";

/** Which Telegram bot a student's course belongs to (12.12.2026). The usernames come from the
 *  server's sign-in settings (docs/telegram-login.md); these are the same ones, for a server without them. */
const BOTS: Record<string, string> = { ege: "lexmentor24_bot", ielts: "alexzeller_bot" };

export function useCourseBot(product: string | null | undefined): string | null {
  const opts = useLoginOptions();
  const code = product === "ielts" ? "ielts" : "ege";
  const name = opts?.telegram_widgets?.find((b) => b.bot === code)?.username || BOTS[code];
  return name ? `https://t.me/${name.replace(/^@/, "")}` : null;
}

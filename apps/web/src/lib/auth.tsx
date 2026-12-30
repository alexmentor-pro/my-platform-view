import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, type Me } from "./api";
import { trTable } from "./i18n";

export function useMe() {
  return useQuery<Me | null>({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api<Me>("/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 60_000,
  });
}

export interface TelegramWidgetBot {
  bot: "ege" | "ielts";
  username: string;
}

interface LoginOptions {
  email_login: boolean; // a student can ask for a sign-in link on the login page
  mail: boolean; // the link goes by e-mail (a mail service set up, or a dev machine)
  bot: boolean; // the link goes through the ЕГЭ / IELTS bot (stage 11)
  telegram_link?: boolean; // «🎓 Открыть платформу» in the bots signs students in
  telegram_widgets?: TelegramWidgetBot[]; // «Войти через Telegram» buttons (Login Widget)
}

/** Where sign-in links go; undefined while loading. */
export function useLoginOptions(): LoginOptions | undefined {
  const q = useQuery({
    queryKey: ["auth-options"],
    queryFn: () => api<LoginOptions>("/auth/options"),
    staleTime: Infinity,
    retry: false,
  });
  return q.isError ? { email_login: true, mail: true, bot: false } : q.data;
}

/** Can students ask for a sign-in link themselves (by e-mail or through the bot)? When not,
 *  a student who signed out asks the teacher for a new invite link. undefined while loading. */
export function useEmailLogin(): boolean | undefined {
  return useLoginOptions()?.email_login;
}

export function useLogout() {
  const qc = useQueryClient();
  return async () => {
    await api("/auth/logout", { method: "POST" });
    // Keep the "me" query (its observer drives the screen) and drop the rest.
    // qc.clear() would detach the observer and the page would not switch to login.
    qc.setQueryData(["me"], null);
    qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
  };
}

export const roleName = trTable<Me["role"]>({
  master: ["Admin", "Мастер"],
  teacher: ["Teacher", "Учитель"],
  student: ["Student", "Ученик"],
});

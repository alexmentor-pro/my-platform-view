import { useState } from "react";
import { useT } from "./i18n";

export function CopyButton({ text, label }: { text: string; label?: string }) {
  const t = useT();
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="rounded-md border border-slate-300 px-2 py-1 text-xs hover:bg-slate-50"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        } catch {
          window.prompt(t("Copy the link:", "Скопируйте ссылку:"), text);
        }
      }}
    >
      {done ? t("Copied", "Скопировано") : label ?? t("Copy", "Копировать")}
    </button>
  );
}

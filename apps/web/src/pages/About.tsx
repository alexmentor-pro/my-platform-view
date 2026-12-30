import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, ExternalLink, FileText, Paperclip, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { videoEmbed } from "../blocks/Views";
import { api, errorText } from "../lib/api";
import { RichText } from "../lib/text";
import { Avatar, Button, Card, Empty, ErrorLine, Field } from "../lib/ui";
import { useT } from "../lib/i18n";

/** «About the tutor» (11.12.2026): the teacher's own page. Students open it from the teacher's photo;
 *  the teacher edits it in «Profile». Later the public site alexmentor.ru will show the same data. */

export interface AboutItem {
  id: string;
  kind: "image" | "video" | "file" | "link";
  title: string;
  url: string;
  file_name: string;
}
export interface About {
  id: number;
  full_name: string;
  avatar_url: string | null;
  headline: string;
  bio: string;
  items: AboutItem[];
}

export function useAbout(teacherId: number | null | undefined) {
  return useQuery({
    queryKey: ["about", teacherId],
    queryFn: () => api<About>(`/users/${teacherId}/about`),
    enabled: !!teacherId,
  });
}

/** The page as a student sees it. */
export function AboutView({ a }: { a: About }) {
  const t = useT();
  const photos = a.items.filter((x) => x.kind === "image");
  const videos = a.items.filter((x) => x.kind === "video" || (x.kind === "link" && videoEmbed(x.url)));
  const links = a.items.filter((x) => x.kind === "file" || (x.kind === "link" && !videoEmbed(x.url)));
  const empty = !a.headline && !a.bio && !a.items.length;
  return (
    <article className="space-y-5">
      <header className="flex flex-col items-center gap-4 rounded-2xl border border-slate-200 bg-white p-6 text-center sm:flex-row sm:text-left">
        <Avatar name={a.full_name} url={a.avatar_url} size={112} />
        <div className="min-w-0">
          <p className="text-xs font-medium uppercase tracking-wide text-brand">{t("About the tutor", "О преподавателе")}</p>
          <h1 className="text-2xl font-semibold text-ink">{a.full_name}</h1>
          {a.headline && <p className="mt-1 text-slate-600">{a.headline}</p>}
        </div>
      </header>
      {empty && <Card><Empty>{t("The teacher hasn't written about themselves yet.", "Учитель пока ничего о себе не написал.")}</Empty></Card>}
      {a.bio && (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 font-serif text-[1.0625rem] leading-relaxed">
          <RichText text={a.bio} />
        </section>
      )}
      {videos.length > 0 && (
        <section className="grid gap-4 md:grid-cols-2">
          {videos.map((v) => (
            <figure key={v.id} className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
              {v.kind === "video" ? (
                <video controls preload="metadata" src={v.url} className="aspect-video w-full bg-black" />
              ) : (
                <iframe src={videoEmbed(v.url)!} title={v.title || "video"} allowFullScreen className="aspect-video w-full"
                  allow="autoplay; fullscreen; picture-in-picture" />
              )}
              {v.title && <figcaption className="px-4 py-2 text-sm text-slate-600">{v.title}</figcaption>}
            </figure>
          ))}
        </section>
      )}
      {photos.length > 0 && (
        <section className="grid grid-cols-2 gap-3 sm:grid-cols-3">
          {photos.map((p) => (
            <figure key={p.id} className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
              <a href={p.url} target="_blank" rel="noopener noreferrer"><img src={p.url} alt={p.title} className="aspect-square w-full object-cover" /></a>
              {p.title && <figcaption className="px-3 py-1.5 text-xs text-slate-600">{p.title}</figcaption>}
            </figure>
          ))}
        </section>
      )}
      {links.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white p-2">
          {links.map((l) => (
            <a key={l.id} href={l.url} target="_blank" rel="noopener noreferrer"
              className="flex items-center gap-3 rounded-lg px-3 py-2.5 hover:bg-slate-50">
              {l.kind === "file" ? <FileText size={18} className="shrink-0 text-brand" /> : <ExternalLink size={18} className="shrink-0 text-brand" />}
              <span className="min-w-0 flex-1 truncate text-ink">{l.title || l.file_name || l.url}</span>
            </a>
          ))}
        </section>
      )}
    </article>
  );
}

/** Student: /tutor */
export function MyTutorPage({ teacherId }: { teacherId: number | null | undefined }) {
  const t = useT();
  const q = useAbout(teacherId);
  if (!teacherId) return <Card><Empty>{t("No teacher yet.", "Учитель пока не назначен.")}</Empty></Card>;
  if (q.isLoading) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (!q.data) return <Card><ErrorLine text={errorText(q.error)} /></Card>;
  return <AboutView a={q.data} />;
}

const KIND_LABEL: Record<AboutItem["kind"], [string, string]> = {
  image: ["photo", "фото"],
  video: ["video", "видео"],
  file: ["document", "документ"],
  link: ["link", "ссылка"],
};

/** Staff: «About me» in «Profile» — text, photos, video, documents, links; saved as one page. */
export function AboutEditor({ meId }: { meId: number }) {
  const t = useT();
  const qc = useQueryClient();
  const q = useAbout(meId);
  const [headline, setHeadline] = useState("");
  const [bio, setBio] = useState("");
  const [items, setItems] = useState<AboutItem[]>([]);
  const [link, setLink] = useState({ url: "", title: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const loaded = useRef(false);
  useEffect(() => {
    if (q.data && !loaded.current) {
      loaded.current = true;
      setHeadline(q.data.headline);
      setBio(q.data.bio);
      setItems(q.data.items);
    }
  }, [q.data]);
  const done = (a: About, text: string) => {
    qc.setQueryData(["about", meId], a);
    setItems(a.items);
    setError(null);
    setMsg(text);
    setTimeout(() => setMsg(null), 2500);
  };
  const body = (extra?: { url: string; title: string }) => ({
    headline,
    bio,
    items: [...items.map((x) => ({ id: x.id, title: x.title })), ...(extra?.url ? [{ url: extra.url, title: extra.title }] : [])],
  });
  const save = useMutation({
    mutationFn: (extra?: { url: string; title: string }) => api<About>("/auth/about", { method: "PUT", json: body(extra) }),
    onSuccess: (a) => {
      setLink({ url: "", title: "" });
      done(a, t("Saved", "Сохранено"));
    },
    onError: (e) => setError(errorText(e)),
  });
  const upload = useMutation({
    mutationFn: async (f: File) => {
      await api<About>("/auth/about", { method: "PUT", json: body() }); // keep unsaved text and order
      const fd = new FormData();
      fd.append("file", f);
      const r = await fetch("/api/auth/about/files", { method: "POST", body: fd, credentials: "include" });
      if (!r.ok) throw new Error(r.status === 413 ? t("The file is too large.", "Файл слишком большой.") : r.status === 422 ? t("This file type isn't allowed.", "Такой тип файла нельзя загрузить.") : String(r.status));
      return (await r.json()) as About;
    },
    onSuccess: (a) => done(a, t("Added", "Добавлено")),
    onError: (e) => setError(errorText(e)),
  });
  const move = (i: number, d: number) =>
    setItems((xs) => {
      const next = [...xs];
      [next[i], next[i + d]] = [next[i + d], next[i]];
      return next;
    });
  if (q.isLoading) return <Card title={t("About me (for students)", "Обо мне (для учеников)")}><Empty>{t("Loading…", "Загрузка…")}</Empty></Card>;
  return (
    <Card title={t("About me (for students)", "Обо мне (для учеников)")}>
      <p className="mb-3 text-sm text-slate-500">
        {t("Your students open this page from your photo. Later the main site alexmentor.ru will show it too.",
          "Ученики открывают эту страницу, нажав на ваше фото. Позже её покажет и основной сайт alexmentor.ru.")}
      </p>
      <div className="space-y-3">
        <Field label={t("One line about you", "Коротко о себе (одна строка)")} maxLength={200} value={headline}
          placeholder={t("EGE and IELTS tutor, 10 years of experience", "Репетитор ЕГЭ и IELTS, 10 лет опыта")}
          onChange={(e) => setHeadline(e.target.value)} />
        <label className="block text-sm">
          <span className="mb-1 block text-slate-600">{t("About me", "О себе")}</span>
          <textarea className="min-h-40 w-full rounded-lg border border-slate-300 px-3 py-2 outline-none focus:border-brand focus:ring-2 focus:ring-brand/20"
            maxLength={10000} value={bio} onChange={(e) => setBio(e.target.value)}
            placeholder={t("Education, experience, results of your students, how lessons go… **bold**, _italic_, lists with “- ”.",
              "Образование, опыт, результаты учеников, как проходят занятия… **жирный**, _курсив_, списки через «- ».")} />
        </label>

        <div>
          <p className="mb-1 text-sm text-slate-600">{t("Photos, video, documents, links", "Фото, видео, документы, ссылки")}</p>
          {!!items.length && (
            <ul className="mb-2 divide-y divide-slate-100 rounded-lg border border-slate-200">
              {items.map((x, i) => (
                <li key={x.id} className="flex items-center gap-2 px-3 py-2 text-sm">
                  <span className="w-20 shrink-0 text-xs text-slate-500">{t(...KIND_LABEL[x.kind])}</span>
                  <input className="min-w-0 flex-1 rounded border border-slate-200 px-2 py-1" value={x.title}
                    placeholder={x.file_name || x.url} aria-label={t("Caption", "Подпись")}
                    onChange={(e) => setItems((xs) => xs.map((y) => (y.id === x.id ? { ...y, title: e.target.value } : y)))} />
                  <button type="button" disabled={i === 0} onClick={() => move(i, -1)} className="text-slate-500 disabled:opacity-30" aria-label={t("Up", "Выше")}><ArrowUp size={16} /></button>
                  <button type="button" disabled={i === items.length - 1} onClick={() => move(i, 1)} className="text-slate-500 disabled:opacity-30" aria-label={t("Down", "Ниже")}><ArrowDown size={16} /></button>
                  <button type="button" onClick={() => setItems((xs) => xs.filter((y) => y.id !== x.id))} className="text-slate-400 hover:text-red-600" aria-label={t("Remove", "Убрать")}><Trash2 size={16} /></button>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <input ref={file} type="file" className="hidden" accept=".jpg,.jpeg,.png,.webp,.mp4,.webm,.mov,.pdf,.doc,.docx,.ppt,.pptx,.xlsx"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
            <Button type="button" variant="outline" disabled={upload.isPending} onClick={() => file.current?.click()}>
              <Paperclip size={15} className="mr-1 inline" />{upload.isPending ? t("Uploading…", "Загружаем…") : t("Add a file", "Добавить файл")}
            </Button>
            <span className="text-xs text-slate-500">{t("photo up to 10 MB, video up to 150 MB, document up to 25 MB", "фото до 10 МБ, видео до 150 МБ, документ до 25 МБ")}</span>
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <input className="min-w-48 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" type="url" placeholder={t("Link: YouTube, Rutube, VK video, a site…", "Ссылка: YouTube, Rutube, VK Видео, сайт…")}
              value={link.url} onChange={(e) => setLink({ ...link, url: e.target.value })} />
            <input className="w-48 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" placeholder={t("Caption", "Подпись")}
              value={link.title} onChange={(e) => setLink({ ...link, title: e.target.value })} />
            <Button type="button" variant="outline" disabled={!link.url || save.isPending} onClick={() => save.mutate(link)}>{t("Add the link", "Добавить ссылку")}</Button>
          </div>
        </div>

        <ErrorLine text={error} />
        <div className="flex flex-wrap items-center gap-3">
          <Button type="button" disabled={save.isPending} onClick={() => save.mutate(undefined)}>{save.isPending ? t("Saving…", "Сохраняем…") : t("Save", "Сохранить")}</Button>
          <button type="button" className="text-sm text-brand underline" onClick={() => setPreview(!preview)}>
            {preview ? t("Hide the preview", "Скрыть предпросмотр") : t("As students see it", "Как видят ученики")}
          </button>
          {msg && <span className="text-sm text-emerald-700">{msg}</span>}
        </div>
        {preview && q.data && (
          <div className="rounded-2xl bg-paper p-3">
            <AboutView a={{ ...q.data, headline, bio, items }} />
          </div>
        )}
      </div>
    </Card>
  );
}

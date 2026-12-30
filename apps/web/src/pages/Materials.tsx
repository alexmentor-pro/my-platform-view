import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, BookOpen, Database, ExternalLink, FileText, ListChecks, Mic, Pencil, PlayCircle, Presentation, Trash2 } from "lucide-react";
import { lazy, Suspense, useState, type FormEvent, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { fmtDate } from "../lib/access";
import { api, errorText } from "../lib/api";
import { Button, Card, Empty, ErrorLine, Field, Select, examName } from "../lib/ui";
import { MarkdownDoc } from "../lib/text";
import { tileImage } from "../lib/tileImages";
import { BlockView } from "../blocks/Views";
import { useT } from "../lib/i18n";

const PdfPages = lazy(() => import("../blocks/PdfPages"));

type MaterialKind = "link" | "pdf" | "document" | "video_course";
type FileKind = "pdf" | "markdown" | "video";
type MaterialSection = "resources" | "webinar_notes";

interface MaterialFile {
  key: string;
  kind: FileKind;
  title: string;
  cards?: boolean; // word-card sets from a course under this text (Vocabulary Database topics)
}

export interface Material {
  id: number;
  title: string;
  description: string;
  url: string;
  free: boolean;
  homework_only: boolean; // not in the students' Materials: opened from a homework it is attached to
  exam_code: string | null;
  position: number;
  kind: MaterialKind;
  section: MaterialSection;
  topic: string | null;
  webinar_date: string | null;
  files: MaterialFile[];
}

export function useMyMaterials(staff = false) {
  return useQuery({
    queryKey: [staff ? "staff-materials" : "my-materials"],
    queryFn: async () => staff
      ? { full: true, items: await api<Material[]>("/materials") }
      : api<{ full: boolean; items: Material[] }>("/my/materials"),
  });
}

function MaterialLink({ item, children, className }: { item: Material; children: ReactNode; className?: string }) {
  return item.kind === "link"
    ? <a href={item.url} className={className} target="_blank" rel="noopener noreferrer">{children}</a>
    : <Link to={`/materials/${item.id}`} className={className}>{children}</Link>;
}

/** Free materials use the same routes as the full catalogue. */
export function MaterialLinks({ items }: { items: Material[] }) {
  const t = useT();
  if (!items.length) return <Empty>{t("Nothing here yet.", "Пока ничего нет.")}</Empty>;
  return (
    <ul className="divide-y divide-slate-100">
      {items.map((m) => (
        <li key={m.id}>
          <MaterialLink item={m} className="group flex items-start gap-3 py-3">
            {m.kind === "link" ? <ExternalLink size={16} className="mt-1 shrink-0 text-brand" /> : <FileText size={16} className="mt-1 shrink-0 text-brand" />}
            <span className="min-w-0">
              <span className="block font-medium text-ink group-hover:text-brand">{m.title}</span>
              {m.description && <span className="block text-sm text-slate-500">{m.description}</span>}
              {m.kind === "link" && <span className="text-xs text-slate-500">{t("External site", "Внешний сайт")}</span>}
            </span>
          </MaterialLink>
        </li>
      ))}
    </ul>
  );
}

/** An icon and a tint for a material, guessed from its title (11.12.2026). */
function look(m: Material): { Icon: typeof FileText; tint: string } {
  const s = `${m.title} ${m.description}`.toLowerCase();
  const tints = [
    "from-brand/15 to-brand/5 text-brand",
    "from-accent/20 to-accent/5 text-accent-800",
    "from-emerald-200/60 to-emerald-50 text-emerald-800",
    "from-indigo-50 to-white text-indigo-700",
  ];
  const tint = tints[m.id % tints.length];
  if (/video|видео|course|курс/.test(s)) return { Icon: PlayCircle, tint };
  if (/speaking|говорен|устн/.test(s)) return { Icon: Mic, tint };
  if (/database|база|vocabulary|слов|word/.test(s)) return { Icon: Database, tint };
  if (/algorithm|алгоритм|structure|структур|шаблон|template/.test(s)) return { Icon: ListChecks, tint };
  if (/book|workbook|тетрад|книг|practice/.test(s)) return { Icon: BookOpen, tint };
  return { Icon: FileText, tint };
}

interface MyNote {
  id: number;
  title: string;
  held_at: string;
}

const tile =
  "hub-tile group flex aspect-square min-w-0 flex-col rounded-2xl border border-slate-200 p-3 text-left shadow-sm transition hover:-translate-y-0.5 hover:border-brand/40 hover:shadow-md sm:p-4";

/** A square picture for a tile (public/tiles, 13.12.2026), or the given icon when there is none. */
function TileArt({ title, children }: { title: string; children: ReactNode }) {
  const t = useT();
  const src = tileImage(title);
  if (!src) return <>{children}</>;
  return (
    <img src={src} width={512} height={512} loading="lazy" alt={t(`Illustration: ${title}`, `Иллюстрация: ${title}`)}
      className="aspect-square h-14 w-14 shrink-0 rounded-xl object-cover sm:h-20 sm:w-20" />
  );
}

/** Student catalogue with square tiles and a dedicated list of notes by topic (section
 *  «webinar_notes»): students never see the word «вебинар» (the owner, 26.12.2026). */
export function MyMaterials({ staff = false }: { staff?: boolean }) {
  const t = useT();
  const q = useMyMaterials(staff);
  const notes = useQuery({
    queryKey: ["my-notes"], queryFn: () => api<MyNote[]>("/my/notes"), enabled: !staff,
  });
  const items = (q.data?.items ?? []).filter((item) => item.section === "resources");
  // a teacher sees what the master has opened: no empty «Webinar notes» tile
  const webinars = !staff || !!q.data?.items.some((item) => item.section === "webinar_notes");
  return (
    <section className="space-y-4">
      <h2 className="hub-title">{t("Materials", "Материалы")}</h2>
      {q.isLoading ? (
        <Empty>{t("Loading…", "Загрузка…")}</Empty>
      ) : q.isError ? <ErrorLine text={errorText(q.error)} /> : !webinars && !items.length ? (
        <Empty>{t("No materials have been opened for you yet.", "Вам пока не открыли материалы.")}</Empty>
      ) : (
        <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3 lg:grid-cols-4">
          {webinars && <li>
            <Link to="/materials/webinars" className={tile}>
              <TileArt title="Notes by topic">
                <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent-50 text-accent-800"><Presentation size={22} strokeWidth={1.8} /></span>
              </TileArt>
              <span className="mt-auto font-serif text-base font-semibold leading-snug text-ink group-hover:text-brand sm:text-lg">{t("Notes by topic", "Конспекты по темам")}</span>
              <span className="text-xs text-slate-600">{t("PDFs by topic", "PDF по темам")}</span>
            </Link>
          </li>}
          {items.map((m) => {
            const { Icon, tint } = look(m);
            return (
              <li key={m.id}>
                <MaterialLink item={m} className={tile}>
                  <TileArt title={m.title}>
                    <span className={`flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br ${tint}`}>
                      <Icon size={22} strokeWidth={1.8} />
                    </span>
                  </TileArt>
                  <span className="mt-auto line-clamp-3 font-serif text-base font-semibold leading-snug text-ink group-hover:text-brand sm:text-lg">{m.title}</span>
                  {m.description && <span className="line-clamp-2 text-xs text-slate-600">{m.description}</span>}
                  {m.kind === "link" && <span className="text-xs text-slate-500">{t("External site", "Внешний сайт")} ↗</span>}
                  {staff && m.homework_only && <span className="text-xs font-medium text-accent-800">
                    📎 {t("Students get it with a homework", "Ученикам — только с домашкой")}</span>}
                </MaterialLink>
              </li>
            );
          })}
        </ul>
      )}
      {!!notes.data?.length && (
        <div>
          <h3 className="mb-1 text-lg font-semibold text-ink">{t("Lesson notes", "Конспекты уроков")}</h3>
          <ul>
            {notes.data.slice(0, 12).map((n) => (
              <li key={n.id}>
                <Link to={`/notes/${n.id}`} className="hub-line">
                  <span className="font-semibold text-ink">{n.title || t("Lesson", "Урок")}</span>
                  <small>{fmtDate(n.held_at)} →</small>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export function WebinarNotes({ staff = false }: { staff?: boolean }) {
  const t = useT();
  const q = useMyMaterials(staff);
  const notes = (q.data?.items ?? []).filter((item) => item.section === "webinar_notes")
    .sort((a, b) => (b.webinar_date ?? "").localeCompare(a.webinar_date ?? "") || a.position - b.position);
  return (
    <section className="space-y-4">
      <Link to="/materials" className="text-sm text-brand">← {t("Materials", "Материалы")}</Link>
      <h2 className="hub-title">{t("Notes by topic", "Конспекты по темам")}</h2>
      {q.isPending ? <Empty>{t("Loading…", "Загрузка…")}</Empty> : q.isError ? <ErrorLine text={errorText(q.error)} />
        : !notes.length ? <Empty>{t("No notes have been published yet.", "Пока нет опубликованных конспектов.")}</Empty> : (
          <ul className="space-y-2">
            {notes.map((item) => (
              <li key={item.id}>
                <MaterialLink item={item} className="hub-line">
                  <span className="font-semibold text-ink">{item.topic || item.title}</span>
                  {item.webinar_date && <small>{fmtDate(item.webinar_date)}</small>}
                </MaterialLink>
              </li>
            ))}
          </ul>
        )}
    </section>
  );
}

const fileUrl = (id: number, key: string) => `/api/materials/${id}/files/${encodeURIComponent(key)}`;

function MaterialText({ id, file }: { id: number; file: MaterialFile }) {
  const t = useT();
  const url = fileUrl(id, file.key);
  const q = useQuery({
    queryKey: ["material-text", id, file.key],
    staleTime: 0,
    queryFn: async ({ signal }) => {
      const response = await fetch(url, { signal, cache: "no-store" });
      if (!response.ok) throw new Error(t("Could not open the text.", "Не удалось открыть текст."));
      return response.text();
    },
  });
  if (q.isPending) return <Empty>{t("Loading…", "Загрузка…")}</Empty>;
  if (q.isError) return <ErrorLine text={errorText(q.error)} />;
  return <article className="rounded-xl border border-slate-200 bg-white p-4 sm:p-6">
    <MarkdownDoc text={q.data} className="break-words" />
  </article>;
}

function MaterialVideo({ id, files }: { id: number; files: MaterialFile[] }) {
  const t = useT();
  const [key, setKey] = useState("");
  const [failed, setFailed] = useState("");
  const active = files.find((item) => item.key === key) ?? files[0];
  if (!active) return <Empty>{t("The videos are not available yet.", "Видео пока недоступны.")}</Empty>;
  return (
    <div className="grid items-start gap-3 md:grid-cols-[minmax(0,1fr)_16rem]">
      <div>
        <video key={active.key} className="w-full rounded-xl bg-ink" controls playsInline preload="metadata"
          src={fileUrl(id, active.key)} aria-label={active.title} onLoadedMetadata={() => setFailed("")}
          onError={() => setFailed(active.key)} />
        {failed === active.key && <ErrorLine text={t("This video is currently unavailable.", "Сейчас это видео недоступно.")} />}
      </div>
      <ol className="space-y-1">
        {files.map((item) => (
          <li key={item.key}>
            <button type="button" aria-pressed={item.key === active.key} onClick={() => { setFailed(""); setKey(item.key); }}
              className="hub-line w-full aria-pressed:border-brand aria-pressed:text-brand">{item.title}</button>
          </li>
        ))}
      </ol>
    </div>
  );
}

/** «Module 1 · Household Chores» → a small «Module 1» over «Household Chores»; «1. Travel» → «Travel». */
function TopicTitle({ title }: { title: string }) {
  const [head, ...rest] = title.replace(/^\d+\.\s*/, "").split(" · ");
  return (
    <span className="mt-auto min-w-0">
      {rest.length > 0 && <span className="block text-xs font-medium text-slate-600">{head}</span>}
      <span className="block font-serif text-base font-semibold leading-snug text-ink group-hover:text-brand sm:text-lg">
        {rest.length ? rest.join(" · ") : head}
      </span>
    </span>
  );
}

interface CardSet {
  id: number;
  title: string;
  lesson: string;
  shuffle: boolean;
  cards: { id: string; front: string; back: string; example: string; image: string }[];
}

/** Marks «знаю» / «ещё учу» stay in this browser only (a practice deck, nothing is graded). */
function storedMarks(id: number) {
  try {
    return JSON.parse(localStorage.getItem(`vocab-cards:${id}`) ?? "null") ?? undefined;
  } catch {
    return undefined;
  }
}

/** The topic's word-card sets, straight from the course lessons (GET …/files/{key}/cards). */
function TopicCards({ id, file }: { id: number; file: MaterialFile }) {
  const t = useT();
  const q = useQuery({
    queryKey: ["material-cards", id, file.key],
    queryFn: () => api<CardSet[]>(`/materials/${id}/files/${encodeURIComponent(file.key)}/cards`),
  });
  const [open, setOpen] = useState<number | null>(null);
  const [marks, setMarks] = useState<Record<number, unknown>>({});
  if (q.isPending) return <Empty>{t("Loading the cards…", "Загружаем карточки…")}</Empty>;
  if (q.isError) return <ErrorLine text={errorText(q.error)} />;
  if (!q.data.length) return null;
  const active = q.data.find((s) => s.id === open);
  function save(setId: number, value: unknown) {
    setMarks((m) => ({ ...m, [setId]: value }));
    try {
      localStorage.setItem(`vocab-cards:${setId}`, JSON.stringify(value));
    } catch {
      /* private mode: the marks live until the page closes */
    }
  }
  return (
    <section className="space-y-3" aria-label={t("Word cards", "Карточки")}>
      <h3 className="text-lg font-semibold text-ink">{t("Word cards", "Карточки")}</h3>
      <ul className="flex flex-wrap gap-2">
        {q.data.map((s) => (
          <li key={s.id}>
            <button type="button" aria-pressed={s.id === open} onClick={() => setOpen(s.id === open ? null : s.id)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-left text-sm hover:border-brand/40 aria-pressed:border-brand aria-pressed:text-brand">
              <span className="block font-medium">{s.title}</span>
              <span className="block text-xs text-slate-500">{s.lesson} · {s.cards.length}</span>
            </button>
          </li>
        ))}
      </ul>
      {active && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <BlockView id={active.id} type="cards"
            content={{ instruction: active.title, shuffle: active.shuffle, cards: active.cards }}
            value={marks[active.id] ?? storedMarks(active.id)} onChange={(v) => save(active.id, v)} />
        </div>
      )}
    </section>
  );
}

export function MaterialView({ staff = false }: { staff?: boolean }) {
  const t = useT();
  const { id } = useParams();
  const q = useQuery({
    queryKey: ["material", id],
    queryFn: () => api<Material>(`/materials/${id}`),
  });
  const m = q.data;
  const back = staff || m?.section !== "webinar_notes" ? "/materials" : "/materials/webinars";
  const pdf = m?.files.find((file) => file.kind === "pdf");
  const texts = m?.files.filter((file) => file.kind === "markdown") ?? [];
  // several texts in one material (Vocabulary Database: one per topic, 13.12.2026) → square tiles
  const [search, setSearch] = useSearchParams();
  const part = texts.length > 1 ? texts.find((file) => file.key === search.get("part")) : undefined;
  const md = texts.length > 1 ? part : texts[0];
  const showPdf = !!pdf && m?.kind !== "video_course" && !texts.length;
  const phone = typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse), (max-width: 767px)").matches;
  return (
    <section className="space-y-4">
      <Link to={back} className="text-sm text-brand">← {back === "/materials" ? t("Materials", "Материалы") : t("Notes by topic", "Конспекты по темам")}</Link>
      {q.isPending ? <Empty>{t("Loading…", "Загрузка…")}</Empty> :
        !m ? <Empty>{t("This material is unavailable.", "Материал недоступен.")}</Empty> : (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="hub-title">{m.topic || m.title}</h2>
            {pdf && <div className="flex flex-wrap gap-3 text-sm text-brand">
              <a href={fileUrl(m.id, pdf.key)} target="_blank" rel="noopener noreferrer">{t("Open PDF separately ↗", "Открыть PDF отдельно ↗")}</a>
              <a href={`${fileUrl(m.id, pdf.key)}?download=true`}>{t("Download PDF", "Скачать PDF")}</a>
            </div>}
          </div>
          {m.webinar_date && <p className="text-sm text-slate-500">{fmtDate(m.webinar_date)}</p>}
          {m.description && <p className="text-sm text-slate-600">{m.description}</p>}
          {m.kind === "link" && <a href={m.url} target="_blank" rel="noopener noreferrer"
            className="text-brand underline">{t("Open external site ↗", "Открыть внешний сайт ↗")}</a>}
          {m.kind === "video_course" && <MaterialVideo key={m.id} id={m.id} files={m.files.filter((file) => file.kind === "video")} />}
          {texts.length > 1 && !part && (
            <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3 lg:grid-cols-4">
              {texts.map((file) => (
                <li key={file.key}>
                  <button type="button" className={`${tile} w-full`} onClick={() => setSearch({ part: file.key })}>
                    <TileArt title={file.title}>
                      <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-brand/10 text-brand"><BookOpen size={22} strokeWidth={1.8} /></span>
                    </TileArt>
                    <TopicTitle title={file.title} />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {part && (
            <button type="button" onClick={() => setSearch({})} className="text-sm text-brand">
              ← {t("All topics", "Все топики")} · <b>{part.title.replace(/^\d+\.\s*/, "")}</b>
            </button>
          )}
          {md && <MaterialText key={md.key} id={m.id} file={md} />}
          {md?.cards && <TopicCards key={`cards-${md.key}`} id={m.id} file={md} />}
          {pdf && (showPdf || m.kind === "video_course") && (
            // phones and tablets draw the pages themselves (a PDF in a frame is blank or one page there)
            phone ? <Suspense fallback={<Empty>{t("Opening the PDF…", "Открываем PDF…")}</Empty>}>
              <PdfPages url={fileUrl(m.id, pdf.key)} title={pdf.title} />
            </Suspense> : <iframe title={pdf.title} src={fileUrl(m.id, pdf.key)} loading="lazy"
              className="h-[70dvh] min-h-80 w-full rounded-xl border border-slate-200 bg-white" />
          )}
          {m.kind !== "link" && !m.files.length && m.kind !== "video_course" &&
            <Empty>{t("No files have been published yet.", "Файлы пока не опубликованы.")}</Empty>}
        </>
      )}
    </section>
  );
}

const blank = {
  title: "", description: "", url: "", free: false, homework_only: false, exam_code: "",
  kind: "link" as MaterialKind, section: "resources" as MaterialSection, topic: "", webinar_date: "",
};
type Draft = typeof blank;

function MaterialForm({ initial, onSave, onCancel, busy, error }: {
  initial: Draft;
  onSave: (d: Draft) => void;
  onCancel?: () => void;
  busy: boolean;
  error: string | null;
}) {
  const t = useT();
  const [d, setD] = useState<Draft>(initial);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setD((x) => ({ ...x, [k]: v }));
  function submit(e: FormEvent) {
    e.preventDefault();
    onSave(d);
  }
  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("Title", "Название")} required maxLength={200} value={d.title} onChange={(e) => set("title", e.target.value)} />
        <Select label={t("Type", "Тип")} value={d.kind} onChange={(e) => set("kind", e.target.value as MaterialKind)}>
          <option value="link">{t("External site", "Внешний сайт")}</option>
          <option value="pdf">PDF</option>
          <option value="document">{t("Document", "Документ")}</option>
          <option value="video_course">{t("Video course", "Видеокурс")}</option>
        </Select>
        {d.kind === "link" && <Field label={t("Link", "Ссылка")} type="url" required placeholder="https://…" maxLength={1000}
          value={d.url} onChange={(e) => set("url", e.target.value)} />}
        <Select label={t("Section", "Раздел")} value={d.section}
          onChange={(e) => set("section", e.target.value as MaterialSection)}>
          <option value="resources">{t("Resources", "Материалы")}</option>
          <option value="webinar_notes">{t("Webinar notes", "Конспекты вебинаров")}</option>
        </Select>
        {d.section === "webinar_notes" && <>
          <Field label={t("Topic", "Тема")} maxLength={200} value={d.topic} onChange={(e) => set("topic", e.target.value)} />
          <Field label={t("Webinar date", "Дата вебинара")} type="date" value={d.webinar_date}
            onChange={(e) => set("webinar_date", e.target.value)} />
        </>}
      </div>
      <Field label={t("Description (optional)", "Описание (по желанию)")} maxLength={500} value={d.description}
        onChange={(e) => set("description", e.target.value)} />
      <div className="grid items-end gap-3 sm:grid-cols-2">
        <Select label={t("Who for", "Для кого")} value={d.exam_code} onChange={(e) => set("exam_code", e.target.value)}>
          <option value="">{t("All students", "Все ученики")}</option>
          <option value="ege">{t("EGE students", "Ученики ЕГЭ")}</option>
          <option value="ielts">{t("IELTS students", "Ученики IELTS")}</option>
        </Select>
        <label className="flex items-start gap-2 pb-2 text-sm">
          <input type="checkbox" className="mt-1" checked={d.free} onChange={(e) => set("free", e.target.checked)} />
          <span>
            {t(<><b className="font-medium">Free</b> — students without payment see it too (a free account through Telegram)</>,
              <><b className="font-medium">Бесплатно</b> — видят и ученики без оплаты (бесплатный аккаунт через Telegram)</>)}
          </span>
        </label>
      </div>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-1" checked={d.homework_only} onChange={(e) => set("homework_only", e.target.checked)} />
        <span>
          {t(<><b className="font-medium">Only with a homework</b> — not in the students’ Materials; a student opens it when a teacher attaches it to their homework (📎)</>,
            <><b className="font-medium">Только с домашкой</b> — нет в «Материалах» ученика; ученик открывает его, когда учитель прикрепил его к домашке (📎)</>)}
        </span>
      </label>
      <ErrorLine text={error} />
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>{busy ? t("Saving…", "Сохраняем…") : t("Save", "Сохранить")}</Button>
        {onCancel && <Button type="button" variant="outline" onClick={onCancel}>{t("Cancel", "Отмена")}</Button>}
      </div>
    </form>
  );
}

const toBody = ({ url, ...draft }: Draft) => ({
  ...draft,
  ...(draft.kind === "link" ? { url } : {}),
  exam_code: draft.exam_code || null,
  topic: draft.section === "webinar_notes" ? draft.topic || null : null,
  webinar_date: draft.section === "webinar_notes" ? draft.webinar_date || null : null,
});

function MaterialFilesAdmin({ material, onChange }: { material: Material; onChange: () => void }) {
  const t = useT();
  const [slot, setSlot] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const path = `/materials/${material.id}/files`;
  const accepts = { pdf: ".pdf", document: ".pdf,.md", video_course: ".mp4,.pdf", link: "" };

  async function doChange(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      onChange();
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function upload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const file = data.get("file");
    if (!(file instanceof File) || !file.name) return;
    const ext = file.name.split(".").at(-1)?.toLowerCase();
    const kind = { pdf: "pdf", md: "markdown", mp4: "video" }[ext ?? ""];
    if (!kind) {
      setError(t("Choose a PDF, Markdown or MP4 file.", "Выберите PDF, Markdown или MP4."));
      return;
    }
    data.set("kind", kind);
    if (!String(data.get("title") ?? "").trim()) data.set("title", file.name.slice(0, 200));
    if (slot) data.set("key", slot);
    if (await doChange(() => api(path, { method: "POST", body: data }))) {
      form.reset();
      setSlot("");
    }
  }

  return (
    <details className="mt-2 text-sm">
      <summary className="cursor-pointer font-medium text-brand">{t("Files", "Файлы")} ({material.files.length})</summary>
      <div className="mt-2 space-y-2">
        {material.files.map((file) => (
          <div className="flex flex-wrap items-center gap-2" key={file.key}>
            <a className="text-brand underline" href={fileUrl(material.id, file.key)}
              target="_blank" rel="noopener noreferrer">{file.title}</a>
            <button type="button" disabled={busy} className="rounded border border-slate-300 px-2 py-1"
              onClick={() => setSlot(file.key)}>{t("Replace", "Заменить")}</button>
            <button type="button" disabled={busy} className="rounded border border-red-200 px-2 py-1 text-red-700"
              onClick={() => {
                if (confirm(t(`Remove “${file.title}”?`, `Удалить «${file.title}»?`))) {
                  void doChange(() => api(`${path}/${encodeURIComponent(file.key)}`, { method: "DELETE" }));
                  if (slot === file.key) setSlot("");
                }
              }}>{t("Remove", "Удалить")}</button>
          </div>
        ))}
        <form onSubmit={upload} className="flex flex-wrap items-end gap-2">
          <label className="space-y-1">
            <span className="block">{slot ? t("Replacement file", "Файл для замены") : t("New file", "Новый файл")}</span>
            <input type="file" name="file" required disabled={busy} accept={accepts[material.kind]} className="max-w-full" />
          </label>
          <Field name="title" label={t("File title (optional)", "Название файла (необязательно)")} maxLength={200} />
          <Button type="submit" disabled={busy}>{busy ? t("Uploading…", "Загрузка…") : t("Upload", "Загрузить")}</Button>
          {slot && <Button type="button" variant="outline" disabled={busy} onClick={() => setSlot("")}>
            {t("Cancel replacement", "Отменить замену")}</Button>}
        </form>
        <ErrorLine text={error} />
      </div>
    </details>
  );
}

/** Master: /materials */
export function MaterialsAdmin() {
  const t = useT();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["materials"], queryFn: () => api<Material[]>("/materials") });
  const [editing, setEditing] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const refresh = () => {
    for (const key of ["materials", "staff-materials", "my-materials", "material", "material-text"]) {
      void qc.invalidateQueries({ queryKey: [key] });
    }
  };
  const save = useMutation({
    mutationFn: ({ id, body }: { id: number | null; body: object }) =>
      id === null
        ? api<Material>("/materials", { method: "POST", json: body })
        : api<Material>(`/materials/${id}`, { method: "PATCH", json: body }),
    onSuccess: () => {
      setEditing(null);
      setAdding(false);
      setError(null);
      refresh();
    },
    onError: (e) => setError(errorText(e)),
  });
  const remove = useMutation({
    mutationFn: (id: number) => api(`/materials/${id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  const items = list.data ?? [];
  // webinar notes sit in their own folder (13.12.2026); arrows move within the folder or the main list
  const resources = items.filter((m) => m.section !== "webinar_notes");
  const webinars = items.filter((m) => m.section === "webinar_notes");
  async function move(list: Material[], i: number, dir: -1 | 1) {
    const a = list[i];
    const b = list[i + dir];
    if (!a || !b) return;
    // positions may repeat (old rows): give both distinct ones
    const pa = b.position === a.position ? a.position + dir : b.position;
    await api(`/materials/${a.id}`, { method: "PATCH", json: { position: pa } });
    await api(`/materials/${b.id}`, { method: "PATCH", json: { position: a.position } });
    refresh();
  }

  const renderRow = (m: Material, i: number, list: Material[]) => (
              <li key={m.id} className="py-3">
                {editing === m.id ? (
                  <MaterialForm busy={save.isPending} error={error}
                    initial={{
                      title: m.title, description: m.description, url: m.url, free: m.free, homework_only: m.homework_only,
                      exam_code: m.exam_code ?? "",
                      kind: m.kind, section: m.section, topic: m.topic ?? "", webinar_date: m.webinar_date ?? "",
                    }}
                    onSave={(d) => save.mutate({ id: m.id, body: toBody(d) })} onCancel={() => setEditing(null)} />
                ) : (
                  <div className="flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <MaterialLink item={m} className="font-medium text-ink hover:text-brand">
                        {m.title}
                      </MaterialLink>
                      <span className="ml-2 inline-flex gap-1 align-middle text-xs">
                        {m.free && <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-emerald-700">{t("free", "бесплатно")}</span>}
                        {m.homework_only && <span className="rounded bg-accent-50 px-1.5 py-0.5 text-accent-800">📎 {t("only with a homework", "только с домашкой")}</span>}
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                          {m.exam_code ? examName[m.exam_code] ?? m.exam_code : t("all", "все")}
                        </span>
                      </span>
                      {m.description && <p className="text-sm text-slate-500">{m.description}</p>}
                      {m.kind === "link" ? <p className="truncate text-xs text-slate-400">{m.url}</p>
                        : <MaterialFilesAdmin material={m} onChange={refresh} />}
                    </div>
                    <div className="flex shrink-0 items-center gap-1 text-slate-500">
                      <button title={t("Up", "Выше")} disabled={i === 0} onClick={() => move(list, i, -1)} className="rounded p-1 hover:bg-slate-100 disabled:opacity-30"><ArrowUp size={16} /></button>
                      <button title={t("Down", "Ниже")} disabled={i === list.length - 1} onClick={() => move(list, i, 1)} className="rounded p-1 hover:bg-slate-100 disabled:opacity-30"><ArrowDown size={16} /></button>
                      <button title={t("Edit", "Изменить")} onClick={() => { setEditing(m.id); setAdding(false); setError(null); }} className="rounded p-1 hover:bg-slate-100"><Pencil size={16} /></button>
                      <button title={t("Delete", "Удалить")} className="rounded p-1 hover:bg-red-50 hover:text-red-600"
                        onClick={() => { if (confirm(t(`Delete “${m.title}”?`, `Удалить «${m.title}»?`))) remove.mutate(m.id); }}>
                        <Trash2 size={16} />
                      </button>
                    </div>
                  </div>
                )}
              </li>
            );

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">{t("Materials", "Материалы")}</h1>
        <p className="mt-1 text-sm text-slate-500">
          {t("Manage resources and webinar notes. Free accounts see the items marked “Free” for their exam; items marked “only with a homework” open to a student only from a homework.",
            "Управляйте материалами и конспектами. Бесплатные аккаунты видят материалы своего экзамена с пометкой «Бесплатно»; материалы «только с домашкой» ученик открывает только из домашки.")}
        </p>
      </div>
      <Card
        title={t("List", "Список")}
        actions={!adding && <Button onClick={() => { setAdding(true); setEditing(null); setError(null); }}>{t("Add", "Добавить")}</Button>}
      >
        {adding && (
          <div className="mb-4 rounded-lg border border-slate-200 p-3">
            <MaterialForm initial={blank} busy={save.isPending} error={error}
              onSave={(d) => save.mutate({ id: null, body: toBody(d) })} onCancel={() => setAdding(false)} />
          </div>
        )}
        {list.isLoading ? (
          <Empty>{t("Loading…", "Загрузка…")}</Empty>
        ) : !items.length ? (
          <Empty>{t("Empty for now. Click “Add”.", "Пока пусто. Нажмите «Добавить».")}</Empty>
        ) : (
          <>
            <ul className="divide-y divide-slate-100">{resources.map((m, i) => renderRow(m, i, resources))}</ul>
            {webinars.length > 0 && (
              <details className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                <summary className="cursor-pointer py-1 font-medium text-ink">
                  📁 {t("Webinar notes", "Конспекты вебинаров")} · {webinars.length}
                </summary>
                <ul className="divide-y divide-slate-100">{webinars.map((m, i) => renderRow(m, i, webinars))}</ul>
              </details>
            )}
          </>
        )}
      </Card>
    </div>
  );
}

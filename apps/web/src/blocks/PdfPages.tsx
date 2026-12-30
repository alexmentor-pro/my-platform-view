import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import { useT } from "../lib/i18n";

/** A PDF drawn page by page inside the page (12.12.2026). Phones need it: Android Chrome shows
 *  nothing for a PDF in a frame and iPhone Safari only its first page. PDF.js (≈1.6 MB with its
 *  worker) loads only when a PDF is opened here; the file comes in ranges, pages are drawn as
 *  they come near the screen and dropped again far away, so a 150-page book stays light. */
export default function PdfPages({ url, title }: { url: string; title: string }) {
  const t = useT();
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    let opened: PDFDocumentProxy | null = null;
    setDoc(null);
    setFailed(false);
    (async () => {
      const pdfjs = await import("pdfjs-dist");
      const worker = (await import("pdfjs-dist/build/pdf.worker.min.mjs?url")).default;
      pdfjs.GlobalWorkerOptions.workerSrc = worker;
      opened = await pdfjs.getDocument({ url, withCredentials: true, disableAutoFetch: true, rangeChunkSize: 256 * 1024 }).promise;
      if (alive) setDoc(opened);
      else void opened.destroy();
    })().catch(() => alive && setFailed(true));
    return () => {
      alive = false;
      void opened?.destroy();
    };
  }, [url]);

  if (failed) return <p className="rounded-xl bg-white p-4 text-sm text-red-700">{t("Could not open the PDF. Try «Download PDF».", "Не удалось открыть PDF. Попробуйте «Скачать PDF».")}</p>;
  if (!doc) return <p className="rounded-xl bg-white p-4 text-sm text-slate-500">{t("Opening the PDF…", "Открываем PDF…")}</p>;
  return (
    <div className="space-y-2" aria-label={title}>
      <p className="text-xs text-slate-500">{t(`${doc.numPages} pages`, `Страниц: ${doc.numPages}`)}</p>
      {Array.from({ length: doc.numPages }, (_, i) => <PdfPage key={i} doc={doc} n={i + 1} />)}
    </div>
  );
}

function PdfPage({ doc, n }: { doc: PDFDocumentProxy; n: number }) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [ratio, setRatio] = useState(1.414); // A4 until the page tells its own size
  const [near, setNear] = useState(n <= 2);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { rootMargin: "1500px 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    if (!near) {
      c.width = c.height = 0; // far away: give the memory back
      return;
    }
    let task: RenderTask | null = null;
    let alive = true;
    (async () => {
      const page = await doc.getPage(n);
      if (!alive) return;
      const base = page.getViewport({ scale: 1 });
      setRatio(base.height / base.width);
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const width = box.current?.clientWidth || 360;
      const vp = page.getViewport({ scale: (width * dpr) / base.width });
      c.width = Math.floor(vp.width);
      c.height = Math.floor(vp.height);
      task = page.render({ canvas: c, viewport: vp });
      await task.promise;
    })().catch(() => {});
    return () => {
      alive = false;
      task?.cancel();
    };
  }, [near, doc, n]);

  return (
    <div ref={box} className="overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm" style={{ aspectRatio: `1 / ${ratio}` }}>
      <canvas ref={canvas} className="block h-full w-full" aria-label={`${n}`} />
    </div>
  );
}

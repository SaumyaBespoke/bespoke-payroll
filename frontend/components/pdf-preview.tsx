"use client";

import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";
import { Button, Notice } from "./ui";
import { ChevronLeft, ChevronRight } from "lucide-react";

export function PdfPreview({ url }: { url: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [document, setDocument] = useState<PDFDocumentProxy>();
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(100);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    let task:
      | ReturnType<(typeof import("pdfjs-dist"))["getDocument"]>
      | undefined;
    setDocument(undefined);
    setPage(1);
    setLoading(true);
    setError("");
    async function load() {
      try {
        const pdfjs = await import("pdfjs-dist");
        pdfjs.GlobalWorkerOptions.workerSrc = new URL(
          "pdfjs-dist/build/pdf.worker.min.mjs",
          import.meta.url,
        ).toString();
        const response = await fetch(url);
        const data = await response.arrayBuffer();
        if (!active) return;
        task = pdfjs.getDocument({
          data,
          enableXfa: false,
        });
        const result = await task.promise;
        if (active) setDocument(result);
      } catch {
        if (active) {
          setError(
            "The PDF could not be displayed. Use Download PDF to inspect the file.",
          );
          setLoading(false);
        }
      }
    }
    void load();
    return () => {
      active = false;
      void task?.destroy().catch(() => {});
    };
  }, [url]);
  useEffect(() => {
    if (!document) return;
    let active = true;
    let render: RenderTask | undefined;
    setLoading(true);
    setError("");
    async function draw() {
      try {
        const pdfPage = await document!.getPage(page);
        if (!active || !canvas.current) return;
        const viewport = pdfPage.getViewport({ scale: 2.5 });
        canvas.current.width = Math.ceil(viewport.width);
        canvas.current.height = Math.ceil(viewport.height);
        render = pdfPage.render({ canvas: canvas.current, viewport });
        await render.promise;
        if (active) setLoading(false);
      } catch {
        if (active) {
          setError("This page could not be displayed.");
          setLoading(false);
        }
      }
    }
    void draw();
    return () => {
      active = false;
      render?.cancel();
    };
  }, [document, page]);
  return (
    <section className="rounded-xl border border-line bg-canvas p-3 sm:p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <label className="flex items-center gap-2 text-xs text-muted">Zoom
          <select className="rounded border border-line bg-surface px-2 py-1" value={zoom} onChange={e => setZoom(Number(e.target.value))}>
            <option value={100}>Fit width</option><option value={125}>125%</option><option value={150}>150%</option>
          </select>
        </label>
        {document && (
          <div className="flex items-center gap-2">
            <Button
              variant="secondary"
              aria-label="Previous PDF page"
              disabled={page <= 1 || loading}
              onClick={() => setPage((p) => p - 1)}
            >
              <ChevronLeft size={16} />
            </Button>
            <span className="text-xs text-muted">
              {page} / {document.numPages}
            </span>
            <Button
              variant="secondary"
              aria-label="Next PDF page"
              disabled={page >= document.numPages || loading}
              onClick={() => setPage((p) => p + 1)}
            >
              <ChevronRight size={16} />
            </Button>
          </div>
        )}
      </div>
      {error && <Notice error>{error}</Notice>}
      {loading && (
        <p className="py-4 text-center text-sm text-muted" role="status">Loading PDF...</p>
      )}
      <div className="overflow-auto">
      <canvas
        ref={canvas}
        aria-label="Payslip document page"
        className={
          "mx-auto block h-auto max-w-none rounded-sm bg-white shadow-sm " +
          (zoom === 125 ? "w-[125%] " : zoom === 150 ? "w-[150%] " : "w-full ") +
          (loading || error ? "invisible" : "")
        }
      />
      </div>
    </section>
  );
}

import { useEffect, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { Button, Notice } from "./ui";
import { PdfPreview } from "./pdf-preview";
import { pdf } from "../lib/api";

export function DocumentWorkspace({ list, preview }: { list: ReactNode; preview?: ReactNode }) {
  return <div className={preview ? "grid items-start gap-4 xl:grid-cols-[minmax(320px,2fr)_minmax(0,3fr)]" : "space-y-4"}>
    <div className="min-w-0 rounded-xl border border-line bg-surface p-4">{list}</div>
    {preview && <div className="min-w-0 rounded-xl border border-line bg-surface xl:sticky xl:top-20">{preview}</div>}
  </div>;
}

export function DocumentPanel({ title, subtitle, onClose, onPrevious, onNext, actions, children, footer }: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
  actions?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return <section className="min-w-0 xl:flex xl:h-[calc(100dvh-9rem)] xl:flex-col">
    <header className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
      <div className="min-w-0"><h3 className="font-semibold">{title}</h3>{subtitle && <p className="text-xs text-muted">{subtitle}</p>}</div>
      <div className="flex flex-wrap items-center gap-1">
        {actions}
        <Button variant="ghost" aria-label="Previous employee" disabled={!onPrevious} onClick={onPrevious}><ChevronLeft size={16} /></Button>
        <Button variant="ghost" aria-label="Next employee" disabled={!onNext} onClick={onNext}><ChevronRight size={16} /></Button>
        <Button variant="ghost" aria-label="Close document" onClick={onClose}><X size={17} /></Button>
      </div>
    </header>
    <div className="min-w-0 p-3 sm:p-4 xl:min-h-0 xl:flex-1 xl:overflow-y-auto">{children}</div>
    {footer && <div className="flex shrink-0 flex-wrap justify-end gap-2 border-t border-line bg-surface p-3">{footer}</div>}
  </section>;
}

export function RemotePdfPreview({ path }: { path: string }) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    let objectUrl = "";
    setUrl("");
    setError("");
    void pdf(path).then(result => {
      objectUrl = result;
      if (active) setUrl(result);
      else URL.revokeObjectURL(result);
    }).catch(cause => {
      if (active) setError(cause instanceof Error ? cause.message : "Unable to retrieve document");
    });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);
  if (error) return <Notice error>{error}</Notice>;
  if (!url) return <p role="status" className="py-16 text-center text-sm text-muted">Loading document...</p>;
  return <PdfPreview url={url} />;
}

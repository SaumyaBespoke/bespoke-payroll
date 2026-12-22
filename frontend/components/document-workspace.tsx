import { useEffect, useState, type ReactNode } from "react";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { Button, Notice } from "./ui";
import { PdfPreview } from "./pdf-preview";
import { ApiError, pdf } from "../lib/api";

// Side by side from 1024px. Below that the preview covers the screen, so opening a document is
// always visible instead of appearing underneath the list.
export function DocumentWorkspace({ list, preview, panel = false }: { list: ReactNode; preview?: ReactNode; panel?: boolean }) {
  const columns = panel ? "lg:grid-cols-[minmax(0,1fr)_minmax(320px,380px)]" : "lg:grid-cols-2 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]";
  return <div className={preview ? "grid items-start gap-4 " + columns : "space-y-4"}>
    <div className="min-w-0 rounded-xl border border-line bg-surface p-4">{list}</div>
    {preview && <div className="fixed inset-0 z-30 min-w-0 overflow-y-auto bg-surface lg:sticky lg:inset-auto lg:top-20 lg:z-0 lg:overflow-visible lg:rounded-xl lg:border lg:border-line">{preview}</div>}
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
  return <section className="flex min-h-dvh min-w-0 flex-col lg:h-[calc(100dvh-7rem)] lg:min-h-0">
    <header className="sticky top-0 z-10 flex shrink-0 bg-surface lg:static lg:rounded-t-xl flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
      <div className="min-w-0"><h3 className="font-semibold">{title}</h3>{subtitle && <p className="text-xs text-muted">{subtitle}</p>}</div>
      <div className="flex flex-wrap items-center gap-1">
        {actions}
        {(onPrevious || onNext) && <><Button variant="ghost" aria-label="Previous employee" disabled={!onPrevious} onClick={onPrevious}><ChevronLeft size={16} /></Button>
        <Button variant="ghost" aria-label="Next employee" disabled={!onNext} onClick={onNext}><ChevronRight size={16} /></Button></>}
        <Button variant="ghost" aria-label="Close document" onClick={onClose}><X size={17} /></Button>
      </div>
    </header>
    <div className="min-w-0 flex-1 p-3 sm:p-4 lg:min-h-0 lg:overflow-y-auto">{children}</div>
    {footer && <div className="flex shrink-0 flex-wrap justify-end gap-2 sticky bottom-0 border-t border-line bg-surface p-3 lg:rounded-b-xl">{footer}</div>}
  </section>;
}

export function RemotePdfPreview({ path, unavailable }: { path: string; unavailable?: ReactNode }) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    let active = true;
    let objectUrl = "";
    setUrl("");
    setError("");
    setMissing(false);
    void pdf(path).then(result => {
      objectUrl = result;
      if (active) setUrl(result);
      else URL.revokeObjectURL(result);
    }).catch(cause => {
      if (!active) return;
      // The API answers 409 when the record is fine but its stored PDF is not.
      setMissing(cause instanceof ApiError && cause.status === 409);
      setError(cause instanceof Error ? cause.message : "Unable to retrieve document");
    });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);
  if (missing && unavailable) return <>{unavailable}</>;
  if (error) return <Notice error>{error}</Notice>;
  if (!url) return <p role="status" className="py-16 text-center text-sm text-muted">Loading document...</p>;
  return <PdfPreview url={url} />;
}

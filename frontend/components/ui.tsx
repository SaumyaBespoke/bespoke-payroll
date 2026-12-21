import { X, ChevronLeft, ChevronRight } from "lucide-react";
import {
  useLayoutEffect,
  useRef,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
} from "react";
import { label } from "../lib/api";

export function Button({
  variant = "primary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
}) {
  const palette = {
    primary: "bg-brand text-white hover:bg-brand-hover",
    secondary: "border border-line bg-surface text-ink hover:bg-canvas",
    danger: "bg-danger text-white hover:opacity-90",
    ghost: "text-brand hover:bg-brand-soft",
  };
  return (
    <button
      type="button"
      className={
        "inline-flex min-h-10 items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand disabled:cursor-not-allowed disabled:opacity-50 " +
        palette[variant] +
        " " +
        className
      }
      {...props}
    />
  );
}
export function Field({
  label: caption,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label className="flex min-w-0 flex-col gap-2 text-sm font-medium text-ink">
      {caption}
      <input
        {...props}
        className="w-full min-w-0 rounded-lg border border-line bg-surface px-3 py-2.5 text-sm outline-none placeholder:text-muted/70 focus:border-brand focus:ring-2 focus:ring-brand-soft"
      />
    </label>
  );
}
export function Select({
  label: caption,
  children,
  ...props
}: React.SelectHTMLAttributes<HTMLSelectElement> & { label: string }) {
  return (
    <label className="flex min-w-0 flex-col gap-2 text-sm font-medium">
      {caption}
      <select
        {...props}
        className="w-full rounded-lg border border-line bg-surface px-3 py-2.5 outline-none focus:border-brand focus:ring-2 focus:ring-brand-soft"
      >
        {children}
      </select>
    </label>
  );
}
export function Card({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={
        "rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-6 " +
        className
      }
    >
      {children}
    </section>
  );
}
export function Badge({ status }: { status: string }) {
  const color =
    status === "published" ||
    status === "Statement generated" ||
    status === "Ready to generate" ||
    status === "Approved" ||
    status === "Published" ||
    status === "sent" ||
    status === "sent to Nucleus" ||
    status === "reviewed" ||
    status === "enabled"
      ? "bg-success-soft text-success"
      : status === "rejected" || status === "failed"
        ? "bg-danger-soft text-danger"
        : status === "preparing" ||
            status === "partially_published" ||
            status === "pending"
          ? "bg-warning-soft text-warning"
          : "bg-canvas text-muted";
  return (
    <span
      className={
        "inline-flex rounded-full px-2.5 py-1 text-xs font-semibold capitalize " +
        color
      }
    >
      {label(status)}
    </span>
  );
}
export function Heading({
  title,
  description,
  actions,
}: {
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
          {title}
        </h1>
        <p className="mt-2 text-sm text-muted">{description}</p>
      </div>
      {actions}
    </header>
  );
}
export function Notice({
  error,
  children,
}: {
  error?: boolean;
  children: ReactNode;
}) {
  return (
    <div
      role={error ? "alert" : "status"}
      className={
        "rounded-lg p-3 text-sm " +
        (error ? "bg-danger-soft text-danger" : "bg-brand-soft text-brand")
      }
    >
      {children}
    </div>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return <div className="py-12 text-center text-sm text-muted">{children}</div>;
}
export const th = "px-4 py-3 text-left text-xs font-semibold text-muted";
export const td = "px-4 py-3.5 text-sm align-middle";
export function Table({
  headers,
  children,
}: {
  headers: string[];
  children: ReactNode;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left">
        <thead className="border-y border-line bg-canvas/80">
          <tr>
            {headers.map((h, i) => (
              <th className={th} key={i}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line [&>tr]:hover:bg-canvas/60">
          {children}
        </tbody>
      </table>
    </div>
  );
}
export function Pagination({
  offset,
  limit,
  total,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  return (
    <div className="mt-4 flex items-center justify-between text-sm text-muted">
      <span>
        {total === 0 ? "0" : offset + 1}–{Math.min(offset + limit, total)} of{" "}
        {total}
      </span>
      <div className="flex gap-2">
        <Button
          variant="secondary"
          aria-label="Previous page"
          disabled={!offset}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          <ChevronLeft size={16} />
        </Button>
        <Button
          variant="secondary"
          aria-label="Next page"
          disabled={offset + limit >= total}
          onClick={() => onChange(offset + limit)}
        >
          <ChevronRight size={16} />
        </Button>
      </div>
    </div>
  );
}
export function Modal({
  title,
  children,
  onClose,
  wide = false,
  workspace = false,
  stable = false,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
  workspace?: boolean;
  stable?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      className={
        "fixed inset-0 m-auto max-h-[90vh] w-[calc(100%_-_2rem)] rounded-xl border border-line bg-surface p-0 text-ink shadow-xl backdrop:bg-ink/40 " +
        (workspace ? "max-w-7xl" : wide ? "max-w-5xl" : "max-w-2xl") +
          (stable ? " h-[85vh] overflow-hidden open:flex open:flex-col" : "")
      }
    >
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface px-6 py-4">
        <h2 className="text-lg font-semibold">{title}</h2>
        <Button variant="ghost" aria-label="Close" onClick={onClose}>
          <X size={20} />
        </Button>
      </div>
      <div className={stable ? "min-h-0 flex-1 overflow-y-auto overscroll-contain [scrollbar-gutter:stable] p-6" : "p-6"}>{children}</div>
    </dialog>
  );
}

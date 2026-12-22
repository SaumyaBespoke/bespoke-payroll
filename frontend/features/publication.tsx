import { useState } from "react";
import { FileWarning, RefreshCw } from "lucide-react";
import { Badge, Button, Notice } from "../components/ui";
import { RemotePdfPreview } from "../components/document-workspace";
import { dateTime, request } from "../lib/api";
import { useAction } from "../lib/hooks";
import { slipPath } from "../lib/payroll-data";
import type { Slip } from "../lib/types";

export const deliveryLabel = (slip: Slip) =>
  slip.delivery_status === "sent" ? "Sent to Nucleus"
    : slip.delivery_status === "failed" ? "Not sent to Nucleus"
      : slip.delivery_status === "pending" ? "Sending to Nucleus" : "";

/** Whether a published payslip's details have reached Nucleus, with a retry when they have not. */
export function DeliveryStatus({ slip, onRetried }: { slip: Slip; onRetried: () => Promise<unknown> }) {
  const action = useAction();
  if (slip.lifecycle_status !== "published") return null;
  const status = slip.delivery_status;
  return <div className="rounded-lg border border-line bg-surface p-3 text-sm">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold">Nucleus delivery</span>
        <Badge status={status === "sent" ? "sent" : status === "failed" ? "failed" : status === "pending" ? "pending" : "No record"} />
      </div>
      {status === "failed" && <Button variant="secondary" disabled={action.busy} onClick={() => void action.run(async () => {
        await request(`payslips/${slip.payslip_code}/nucleus-sync/retry`, "POST");
        await onRetried();
      })}><RefreshCw size={15} /> {action.busy ? "Retrying..." : "Retry"}</Button>}
    </div>
    <p className="mt-1.5 text-muted">
      {status === "sent" ? slip.delivery_sent_at ? `Delivered on ${dateTime(slip.delivery_sent_at)}` : "Delivered. The time was not recorded."
        : status === "failed" ? `The employee can't see this payslip in Nucleus yet.${slip.delivery_last_attempt_at ? ` Last tried on ${dateTime(slip.delivery_last_attempt_at)}.` : ""}`
          : status === "pending" ? slip.delivery_last_attempt_at ? `Last tried on ${dateTime(slip.delivery_last_attempt_at)}. It will try again by itself.` : "Waiting to be sent. This happens by itself."
            : "No delivery was recorded for this payslip."}
    </p>
    {status !== "sent" && slip.delivery_error && <p className={"mt-1.5 " + (status === "failed" ? "text-danger" : "text-muted")}>Reason: {slip.delivery_error}</p>}
    {action.error && <div className="mt-2"><Notice error>{action.error}</Notice></div>}
  </div>;
}

/** A payslip PDF. If a published one is missing from storage, offers to restore it. */
export function PayslipPdf({ slip }: { slip: Slip }) {
  const [attempt, setAttempt] = useState(0);
  const action = useAction();
  const recovery = slip.lifecycle_status === "published" ? <div className="rounded-lg border border-line bg-warning-soft p-5 text-center text-sm">
    <FileWarning size={30} strokeWidth={1.5} className="mx-auto mb-2 text-warning" aria-hidden="true" />
    <p className="font-semibold text-ink">This payslip&apos;s PDF is unavailable</p>
    <p className="mx-auto mt-1 mb-4 max-w-sm text-ink">You can restore it from the saved payslip. The amounts and version stay exactly the same.</p>
    <Button disabled={action.busy} onClick={() => void action.run(async () => {
      const result = await request<{ status: string }>(`payslips/${slip.payslip_code}/recover-pdf`, "POST");
      setAttempt(value => value + 1);
      return result;
    }, "PDF recovered.")}><RefreshCw size={15} /> {action.busy ? "Recovering..." : "Recover PDF"}</Button>
    {action.error && <div className="mt-3 text-left"><Notice error>{action.error}</Notice></div>}
  </div> : undefined;
  return <>
    {action.message && <div className="mb-3"><Notice>{action.message}</Notice></div>}
    <RemotePdfPreview key={attempt} path={slipPath(slip)} unavailable={recovery} />
  </>;
}

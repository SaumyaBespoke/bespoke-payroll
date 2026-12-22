import { Clock } from "lucide-react";
import { Card, Notice } from "../components/ui";
import { dateTime } from "../lib/api";
import type { EmployeeSyncStatus } from "../lib/types";

const outcomes = [
  ["added", "Added"], ["updated", "Updated"], ["deactivated", "Deactivated"],
  ["reactivated", "Reactivated"], ["unchanged", "Unchanged"], ["failed", "Failed"],
] as const;

/** When employees were last brought in from Nucleus, and what that sync did. */
export function EmployeeSyncSummary({ status, loading, error }: { status?: EmployeeSyncStatus; loading: boolean; error: string }) {
  if (error) return <div className="mb-4"><Notice error>Sync details could not be loaded. {error}</Notice></div>;
  const result = status?.last_result;
  return <Card className="mb-4 !py-4">
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 text-sm">
      <p className="flex items-center gap-2">
        <Clock size={16} className="shrink-0 text-brand-strong" aria-hidden="true" />
        <span className="text-muted">Last successful sync</span>
        <span className="font-semibold">{loading ? "Checking..." : status?.last_successful_at ? dateTime(status.last_successful_at) : "Not yet"}</span>
      </p>
      {result && result.status !== "failed" && <dl className="flex flex-wrap gap-2" aria-label="Latest sync result">
        {outcomes.map(([key, text]) => <div key={key} className={"flex items-center gap-1.5 rounded-full px-3 py-1 text-xs " + (key === "failed" && result.failed ? "bg-danger-soft text-danger" : "bg-canvas text-ink")}>
          <dt>{text}</dt><dd className="font-bold tabular-nums">{result[key]}</dd>
        </div>)}
      </dl>}
    </div>
    {result?.status === "failed" && <div className="mt-3"><Notice error>The last sync, on {dateTime(status?.last_attempt_at)}, did not go through and no employees were changed. Reason: {result.error}</Notice></div>}
    {result && result.failed > 0 && <details className="mt-3 rounded-lg bg-danger-soft text-sm text-danger">
      <summary className="cursor-pointer px-3 py-2.5 font-semibold">{result.failed} {result.failed === 1 ? "employee" : "employees"} could not be synced on {dateTime(status?.last_attempt_at)}. See why</summary>
      <ul className="space-y-1 px-3 pb-3">{result.errors.map((item, i) => <li key={i}><span className="font-semibold">{item.employee_code}</span>: {item.reason}</li>)}</ul>
      <p className="px-3 pb-3">Correct these in Nucleus, then choose Sync again. Everyone else was synced.</p>
    </details>}
  </Card>;
}

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { Button, Card, Empty, Heading, Notice } from "../components/ui";
import { month, monthName, query, request } from "../lib/api";
import { useQuery } from "../lib/hooks";
import { listRuns } from "../lib/payroll-data";
import type { GenerationJob, PayrollReadiness } from "../lib/types";
import { GeneratePayslips } from "./generate-payslips";
import { ReviewPayslips } from "./review-payslips";
import { PublishedPayslips } from "./published-payslips";

type Step = "generate" | "review";

export function Runs({ initialRun, selectedPeriod, onPeriodChange, onSetup }: {
  initialRun?: string;
  selectedPeriod?: string;
  onPeriodChange: (period: string) => void;
  onSetup: (person: PayrollReadiness) => void;
}) {
  const queryClient = useQueryClient();
  const runs = useQuery(listRuns, [], "runs-all");
  const [chosenStep, setChosenStep] = useState<Step>();
  const [archive, setArchive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const period = selectedPeriod && /^\d{4}-(0[1-9]|1[0-2])$/.test(selectedPeriod) && !selectedPeriod.startsWith("0000")
    ? selectedPeriod
    : runs.data?.find(run => run.payroll_run_code === initialRun)?.pay_period ?? month();
  const progress = useQuery(() => request<{ payroll_run_code: string | null; generation_in_progress: boolean; generation_job: GenerationJob | null }>(
    "orchestration/payroll/generation?" + query({ pay_period: period })), [period], "generation-progress",
    data => data?.generation_job?.status === "queued" || data?.generation_in_progress ? 2000 : false, true, 0);
  const job = progress.data?.generation_job;
  const generating = busy || job?.status === "queued" || Boolean(progress.data?.generation_in_progress);
  const current = progress.data?.payroll_run_code ?? runs.data?.find(run => run.pay_period === period)?.payroll_run_code;
  const previous = useRef({ period, generating: false });
  useEffect(() => {
    const finished = previous.current.period === period && previous.current.generating && !generating;
    previous.current = { period, generating };
    if (finished) {
      // A successful job is removed from the queue after completion. Reload
      // current drafts and readiness on the final active-to-idle transition.
      void runs.refresh();
      void queryClient.invalidateQueries({ queryKey: ["payroll", "payroll-readiness", period], exact: true }, { cancelRefetch: false });
      if (current) void queryClient.invalidateQueries({ queryKey: ["payroll", "payslip-queue", current] }, { cancelRefetch: false });
    }
  }, [period, generating, current]);
  // A month that already has payslips opens on review; a new month opens on generate.
  const step: Step = chosenStep ?? (current ? "review" : "generate");

  if (archive) return <>
    <Heading title="Published payslips" description="Payslips that have already been published."
      actions={<Button variant="secondary" onClick={() => setArchive(false)}>Back to payslips</Button>} />
    <PublishedPayslips runs={runs.data ?? []} />
  </>;

  return <>
    {!editing && <>
      <Heading title={`${monthName(period)} payslips`}
        actions={<div className="flex flex-wrap items-center gap-2">
          <input type="month" aria-label="Month" value={period} disabled={busy}
            className="min-h-10 rounded-lg border border-line bg-surface px-3 text-sm font-medium outline-none focus:border-brand focus:ring-2 focus:ring-brand-soft"
            onChange={e => { if (e.target.value) { onPeriodChange(e.target.value); setChosenStep(undefined); } }} />
          <Button variant="secondary" disabled={busy} onClick={() => setArchive(true)}>Published payslips</Button>
        </div>} />
      <Steps step={step} canReview={Boolean(current)} disabled={busy} onChange={next => { setChosenStep(next); }} />
    </>}
    {runs.error && <Notice error>{runs.error}</Notice>}
    {progress.error && <Notice error>{progress.error}</Notice>}
    {!generating && step === "review" && job?.result && (job.result.failed_employees?.length ?? 0) > 0 && <div className="mb-4 flex flex-wrap items-center gap-3"><Notice error>{`${job.result.failed_employees?.length} payslip generations failed.`}</Notice><Button variant="secondary" onClick={() => setChosenStep("generate")}>View and retry failures</Button></div>}
    {generating && job?.status !== "queued" && <Notice>Payroll generation is in progress. Completed drafts can be reviewed as they become available.</Notice>}
    {job?.status === "queued" && <div className="mb-4 rounded-xl border border-line bg-surface px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm" role="status">
        <p className="font-semibold">{progress.data?.generation_in_progress ? "Generating payslips" : "Generation queued"}</p>
        <p className="tabular-nums text-muted">{job.generated_employee_ids.length} of {job.employee_user_ids.length} drafts ready</p>
      </div>
      <progress
        aria-label="Payslip generation progress"
        className="mt-2 block h-2 w-full appearance-none overflow-hidden rounded-full bg-hover [&::-webkit-progress-bar]:bg-transparent [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-brand [&::-moz-progress-bar]:bg-brand"
        value={job.generated_employee_ids.length}
        max={job.employee_user_ids.length}
      />
    </div>}
    {runs.loading ? <Card><Empty>Loading payslips...</Empty></Card>
      : step === "review" && current ? <ReviewPayslips key={current} id={current} onEditing={setEditing} generationActive={generating} />
        : <GeneratePayslips key={period} period={period} job={job} generationActive={generating} onSetup={onSetup} onBusy={setBusy} onDone={async () => { await progress.refresh(); }} />}
  </>;
}

function Steps({ step, canReview, disabled, onChange }: { step: Step; canReview: boolean; disabled: boolean; onChange: (step: Step) => void }) {
  const item = (number: number, text: string, active: boolean) => <>
    <span className={"grid size-6 shrink-0 place-items-center rounded-full text-xs font-bold " + (active ? "bg-brand text-on-brand" : "bg-line text-ink")}>{number}</span>
    <span className={active ? "font-bold text-ink" : "font-medium text-muted"}>{text}</span>
  </>;
  const button = "flex items-center gap-2 rounded-lg px-2 py-1.5 enabled:hover:bg-line/60 disabled:cursor-not-allowed";
  return <nav aria-label="Payslip steps" className="mb-5 flex flex-wrap items-center gap-1 text-sm sm:gap-2">
    <button className={button} aria-current={step === "generate" ? "step" : undefined} disabled={disabled} onClick={() => onChange("generate")}>{item(1, "Generate", step === "generate")}</button>
    <ChevronRight size={15} className="hidden text-muted sm:block" aria-hidden="true" />
    <button className={button} aria-current={step === "review" ? "step" : undefined} disabled={disabled || !canReview} onClick={() => onChange("review")}>{item(2, "Review", step === "review")}</button>
    <ChevronRight size={15} className="hidden text-muted sm:block" aria-hidden="true" />
    <span className="flex items-center gap-2 px-2 py-1.5">{item(3, "Publish", false)}</span>
  </nav>;
}

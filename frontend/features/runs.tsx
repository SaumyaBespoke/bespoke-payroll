import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { Button, Card, Empty, Heading, Notice } from "../components/ui";
import { month, monthName } from "../lib/api";
import { useQuery } from "../lib/hooks";
import { listRuns } from "../lib/payroll-data";
import type { PayrollReadiness } from "../lib/types";
import { GeneratePayslips } from "./generate-payslips";
import { ReviewPayslips } from "./review-payslips";
import { PublishedPayslips } from "./published-payslips";

type Step = "generate" | "review";

export function Runs({ initialRun, onSetup }: { initialRun?: string; onSetup: (person: PayrollReadiness) => void }) {
  const runs = useQuery(listRuns, [], "runs-all");
  const [selectedPeriod, setSelectedPeriod] = useState<string>();
  const [generatedRun, setGeneratedRun] = useState<{ period: string; id: string }>();
  const [chosenStep, setChosenStep] = useState<Step>();
  const [archive, setArchive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState("");
  const period = selectedPeriod ?? runs.data?.find(run => run.payroll_run_code === initialRun)?.pay_period ?? month();
  const current = runs.data?.find(run => run.pay_period === period)?.payroll_run_code ?? (generatedRun?.period === period ? generatedRun.id : undefined);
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
            onChange={e => { if (e.target.value) { setSelectedPeriod(e.target.value); setChosenStep(undefined); setNotice(""); } }} />
          <Button variant="secondary" disabled={busy} onClick={() => setArchive(true)}>Published payslips</Button>
        </div>} />
      <Steps step={step} canReview={Boolean(current)} disabled={busy} onChange={next => { setChosenStep(next); setNotice(""); }} />
    </>}
    {runs.error && <Notice error>{runs.error}</Notice>}
    {notice && !editing && <div className="mb-4"><Notice>{notice}</Notice></div>}
    {runs.loading ? <Card><Empty>Loading payslips...</Empty></Card>
      : step === "review" && current ? <ReviewPayslips key={current} id={current} onEditing={setEditing} />
        : <GeneratePayslips key={period} period={period} onSetup={onSetup} onBusy={setBusy} onDone={result => {
          setGeneratedRun({ period, id: result.payroll_run_code });
          void runs.refresh();
          if (result.generated_payslip_count && !result.skipped_employees.length) {
            setNotice(`${result.generated_payslip_count} draft payslips created. Check and approve them below, then publish.`);
            setChosenStep("review");
            window.scrollTo(0, 0);
          }
        }} />}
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

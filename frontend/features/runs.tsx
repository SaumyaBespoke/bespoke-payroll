import { useState, useRef, useEffect } from "react";
import { Check, Download, FileSpreadsheet, Play } from "lucide-react";
import { Badge, Button, Card, Empty, Field, Heading, Notice, Pagination, Select, Table, td } from "../components/ui";
import { DocumentPanel, DocumentWorkspace, RemotePdfPreview } from "../components/document-workspace";
import { download, fileUrl, month, money, pdf, query, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import type { Run, Slip } from "../lib/types";
import { CompensationForm, MonthlyItems } from "./employee-forms";
import { employeePayslips, getPayrollReadiness, listRuns, readinessLabels } from "../lib/payroll-data";

type Queue = {
  pay_period: string;
  payslips: Slip[];
  total: number;
  draft_count: number;
  reviewed_count: number;
  rejected_count: number;
  published_count: number;
};
type Generated = {
  payroll_run_code: string;
  generated_payslip_count: number;
  skipped_employees: { employee_user_id: string; reason: string }[];
};
const slipName = (slip: Slip) => [slip.employee_first_name, slip.employee_last_name].filter(Boolean).join(" ");
const slipStatus = (slip: Slip) => slip.lifecycle_status === "reviewed" ? "Approved" : slip.lifecycle_status;
const slipPath = (slip: Slip, action = "viewAdminPayslip") => action + "?" + query({ payslip_code: slip.payslip_code });

export function Runs({ initialRun }: { initialRun?: string }) {
  const runs = useQuery(listRuns, [], "runs-all");
  const [selectedPeriod, setSelectedPeriod] = useState<string>();
  const [generatedRun, setGeneratedRun] = useState<{ period: string; id: string }>();
  const [archive, setArchive] = useState(false);
  const [generating, setGenerating] = useState(false);
  const period = selectedPeriod ?? runs.data?.find(run => run.payroll_run_code === initialRun)?.pay_period ?? month();
  const current = runs.data?.find(run => run.pay_period === period)?.payroll_run_code ?? (generatedRun?.period === period ? generatedRun.id : undefined);
  const reviewRef = useRef<HTMLDivElement>(null);
  return (
    <>
      <Heading title="Payroll runs" description="Generate drafts, review each payslip and publish approved records."
        actions={<Button variant="secondary" disabled={generating} onClick={() => setArchive(value => !value)}>{archive ? "Back to payroll run" : "Published history"}</Button>} />
      {runs.error && <Notice error>{runs.error}</Notice>}
      {archive ? <PublishedPayslips runs={runs.data ?? []} /> : (
        <>
          <Card className="mb-5">
            <div className="mb-4 max-w-sm">
              <Field label="Payroll period" type="month" value={period} disabled={generating} onChange={e => { if (e.target.value) setSelectedPeriod(e.target.value); }} />
            </div>
            <GenerateForm key={period} period={period} onBusy={setGenerating} onDone={result => {
              setGeneratedRun({ period, id: result.payroll_run_code });
              void runs.refresh();
              if (result.generated_payslip_count) requestAnimationFrame(() => reviewRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
            }} />
          </Card>
          <div ref={reviewRef} className="scroll-mt-20">
            {current ? <RunQueue key={current} id={current} /> : <Card><Empty>{runs.loading ? "Loading payroll..." : "Generated payslips will appear here for review."}</Empty></Card>}
          </div>
        </>
      )}
    </>
  );
}

function GenerateForm({ period, onDone, onBusy }: { period: string; onDone: (result: Generated) => void; onBusy: (busy: boolean) => void }) {
  const [selected, setSelected] = useState<string[] | null>(null);
  const [filter, setFilter] = useState<"ready" | "blocked" | "generated">("ready");
  const [result, setResult] = useState<Generated>();
  const [adjustEmployee, setAdjustEmployee] = useState<string | null>(null);
  const action = useAction();
  const readiness = useQuery(() => getPayrollReadiness(period), [period], "payroll-readiness");
  const people = readiness.data?.employees ?? [];
  const ready = people.filter(employee => employee.status === "ready");
  const generated = people.filter(employee => employee.status === "already_generated");
  const blocked = people.filter(employee => employee.status !== "ready" && employee.status !== "already_generated");
  const visible = filter === "ready" ? ready : filter === "blocked" ? blocked : generated;
  const chosen = ready.filter(employee => selected === null || selected.includes(employee.employee_id));
  const ids = chosen.map(employee => employee.employee_id);
  const canSubmit = readiness.data?.can_generate && !readiness.loading && !readiness.refreshing && !readiness.error && ids.length > 0 && ids.length <= 1000;
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold text-lg">Generate payslips</h2>
        <Button disabled={action.busy || !canSubmit} onClick={() => {
          setResult(undefined);
          onBusy(true);
          void action.run(async () => {
            const response = await request<Generated>("orchestration/payroll/generate", "POST", { pay_period: period, employee_user_ids: ids });
            setResult(response);
            setSelected([]);
            setAdjustEmployee(null);
            await readiness.refresh(true);
            onDone(response);
          }).finally(() => onBusy(false));
        }}><Play size={16} /> {action.busy ? "Generating..." : `Generate drafts (${ids.length})`}</Button>
      </div>
      <div className="flex flex-wrap gap-2 border-b border-line pb-3" aria-label="Employee readiness">
        {([["ready", "Ready", ready.length], ["blocked", "Setup required", blocked.length], ["generated", "Already generated", generated.length]] as const).map(([value,label,count]) => <Button key={value} variant={filter === value ? "primary" : "ghost"} aria-pressed={filter === value} onClick={() => { setFilter(value); setAdjustEmployee(null); }}>{label} ({count})</Button>)}
      </div>
      {readiness.error && <Notice error>{readiness.error}</Notice>}
      {readiness.data && !readiness.data.can_generate && <Notice error>This period is closed for generation.</Notice>}
      {action.error && <Notice error>{action.error}</Notice>}
      {result && <Notice>{result.generated_payslip_count} drafts generated. {result.skipped_employees.length} skipped.</Notice>}
      {result?.skipped_employees.map(item => <p className="text-sm text-muted" key={item.employee_user_id}>{people.find(person => person.employee_id === item.employee_user_id)?.full_name ?? "Employee"} — {item.reason}</p>)}
      {filter === "ready" && <div className="flex items-center gap-3 text-sm text-muted">
        <input type="checkbox" className="size-4 accent-brand" aria-label="Select all ready employees" checked={Boolean(ready.length && chosen.length === ready.length)} disabled={action.busy || !ready.length} onChange={e => setSelected(e.target.checked ? null : [])} />
        {chosen.length} selected
      </div>}
      <Table headers={[...(filter === "ready" ? ["Select"] : []), "Employee", "Status", ...(filter === "ready" ? ["Monthly adjustments"] : ["Details"])]}>
        {visible.map(employee => <tr key={employee.employee_id}>
          {filter === "ready" && <td className={td}><input type="checkbox" aria-label={`Select ${employee.full_name}`} className="size-4 accent-brand" checked={ids.includes(employee.employee_id)} disabled={action.busy} onChange={e => setSelected(current => {
            const previous = current ?? ready.map(item => item.employee_id);
            return e.target.checked ? [...previous, employee.employee_id] : previous.filter(id => id !== employee.employee_id);
          })} /></td>}
          <td className={td}><div className="font-medium">{employee.full_name}</div><div className="text-xs text-muted">{employee.employee_code}</div></td>
          <td className={td}><Badge status={readinessLabels[employee.status] ?? employee.status} /></td>
          <td className={td}>{filter === "ready" ? <Button variant="ghost" disabled={action.busy} onClick={() => setAdjustEmployee(current => current === employee.employee_id ? null : employee.employee_id)}>Edit adjustments</Button> : <span className="text-sm text-muted">{employee.reason}</span>}</td>
        </tr>)}
      </Table>
      {!visible.length && <Empty>{readiness.loading ? "Checking readiness..." : filter === "ready" ? "No employees ready to generate for this month." : "No employees in this group."}</Empty>}
      {adjustEmployee && <div className="rounded-lg border border-line p-4 space-y-3">
        <div className="flex justify-between gap-3"><h3 className="font-medium">{people.find(item => item.employee_id === adjustEmployee)?.full_name} · {period}</h3><Button variant="ghost" onClick={() => setAdjustEmployee(null)}>Close</Button></div>
        <MonthlyItems key={adjustEmployee} employeeId={adjustEmployee} period={period} />
      </div>}
      {ids.length > 1000 && <Notice error>Select up to 1,000 employees per request.</Notice>}
    </section>
  );
}

const statusFilters = [["", "All statuses"], ["draft", "Draft"], ["reviewed", "Approved"], ["rejected", "Rejected"], ["published", "Published"]] as const;

function RunQueue({ id }: { id: string }) {
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [activeCode, setActiveCode] = useState<string>();
  const [activeFallback, setActiveFallback] = useState<Slip>();
  const [mode, setMode] = useState<"preview" | "edit" | "reject">("preview");
  const [reason, setReason] = useState("");
  const sectionRef = useRef<HTMLElement>(null);
  const previewOpen = Boolean(activeCode);
  useEffect(() => {
    if (previewOpen) sectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [previewOpen]);
  const action = useAction();
  const data = useQuery(() => request<Queue>("getAdminPayslips?" + query({
    payroll_run_code: id, offset, limit: 25, include_history: "false", ...(filter ? { lifecycle_status: filter } : {}),
  })), [id, offset, filter], "payslip-queue", queue => queue?.payslips.some(slip => slip.delivery_status === "pending") ? 5000 : false);
  const rows = data.data?.payslips ?? [];
  const approved = rows.filter(row => row.lifecycle_status === "reviewed");
  const approvedCount = data.data?.reviewed_count ?? 0;
  const active = rows.find(slip => slip.payslip_code === activeCode) ?? (activeFallback?.payslip_code === activeCode ? activeFallback : undefined);
  const selectedApproved = selected.filter(code => approved.some(row => row.payslip_code === code));
  function open(slip: Slip) {
    setActiveCode(slip.payslip_code); setActiveFallback(slip); setMode("preview"); setReason("");
  }
  function close() { setActiveCode(undefined); setActiveFallback(undefined); setMode("preview"); setReason(""); }
  function changeFilter(value: string) { setFilter(value); setOffset(0); setSelected([]); close(); }
  function updateSlip(path: string, slip: Slip, body: Record<string, unknown>, message: string, lifecycle: string) {
    action.run(async () => {
      await request(path, "POST", { payslip_code: slip.payslip_code, ...body });
      setActiveFallback({ ...slip, lifecycle_status: lifecycle, ...(lifecycle === "rejected" ? { rejection_reason: reason } : {}) });
      setMode("preview"); setReason("");
      if (lifecycle === "rejected") setSelected(old => old.filter(code => code !== slip.payslip_code));
      await data.refresh(true);
    }, message);
  }
  function publishSelected() {
    action.run(async () => {
      await request("publishPayrollRun", "POST", { payroll_run_code: id, ...(selectedApproved.length ? { payslip_codes: selectedApproved } : {}) });
      setSelected([]);
      setFilter(""); setOffset(0); close();
      await data.refresh(true);
    }, "Approved payslips published.");
  }
  function publishOne(slip: Slip) {
    action.run(async () => {
      await request("publishPayrollRun", "POST", { payroll_run_code: id, payslip_codes: [slip.payslip_code] });
      setActiveFallback({ ...slip, lifecycle_status: "published" });
      setSelected(old => old.filter(code => code !== slip.payslip_code));
      await data.refresh(true);
    }, "Payslip published.");
  }
  function regenerate(slip: Slip) {
    action.run(async () => {
      const response = await request<Generated>(`payslips/${slip.payslip_code}/regenerate`, "POST", slip.lifecycle_status === "published" ? { correction_reason: reason.trim() } : {});
      if (!response.generated_payslip_count) throw new Error(response.skipped_employees[0]?.reason ?? "No draft generated");
      const versions = await employeePayslips(id, slip.employee_user_id);
      const latest = versions.filter(version => version.version > slip.version).sort((a,b) => b.version - a.version)[0];
      if (!latest) throw new Error("New draft generated. Open the employee's latest payslip.");
      setFilter(""); setOffset(0); setSelected(old => old.filter(code => code !== slip.payslip_code)); open(latest);
      await data.refresh(true);
    }, "Updated draft ready for review.");
  }
  const index = rows.findIndex(slip => slip.payslip_code === activeCode);
  const busy = action.busy || data.refreshing;
  return <section ref={sectionRef} className="space-y-4 scroll-mt-20">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="text-lg font-semibold">Review and publish {data.data?.pay_period && `· ${new Date(data.data.pay_period + "-01T12:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" })}`}</h2><p className="text-sm text-muted">{data.data?.draft_count ?? 0} drafts · {approvedCount} approved · {data.data?.rejected_count ?? 0} rejected · {data.data?.published_count ?? 0} published</p></div>
      <Button disabled={busy || !approvedCount || Boolean(data.error)} onClick={publishSelected}><Check size={16} /> {selectedApproved.length ? `Publish selected (${selectedApproved.length})` : `Publish all approved (${approvedCount})`}</Button>
    </div>
    {data.error && <Notice error>{data.error}</Notice>}
    {action.error && <Notice error>{action.error}</Notice>}
    {action.message && <Notice>{action.message}</Notice>}
    <DocumentWorkspace list={<>
      <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
        <Select label="Status" value={filter} onChange={e => changeFilter(e.target.value)} disabled={action.busy}>{statusFilters.map(([value,label]) => <option key={value} value={value}>{label}</option>)}</Select>
        <span className="text-xs text-muted">{selectedApproved.length} selected</span>
      </div>
      <Table headers={["Select", "Employee", "Net pay", "Status"]}>
        {rows.map(slip => <tr key={slip.payslip_code} className={activeCode === slip.payslip_code ? "bg-brand-soft" : ""}>
          <td className={td}><input type="checkbox" className="size-4 accent-brand" aria-label={`Select ${slipName(slip)} for publication`} disabled={action.busy || slip.lifecycle_status !== "reviewed"} checked={selectedApproved.includes(slip.payslip_code)} onChange={e => setSelected(old => e.target.checked ? [...old, slip.payslip_code] : old.filter(code => code !== slip.payslip_code))}/></td>
          <td className={td}><button className="text-left font-semibold text-ink hover:text-brand" onClick={() => open(slip)} disabled={action.busy}>{slipName(slip)}<span className="block text-xs font-normal text-muted">Version {slip.version} · {slip.lifecycle_status === "published" ? "View" : "Review"}</span></button></td>
          <td className={td}>{money(slip.net_pay)}</td>
          <td className={td}><Badge status={slipStatus(slip)} />{slip.delivery_status && <span className="mt-1 block text-xs text-muted">{slip.delivery_status === "sent" ? "Sent to Nucleus" : `Delivery ${slip.delivery_status}`}</span>}</td>
        </tr>)}
      </Table>
      {!rows.length && <Empty>{data.loading ? "Loading payslips..." : "No payslips in this view."}</Empty>}
      {approved.length > 0 && <Button className="mt-3" variant="ghost" onClick={() => setSelected(approved.every(row => selected.includes(row.payslip_code)) ? [] : approved.map(row => row.payslip_code))} disabled={action.busy}>{approved.every(row => selected.includes(row.payslip_code)) ? "Clear selection" : "Select approved on page"}</Button>}
      <Pagination offset={offset} limit={25} total={data.data?.total ?? 0} onChange={value => { setOffset(value); setSelected([]); close(); }} />
    </>} preview={active && <DocumentPanel title={slipName(active)} subtitle={`Payslip · ${active.pay_period} · Version ${active.version}`} onClose={close}
      onPrevious={index > 0 ? () => open(rows[index - 1]) : undefined} onNext={index >= 0 && index < rows.length - 1 ? () => open(rows[index + 1]) : undefined}
      actions={active.can_view_pdf && <Button variant="ghost" aria-label="Download PDF" onClick={() => action.run(async () => download(await pdf(slipPath(active, "downloadAdminPayslip")), `payslip-${active.pay_period}-v${active.version}.pdf`))}><Download size={16} /></Button>}
      footer={mode === "preview" && active.can_view_pdf ? <>
        <Button variant="secondary" disabled={action.busy} onClick={() => { setMode("edit"); setReason(""); }}>{active.lifecycle_status === "published" ? "Correct payslip" : "Edit adjustments"}</Button>
        {["draft","reviewed"].includes(active.lifecycle_status) && <Button variant="secondary" disabled={action.busy} onClick={() => { setMode("reject"); setReason(""); }}>Reject</Button>}
        {active.lifecycle_status === "draft" && <Button disabled={action.busy} onClick={() => updateSlip("reviewPayslip", active, {}, "Payslip approved.", "reviewed")}>Approve</Button>}
        {active.lifecycle_status === "reviewed" && <Button disabled={action.busy} onClick={() => publishOne(active)}>Publish</Button>}
      </> : undefined}>
      {mode === "preview" ? <>
        {active.rejection_reason && active.lifecycle_status === "rejected" && <div className="mb-3"><Notice error>{active.rejection_reason}</Notice></div>}
        {active.delivery_status === "failed" && active.delivery_error && <div className="mb-3"><Notice error>{active.delivery_error}</Notice></div>}
        {active.can_view_pdf ? <RemotePdfPreview key={active.payslip_code} path={slipPath(active)} /> : <Empty>Payroll Admin access is required to view this published payslip.</Empty>}
      </> : mode === "reject" ? <div className="space-y-4">
        <Field label="Reason for rejection" value={reason} maxLength={500} onChange={e => setReason(e.target.value)} required />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setMode("preview")}>Back to review</Button><Button variant="danger" disabled={reason.trim().length < 3 || action.busy} onClick={() => updateSlip("rejectPayslip", active, { rejection_reason: reason.trim() }, "Payslip rejected.", "rejected")}>Reject payslip</Button></div>
      </div> : <div className="space-y-4">
        {active.lifecycle_status === "published" && <Field label="Correction reason" value={reason} maxLength={500} onChange={e => setReason(e.target.value)} />}
        <p className="text-sm text-muted">Save your changes before regenerating. Monthly adjustments apply only to this pay period.</p>
        <h3 className="font-semibold">Salary structure</h3>
        <CompensationForm employee={{ employee_id: active.employee_user_id }} period={active.pay_period} readOnly={active.lifecycle_status !== "published"} />
        <h3 className="border-t border-line pt-4 font-semibold">Monthly adjustments</h3>
        <MonthlyItems employeeId={active.employee_user_id} period={active.pay_period} />
        <div className="flex flex-wrap justify-end gap-2"><Button variant="secondary" onClick={() => setMode("preview")}>Back to review</Button><Button disabled={action.busy || (active.lifecycle_status === "published" && !reason.trim())} onClick={() => regenerate(active)}>Regenerate draft</Button></div>
      </div>}
    </DocumentPanel>} />
  </section>;
}

function PublishedPayslips({ runs }: { runs: Run[] }) {
  const [period, setPeriod] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [active, setActive] = useState<Slip>();
  const action = useAction();
  const data = useQuery(() => request<{ total: number; payslips: Slip[] }>("getPublishedPayslips?" + query({ offset, limit: 25, ...(period ? { pay_period: period } : {}), ...(search ? { search } : {}) })), [period, search, offset], "published-payslips");
  const rows = data.data?.payslips ?? [];
  const index = rows.findIndex(slip => slip.payslip_code === active?.payslip_code);
  const run = runs.find(item => item.pay_period === period);
  function exportMetadata(format: "csv" | "xlsx") {
    if (!run) return;
    action.run(async () => download(await fileUrl("exportPayrollReport?" + query({ payroll_run_code: run.payroll_run_code, file_format: format })), `payslip-metadata-${period}.${format}`));
  }
  return <section className="space-y-4">
    <Card>
      <h2 className="text-lg font-semibold">Published payslip history</h2>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <Select label="Payroll month" value={period} onChange={e => { setPeriod(e.target.value); setOffset(0); setActive(undefined); }}><option value="">All months</option>{runs.map(run => <option key={run.payroll_run_code} value={run.pay_period}>{run.pay_period}</option>)}</Select>
        <Field label="Find employee" value={search} onChange={e => { setSearch(e.target.value); setOffset(0); setActive(undefined); }} />
        <Button variant="secondary" disabled={!run || action.busy} onClick={() => exportMetadata("csv")}><Download size={16} /> Export metadata CSV</Button>
        <Button variant="secondary" disabled={!run || action.busy} onClick={() => exportMetadata("xlsx")}><FileSpreadsheet size={16} /> Export metadata Excel</Button>
      </div>
      {!period && <p className="mt-2 text-xs text-muted">Select a payroll month to export its published metadata.</p>}
    </Card>
    {data.error && <Notice error>{data.error}</Notice>}{action.error && <Notice error>{action.error}</Notice>}
    <DocumentWorkspace list={<>
      <Table headers={["Employee", "Period", "Version", "Delivery"]}>{rows.map(slip => <tr key={slip.payslip_code} className={active?.payslip_code === slip.payslip_code ? "bg-brand-soft" : ""}>
        <td className={td}><button className="text-left font-semibold hover:text-brand" onClick={() => setActive(slip)}>{slipName(slip)}</button></td>
        <td className={td}>{slip.pay_period}</td><td className={td}>{slip.version}</td><td className={td}><Badge status={slip.delivery_status === "sent" ? "sent to Nucleus" : slip.delivery_status ?? "not queued"} /></td>
      </tr>)}</Table>
      {!rows.length && <Empty>{data.loading ? "Loading history..." : "No published payslips found."}</Empty>}
      <Pagination total={data.data?.total ?? 0} offset={offset} limit={25} onChange={value => { setOffset(value); setActive(undefined); }} />
    </>} preview={active && <DocumentPanel title={slipName(active)} subtitle={`Published · ${active.pay_period} · Version ${active.version}`} onClose={() => setActive(undefined)}
      onPrevious={index > 0 ? () => setActive(rows[index - 1]) : undefined} onNext={index < rows.length - 1 ? () => setActive(rows[index + 1]) : undefined}
      actions={<Button variant="ghost" onClick={() => action.run(async () => download(await pdf(slipPath(active, "downloadAdminPayslip")), `payslip-${active.pay_period}-v${active.version}.pdf`))} aria-label="Download PDF"><Download size={16}/></Button>}>
      {active.delivery_status === "failed" && active.delivery_error && <Notice error>{active.delivery_error}</Notice>}
      <RemotePdfPreview key={active.payslip_code} path={slipPath(active)} />
    </DocumentPanel>} />
  </section>;
}

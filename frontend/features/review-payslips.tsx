import { useEffect, useRef, useState } from "react";
import { Download, Pencil } from "lucide-react";
import { Badge, Button, Empty, Field, Modal, Notice, Pagination, Select, Table, td } from "../components/ui";
import { DocumentPanel, DocumentWorkspace } from "../components/document-workspace";
import { download, money, monthName, pdf, query, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import { canPublish, canSelect, employeePayslips, approvedPayslips, slipName, slipPath, slipStatus } from "../lib/payroll-data";
import type { Slip } from "../lib/types";
import { CompensationForm, MonthlyItems } from "./employee-forms";
import { EditPayslip } from "./edit-payslip";
import { PayslipVersions } from "./payslip-versions";
import { DeliveryStatus, deliveryLabel, PayslipPdf } from "./publication";

type Queue = {
  pay_period: string;
  payslips: Slip[];
  total: number;
  draft_count: number;
  reviewed_count: number;
  rejected_count: number;
  published_count: number;
};
const statusFilters = [["", "All"], ["draft", "Draft"], ["reviewed", "Approved"], ["rejected", "Rejected"], ["published", "Published"]] as const;
const MAX_PUBLISH = 1000;

export function ReviewPayslips({ id, onEditing }: { id: string; onEditing: (editing: boolean) => void }) {
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<Slip[]>([]);
  const [activeCode, setActiveCode] = useState<string>();
  const [activeFallback, setActiveFallback] = useState<Slip>();
  const [mode, setMode] = useState<"preview" | "correct" | "reject">("preview");
  const [editing, setEditing] = useState<Slip>();
  const [confirming, setConfirming] = useState(false);
  const [approving, setApproving] = useState(false);
  const [reason, setReason] = useState("");
  const opened = useRef(false);
  const action = useAction();
  const publishing = useAction();
  const data = useQuery(() => request<Queue>("getAdminPayslips?" + query({
    payroll_run_code: id, offset, limit: 25, include_history: "false", ...(filter ? { lifecycle_status: filter } : {}),
  })), [id, offset, filter], "payslip-queue", queue => queue?.payslips.some(slip => slip.delivery_status === "pending") ? 5000 : false);
  const rows = data.data?.payslips ?? [];
  const selectable = rows.filter(canSelect);
  const active = rows.find(slip => slip.payslip_code === activeCode) ?? (activeFallback?.payslip_code === activeCode ? activeFallback : undefined);
  const isSelected = (slip: Slip) => selected.some(item => item.payslip_code === slip.payslip_code);
  const allOnPage = selectable.length > 0 && selectable.every(isSelected);
  const approvedCount = data.data?.reviewed_count ?? 0;
  const openCount = (data.data?.draft_count ?? 0) + approvedCount;
  const index = rows.findIndex(slip => slip.payslip_code === activeCode);
  const selectedDrafts = selected.filter(slip => !canPublish(slip));
  const busy = action.busy || publishing.busy || data.refreshing;

  // Show the first payslip straight away where there is room beside the list.
  const first = rows[0];
  useEffect(() => {
    if (!first || opened.current) return;
    opened.current = true;
    if (window.matchMedia("(min-width: 1024px)").matches) { setActiveCode(first.payslip_code); setActiveFallback(first); }
  }, [first]);

  function open(slip: Slip) { setActiveCode(slip.payslip_code); setActiveFallback(slip); setMode("preview"); setReason(""); }
  function close() { setActiveCode(undefined); setActiveFallback(undefined); setMode("preview"); setReason(""); }
  function deselect(slip: Slip) { setSelected(old => old.filter(item => item.payslip_code !== slip.payslip_code)); }
  function toggle(slips: Slip[], on: boolean) {
    setSelected(old => [...old.filter(item => !slips.some(slip => slip.payslip_code === item.payslip_code)), ...(on ? slips : [])]);
  }
  function edit(slip: Slip) { action.clear(); publishing.clear(); setEditing(slip); onEditing(true); window.scrollTo(0, 0); }
  function setStatus(path: string, slip: Slip, body: Record<string, unknown>, message: string, lifecycle: string) {
    void action.run(async () => {
      await request(path, "POST", { payslip_code: slip.payslip_code, ...body });
      const updated = { ...slip, lifecycle_status: lifecycle, ...(lifecycle === "rejected" ? { rejection_reason: reason } : {}) };
      setActiveFallback(updated); setMode("preview"); setReason("");
      if (lifecycle === "rejected") deselect(slip);
      else setSelected(old => old.map(item => item.payslip_code === slip.payslip_code ? updated : item));
      await data.refresh(true);
    }, message);
  }
  function approveSelected() {
    const drafts = selectedDrafts;
    void publishing.run(async () => {
      let done = 0;
      try {
        for (const slip of drafts) {
          await request("reviewPayslip", "POST", { payslip_code: slip.payslip_code });
          done++;
          setSelected(old => old.map(item => item.payslip_code === slip.payslip_code ? { ...item, lifecycle_status: "reviewed" } : item));
          setActiveFallback(old => old?.payslip_code === slip.payslip_code ? { ...old, lifecycle_status: "reviewed" } : old);
        }
        setApproving(false);
      } catch (cause) {
        const problem = cause instanceof Error ? cause.message : "Request failed";
        throw new Error(`${done} of ${drafts.length} approved. ${slipName(drafts[done])}: ${problem}`);
      } finally {
        await data.refresh(true);
      }
    }, `${drafts.length} payslip${drafts.length === 1 ? "" : "s"} approved. You can publish ${drafts.length === 1 ? "it" : "them"} now.`);
  }
  function publish() {
    void publishing.run(async () => {
      await request("publishPayrollRun", "POST", { payroll_run_code: id, payslip_codes: selected.map(slip => slip.payslip_code) });
      setSelected([]); setConfirming(false); setFilter(""); setOffset(0); close();
      await data.refresh(true);
    }, `${selected.length} payslip${selected.length === 1 ? "" : "s"} published.`);
  }
  function correct(slip: Slip) {
    void action.run(async () => {
      const response = await request<{ generated_payslip_count: number; skipped_employees: { reason: string }[] }>(`payslips/${slip.payslip_code}/regenerate`, "POST", { correction_reason: reason.trim() });
      if (!response.generated_payslip_count) throw new Error(response.skipped_employees[0]?.reason ?? "No draft was created");
      const latest = (await employeePayslips(id, slip.employee_user_id)).filter(version => version.version > slip.version).sort((a, b) => b.version - a.version)[0];
      if (!latest) throw new Error("A new draft was created. Open the employee's latest payslip.");
      setFilter(""); setOffset(0); open(latest);
      await data.refresh(true);
    }, "Corrected draft created. Check and approve it, then publish.");
  }

  if (editing) return <EditPayslip key={editing.employee_user_id} slip={editing} runId={id}
    onSaved={slip => { deselect(editing); setEditing(slip); open(slip); }}
    onBack={() => { setEditing(undefined); onEditing(false); }} />;

  return <section className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 className="text-lg font-bold">Review draft payslips</h2>
        <p className="text-sm text-muted">Click a name to check a payslip. Tick people to approve or publish several together.</p>
      </div>
      <div className="flex items-center gap-3">
        <span className="text-sm text-muted">{selected.length} selected</span>
        {selectedDrafts.length > 0 && <Button disabled={busy || selectedDrafts.length > MAX_PUBLISH || Boolean(data.error)} onClick={() => { publishing.clear(); setApproving(true); }}>Approve selected ({selectedDrafts.length})</Button>}
        <Button variant={selectedDrafts.length ? "secondary" : "primary"} title={selectedDrafts.length ? "Approve the selected drafts first" : undefined} disabled={busy || !selected.length || selectedDrafts.length > 0 || selected.length > MAX_PUBLISH || Boolean(data.error)} onClick={() => { publishing.clear(); setConfirming(true); }}>Publish selected</Button>
      </div>
    </div>
    {data.error && <Notice error>{data.error}</Notice>}
    {action.error && <Notice error>{action.error}</Notice>}
    {action.message && <Notice>{action.message}</Notice>}
    {publishing.message && <Notice>{publishing.message}</Notice>}
    {selected.length > MAX_PUBLISH && <Notice error>Publish up to {MAX_PUBLISH.toLocaleString("en-IN")} payslips at a time.</Notice>}
    <DocumentWorkspace list={<>
      <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
        <Select label="Show" value={filter} disabled={busy} onChange={e => { setFilter(e.target.value); setOffset(0); close(); }}>
          {statusFilters.map(([value, text]) => <option key={value} value={value}>{text} ({value === "" ? openCount + (data.data?.rejected_count ?? 0) + (data.data?.published_count ?? 0) : value === "draft" ? data.data?.draft_count ?? 0 : value === "reviewed" ? data.data?.reviewed_count ?? 0 : value === "rejected" ? data.data?.rejected_count ?? 0 : data.data?.published_count ?? 0})</option>)}
        </Select>
        {selected.length > 0 ? <Button variant="ghost" disabled={busy} onClick={() => setSelected([])}>Clear selection</Button>
          : approvedCount > 0 && <Button variant="ghost" disabled={busy} onClick={() => void action.run(async () => setSelected(await approvedPayslips(id)))}>Select all approved ({approvedCount})</Button>}
      </div>
      {rows.length > 0 && <Table headers={[
        <input key="all" type="checkbox" className="size-4 accent-brand align-middle" aria-label="Select everyone on this page" checked={allOnPage} disabled={busy || !selectable.length} onChange={e => toggle(selectable, e.target.checked)} />,
        "Employee", "Net pay", "Status",
      ]}>
        {rows.map(slip => <tr key={slip.payslip_code} className={"cursor-pointer " + (activeCode === slip.payslip_code ? "bg-brand-soft" : "")} onClick={() => { if (!action.busy) open(slip); }}>
          <td className={td + " w-px"} onClick={e => e.stopPropagation()}><input type="checkbox" className="size-4 accent-brand align-middle" aria-label={`Select ${slipName(slip)}`} disabled={busy || !canSelect(slip)} title={slip.lifecycle_status === "rejected" ? "Rejected. Edit this payslip first" : slip.lifecycle_status === "published" ? "Already published" : undefined} checked={isSelected(slip)} onChange={e => toggle([slip], e.target.checked)} /></td>
          <td className={td}><button className={"text-left hover:underline " + (activeCode === slip.payslip_code ? "font-bold" : "font-semibold")} disabled={action.busy}>{slipName(slip)}</button></td>
          <td className={td + " whitespace-nowrap tabular-nums"}>{money(slip.net_pay)}</td>
          <td className={td}><Badge status={slipStatus(slip)} />{slip.delivery_status && <span className="mt-1 block text-xs text-muted">{deliveryLabel(slip)}</span>}</td>
        </tr>)}
      </Table>}
      {!rows.length && <Empty>{data.loading ? "Loading payslips..." : "No payslips here."}</Empty>}
      {(data.data?.total ?? 0) > 25 && <Pagination offset={offset} limit={25} total={data.data?.total ?? 0} onChange={value => { setOffset(value); close(); }} />}
    </>} preview={active && <DocumentPanel title={slipName(active)} subtitle={`${monthName(active.pay_period)} payslip${active.version > 1 ? ` · Version ${active.version}` : ""}`} onClose={close}
      onPrevious={index > 0 ? () => open(rows[index - 1]) : undefined} onNext={index >= 0 && index < rows.length - 1 ? () => open(rows[index + 1]) : undefined}
      actions={mode === "preview" && active.can_view_pdf && <>
        {active.lifecycle_status !== "published" && <Button variant="secondary" disabled={action.busy} onClick={() => edit(active)}><Pencil size={14} /> Edit</Button>}
        <Button variant="ghost" aria-label="Download PDF" disabled={action.busy} onClick={() => void action.run(async () => download(await pdf(slipPath(active, "downloadAdminPayslip")), `payslip-${active.pay_period}-v${active.version}.pdf`))}><Download size={16} /></Button>
      </>}
      footer={mode === "preview" && active.can_view_pdf ? <>
        {active.lifecycle_status === "published" && <Button variant="secondary" disabled={action.busy} onClick={() => { setMode("correct"); setReason(""); }}>Correct this payslip</Button>}
        {["draft", "reviewed"].includes(active.lifecycle_status) && <Button variant="secondary" disabled={busy} onClick={() => { setMode("reject"); setReason(""); }}>Reject</Button>}
        {active.lifecycle_status === "draft" && <Button disabled={busy} onClick={() => setStatus("reviewPayslip", active, {}, `${slipName(active)}'s payslip approved.`, "reviewed")}>Approve</Button>}
        {canPublish(active) && <Button disabled={busy} onClick={() => toggle([active], !isSelected(active))}>{isSelected(active) ? "Remove from selection" : "Select to publish"}</Button>}
      </> : undefined}>
      {mode === "preview" ? <>
        {active.rejection_reason && active.lifecycle_status === "rejected" && <div className="mb-3"><Notice error>Rejected: {active.rejection_reason}. Choose Edit to fix it.</Notice></div>}
        <div className="mb-3 empty:hidden"><DeliveryStatus key={active.payslip_code} slip={active} onRetried={() => data.refresh(true)} /></div>
        {active.lifecycle_status === "published" && <div className="mb-3"><Notice>Published, so it can&apos;t be edited. To change it, choose “Correct this payslip”.</Notice></div>}
        <div className="mb-3 empty:hidden"><PayslipVersions key={active.payslip_code} slip={active} runId={id} /></div>
        {active.can_view_pdf ? <PayslipPdf key={active.payslip_code} slip={active} /> : <Empty>Only a Payroll Admin can view this published payslip.</Empty>}
      </> : mode === "reject" ? <div className="space-y-4">
        <Field label="What is wrong with this payslip?" value={reason} maxLength={500} onChange={e => setReason(e.target.value)} required />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setMode("preview")}>Cancel</Button><Button variant="danger" disabled={reason.trim().length < 3 || action.busy} onClick={() => setStatus("rejectPayslip", active, { rejection_reason: reason.trim() }, `${slipName(active)}'s payslip rejected.`, "rejected")}>Reject payslip</Button></div>
      </div> : <div className="space-y-4">
        <Field label="Why does it need correcting?" value={reason} maxLength={500} onChange={e => setReason(e.target.value)} />
        <p className="text-sm text-muted">Save your changes below first, then create the corrected draft. The published payslip stays in place until you publish the new one.</p>
        <h3 className="font-semibold">Salary</h3>
        <CompensationForm employee={{ employee_id: active.employee_user_id }} period={active.pay_period} />
        <h3 className="border-t border-line pt-4 font-semibold">Extra pay and deductions this month</h3>
        <MonthlyItems employeeId={active.employee_user_id} period={active.pay_period} fixedPeriod />
        <div className="flex flex-wrap justify-end gap-2"><Button variant="secondary" onClick={() => setMode("preview")}>Cancel</Button><Button disabled={action.busy || !reason.trim()} onClick={() => correct(active)}>{action.busy ? "Creating..." : "Create corrected draft"}</Button></div>
      </div>}
    </DocumentPanel>} />
    {approving && <Modal title={`Approve ${selectedDrafts.length} payslip${selectedDrafts.length === 1 ? "" : "s"}?`} onClose={() => { if (!publishing.busy) setApproving(false); }}>
      <p className="text-sm">Approving means the amounts have been checked. Nothing is sent to employees until you publish.</p>
      <ul className="mt-4 max-h-64 divide-y divide-line overflow-y-auto rounded-lg border border-line text-sm">
        {selectedDrafts.map(slip => <li key={slip.payslip_code} className="flex justify-between gap-3 px-3 py-2"><span className="font-semibold">{slipName(slip)}</span><span className="tabular-nums">{money(slip.net_pay)}</span></li>)}
      </ul>
      {publishing.error && <div className="mt-4"><Notice error>{publishing.error}</Notice></div>}
      <div className="mt-6 flex justify-end gap-2"><Button variant="secondary" disabled={publishing.busy} onClick={() => setApproving(false)}>Cancel</Button><Button disabled={publishing.busy || !selectedDrafts.length} onClick={approveSelected}>{publishing.busy ? "Approving..." : "Yes, approve"}</Button></div>
    </Modal>}
    {confirming && <Modal title={`Publish ${selected.length} payslip${selected.length === 1 ? "" : "s"}?`} onClose={() => { if (!publishing.busy) setConfirming(false); }}>
      <dl className="grid grid-cols-2 gap-3">
        <div className="rounded-lg bg-canvas p-4"><dt className="text-xs text-muted">People</dt><dd className="mt-1 text-xl font-bold">{selected.length}</dd></div>
        <div className="rounded-lg bg-canvas p-4"><dt className="text-xs text-muted">Total net pay</dt><dd className="mt-1 text-xl font-bold tabular-nums">{money(String(selected.reduce((sum, slip) => sum + Math.round(Number(slip.net_pay ?? 0) * 100), 0) / 100))}</dd></div>
      </dl>
      <p className="mt-4 text-sm">Employees will be able to see their payslips in Nucleus. Once published, a payslip can&apos;t be edited; you would need to issue a corrected one.</p>
      {publishing.error && <div className="mt-4"><Notice error>{publishing.error}</Notice></div>}
      <div className="mt-6 flex justify-end gap-2"><Button variant="secondary" disabled={publishing.busy} onClick={() => setConfirming(false)}>Cancel</Button><Button disabled={publishing.busy} onClick={publish}>{publishing.busy ? "Publishing..." : "Yes, publish"}</Button></div>
    </Modal>}
  </section>;
}

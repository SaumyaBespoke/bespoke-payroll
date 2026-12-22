import { useState } from "react";
import { ChevronRight, Plus, RefreshCw, Trash2 } from "lucide-react";
import { Button, Card, Empty, Field, Notice } from "../components/ui";
import { RemotePdfPreview } from "../components/document-workspace";
import { money, monthName, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import { employeePayslips, slipName, slipPath } from "../lib/payroll-data";
import type { Slip } from "../lib/types";
import { PayslipVersions } from "./payslip-versions";

type Line = { line_key: string; display_label: string; amount: string; custom?: boolean };
type Lines = { payslip_code: string; earnings: Line[]; deductions: Line[]; uan_masked: string | null };
type Group = "earnings" | "deductions";
type Edited = { payslip_code: string; version: number; lifecycle_status: string; gross_earnings: string; total_deductions: string; net_pay: string };

// Whole paise, so adding many amounts never drifts.
const paise = (amount: string) => Math.round(Number(amount || 0) * 100);
const total = (lines: Line[]) => lines.reduce((sum, line) => sum + paise(line.amount), 0);
const rupees = (value: number) => money((value / 100).toFixed(2));

export function EditPayslip({ slip, runId, onBack, onSaved }: { slip: Slip; runId: string; onBack: () => void; onSaved: (slip: Slip) => void }) {
  const [dirty, setDirty] = useState(false);
  const [message, setMessage] = useState("");
  const data = useQuery(() => request<Lines>(`payslips/${slip.payslip_code}/lines`), [slip.payslip_code], "payslip-lines");
  function leave() { if (!dirty || window.confirm("Leave without saving your changes?")) onBack(); }
  return <section>
    <nav aria-label="Breadcrumb" className="mb-1 flex flex-wrap items-center gap-1 text-sm text-muted">
      <button className="hover:text-ink hover:underline" onClick={leave}>Payslips</button><ChevronRight size={14} />
      <button className="hover:text-ink hover:underline" onClick={leave}>{monthName(slip.pay_period)}</button><ChevronRight size={14} />
      <span>{slipName(slip)}</span>
    </nav>
    <h1 className="mb-5 text-2xl font-bold tracking-tight">Edit payslip</h1>
    {message && !dirty && <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-brand-soft p-3 text-sm" role="status"><span>{message}</span><Button onClick={onBack}>Back to the list</Button></div>}
    <div className="mb-4 empty:hidden"><PayslipVersions slip={slip} runId={runId} /></div>
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card>
        {data.error ? <><Notice error>{data.error}</Notice><Button className="mt-4" variant="secondary" onClick={onBack}>Back to the list</Button></>
          : !data.data ? <Empty>Loading payslip...</Empty>
            : <EditForm key={data.data.payslip_code} slip={slip} runId={runId} lines={data.data} onDirty={setDirty} onCancel={leave}
              onSaved={(next, text) => { setDirty(false); setMessage(text); onSaved(next); window.scrollTo(0, 0); }} />}
      </Card>
      <Card className="lg:sticky lg:top-20 lg:max-h-[calc(100dvh-7rem)] lg:overflow-y-auto">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-bold">Preview</h2>
          {dirty ? <span className="rounded-full bg-warning-soft px-3 py-1 text-xs font-semibold text-warning">Out of date · update to refresh</span>
            : <span className="rounded-full bg-brand-soft px-3 py-1 text-xs font-semibold text-ink/75">Up to date</span>}
        </div>
        <div className={dirty ? "opacity-45 transition-opacity" : "transition-opacity"}><RemotePdfPreview key={slip.payslip_code} path={slipPath(slip)} /></div>
      </Card>
    </div>
  </section>;
}

function EditForm({ slip, runId, lines, onDirty, onCancel, onSaved }: { slip: Slip; runId: string; lines: Lines; onDirty: (dirty: boolean) => void; onCancel: () => void; onSaved: (slip: Slip, message: string) => void }) {
  const [values, setValues] = useState({ earnings: lines.earnings, deductions: lines.deductions });
  const [uan, setUan] = useState("");
  const [reason, setReason] = useState("");
  const [nextKey, setNextKey] = useState(1);
  const action = useAction();
  const before = total(lines.earnings) - total(lines.deductions);
  const gross = total(values.earnings), deductions = total(values.deductions), net = gross - deductions;
  const same = (group: Group) => values[group].length === lines[group].length && values[group].every((line, i) => line.line_key === lines[group][i].line_key && line.display_label === lines[group][i].display_label && paise(line.amount) === paise(lines[group][i].amount));
  const edited = (group: Group, line: Line) => { const original = lines[group].find(item => item.line_key === line.line_key); return Boolean(original) && paise(original!.amount) !== paise(line.amount); };
  const uanValid = !uan || /^\d{12}$/.test(uan.trim());
  const changed = !same("earnings") || !same("deductions") || Boolean(uan.trim());

  function update(group: Group, next: Line[]) { setValues(old => ({ ...old, [group]: next })); onDirty(true); }
  function change(group: Group, key: string, patch: Partial<Line>) { update(group, values[group].map(line => line.line_key === key ? { ...line, ...patch } : line)); }
  function add(group: Group) {
    const used = new Set([...values.earnings, ...values.deductions].map(line => line.line_key));
    let number = nextKey;
    while (used.has(`added_${number}`)) number++;
    setNextKey(number + 1);
    update(group, [...values[group], { line_key: `added_${number}`, display_label: "", amount: "", custom: true }]);
  }
  const plain = (items: Line[]) => items.map(({ line_key, display_label, amount }) => ({ line_key, display_label: display_label.trim(), amount: amount || "0" }));

  function save() {
    void action.run(async () => {
      const result = await request<Edited>(`payslips/${slip.payslip_code}/edit`, "POST", {
        earnings: plain(values.earnings), deductions: plain(values.deductions),
        ...(reason.trim() ? { reason: reason.trim() } : {}), ...(uan.trim() ? { uan_number: uan.trim() } : {}),
      });
      onSaved({ ...slip, ...result, rejection_reason: undefined }, "Payslip updated. Go back to the list to approve it.");
    });
  }
  function recalculate() {
    if (!window.confirm("Work this payslip out again from the saved salary and this month's extras? Changes made only on this payslip will be replaced.")) return;
    void action.run(async () => {
      const response = await request<{ generated_payslip_count: number; skipped_employees: { reason: string }[] }>(`payslips/${slip.payslip_code}/regenerate`, "POST", {});
      if (!response.generated_payslip_count) throw new Error(response.skipped_employees[0]?.reason ?? "No draft was created");
      const latest = (await employeePayslips(runId, slip.employee_user_id)).sort((a, b) => b.version - a.version)[0];
      onSaved(latest, "Payslip worked out again from the saved salary. Go back to the list to approve it.");
    });
  }

  const group = (name: Group, title: string, addText: string) => <fieldset className="space-y-3" disabled={action.busy}>
    <legend className="mb-3 text-base font-bold">{title}</legend>
    <div className="grid items-end gap-3 sm:grid-cols-2">
    {values[name].map(line => line.custom ? <div key={line.line_key} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-end gap-2 sm:col-span-2">
      <Field label="Name" required maxLength={100} value={line.display_label} onChange={e => change(name, line.line_key, { display_label: e.target.value })} />
      <Field label="Amount (₹)" type="number" min="0" step="0.01" required value={line.amount} onChange={e => change(name, line.line_key, { amount: e.target.value })} />
      <Button variant="ghost" aria-label={`Remove ${line.display_label || "line"}`} onClick={() => update(name, values[name].filter(item => item.line_key !== line.line_key))}><Trash2 size={16} /></Button>
    </div> : <Field key={line.line_key} className={edited(name, line) ? "border-warning! ring-2 ring-warning-soft!" : ""} label={`${line.display_label} (₹)`} type="number" min="0" step="0.01" required value={line.amount} onChange={e => change(name, line.line_key, { amount: e.target.value })} />)}
    </div>
    {name === "deductions" && <div>
      <Field label="PF number (UAN)" inputMode="numeric" autoComplete="off" maxLength={12} placeholder={lines.uan_masked ?? "Not added yet"} value={uan} onChange={e => { setUan(e.target.value); onDirty(true); }} />
      <p className={"mt-1 text-xs " + (uanValid ? "text-muted" : "text-danger")}>{uanValid ? "Leave blank to keep the current number. A new number is also saved on the employee's profile." : "Enter all 12 digits."}</p>
    </div>}
    <Button variant="ghost" onClick={() => add(name)}><Plus size={15} /> {addText}</Button>
  </fieldset>;

  return <form className="space-y-6" onSubmit={event => { event.preventDefault(); save(); }}>
    <p className="text-sm text-muted">Changes here affect this {monthName(slip.pay_period)} payslip only, not the regular salary.</p>
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-canvas p-3 text-sm">
      <p className="min-w-0 flex-1 basis-52"><span className="font-semibold">Has the saved salary changed?</span> <span className="text-muted">Recalculate this payslip from the saved salary and this month&apos;s extras.</span></p>
      <Button variant="secondary" disabled={action.busy} onClick={recalculate}><RefreshCw size={15} /> Work it out again</Button>
    </div>
    {group("earnings", "Earnings", "Add an earning")}
    {group("deductions", "Deductions & PF number", "Add a deduction")}
    <Field label="Reason for change (optional)" maxLength={500} value={reason} onChange={e => setReason(e.target.value)} />
    <dl className="space-y-1.5 rounded-lg bg-canvas p-4 text-sm tabular-nums">
      <div className="flex justify-between"><dt className="text-muted">Earnings</dt><dd>{rupees(gross)}</dd></div>
      <div className="flex justify-between"><dt className="text-muted">Deductions</dt><dd>−{rupees(deductions)}</dd></div>
      <div className="flex justify-between border-t border-line pt-2 text-base font-bold"><dt>Net pay</dt><dd>{rupees(net)}</dd></div>
      {net !== before && <p className="text-right text-xs text-muted">Was {rupees(before)}</p>}
    </dl>
    {net < 0 && <Notice error>Deductions are more than earnings.</Notice>}
    {action.error && <Notice error>{action.error}</Notice>}
    <div className="sticky bottom-0 -mx-5 flex flex-wrap items-center gap-2 border-y border-line bg-surface px-5 py-3 sm:-mx-6 sm:px-6">
      <Button variant="secondary" disabled={action.busy} onClick={onCancel}>Cancel</Button>
      <Button type="submit" disabled={action.busy || !changed || !uanValid || net < 0}>{action.busy ? "Updating..." : "Update payslip"}</Button>
      <span className="ml-auto text-sm text-muted tabular-nums">Net pay <strong className="text-ink">{rupees(net)}</strong></span>
    </div>
  </form>;
}

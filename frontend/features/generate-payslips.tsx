import { useState } from "react";
import { Plus, Trash2, FileText, TriangleAlert, Wrench } from "lucide-react";
import { Badge, Button, Card, Empty, Field, Notice, Select, Table, td } from "../components/ui";
import { DocumentPanel, DocumentWorkspace } from "../components/document-workspace";
import { money, monthName, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import { getPayrollReadiness, readinessLabels } from "../lib/payroll-data";
import type { GenerationJob, OptionalItem, PayrollReadiness } from "../lib/types";
import { MonthlyItems } from "./employee-forms";

type Tab = "ready" | "blocked" | "generated";
type Panel = { type: "add" } | { type: "edit"; employee: PayrollReadiness };

function periodDates(period: string) {
  const [year, month] = period.split("-").map(Number);
  const text = (day: number) => new Date(year, month - 1, day, 12).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
  return `${text(1)} – ${text(new Date(year, month, 0).getDate())}`;
}

const lastDay = (period: string) => {
  const [year, month] = period.split("-").map(Number);
  return `${period}-${String(new Date(year, month, 0).getDate()).padStart(2, "0")}`;
};

export function GeneratePayslips({ period, job, generationActive, onDone, onBusy, onSetup }: { period: string; job?: GenerationJob | null; generationActive: boolean; onSetup: (person: PayrollReadiness) => void; onDone: () => Promise<void>; onBusy: (busy: boolean) => void }) {
  const [selected, setSelected] = useState<string[] | null>(null);
  const [tab, setTab] = useState<Tab>("ready");
  const [panel, setPanel] = useState<Panel>();
  const [payDate, setPayDate] = useState({ period, value: lastDay(period) });
  const [saved, setSaved] = useState("");
  const action = useAction();
  // A new month starts again from its own last day.
  const paymentDate = payDate.period === period ? payDate.value : lastDay(period);
  const paymentDateValid = paymentDate >= `${period}-01` && paymentDate <= lastDay(period);
  const readiness = useQuery(() => getPayrollReadiness(period), [period], "payroll-readiness", undefined, true, 0);
  const inputs = useQuery(() => request<{ items: Record<string, OptionalItem[]> }>(`payroll/monthly-inputs/${period}`), [period], "monthly-inputs-all");
  const result = generationActive ? undefined : job?.result;
  const generating = action.busy || generationActive;
  const people = readiness.data?.employees ?? [];
  const groups: Record<Tab, PayrollReadiness[]> = {
    ready: people.filter(person => person.status === "ready"),
    blocked: people.filter(person => person.status !== "ready" && person.status !== "already_generated"),
    generated: people.filter(person => person.status === "already_generated"),
  };
  const ready = groups.ready;
  const visible = groups[tab];
  const ids = ready.filter(person => selected === null || selected.includes(person.employee_id)).map(person => person.employee_id);
  const canGenerate = readiness.data?.can_generate && !readiness.loading && !readiness.refreshing && !readiness.error && ids.length > 0 && ids.length <= 1000 && paymentDateValid;

  function generate(employeeIds = ids, date = paymentDate) {
    setSaved(""); setPanel(undefined); onBusy(true);
    void action.run(async () => {
      await request("orchestration/payroll/generate", "POST", { pay_period: period, employee_user_ids: employeeIds, payment_date: date, background: true });
      setSelected(null);
      await onDone();
    }).finally(() => onBusy(false));
  }

  return <section className="space-y-4">
    <Card className="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h2 className="text-lg font-bold">{readiness.loading ? "Checking who is ready..." : ready.length ? `Ready to create payslips for ${ready.length} ${ready.length === 1 ? "person" : "people"}` : "No one is waiting for a payslip"}</h2>
        <p className="mt-1 text-sm text-muted">Pay period {periodDates(period)}{groups.blocked.length > 0 && ` · ${groups.blocked.length} ${groups.blocked.length === 1 ? "person needs" : "people need"} setup first`}</p>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Payment date" type="date" required min={`${period}-01`} max={lastDay(period)} value={paymentDate} disabled={generating || !ready.length} aria-invalid={!paymentDateValid} onChange={e => setPayDate({ period, value: e.target.value })} />
        <Button variant="secondary" disabled={generating || !ready.length} onClick={() => { setSaved(""); setPanel({ type: "add" }); }}>Add bonus or deduction</Button>
        <Button disabled={generating || !canGenerate} onClick={() => generate()}>{generating ? "Creating payslips..." : `Generate ${ids.length || ""} payslip${ids.length === 1 ? "" : "s"}`}</Button>
      </div>
    </Card>
    {!paymentDateValid && <Notice error>Choose a payment date in {monthName(period)}.</Notice>}
    {readiness.error && <Notice error>{readiness.error}</Notice>}
    {inputs.error && <Notice error>{inputs.error}</Notice>}
    {readiness.data && !readiness.data.can_generate && <Notice error>This month is closed. No new payslips can be created.</Notice>}
    {action.error && <Notice error>{action.error}</Notice>}
    {saved && <Notice>{saved}</Notice>}
    {ids.length > 1000 && <Notice error>Choose up to 1,000 people at a time.</Notice>}
    {!!result?.failed_employees?.length && <Notice error>{result.failed_employees.length} payslip generations failed.
      {result.failed_employees.map(item => <span className="mt-1 block" key={item.employee_user_id}>{people.find(person => person.employee_id === item.employee_user_id)?.full_name ?? "Employee"}: {item.reason}</span>)}
      {job?.employee_user_ids.some(id => ready.some(person => person.employee_id === id)) && <Button variant="secondary" disabled={generating} onClick={() => generate(job.employee_user_ids.filter(id => ready.some(person => person.employee_id === id)), job.payment_date)}>Retry failed payslips</Button>}
    </Notice>}
    {groups.blocked.length > 0 && tab !== "blocked" && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-warning-soft p-3 text-sm">
      <span className="flex items-center gap-2 font-medium text-ink"><TriangleAlert size={17} className="shrink-0 text-warning" aria-hidden="true" /> {groups.blocked.length} {groups.blocked.length === 1 ? "person can\u2019t" : "people can\u2019t"} get a payslip yet because details are missing.</span>
      <Button variant="secondary" disabled={generating} onClick={() => { setTab("blocked"); setPanel(undefined); }}>See who and fix</Button>
    </div>}
    <DocumentWorkspace panel list={<>
      <div className="mb-3 flex flex-wrap gap-1" role="group" aria-label="Show">
        {([["ready", "Ready"], ["blocked", "Needs setup"], ["generated", "Payslip created"]] as const).map(([value, text]) =>
          <Button key={value} variant={tab === value ? "primary" : "ghost"} aria-pressed={tab === value} onClick={() => { setTab(value); setPanel(undefined); }}>{text} ({groups[value].length})</Button>)}
      </div>
      {visible.length > 0 && <Table headers={tab === "ready" ? [
        <input key="all" type="checkbox" className="size-4 accent-brand align-middle" aria-label="Select everyone who is ready" checked={ids.length === ready.length} disabled={generating} onChange={e => setSelected(e.target.checked ? null : [])} />,
        "Employee", "Bonus or deduction this month", "",
      ] : ["Employee", tab === "blocked" ? "What is missing" : "Status", ...(tab === "blocked" ? [""] : [])]}>
        {visible.map(person => {
          const items = inputs.data?.items[person.employee_id] ?? [];
          return <tr key={person.employee_id} className={panel?.type === "edit" && panel.employee.employee_id === person.employee_id ? "bg-brand-soft" : ""}>
            {tab === "ready" && <td className={td + " w-px"}><input type="checkbox" aria-label={`Select ${person.full_name}`} className="size-4 accent-brand align-middle" checked={ids.includes(person.employee_id)} disabled={generating}
              onChange={e => setSelected(current => {
                const previous = current ?? ready.map(item => item.employee_id);
                return e.target.checked ? [...previous, person.employee_id] : previous.filter(id => id !== person.employee_id);
              })} /></td>}
            <td className={td}><div className="font-semibold">{person.full_name}</div><div className="text-xs text-muted">{person.employee_code}</div></td>
            {tab === "ready" ? <>
              <td className={td}>{items.length ? items.map((item, i) => <div key={i} className="text-xs"><span className="font-semibold">{item.kind === "deduction" ? "−" : "+"}{money(item.amount)}</span> <span className="text-muted">{item.label}</span></div>) : <span className="text-muted">None</span>}</td>
              <td className={td + " w-px text-right"}><Button variant="ghost" disabled={generating} aria-label={`${items.length ? "Edit" : "Add"} bonus or deduction for ${person.full_name}`} onClick={() => { setSaved(""); setPanel({ type: "edit", employee: person }); }}>{items.length ? "Edit bonus/deduction" : "Add bonus/deduction"}</Button></td>
            </> : <td className={td}><Badge status={readinessLabels[person.status] ?? person.status} />{tab === "blocked" && <span className="mt-1 block text-xs text-muted">{person.reason}</span>}</td>}
            {tab === "blocked" && <td className={td + " w-px text-right"}><Button aria-label={`Fix ${person.full_name}`} onClick={() => onSetup(person)}><Wrench size={15} /> Fix</Button></td>}
          </tr>;
        })}
      </Table>}
      {!visible.length && <Empty>
        <FileText size={32} strokeWidth={1.4} className="mx-auto mb-3 text-muted" aria-hidden="true" />
        {readiness.loading ? "Checking who is ready..." : tab === "ready" ? <><p className="font-bold text-ink">No one is ready for {monthName(period)}</p><p className="mt-1">{groups.blocked.length ? "Open “Needs setup” to see what is missing." : groups.generated.length ? "Everyone has a payslip. Go to step 2 to review them." : "Add employees first."}</p></> : "No one in this group."}
      </Empty>}
    </>} preview={panel?.type === "add" ? <AddComponents people={[...ready, ...groups.blocked]} readyIds={ready.map(person => person.employee_id)} period={period}
      onClose={() => setPanel(undefined)} onSaved={count => { setPanel(undefined); setSaved(`Saved for ${count} ${count === 1 ? "person" : "people"}. It will be on their ${monthName(period)} payslip.`); }} />
      : panel?.type === "edit" ? <DocumentPanel title={panel.employee.full_name} subtitle={`Bonus or deduction · ${monthName(period)} only`} onClose={() => setPanel(undefined)}>
        <MonthlyItems key={panel.employee.employee_id} employeeId={panel.employee.employee_id} period={period} fixedPeriod />
      </DocumentPanel> : undefined} />
  </section>;
}

const presets: { label: string; kind: OptionalItem["kind"] }[] = [
  { label: "One-time bonus", kind: "earning" }, { label: "Incentive", kind: "earning" }, { label: "Overtime", kind: "earning" },
  { label: "Reimbursement", kind: "earning" }, { label: "Salary advance recovery", kind: "deduction" }, { label: "Loan recovery", kind: "deduction" },
];
type Component = OptionalItem & { employee_ids: string[] };

function AddComponents({ people, readyIds, period, onClose, onSaved }: { people: PayrollReadiness[]; readyIds: string[]; period: string; onClose: () => void; onSaved: (count: number) => void }) {
  const [added, setAdded] = useState<Component[]>([]);
  const [preset, setPreset] = useState("One-time bonus");
  const [name, setName] = useState("");
  const [amount, setAmount] = useState("");
  const [everyone, setEveryone] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const action = useAction();
  const custom = preset === "earning" || preset === "deduction";
  const kind = custom ? preset : presets.find(item => item.label === preset)!.kind;
  const targets = everyone ? readyIds : chosen;
  const complete = Number(amount) > 0 && targets.length > 0 && (!custom || Boolean(name.trim()));
  const started = amount !== "" || chosen.length > 0 || Boolean(name);
  const component = (): Component => ({ label: custom ? name.trim() : preset, kind, amount, employee_ids: targets });
  const sign = kind === "deduction" ? "−" : "+";
  const matches = people.filter(person => (person.full_name + " " + person.employee_code).toLowerCase().includes(search.trim().toLowerCase()));

  function addAnother() {
    setAdded(old => [...old, component()]);
    setPreset("One-time bonus"); setName(""); setAmount(""); setEveryone(false); setChosen([]); setSearch("");
  }
  function save() {
    const components = complete ? [...added, component()] : added;
    void action.run(async () => {
      const result = await request<{ employee_count: number }>(`payroll/monthly-inputs/${period}`, "POST", { components });
      onSaved(result.employee_count);
    });
  }
  return <DocumentPanel title="Add bonus or deduction" subtitle={`For ${monthName(period)} only. Optional.`} onClose={onClose} footer={<>
    <Button variant="secondary" disabled={!complete || action.busy || added.length >= 19} onClick={addAnother}><Plus size={15} /> Add another bonus or deduction</Button>
    <Button disabled={action.busy || !(complete || (added.length && !started))} onClick={save}>{action.busy ? "Saving..." : "Save"}</Button>
  </>}>
    <div className="space-y-4">
      {added.length > 0 && <ul className="divide-y divide-line rounded-lg border border-line">
        {added.map((item, i) => <li key={i} className="flex items-center justify-between gap-2 py-1 pl-3 text-sm">
          <span><span className="font-semibold">{item.label}</span> {item.kind === "deduction" ? "−" : "+"}{money(item.amount)} <span className="text-muted">· {item.employee_ids.length} {item.employee_ids.length === 1 ? "person" : "people"}</span></span>
          <Button variant="ghost" aria-label={`Remove ${item.label}`} disabled={action.busy} onClick={() => setAdded(old => old.filter((_, j) => j !== i))}><Trash2 size={15} /></Button>
        </li>)}
      </ul>}
      <Select label="What is it?" value={preset} onChange={e => setPreset(e.target.value)}>
        <optgroup label="Adds to pay">{presets.filter(item => item.kind === "earning").map(item => <option key={item.label}>{item.label}</option>)}<option value="earning">Something else (adds to pay)</option></optgroup>
        <optgroup label="Takes from pay">{presets.filter(item => item.kind === "deduction").map(item => <option key={item.label}>{item.label}</option>)}<option value="deduction">Something else (takes from pay)</option></optgroup>
      </Select>
      {custom && <Field label="Name shown on the payslip" maxLength={100} value={name} onChange={e => setName(e.target.value)} />}
      <Field label="Amount per person (₹)" type="number" min="0" step="0.01" inputMode="decimal" placeholder="0.00" value={amount} onChange={e => setAmount(e.target.value)} />
      <Select label="Who is it for?" value={everyone ? "all" : "some"} onChange={e => setEveryone(e.target.value === "all")}>
        <option value="some">Choose people</option>
        <option value="all">Everyone who is ready ({readyIds.length})</option>
      </Select>
      {!everyone && <div>
        <Field label={`Choose people (${chosen.length} chosen)`} placeholder="Search by name or code" value={search} onChange={e => setSearch(e.target.value)} />
        <ul className="mt-2 max-h-72 divide-y divide-line overflow-y-auto rounded-lg border border-line">
          {matches.map(person => { const on = chosen.includes(person.employee_id); return <li key={person.employee_id}>
            <label className="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-hover">
              <input type="checkbox" className="size-4 shrink-0 accent-brand" checked={on} onChange={e => setChosen(old => e.target.checked ? [...old, person.employee_id] : old.filter(id => id !== person.employee_id))} />
              <span className="min-w-0 flex-1 truncate">{person.full_name}</span>
              <span className="text-xs text-muted tabular-nums">{on && Number(amount) > 0 ? sign + money(amount) : person.employee_code}</span>
            </label></li>; })}
          {!matches.length && <li className="p-4 text-center text-sm text-muted">No one matches.</li>}
        </ul>
      </div>}
      {action.error && <Notice error>{action.error}</Notice>}
    </div>
  </DocumentPanel>;
}

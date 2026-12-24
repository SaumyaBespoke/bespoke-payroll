import { useEffect, useRef, useState } from "react";
import { Check, Download, Pencil } from "lucide-react";
import { Badge, Button, Card, Empty, Field, Heading, Modal, Notice, Pagination, Select, Table, td } from "../components/ui";
import { DocumentPanel, DocumentWorkspace, RemotePdfPreview } from "../components/document-workspace";
import { download, month, money, pdf, query, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import type { Employee, Policy, TaxResult } from "../lib/types";
import { ActivatePolicy, TaxPolicyForm } from "./tax-policy";
import { CompensationForm, TaxProfileForm } from "./employee-forms";

function statementPath(item: TaxResult, preview = false) {
  return (preview ? "previewAnnualTaxStatement?" : "downloadAnnualTaxStatement?") + query({ tax_computation_code: item.tax_computation_code });
}
type TaxRow = {
  employee: Employee;
  regime: string | null;
  readiness: string;
  computation: TaxResult | null;
};

const statuses: Record<string, string> = {
  profile_required: "Set up tax profile",
  policy_required: "Tax policy required",
  salary_required: "Salary setup required",
  ready_to_calculate: "Calculation required",
  exempt: "Tax exempt",
  draft: "Awaiting approval",
  reviewed: "Approved",
  published: "Published",
  inactive: "Inactive employee",
};

const percent = (rate: string) => new Intl.NumberFormat("en-IN", { style: "percent", maximumFractionDigits: 2 }).format(Number(rate));
const policyDate = (value: string | null) => value ? new Date(value).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";

function PolicyDetails({ policy }: { policy: Policy }) {
  const rules = policy.rules;
  return (
    <div className="space-y-5">
      <p className="text-sm text-muted">Version {policy.version} · Effective {policy.effective_from} to {policy.effective_to ?? "open-ended"}</p>
      <dl className="grid gap-3 sm:grid-cols-2 text-sm">
        <div><dt className="text-muted">Saved on</dt><dd className="font-medium">{policyDate(policy.created_at)}</dd></div>
        <div><dt className="text-muted">Activated on</dt><dd className="font-medium">{policyDate(policy.approved_at)}</dd></div>
      </dl>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg bg-canvas p-4">Standard deduction <p className="font-semibold">{money(rules.standard_deduction)}</p></div>
        <div className="rounded-lg bg-canvas p-4">Cess <p className="font-semibold">{percent(rules.cess_rate)}</p></div>
      </div>
      <h3 className="font-semibold">Income tax slabs</h3>
      <Table headers={["Income above", "Income up to", "Tax rate"]}>
        {rules.slabs.map((slab, index) => (
          <tr key={index}><td className={td}>{money(index ? rules.slabs[index - 1].up_to : "0")}</td><td className={td}>{slab.up_to === null ? "No upper limit" : money(slab.up_to)}</td><td className={td}>{percent(slab.rate)}</td></tr>
        ))}
      </Table>
      <h3 className="font-semibold">Rebate</h3>
      {rules.rebate ? <p className="text-sm">Income limit {money(rules.rebate.income_limit)} · Maximum {money(rules.rebate.maximum_amount)} · Marginal relief {rules.rebate.marginal_relief ? "enabled" : "disabled"}</p> : <p className="text-sm text-muted">No rebate configured.</p>}
      <h3 className="font-semibold">Surcharge</h3>
      {rules.surcharge_slabs.length ? <Table headers={["Income above", "Rate", "Marginal relief"]}>
        {rules.surcharge_slabs.map((slab, index) => <tr key={index}><td className={td}>{money(slab.over)}</td><td className={td}>{percent(slab.rate)}</td><td className={td}>{slab.marginal_relief ? "Yes" : "No"}</td></tr>)}
      </Table> : <p className="text-sm text-muted">No surcharge configured.</p>}
    </div>
  );
}

const filters = [
  ["all", "All employees"], ["draft", "Awaiting approval"], ["reviewed", "Approved"], ["published", "Published"], ["setup", "Setup required"], ["exempt", "Tax exempt"],
] as const;

export function AnnualTax({ initialSearch = "" }: { initialSearch?: string }) {
  const now = new Date();
  const yr = now.getFullYear() - (now.getMonth() < 3 ? 1 : 0);
  const [year, setYear] = useState(`${yr}-${String(yr + 1).slice(-2)}`);
  const [archive, setArchive] = useState(false);
  return <>
    <Heading title="Annual tax" description="Review calculated tax and publish approved annual statements."
      actions={<Button variant="secondary" onClick={() => setArchive(value => !value)}>{archive ? "Back to annual tax" : "Published history"}</Button>} />
    {archive ? <PublishedTaxStatements /> : <TaxWorkspace initialSearch={initialSearch} year={year} setYear={setYear} />}
  </>;
}

function TaxWorkspace({ year, setYear, initialSearch }: { initialSearch: string; year: string; setYear: (year: string) => void }) {
  const [policyOpen, setPolicyOpen] = useState(false);
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [creating, setCreating] = useState(false);
  const [editingPolicy, setEditingPolicy] = useState(false);
  const [activeId, setActiveId] = useState<string>();
  const [mode, setMode] = useState<"preview" | "tax" | "salary">("preview");
  const [selected, setSelected] = useState<string[]>([]);
  const [search, setSearch] = useState(initialSearch);
  const [filter, setFilter] = useState("all");
  const [results, setResults] = useState<string[]>([]);
  const reviewRef = useRef<HTMLElement>(null);
  const previewOpen = Boolean(activeId);
  useEffect(() => {
    if (previewOpen) reviewRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [previewOpen]);
  const validYear = /^\d{4}-\d{2}$/.test(year) && Number(year.slice(0, 4)) > 0 && Number(year.slice(0, 4)) < 9999 && year.slice(-2) === String(Number(year.slice(0, 4)) + 1).slice(-2).padStart(2, "0");
  const data = useQuery(() => validYear ? request<{ employees: TaxRow[]; policies: Policy[] }>("getTaxOverview?" + query({ tax_year: year })) : Promise.resolve({ employees: [], policies: [] }), [year], "tax-overview");
  const action = useAction();
  const rows = data.data?.employees ?? [];
  const policies = data.data?.policies ?? [];
  const setupStatuses = ["profile_required", "policy_required", "salary_required", "ready_to_calculate"];
  const visible = rows.filter(row => (row.employee.full_name + " " + row.employee.employee_code).toLowerCase().includes(search.toLowerCase()) && (filter === "all" || (filter === "setup" ? setupStatuses.includes(row.readiness) : row.readiness === filter)));
  const approved = rows.filter(row => row.readiness === "reviewed" && row.computation);
  const selectedApproved = approved.filter(row => selected.includes(row.employee.employee_id));
  const active = rows.find(row => row.employee.employee_id === activeId);
  const index = visible.findIndex(row => row.employee.employee_id === activeId);
  const busy = action.busy || data.refreshing;
  function open(row: TaxRow, nextMode?: "tax" | "salary" | "preview") {
    setActiveId(row.employee.employee_id);
    setMode(nextMode ?? (row.readiness === "profile_required" ? "tax" : row.readiness === "salary_required" ? "salary" : "preview"));
  }
  function close() { setActiveId(undefined); setMode("preview"); }
  function prepare(row: TaxRow) {
    const first = year.slice(0,4) + "-04";
    const last = String(Number(year.slice(0,4)) + 1) + "-03";
    const period = month() < first ? first : month() > last ? last : month();
    action.run(async () => { await request("calculateAnnualTax", "POST", { employee_user_id: row.employee.employee_id, tax_year: year, as_of_period: period }); await data.refresh(true); }, "Tax calculation ready for approval.");
  }
  function approve(row: TaxRow) {
    if (!row.computation) return;
    action.run(async () => { await request("reviewAnnualTax", "POST", { tax_computation_code: row.computation!.tax_computation_code }); await data.refresh(true); }, "Annual tax calculation approved.");
  }
  function publish(targets: TaxRow[]) {
    setResults([]);
    action.run(async () => {
      const started = performance.now();
      const completed: string[] = [];
      const errors: string[] = [];
      // Keep publication requests flowing as individual statements finish.
      // The backend independently limits rendering and uploads.
      let next = 0;
      async function publishNext() {
        while (next < targets.length) {
          const row = targets[next++];
          try {
            await request("publishAnnualTax", "POST", { tax_computation_code: row.computation!.tax_computation_code });
            completed.push(row.employee.employee_id);
          } catch (error) {
            errors.push(row.employee.full_name + " — " + (error instanceof Error ? error.message : "Publication failed"));
          }
        }
      }
      await Promise.all(Array.from({ length: Math.min(8, targets.length) }, publishNext));
      console.info("PAYROLL_TIMING operation=annual_tax_publication_batch", {
        duration_ms: Math.round(performance.now() - started), selected: targets.length,
        published: completed.length, failed: errors.length,
      });
      setSelected(previous => previous.filter(id => !completed.includes(id)));
      await data.refresh(true);
      setResults([`${completed.length} of ${targets.length} statements published.`, ...errors]);
    });
  }
  return <>
    <Card className="mb-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <Field label="Financial year" value={year} disabled={action.busy} onChange={e => { setYear(e.target.value); setSelected([]); setResults([]); close(); }} />
        <Button variant="secondary" disabled={!validYear || action.busy} onClick={() => { setPolicyOpen(true); setPolicy(null); setCreating(false); setEditingPolicy(false); }}>Tax policies</Button>
      </div>
      <div className="mt-4 flex flex-wrap gap-4 rounded-lg bg-canvas p-3 text-sm">
        {["new","old"].map(regime => { const active = policies.find(item => item.tax_regime === regime && item.lifecycle_status === "active"); return <div key={regime} className="flex items-center gap-2"><span className="capitalize">{regime} regime</span><Badge status={active ? "Active" : "Setup required"} /></div>; })}
      </div>
    </Card>
    <section ref={reviewRef} className="space-y-4 scroll-mt-20">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div><h2 className="text-lg font-semibold">Review and publish · {year}</h2><p className="text-sm text-muted">Tax is calculated automatically from saved employee details.</p></div>
        <Button disabled={busy || !approved.length || Boolean(data.error)} onClick={() => publish(selectedApproved.length ? selectedApproved : approved)}><Check size={16} /> {selectedApproved.length ? `Publish selected (${selectedApproved.length})` : `Publish all approved (${approved.length})`}</Button>
      </div>
      {data.error && <Notice error>{data.error}</Notice>}{action.error && <Notice error>{action.error}</Notice>}{action.message && <Notice>{action.message}</Notice>}
      {results.map((result,i) => <Notice key={i} error={i > 0}>{result}</Notice>)}
      <DocumentWorkspace list={<>
        <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
          <Select label="Status" value={filter} disabled={action.busy} onChange={e => { setFilter(e.target.value); setSelected([]); close(); }}>{filters.map(([value,label]) => <option key={value} value={value}>{label} ({value === "all" ? rows.length : rows.filter(row => value === "setup" ? setupStatuses.includes(row.readiness) : row.readiness === value).length})</option>)}</Select>
          <Field label="Find employee" placeholder="Name or code" value={search} onChange={e => setSearch(e.target.value)} />
          <span className="text-xs text-muted">{selectedApproved.length} selected</span>
        </div>
        <Table headers={["Select", "Employee", "Annual tax", "Monthly TDS", "Status"]}>{visible.map(row => <tr key={row.employee.employee_id} className={activeId === row.employee.employee_id ? "bg-brand-soft" : ""}>
          <td className={td}><input type="checkbox" className="size-4 accent-brand" aria-label={`Select ${row.employee.full_name} for publication`} disabled={action.busy || row.readiness !== "reviewed"} checked={selectedApproved.some(item => item.employee.employee_id === row.employee.employee_id)} onChange={e => setSelected(old => e.target.checked ? [...old, row.employee.employee_id] : old.filter(code => code !== row.employee.employee_id))} /></td>
          <td className={td}><button className="text-left font-semibold hover:text-brand-strong" disabled={action.busy} onClick={() => open(row)}>{row.employee.full_name}<span className="block text-xs font-normal capitalize text-muted">{row.employee.employee_code} · {row.regime ?? "Tax setup"}</span></button></td>
          <td className={td}>{row.readiness === "exempt" ? money("0") : ["draft","reviewed","published"].includes(row.readiness) ? money(row.computation?.projected_annual_tax) : "—"}</td>
          <td className={td}>{row.readiness === "exempt" ? money("0") : ["draft","reviewed","published"].includes(row.readiness) ? money(row.computation?.recommended_monthly_tds) : "—"}</td>
          <td className={td}><Badge status={statuses[row.readiness] ?? row.readiness} /></td>
        </tr>)}</Table>
        {!visible.length && <Empty>{data.loading ? "Loading employees..." : "No employees in this view."}</Empty>}
        {visible.some(row => row.readiness === "reviewed") && <Button className="mt-3" variant="ghost" disabled={action.busy} onClick={() => {
          const ids = visible.filter(row => row.readiness === "reviewed").map(row => row.employee.employee_id);
          setSelected(ids.every(id => selected.includes(id)) ? [] : ids);
        }}>Select approved in view</Button>}
      </>} preview={active && <DocumentPanel title={active.employee.full_name} subtitle={`Annual tax · ${year}${active.computation ? " · Version " + active.computation.version : ""}`}
        onClose={close} onPrevious={index > 0 ? () => open(visible[index - 1]) : undefined} onNext={index >= 0 && index < visible.length - 1 ? () => open(visible[index + 1]) : undefined}
        actions={active.readiness === "published" && active.computation && <Button variant="ghost" aria-label="Download PDF" onClick={() => action.run(async () => download(await pdf(statementPath(active.computation!)), `tax-${year}-v${active.computation!.version}.pdf`))}><Download size={16}/></Button>}
        footer={mode === "preview" ? <>
          {active.employee.active && <><Button variant="secondary" disabled={action.busy} onClick={() => setMode("tax")}>Edit tax profile</Button><Button variant="secondary" disabled={action.busy} onClick={() => setMode("salary")}>Edit salary</Button></>}
          {active.readiness === "ready_to_calculate" && <Button disabled={busy} onClick={() => prepare(active)}>Prepare calculation</Button>}
          {active.readiness === "draft" && <Button disabled={busy} onClick={() => approve(active)}>Approve</Button>}
          {active.readiness === "reviewed" && <Button disabled={busy} onClick={() => publish([active])}>Publish</Button>}
        </> : <Button variant="secondary" onClick={() => setMode("preview")}>Back to review</Button>}>
        {mode === "tax" ? <TaxProfileForm key={active.employee.employee_id} employee={active.employee} initialYear={year} onSaved={data.refresh} /> :
        mode === "salary" ? <CompensationForm key={active.employee.employee_id} employee={active.employee} onSaved={data.refresh} /> :
        active.computation && ["draft","reviewed","published"].includes(active.readiness) ? <RemotePdfPreview key={active.computation.tax_computation_code + active.readiness} path={statementPath(active.computation, true)} /> :
        <Empty>{statuses[active.readiness] ?? active.readiness}. Complete the relevant setup before review.</Empty>}
      </DocumentPanel>} />
    </section>
    {policyOpen && <Modal title={creating ? "Create tax policy" : policy ? `${editingPolicy ? "Edit " : ""}${policy.tax_regime === "new" ? "New" : "Old"} regime rules` : "Tax policies"} wide stable onClose={() => { setPolicyOpen(false); void data.refresh(); }}>
      {creating ? <><Button variant="ghost" onClick={() => {setCreating(false); void data.refresh();}}>Back to policies</Button><TaxPolicyForm initialYear={year} policies={policies} /></> : policy ? editingPolicy ? <>
        <Button variant="ghost" onClick={() => { setEditingPolicy(false); setPolicy(null); void data.refresh(); }}>Back to policies</Button>
        <TaxPolicyForm initialYear={year} policies={policies} source={policy} onCancel={() => setEditingPolicy(false)} />
      </> : <>
        <Button variant="ghost" onClick={() => { setPolicy(null); void data.refresh(); }}>Back to policies</Button>
        <PolicyDetails policy={policy} />
        {policy.lifecycle_status === "draft" && <div className="mt-5"><ActivatePolicy code={policy.tax_policy_code} regime={policy.tax_regime} replaces={policies.find(item => item.lifecycle_status === "active" && item.tax_regime === policy.tax_regime)?.version ?? null} /></div>}
        {policy.lifecycle_status !== "retired" && <div className="sticky -bottom-6 -mx-6 mt-6 flex justify-end border-t border-line bg-surface px-6 py-3"><Button onClick={() => setEditingPolicy(true)}><Pencil size={15} /> Edit rules</Button></div>}
      </> : <div className="space-y-4">
        <Button onClick={() => setCreating(true)}>New tax year / rules</Button>
        {policies.map(item => <div key={item.tax_policy_code} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line p-4"><div className="capitalize">{item.tax_regime} regime · {item.version} <Badge status={item.lifecycle_status}/><p className="mt-1 text-xs text-muted">Saved {policyDate(item.created_at)} · Activated {policyDate(item.approved_at)}</p></div><Button variant="secondary" onClick={() => setPolicy(item)}>View rules</Button></div>)}
        {!policies.length && <Empty>No policies for this financial year.</Empty>}
      </div>}
    </Modal>}
  </>;
}

type TaxArchiveItem = { employee_name: string; employee_code: string; computation: TaxResult };

function PublishedTaxStatements() {
  const [year, setYear] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [active, setActive] = useState<TaxArchiveItem>();
  const action = useAction();
  const valid = !year || /^\d{4}-\d{2}$/.test(year);
  const data = useQuery(() => valid ? request<{ total: number; statements: TaxArchiveItem[] }>("getPublishedAnnualTaxStatements?" + query({ offset, limit: 25, ...(year ? { tax_year: year } : {}), ...(search ? { search } : {}) })) : Promise.resolve({ total: 0, statements: [] }), [year, search, offset], "published-tax");
  const rows = data.data?.statements ?? [];
  const index = rows.findIndex(row => row.computation.tax_computation_code === active?.computation.tax_computation_code);
  return <div className="space-y-4">
    <Card><h2 className="text-lg font-semibold">Published annual tax history</h2><div className="mt-3 flex flex-wrap gap-3">
      <Field label="Financial year" placeholder="All years" value={year} onChange={e => { setYear(e.target.value); setOffset(0); setActive(undefined); }} />
      <Field label="Find employee" value={search} onChange={e => { setSearch(e.target.value); setOffset(0); setActive(undefined); }} />
    </div></Card>
    {!valid && <Notice error>Enter a financial year in YYYY-YY format.</Notice>}
    {data.error && <Notice error>{data.error}</Notice>}{action.error && <Notice error>{action.error}</Notice>}
    <DocumentWorkspace list={<>
      <Table headers={["Employee", "Year", "Version", "Annual tax"]}>{rows.map(row => <tr key={row.computation.tax_computation_code} className={active?.computation.tax_computation_code === row.computation.tax_computation_code ? "bg-brand-soft" : ""}>
        <td className={td}><button className="text-left font-semibold hover:text-brand-strong" onClick={() => setActive(row)}>{row.employee_name}<span className="block text-xs text-muted">{row.employee_code}</span></button></td>
        <td className={td}>{row.computation.tax_year}</td><td className={td}>{row.computation.version}</td><td className={td}>{money(row.computation.projected_annual_tax)}</td>
      </tr>)}</Table>
      {!rows.length && <Empty>{data.loading ? "Loading statements..." : "No published statements found."}</Empty>}
      <Pagination total={data.data?.total ?? 0} limit={25} offset={offset} onChange={value => {setOffset(value); setActive(undefined);}}/>
    </>} preview={active && <DocumentPanel title={active.employee_name} subtitle={`Published · ${active.computation.tax_year} · Version ${active.computation.version}`} onClose={() => setActive(undefined)}
      onPrevious={index > 0 ? () => setActive(rows[index - 1]) : undefined} onNext={index < rows.length - 1 ? () => setActive(rows[index + 1]) : undefined}
      actions={<Button variant="ghost" aria-label="Download PDF" onClick={() => action.run(async () => download(await pdf(statementPath(active.computation)), `tax-${active.computation.tax_year}-v${active.computation.version}.pdf`))}><Download size={16}/></Button>}>
      <RemotePdfPreview key={active.computation.tax_computation_code} path={statementPath(active.computation, true)} />
    </DocumentPanel>} />
  </div>;
}

import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Button, Field, Notice, Select } from "../components/ui";
import { month, today, request, query, ApiError, money } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import type { Employee, OptionalItem } from "../lib/types";
export function MonthlyItems({
  employeeId,
  period: initialPeriod,
  fixedPeriod = false,
  onSaved,
}: {
  employeeId: string;
  period?: string;
  fixedPeriod?: boolean;
  onSaved?: () => void;
}) {
  const [period, setPeriod] = useState(initialPeriod ?? month());
  const data = useQuery(
    () =>
      request<{ items: OptionalItem[] }>(
        `employees/${employeeId}/monthly-inputs/${period}`,
      ),
    [employeeId, period],
    "monthly-inputs",
  );
  return (
    <div className="space-y-5">
      {!fixedPeriod && <Field
        label="Month"
        type="month"
        value={period}
        onChange={(e) => { if (e.target.value) setPeriod(e.target.value); }}
      />}
      {data.error && <Notice error>{data.error}</Notice>}
      {data.loading ? (
        <p className="text-sm text-muted">Loading...</p>
      ) : (
        data.data && (
          <ItemEditor
            key={period}
            initial={data.data.items}
            employeeId={employeeId}
            period={period}
            onSaved={onSaved}
          />
        )
      )}
    </div>
  );
}
function ItemEditor({
  initial,
  employeeId,
  period,
  onSaved,
}: {
  initial: OptionalItem[];
  employeeId: string;
  period: string;
  onSaved?: () => void;
}) {
  const [items, setItems] = useState(initial);
  const [editing, setEditing] = useState(true);
  const action = useAction();
  const update = (index: number, patch: Partial<OptionalItem>) =>
    setItems(
      items.map((item, i) => (i === index ? { ...item, ...patch } : item)),
    );
  if (!editing) return (
    <section className="space-y-4">
      <Notice>Saved. These apply to this month only.</Notice>
      {items.length ? (
        <dl className="divide-y divide-line rounded-lg border border-line px-4">
          {items.map((item, index) => <div key={index} className="flex items-center justify-between gap-3 py-3">
            <dt>{item.label}</dt>
            <dd className="font-medium">{item.kind === "deduction" ? "−" : "+"}{money(item.amount)}</dd>
          </div>)}
        </dl>
      ) : <p className="text-sm text-muted">No bonus or deduction this month.</p>}
      <Button variant="secondary" onClick={() => setEditing(true)}>Edit bonus or deduction</Button>
    </section>
  );
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          await request(
            `employees/${employeeId}/monthly-inputs/${period}`,
            "PUT",
            {
              items: items.map((item) => ({
                label: item.label,
                kind: item.kind,
                amount: item.amount,
              })),
            },
          );
          setEditing(false);
          onSaved?.();
        }, "Bonus and deductions saved");
      }}
    >
      {items.map((item, i) => (
        <div
          key={i}
          className="grid gap-3 rounded-lg border border-line p-4 sm:grid-cols-2"
        >
          <Field
            label="Name shown on the payslip"
            required
            maxLength={100}
            value={item.label}
            onChange={(e) => update(i, { label: e.target.value })}
          />
          <Select
            label="How it affects pay"
            value={item.kind}
            onChange={(e) =>
              update(i, { kind: e.target.value as OptionalItem["kind"] })
            }
          >
            <option value="earning">Adds to pay</option>
            <option value="deduction">Takes from pay</option>
          </Select>
          <Field
            label="Amount (INR)"
            type="number"
            step="0.01"
            min="0"
            required
            value={item.amount}
            onChange={(e) => update(i, { amount: e.target.value })}
          />
          <Button
            className="self-end"
            variant="ghost"
            onClick={() => setItems(items.filter((_, j) => j !== i))}
          >
            <Trash2 size={16} /> Remove
          </Button>
        </div>
      ))}
      {!items.length && (
        <p className="rounded-lg bg-canvas p-4 text-sm text-muted">
          No bonus or deduction has been added for this month.
        </p>
      )}
      <div className="space-y-2">
        <p className="text-sm font-semibold">Add to this month&apos;s payslip</p>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="secondary"
            disabled={items.length >= 100}
            onClick={() => setItems([...items, { label: "", kind: "earning", amount: "" }])}
          >
            <Plus size={15} /> Add bonus or extra pay
          </Button>
          <Button
            variant="secondary"
            disabled={items.length >= 100}
            onClick={() => setItems([...items, { label: "", kind: "deduction", amount: "" }])}
          >
            <Plus size={15} /> Add deduction from pay
          </Button>
        </div>
      </div>
      <div className="flex justify-end">
        <Button type="submit" disabled={action.busy}>
          {action.busy ? "Saving..." : "Save"}
        </Button>
      </div>
      {action.error && <Notice error>{action.error}</Notice>}
    </form>
  );
}
const compensationFields = [
  ["annual_ctc", "Annual CTC"],
  ["basic_salary", "Monthly basic pay"],
  ["hra", "House rent allowance"],
  ["special_allowance", "Special allowance"],
  ["bonus", "Regular bonus"],
  ["employee_pf", "Employee PF"],
  ["employer_pf", "Employer PF"],
  ["professional_tax", "Professional tax"],
] as const;
type Compensation = Record<string, string | boolean | null>;
export function CompensationForm({
  employee,
  period,
  readOnly = false,
  onSaved,
}: {
  employee: Pick<Employee, "employee_id">;
  period?: string;
  readOnly?: boolean;
  onSaved?: () => void;
}) {
  const asOf = period
    ? new Date(Number(period.slice(0, 4)), Number(period.slice(5, 7)), 0)
        .getDate()
        .toString()
        .padStart(2, "0")
    : "";
  const lookupDate = period ? period + "-" + asOf : today();
  const [editing, setEditing] = useState(false);
  const [savedMessage, setSavedMessage] = useState("");
  const load = useQuery(
    async () => {
      try {
        const active = await request<Compensation>(
          "getActiveCompensation?" +
            query({
              employee_user_id: employee.employee_id,
              as_of: lookupDate,
            }),
        );
        return { active, latest: active };
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 404)) throw e;
        const history = await request<{
          compensation_versions: Compensation[];
        }>(
          "getCompensationHistory?" +
            query({
              employee_user_id: employee.employee_id,
              limit: 1,
              offset: 0,
            }),
        );
        return {
          active: null,
          latest: history.compensation_versions[0] ?? null,
        };
      }
    },
    [employee.employee_id, lookupDate],
    "compensation",
  );
  const saved = load.data?.active ?? load.data?.latest ?? null;
  const lookupYear = Number(lookupDate.slice(0, 4)) - (Number(lookupDate.slice(5, 7)) < 4 ? 1 : 0);
  const taxYear = `${lookupYear}-${String(lookupYear + 1).slice(-2)}`;
  const initialProfile = useQuery(
    () => request<{ profile: TaxProfile | null }>("getEmployeeTaxProfile?" + query({ employee_id: employee.employee_id, tax_year: taxYear })),
    [employee.employee_id, taxYear], "employee-tax-profile", undefined,
    editing && !readOnly && Boolean(load.data) && !saved,
  );
  if (load.error) return <Notice error>{load.error}</Notice>;
  if (load.loading)
    return <p className="text-sm text-muted">Loading compensation...</p>;
  if (!editing || readOnly)
    return (
      <div className="space-y-4">
        {savedMessage && <Notice>{savedMessage}</Notice>}
        {saved ? (
          <>
            <div className="flex flex-wrap justify-between text-sm">
              <span className="font-medium">
                {load.data?.active
                  ? "Current salary structure"
                  : "Saved salary version (not effective today)"}
              </span>
              <span className="text-muted">
                Effective from {String(saved.effective_from)}{saved.effective_to ? ` until ${String(saved.effective_to)}` : ""}
              </span>
            </div>
            <dl className="grid gap-3 sm:grid-cols-2">
              {compensationFields.map(([key, name]) => (
                <div
                  key={key}
                  className="rounded-lg border border-line bg-surface p-3"
                >
                  <dt className="text-xs text-muted">{name}</dt>
                  <dd className="mt-1 font-semibold">
                    {saved[key] == null
                      ? "Not configured"
                      : money(String(saved[key]))}
                  </dd>
                </div>
              ))}
            </dl>
          </>
        ) : (
          <div className="rounded-lg border border-line bg-canvas p-5">
            <p className="font-medium">
              Salary structure has not been configured
            </p>
            <p className="mt-2 text-sm text-muted">
              Enter the approved compensation once. It will be saved and reused
              until a later revision.
            </p>
          </div>
        )}
        {!readOnly && (
          <Button variant="secondary" onClick={() => { setSavedMessage(""); setEditing(true); }}>
            {saved ? "Edit salary structure" : "Set up salary structure"}
          </Button>
        )}
      </div>
    );
  return (
    !saved && initialProfile.loading ? <p className="text-sm text-muted">Loading joining date...</p> :
    !saved && initialProfile.error ? <><Notice error>{initialProfile.error}</Notice><Button variant="secondary" onClick={() => setEditing(false)}>Cancel</Button></> :
    <CompensationEditor
      employee={employee}
      existing={saved}
      effectiveDate={
        saved
          ? (period ? period + "-01" : String(saved.effective_from))
          : initialProfile.data?.profile?.employment_start_date ?? ""
      }
      onSaved={(version) => {
        setEditing(false);
        load.refresh();
        setSavedMessage(version.effective_to
          ? `Salary saved from ${String(version.effective_from)} through ${String(version.effective_to)}.`
          : "Salary structure saved successfully.");
        onSaved?.();
      }}
      onCancel={() => setEditing(false)}
    />
  );
}

function CompensationEditor({
  employee,
  existing,
  effectiveDate,
  onSaved,
  onCancel,
}: {
  employee: Pick<Employee, "employee_id">;
  existing: Compensation | null;
  effectiveDate: string;
  onSaved: (version: Compensation) => void;
  onCancel?: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      compensationFields.map(([key]) => [key, String(existing?.[key] ?? "")]),
    ),
  );
  const [effective, setEffective] = useState(effectiveDate);
  const [pf, setPf] = useState(Boolean(existing?.pf_applicable));
  const [reason, setReason] = useState("");
  const [state, setState] = useState(
    String(existing?.professional_tax_state ?? ""),
  );
  const action = useAction();
  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          const result = await request<{ compensation: Compensation }>("createCompensationVersion", "POST", {
            employee_user_id: employee.employee_id,
            effective_from: effective,
            currency_code: "INR",
            ...Object.fromEntries(
              Object.entries(values).map(([key, value]) => [key, value || "0"]),
            ),
            pf_applicable: pf,
            employee_pf: pf ? values.employee_pf || "0" : "0",
            employer_pf: pf ? values.employer_pf || "0" : "0",
            professional_tax_state: state || null,
            salary_revision_reason: existing ? reason.trim() || null : null,
          });
          onSaved(result.compensation);
        }, "Compensation saved");
      }}
    >
      <p className="text-sm text-muted">
        {existing
          ? "The effective date is when this salary starts applying. Choose a date before the first saved version to add missing earlier salary, or a later month for a revision. A salary version already used on a payslip requires a correction."
          : "Enter the approved salary and the date it first applies."}
      </p>
      <Field
        label="Effective from"
        type="date"
        required
        value={effective}
        onChange={(e) => setEffective(e.target.value)}
      />
      <label className="flex items-center gap-2 text-sm font-medium">
        <input
          type="checkbox"
          className="accent-brand"
          checked={pf}
          onChange={(e) => setPf(e.target.checked)}
        />{" "}
        PF applicable
      </label>
      <div className="grid gap-4 sm:grid-cols-2">
        {compensationFields.map(([key, name]) => (
          <Field
            key={key}
            label={name + " (INR)"}
            type="number"
            min={key === "annual_ctc" ? "0.01" : "0"}
            step="0.01"
            required={key === "annual_ctc" || key === "basic_salary"}
            placeholder={
              key === "annual_ctc" || key === "basic_salary"
                ? "Enter approved amount"
                : "0 if not applicable"
            }
            disabled={!pf && (key === "employee_pf" || key === "employer_pf")}
            value={values[key]}
            onChange={(e) => setValues({ ...values, [key]: e.target.value })}
          />
        ))}
      </div>
      <Field
        label="Professional tax state"
        value={state}
        onChange={(e) => setState(e.target.value)}
      />
      {existing && (
        <Field
          label="Revision reason (optional)"
          maxLength={500}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      )}
      <div className="flex flex-wrap gap-2">
        {onCancel && (
          <Button variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
        )}
        <Button type="submit" disabled={action.busy}>
          {action.busy ? "Saving..." : "Save compensation"}
        </Button>
      </div>
      {action.error && <Notice error>{action.error}</Notice>}
      {action.message && <Notice>{action.message}</Notice>}
    </form>
  );
}
type TaxProfile = {
  tax_regime: "new" | "old";
  tax_applicable: boolean;
  exemption_reason: string | null;
  employment_start_date: string | null;
  employment_end_date: string | null;
};

export function TaxProfileForm({ employee, initialYear, onSaved }: { employee: Employee; initialYear?: string; onSaved?: () => void }) {
  const current = new Date();
  const year = current.getFullYear() - (current.getMonth() < 3 ? 1 : 0);
  const [taxYear, setTaxYear] = useState(initialYear ?? `${year}-${String(year + 1).slice(-2)}`);
  const validYear = /^\d{4}-\d{2}$/.test(taxYear);
  const data = useQuery(
    () => validYear ? request<{profile: TaxProfile | null}>(
      "getEmployeeTaxProfile?" + query({employee_id: employee.employee_id, tax_year: taxYear}),
    ) : Promise.resolve({profile: null}),
    [employee.employee_id, taxYear],
    "employee-tax-profile",
  );
  return (
    <section className="space-y-4">
      <p className="text-sm text-muted">This tax profile is shared between Employees and Annual Tax for the selected financial year.</p>
      <Field label="Financial year" required pattern="[0-9]{4}-[0-9]{2}" value={taxYear} readOnly={Boolean(initialYear)}
        onChange={(e) => setTaxYear(e.target.value)} />
      {data.error && <Notice error>{data.error}</Notice>}
      {validYear && data.loading && <p className="text-sm text-muted">Loading tax profile...</p>}
      {validYear && data.data && <TaxProfileEditor key={taxYear} employee={employee} taxYear={taxYear}
        initial={data.data.profile} onSaved={() => { data.refresh(); onSaved?.(); }} />}
    </section>
  );
}

function TaxProfileEditor({employee, taxYear, initial, onSaved}: {
  employee: Employee; taxYear: string; initial: TaxProfile | null; onSaved: () => void;
}) {
  const action = useAction();
  const [editing, setEditing] = useState(!initial);
  const [regime, setRegime] = useState(initial?.tax_regime ?? "new");
  const [applicable, setApplicable] = useState(initial?.tax_applicable ?? true);
  const [reason, setReason] = useState(initial?.exemption_reason ?? "");
  const [start, setStart] = useState(initial?.employment_start_date ?? "");
  const [end, setEnd] = useState(initial?.employment_end_date ?? "");
  if (!editing) return (
    <section className="space-y-4">
      {action.message && <Notice>{action.message}</Notice>}
      <dl className="grid gap-3 sm:grid-cols-2">
        {[
          ["Income tax applicable", applicable ? "Yes" : "No"],
          ...(applicable ? [["Tax regime", regime === "new" ? "New" : "Old"]] : [["Exemption reason", reason || "Not specified"]]),
          ["Joining date", start || "Not configured"],
          ["Last working date", end || "Not configured"],
        ].map(([label, value]) => <div key={label} className="rounded-lg border border-line p-4">
          <dt className="text-xs text-muted">{label}</dt>
          <dd className="mt-1 font-medium">{value}</dd>
        </div>)}
      </dl>
      <Button variant="secondary" onClick={() => setEditing(true)}>Edit tax profile</Button>
    </section>
  );
  return (
    <form className="space-y-4" onSubmit={(e) => {
      e.preventDefault();
      action.run(async () => {
        await request("saveEmployeeTaxProfile", "POST", {
          employee_user_id: employee.employee_id, tax_year: taxYear,
          tax_regime: regime, tax_applicable: applicable,
          exemption_reason: applicable ? null : reason.trim() || null,
          employment_start_date: start || null, employment_end_date: end || null,
        });
        setEditing(false);
        onSaved();
      }, applicable ? "Tax profile saved" : "Tax exemption saved");
    }}>
      <label className="flex items-start gap-3 rounded-lg border border-line p-4">
        <input type="checkbox" className="mt-0.5 size-5 accent-brand" checked={applicable}
          onChange={(e) => setApplicable(e.target.checked)} />
        <span>
          <span className="block font-medium">Income tax applicable</span>
          <span className="mt-1 block text-sm text-muted">Keep enabled for taxable salary, including employees whose calculated TDS is zero.</span>
        </span>
      </label>
      {applicable ? (
        <Select label="Tax regime" value={regime} onChange={(e) => setRegime(e.target.value as "new" | "old")}>
          <option value="new">New</option><option value="old">Old</option>
        </Select>
      ) : (
        <>
          <Notice>Tax exemption applies to this financial year. Monthly income-tax TDS will be zero.</Notice>
          <Field label="Exemption reason (optional)" maxLength={500} value={reason}
            onChange={(e) => setReason(e.target.value)} />
        </>
      )}
      <Field label="Joining date" type="date" value={start} onChange={(e) => setStart(e.target.value)} />
      <Field label="Last working date (optional)" type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
      <Button type="submit" disabled={action.busy}>{action.busy ? "Saving..." : "Save tax profile"}</Button>
      {action.error && <Notice error>{action.error}</Notice>}
    </form>
  );
}

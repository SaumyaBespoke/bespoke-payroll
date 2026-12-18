import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Button, Field, Notice, Select } from "../components/ui";
import { month, today, request, query, ApiError } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import type { Employee, OptionalItem } from "../lib/types";
export function MonthlyItems({
  employeeId,
  period: initialPeriod,
  onSaved,
}: {
  employeeId: string;
  period?: string;
  onSaved?: () => void;
}) {
  const [period, setPeriod] = useState(initialPeriod ?? month());
  const data = useQuery(
    () =>
      request<{ items: OptionalItem[] }>(
        `employees/${employeeId}/monthly-inputs/${period}`,
      ),
    [employeeId, period],
  );
  return (
    <div className="space-y-5">
      <Field
        label="Pay period"
        type="month"
        value={period}
        onChange={(e) => setPeriod(e.target.value)}
      />
      {data.error && <Notice error>{data.error}</Notice>}
      {data.loading ? (
        <p className="text-sm text-muted">Loading adjustments…</p>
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
  const action = useAction();
  const update = (index: number, patch: Partial<OptionalItem>) =>
    setItems(
      items.map((item, i) => (i === index ? { ...item, ...patch } : item)),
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
                amount: item.kind === "display" ? null : item.amount,
                value: item.kind === "display" ? item.value : null,
              })),
            },
          );
          onSaved?.();
        }, "Monthly items saved");
      }}
    >
      {items.map((item, i) => (
        <div
          key={i}
          className="grid gap-3 rounded-lg border border-line p-4 sm:grid-cols-2"
        >
          <Field
            label="Label"
            required
            maxLength={100}
            value={item.label}
            onChange={(e) => update(i, { label: e.target.value })}
          />
          <Select
            label="Type"
            value={item.kind}
            onChange={(e) =>
              update(i, { kind: e.target.value as OptionalItem["kind"] })
            }
          >
            <option value="earning">Earning</option>
            <option value="reimbursement">Reimbursement</option>
            <option value="deduction">Deduction</option>
            <option value="display">Display only</option>
          </Select>
          {item.kind === "display" ? (
            <Field
              label="Value"
              required
              value={item.value ?? ""}
              onChange={(e) => update(i, { value: e.target.value })}
            />
          ) : (
            <Field
              label="Amount (INR)"
              type="number"
              step="0.01"
              min="0"
              required
              value={item.amount ?? ""}
              onChange={(e) => update(i, { amount: e.target.value })}
            />
          )}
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
        <p className="text-sm text-muted">
          No optional items for this pay period.
        </p>
      )}
      <Button
        variant="secondary"
        disabled={items.length >= 100}
        onClick={() =>
          setItems([...items, { label: "", kind: "earning", amount: "" }])
        }
      >
        <Plus size={16} /> Add item
      </Button>
      <div className="flex justify-end">
        <Button type="submit" disabled={action.busy}>
          Save monthly items
        </Button>
      </div>
      {action.error && <Notice error>{action.error}</Notice>}
      {action.message && <Notice>{action.message}</Notice>}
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
export function CompensationForm({ employee }: { employee: Employee }) {
  const load = useQuery(async () => {
    try {
      return await request<Compensation>(
        "getActiveCompensation?" +
          query({ employee_user_id: employee.employee_id, as_of: today() }),
      );
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  }, [employee.employee_id]);
  if (load.error) return <Notice error>{load.error}</Notice>;
  if (load.loading)
    return <p className="text-sm text-muted">Loading compensation…</p>;
  return (
    <CompensationEditor employee={employee} existing={load.data ?? null} />
  );
}
function CompensationEditor({
  employee,
  existing,
}: {
  employee: Employee;
  existing: Compensation | null;
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      compensationFields.map(([key]) => [key, String(existing?.[key] ?? "0")]),
    ),
  );
  const [effective, setEffective] = useState(today());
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
        action.run(
          () =>
            request("createCompensationVersion", "POST", {
              employee_user_id: employee.employee_id,
              effective_from: effective,
              currency_code: "INR",
              ...values,
              pf_applicable: pf,
              employee_pf: pf ? values.employee_pf : "0",
              employer_pf: pf ? values.employer_pf : "0",
              professional_tax_state: state || null,
              salary_revision_reason: reason || null,
            }),
          "Compensation saved",
        );
      }}
    >
      <p className="text-sm text-muted">
        {existing
          ? "Current salary loaded. Choose the effective date for the new version."
          : "Set the employee's initial salary structure."}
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
            required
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
      <Field
        label="Revision reason"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
      />
      <Button type="submit" disabled={action.busy}>
        Save compensation
      </Button>
      {action.error && <Notice error>{action.error}</Notice>}
      {action.message && <Notice>{action.message}</Notice>}
    </form>
  );
}
export function TaxProfileForm({ employee }: { employee: Employee }) {
  const action = useAction();
  const current = new Date();
  const year = current.getFullYear() - (current.getMonth() < 3 ? 1 : 0);
  const [taxYear, setTaxYear] = useState(
    `${year}-${String(year + 1).slice(-2)}`,
  );
  const [regime, setRegime] = useState("new");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        action.run(
          () =>
            request("saveEmployeeTaxProfile", "POST", {
              employee_user_id: employee.employee_id,
              tax_year: taxYear,
              tax_regime: regime,
              employment_start_date: start || null,
              employment_end_date: end || null,
            }),
          "Tax profile saved",
        );
      }}
    >
      <Field
        label="Financial year"
        required
        pattern="\d{4}-\d{2}"
        value={taxYear}
        onChange={(e) => setTaxYear(e.target.value)}
      />
      <Select
        label="Tax regime"
        value={regime}
        onChange={(e) => setRegime(e.target.value)}
      >
        <option value="new">New</option>
        <option value="old">Old</option>
      </Select>
      <Field
        label="Employment start"
        type="date"
        value={start}
        onChange={(e) => setStart(e.target.value)}
      />
      <Field
        label="Employment end (optional)"
        type="date"
        value={end}
        onChange={(e) => setEnd(e.target.value)}
      />
      <Button type="submit" disabled={action.busy}>
        Save tax profile
      </Button>
      {action.error && <Notice error>{action.error}</Notice>}
      {action.message && <Notice>{action.message}</Notice>}
    </form>
  );
}

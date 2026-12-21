import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Button, Field, Notice, Select } from "../components/ui";
import { request } from "../lib/api";
import { useAction } from "../lib/hooks";

type Slab = { up_to: string; rate: string };
type Surcharge = { over: string; rate: string; marginal_relief: boolean };
const percentage = (value: string) => (Number(value) / 100).toFixed(4);

// Reference form values are tied to a specific tax year. The backend calculates
// from the admin-approved database policy, never from these editable suggestions.
const REFERENCE_YEAR = "2026-27";
function taxDefaults(year: string, regime: string) {
  if (year !== REFERENCE_YEAR) {
    return {
      deduction: "", cess: "", slabs: [{ up_to: "", rate: "" }], highestRate: "",
      rebate: false, rebateIncome: "", rebateAmount: "", rebateRelief: false,
      surcharge: [] as Surcharge[],
    };
  }
  const old = regime === "old";
  const slabs = old ? [
    { up_to: "250000", rate: "0" },
    { up_to: "500000", rate: "5" },
    { up_to: "1000000", rate: "20" },
  ] : [
    { up_to: "400000", rate: "0" },
    { up_to: "800000", rate: "5" },
    { up_to: "1200000", rate: "10" },
    { up_to: "1600000", rate: "15" },
    { up_to: "2000000", rate: "20" },
    { up_to: "2400000", rate: "25" },
  ];
  const surcharge: Surcharge[] = [
    { over: "5000000", rate: "10", marginal_relief: true },
    { over: "10000000", rate: "15", marginal_relief: true },
    { over: "20000000", rate: "25", marginal_relief: true },
  ];
  if (old) surcharge.push({ over: "50000000", rate: "37", marginal_relief: true });
  return {
    deduction: old ? "50000" : "75000",
    cess: "4",
    slabs,
    highestRate: "30",
    rebate: true,
    rebateIncome: old ? "500000" : "1200000",
    rebateAmount: old ? "12500" : "60000",
    rebateRelief: !old,
    surcharge,
  };
}


export function TaxPolicyForm({ initialYear }: { initialYear: string }) {
  const [year, setYear] = useState(initialYear);
  const [initialDefaults] = useState(() => taxDefaults(initialYear, "new"));
  const [defaultsYear, setDefaultsYear] = useState(initialYear);
  const [regime, setRegime] = useState("new");
  const [version, setVersion] = useState("");
  const [from, setFrom] = useState(initialYear.slice(0, 4) + "-04-01");
  const [to, setTo] = useState("");
  const [deduction, setDeduction] = useState(initialDefaults.deduction);
  const [cess, setCess] = useState(initialDefaults.cess);
  const [slabs, setSlabs] = useState<Slab[]>(initialDefaults.slabs);
  const [highestRate, setHighestRate] = useState(initialDefaults.highestRate);
  const [rebate, setRebate] = useState(initialDefaults.rebate);
  const [rebateIncome, setRebateIncome] = useState(initialDefaults.rebateIncome);
  const [rebateAmount, setRebateAmount] = useState(initialDefaults.rebateAmount);
  const [rebateRelief, setRebateRelief] = useState(initialDefaults.rebateRelief);
  const [surcharge, setSurcharge] = useState<Surcharge[]>(initialDefaults.surcharge);
  const [draft, setDraft] = useState("");
  const [replace, setReplace] = useState(false);
  const [activated, setActivated] = useState(false);
  const action = useAction();
  function loadDefaults(nextYear: string, nextRegime: string) {
    const defaults = taxDefaults(nextYear, nextRegime);
    setDefaultsYear(nextYear);
    setDeduction(defaults.deduction);
    setCess(defaults.cess);
    setSlabs(defaults.slabs);
    setHighestRate(defaults.highestRate);
    setRebate(defaults.rebate);
    setRebateIncome(defaults.rebateIncome);
    setRebateAmount(defaults.rebateAmount);
    setRebateRelief(defaults.rebateRelief);
    setSurcharge(defaults.surcharge);
  }
  function changeYear(nextYear: string) {
    setYear(nextYear);
    if (/^\d{4}-\d{2}$/.test(nextYear) && nextYear !== defaultsYear) {
      loadDefaults(nextYear, regime);
      setFrom(nextYear.slice(0, 4) + "-04-01");
      setTo("");
    }
  }
  function changeRegime(nextRegime: string) {
    setRegime(nextRegime);
    loadDefaults(year, nextRegime);
  }
  const lastLimit = slabs[slabs.length - 1].up_to;
  const formatIncome = (value: string) => Number(value).toLocaleString("en-IN", {
    style: "currency", currency: "INR", maximumFractionDigits: 2, minimumFractionDigits: 0,
  });
  const updateSlab = (i: number, patch: Partial<Slab>) =>
    setSlabs((rows) =>
      rows.map((row, index) => (index === i ? { ...row, ...patch } : row)),
    );
  const updateSurcharge = (i: number, patch: Partial<Surcharge>) =>
    setSurcharge((rows) =>
      rows.map((row, index) => (index === i ? { ...row, ...patch } : row)),
    );
  if (draft)
    return (
      <div className="space-y-4">
        <Notice>
          {activated ? "Tax policy activated." : "Tax policy saved as draft."}
        </Notice>
        <Field label="Tax policy code" readOnly value={draft} />
        {!activated && (
          <>
            <p className="text-sm text-muted">
              Review the policy before activating it. Activation makes it
              available for employee tax calculations.
            </p>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-brand"
                checked={replace}
                onChange={(e) => setReplace(e.target.checked)}
              />{" "}
              Replace the current active version if one exists
            </label>
            <Button
              disabled={action.busy}
              onClick={() =>
                action.run(async () => {
                  await request("activateTaxPolicy", "POST", {
                    tax_policy_code: draft,
                    replace_active_policy: replace,
                  });
                  setActivated(true);
                }, "Tax policy activated")
              }
            >
              Activate policy
            </Button>
          </>
        )}
        {action.error && <Notice error>{action.error}</Notice>}
      </div>
    );
  return (
    <form
      className="space-y-6"
      onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          let previousLimit = 0;
          for (const [index, slab] of slabs.entries()) {
            const upperLimit = Number(slab.up_to);
            if (!slab.up_to.trim() || !Number.isFinite(upperLimit) || upperLimit <= previousLimit) {
              throw new Error(`Income band ${index + 1} must end above ${formatIncome(String(previousLimit))}.`);
            }
            previousLimit = upperLimit;
          }
          const result = await request<{ tax_policy_code: string }>(
            "createTaxPolicy",
            "POST",
            {
              tax_year: year,
              tax_regime: regime,
              version,
              effective_from: from,
              effective_to: to || null,
              rules: {
                standard_deduction: deduction || "0",
                cess_rate: percentage(cess || "0"),
                slabs: [
                  ...slabs.map((row) => ({ up_to: row.up_to, rate: percentage(row.rate) })),
                  { up_to: null, rate: percentage(highestRate) },
                ],
                rebate: rebate
                  ? {
                      income_limit: rebateIncome,
                      maximum_amount: rebateAmount,
                      marginal_relief: rebateRelief,
                    }
                  : null,
                surcharge_slabs: surcharge.map((row) => ({
                  over: row.over,
                  rate: percentage(row.rate),
                  marginal_relief: row.marginal_relief,
                })),
              },
            },
          );
          setDraft(result.tax_policy_code);
        });
      }}
    >
      <div className="rounded-lg border border-line bg-canvas p-4 text-sm text-muted">
        {year === REFERENCE_YEAR ? (
          <>
            <p className="font-medium text-ink">Editable reference values for FY {REFERENCE_YEAR}</p>
            <p className="mt-1">The defaults cover ordinary salary income for a resident individual{regime === "old" ? " under age 60" : ""}. Review and adjust them before saving and activating the policy. Changing the year or regime loads its reference values.</p>
            <a className="mt-2 inline-block font-medium text-brand underline underline-offset-2"
              href="https://www.incometaxindia.gov.in/documents/d/guest/income_tax_act_2025_as_amended_by_fa_act_2026-pdf" target="_blank" rel="noreferrer">Income Tax Act, 2025</a>
          </>
        ) : (
          <p>Reference values are unavailable for this financial year. Enter the applicable approved tax rules manually.</p>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field
          label="Financial year (YYYY-YY)"
          pattern="[0-9]{4}-[0-9]{2}"
          required
          value={year}
          onChange={(e) => changeYear(e.target.value)}
        />
        <Select
          label="Tax regime"
          value={regime}
          onChange={(e) => changeRegime(e.target.value)}
        >
          <option value="new">New regime</option>
          <option value="old">Old regime</option>
        </Select>
        <Field
          label="Policy version"
          required
          maxLength={30}
          placeholder="e.g. v1"
          value={version}
          onChange={(e) => setVersion(e.target.value)}
        />
        <Field
          label="Effective from"
          type="date"
          required
          value={from}
          onChange={(e) => setFrom(e.target.value)}
        />
        <Field
          label="Effective to (optional)"
          type="date"
          min={from}
          value={to}
          onChange={(e) => setTo(e.target.value)}
        />
        <Field
          label="Standard deduction (INR)"
          type="number"
          min="0"
          step="0.01"
          value={deduction}
          onChange={(e) => setDeduction(e.target.value)}
        />
        <Field
          label="Cess (%)"
          type="number"
          min="0"
          max="100"
          step="0.01"
          value={cess}
          onChange={(e) => setCess(e.target.value)}
        />
      </div>
      <section className="space-y-4 border-t border-line pt-5">
        <div>
          <h3 className="font-semibold">Income tax slabs</h3>
          <p className="mt-1 text-sm text-muted">
            Divide annual taxable income into bands. Each rate applies to the portion of income in that band.
            Start with the lowest income limit, then add higher bands.
          </p>
        </div>
        <div className="rounded-lg border border-line bg-canvas p-3 text-sm text-muted">
          Example: If the first band ends at INR 4,00,000 with a rate of 0%, the first
          INR 4,00,000 attracts zero tax. An employee earning more than that pays the next rate only on the additional income.
        </div>
        <div className="space-y-3">
          {slabs.map((row, index) => {
            const priorLimit = index === 0 ? "0" : slabs[index - 1].up_to;
            return (
              <div key={index} className="rounded-lg border border-line p-4">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h4 className="text-sm font-semibold">Income band {index + 1}</h4>
                  {index > 0 && (
                    <Button variant="ghost" aria-label={`Remove income band ${index + 1}`}
                      onClick={() => setSlabs((rows) => rows.filter((_, i) => i !== index))}>
                      <Trash2 size={15} /> Remove
                    </Button>
                  )}
                </div>
                <div className="grid items-end gap-3 sm:grid-cols-3">
                  <div className="rounded-lg bg-canvas px-3 py-2.5">
                    <p className="text-xs text-muted">{index === 0 ? "Income starts at" : "Income above (automatic)"}</p>
                    <p className="mt-1 text-sm font-semibold">{priorLimit ? formatIncome(priorLimit) : "Enter previous band limit"}</p>
                  </div>
                  <Field label="Income up to (INR)" required type="number"
                    min={0.01} step="0.01" placeholder="Enter upper limit"
                    value={row.up_to} onChange={(e) => updateSlab(index, { up_to: e.target.value })} />
                  <Field label="Tax rate (%)" required type="number" min="0" max="100" step="0.01"
                    placeholder="Enter rate, including 0"
                    value={row.rate} onChange={(e) => updateSlab(index, { rate: e.target.value })} />
                </div>
              </div>
            );
          })}
        </div>
        <Button variant="secondary" onClick={() => setSlabs((rows) => [...rows, { up_to: "", rate: "" }])}>
          <Plus size={15} /> Add another income band
        </Button>
        <div className="grid gap-4 rounded-lg border border-line bg-canvas p-4 sm:grid-cols-2 sm:items-end">
          <div>
            <h4 className="font-semibold">Final tax rate</h4>
            <p className="mt-1 text-sm text-muted">
              {lastLimit ? `Applies only to income above ${formatIncome(lastLimit)}.` : "Complete the last income band to calculate this starting point."}
            </p>
          </div>
          <Field label="Tax rate above the last income limit (%)" type="number" required
            min="0" max="100" step="0.01" placeholder="Enter final rate"
            value={highestRate} onChange={(e) => setHighestRate(e.target.value)} />
        </div>
      </section>
      <section className="space-y-3 border-t border-line pt-5">
        <h3 className="font-semibold">Rebate</h3>
        <p className="text-sm text-muted">A rebate reduces the calculated tax for eligible employees within the configured income limit.</p>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={rebate}
            onChange={(e) => setRebate(e.target.checked)}
            className="size-4 accent-brand"
          />{" "}
          Apply a rebate
        </label>
        {rebate && (
          <div className="grid gap-3 sm:grid-cols-2">
            <Field
              label="Income limit (INR)"
              type="number"
              min="0"
              step="0.01"
              required
              value={rebateIncome}
              onChange={(e) => setRebateIncome(e.target.value)}
            />
            <Field
              label="Maximum rebate (INR)"
              type="number"
              min="0"
              step="0.01"
              required
              value={rebateAmount}
              onChange={(e) => setRebateAmount(e.target.value)}
            />
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-brand"
                checked={rebateRelief}
                onChange={(e) => setRebateRelief(e.target.checked)}
              />{" "}
              Marginal relief
            </label>
          </div>
        )}
      </section>
      <section className="space-y-3 border-t border-line pt-5">
        <h3 className="font-semibold">Surcharge</h3>
        <p className="text-sm text-muted">An additional percentage of calculated income tax for income above a configured threshold.</p>
        {surcharge.map((row, index) => (
          <div
            key={index}
            className="grid gap-3 sm:grid-cols-2 rounded-lg border border-line p-3"
          >
            <Field
              label="Income above (INR)"
              type="number"
              min="0.01"
              step="0.01"
              required
              value={row.over}
              onChange={(e) => updateSurcharge(index, { over: e.target.value })}
            />
            <Field
              label="Surcharge (%)"
              type="number"
              min="0"
              max="100"
              step="0.01"
              required
              value={row.rate}
              onChange={(e) => updateSurcharge(index, { rate: e.target.value })}
            />
            <label className="flex gap-2 items-center text-sm">
              <input
                type="checkbox"
                className="size-4 accent-brand"
                checked={row.marginal_relief}
                onChange={(e) =>
                  updateSurcharge(index, { marginal_relief: e.target.checked })
                }
              />{" "}
              Marginal relief
            </label>
            <Button
              variant="ghost"
              onClick={() =>
                setSurcharge((rows) => rows.filter((_, i) => i !== index))
              }
            >
              Remove
            </Button>
          </div>
        ))}
        <Button
          variant="secondary"
          onClick={() =>
            setSurcharge((rows) => [
              ...rows,
              { over: "", rate: "", marginal_relief: true },
            ])
          }
        >
          <Plus size={15} /> Add surcharge
        </Button>
      </section>
      {action.error && <Notice error>{action.error}</Notice>}
      <Button type="submit" disabled={action.busy}>
        {action.busy ? "Saving..." : "Save draft tax policy"}
      </Button>
    </form>
  );
}

import { useEffect, useState } from "react";
import { RefreshCw, ChevronRight } from "lucide-react";
import { PdfPreview } from "../components/pdf-preview";
import {
  Button,
  Card,
  Heading,
  Field,
  Modal,
  Notice,
  Empty,
  Table,
  td,
  Badge,
  Select,
} from "../components/ui";
import { useAction, useQuery } from "../lib/hooks";
import { request, query, pdf, download, money, month } from "../lib/api";
import { listRuns, employeePayslips, getPayrollReadiness, readinessLabels } from "../lib/payroll-data";
import type { Employee } from "../lib/types";
import {
  CompensationForm,
  MonthlyItems,
  TaxProfileForm,
} from "./employee-forms";
export function Employees() {
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const data = useQuery(
    () =>
      request<{ employees: Employee[] }>(
        "employees?" +
          query({ offset, limit: 25, ...(search ? { search } : {}) }),
      ),
    [search, offset],
    "employees-page",
  );
  const payrollMonth = month();
  const readiness = useQuery(() => getPayrollReadiness(payrollMonth), [payrollMonth], "payroll-readiness");
  const readinessByEmployee = new Map(readiness.data?.employees.map(item => [item.employee_id, item]));
  const [modal, setModal] = useState<
    | "profile"
    | "compensation"
    | "items"
    | "tax"
    | "history"
    | null
  >(null);
  const [employee, setEmployee] = useState<Employee>();
  const [savedMessage, setSavedMessage] = useState("");
  const sync = useAction();
  function open(item: Employee, mode: typeof modal) {
    setSavedMessage("");
    setEmployee(item);
    setModal(mode);
  }
  function saved(message: string) {
    setSavedMessage(message);
    data.refresh();
  }
  return (
    <>
      <Heading
        title="Employees"
        description="Manage employee profiles, compensation and monthly payroll inputs."
        actions={
          <Button disabled={sync.busy} onClick={() => sync.run(async () => {
            await request<{added: number; updated: number}>("employees/sync", "POST");
          }, "Employee synchronization completed")}>
            <RefreshCw size={17} /> {sync.busy ? "Synchronizing..." : "Sync employees"}
          </Button>
        }
      />
      <Card>
        <div className="mb-5 max-w-md">
          <Field
            label="Search employees"
            placeholder="Name or employee code"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
          />
        </div>
        {sync.error && <Notice error>{sync.error}</Notice>}
        {sync.message && <Notice>{sync.message}</Notice>}
        {savedMessage && !modal && <Notice>{savedMessage}</Notice>}
        {data.error && <Notice error>{data.error}</Notice>}
        {readiness.error && <Notice error>{readiness.error}</Notice>}
        <p className="mb-3 text-xs text-muted">Payroll readiness for {new Date(payrollMonth + "-01T12:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</p>
        <Table headers={["Employee", "Department", "Designation", "Payroll readiness", "Actions"]}>
          {data.data?.employees.map((item) => {
            const status = readinessByEmployee.get(item.employee_id)?.status;
            const setupTab = status === "salary_required" ? "compensation" : status === "tax_profile_required" || status === "employment_date_mismatch" ? "tax" : "profile";
            return (
            <tr key={item.employee_id}>
              <td className={td}>
                <div className="font-semibold">{item.full_name}</div>
                <div className="text-xs text-muted">{item.employee_code}</div>
                {item.work_email && (
                  <div className="text-xs text-muted">{item.work_email}</div>
                )}
              </td>
              <td className={td}>{item.department ?? "—"}</td>
              <td className={td}>{item.designation ?? "—"}</td>
              <td className={td}>
                {item.active ? (
                  status ? <Badge status={readinessLabels[status] ?? status} /> : <span className="text-xs text-muted">{readiness.loading ? "Checking..." : "Unavailable"}</span>
                ) : <Badge status="Inactive" />}
              </td>
              <td className={td}>
                <Button
                  variant="secondary"
                  onClick={() => open(item, setupTab)}
                >
                  {setupTab === "compensation" ? "Set up salary" : setupTab === "tax" ? "Open tax profile" : "Open employee"} <ChevronRight size={16} />
                </Button>
              </td>
            </tr>
          ); })}
        </Table>
        {!data.data?.employees.length && (
          <Empty>
            {data.loading
              ? "Loading employees…"
              : "No employees found. Sync employees from Nucleus."}
          </Empty>
        )}
        <div className="mt-4 flex justify-end gap-2">
          <Button
            variant="secondary"
            disabled={!offset}
            onClick={() => setOffset((n) => n - 25)}
          >
            Previous
          </Button>
          <Button
            variant="secondary"
            disabled={(data.data?.employees.length ?? 0) < 25}
            onClick={() => setOffset((n) => n + 25)}
          >
            Next
          </Button>
        </div>
      </Card>
      {modal && employee && (
        <Modal
          title={employee.full_name}
          wide
          stable
          onClose={() => { setModal(null); setEmployee(undefined); }}
        >
          {employee && (
            <>
              <dl className="mb-5 grid gap-3 sm:grid-cols-3">
                {[
                  ["Employee code", employee.employee_code],
                  ["Department", employee.department],
                  ["Designation", employee.designation],
                ].map(([name, value]) => (
                  <div key={name} className="rounded-lg bg-canvas p-3">
                    <dt className="text-xs text-muted">{name}</dt>
                    <dd className="mt-1 font-medium">
                      {value ?? "Unavailable"}
                    </dd>
                  </div>
                ))}
              </dl>
              <nav
                aria-label="Employee detail sections"
                className="mb-6 flex flex-wrap gap-1 border-b border-line pb-2"
              >
                {(
                  [
                    ["profile", "Profile"],
                    ["tax", "Tax"],
                    ["compensation", "Pay details"],
                    ["items", "Monthly adjustments"],
                    ["history", "Payslips"],
                  ] as const
                ).map(([key, name]) => (
                  <Button
                    key={key}
                    variant={modal === key ? "primary" : "ghost"}
                    onClick={() => { setSavedMessage(""); setModal(key); }}
                    aria-current={modal === key ? "page" : undefined}
                  >
                    {name}
                  </Button>
                ))}
              </nav>
            </>
          )}
          <div hidden={modal !== "profile"}>
            <ProfileSection employee={employee} onSaved={(updated) => {
              setEmployee({ ...updated, account_number: undefined, pan_number: undefined, uan_number: undefined });
              saved(`${employee.full_name}: employee profile saved.`);
            }} />
          </div>
          <div hidden={modal !== "tax"}>
            <TaxProfileForm employee={employee} onSaved={() => saved(`${employee.full_name}: tax profile saved.`)} />
          </div>
          <div hidden={modal !== "compensation"}>
            <CompensationForm employee={employee} onSaved={() => saved(`${employee.full_name}: salary structure saved.`)} />
          </div>
          <div hidden={modal !== "items"}>
            <MonthlyItems employeeId={employee.employee_id} onSaved={() => saved(`${employee.full_name}: monthly adjustments saved.`)} />
          </div>
          <div hidden={modal !== "history"}>
            <EmployeeHistory employee={employee} />
          </div>
        </Modal>
      )}
    </>
  );
}
const profileFields = [
  ["department", "Department"],
  ["designation", "Designation"],
  ["work_location", "Location"],
  ["bank_name", "Bank name"],
  ["account_number", "Account number"],
  ["pan_number", "PAN"],
  ["uan_number", "UAN"],
] as const;

function ProfileSection({employee, onSaved}: {employee: Employee; onSaved: (employee: Employee) => void}) {
  const [profile, setProfile] = useState<Employee>();
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [changed, setChanged] = useState<string[]>([]);
  const action = useAction();
  const path = `employees/${employee.employee_id}`;
  useEffect(() => {
    let current = true;
    request<Employee>(path).then((value) => {
      if (current) setProfile(value);
    }).catch((error: Error) => {
      if (current) setError(error.message);
    });
    return () => { current = false; };
  }, [path]);
  if (error) return <Notice error>{error}</Notice>;
  if (!profile) return <div className="min-h-48 rounded-lg bg-canvas p-4 text-sm text-muted">Loading employee information...</div>;
  return (
    <section className="space-y-5">
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-semibold">Employee information</h3>
        {!editing && <Button variant="secondary" onClick={() => {
          setValues(Object.fromEntries(profileFields.map(([key]) => [key, String(profile[key] ?? "")])));
          setChanged([]);
          setEditing(true);
        }}>Edit profile</Button>}
      </div>
      <div className="rounded-lg border border-line p-4">
        <p className="text-xs text-muted">Work email</p><p className="mt-1 font-medium">{profile.work_email ?? "Not supplied"}</p>
      </div>
      {editing ? (
        <form className="space-y-4" onSubmit={(event) => {
          event.preventDefault();
          action.run(async () => {
            const updated = await request<Employee>(path, "PUT", Object.fromEntries(changed.map((key) => [key, values[key] || null])));
            setProfile(updated);
            setEditing(false);
            onSaved(updated);
          }, "Employee profile saved");
        }}>
          <div className="grid gap-4 sm:grid-cols-2">
            {profileFields.map(([key, label]) => <Field key={key} label={label} value={values[key]} autoComplete="off"
              onChange={(e) => {
                setValues({...values, [key]: e.target.value});
                setChanged((fields) => fields.includes(key) ? fields : [...fields, key]);
              }} />)}
          </div>
          <div className="flex gap-2">
            <Button type="submit" disabled={action.busy || !changed.length}>{action.busy ? "Saving..." : "Save profile"}</Button>
            <Button variant="secondary" disabled={action.busy} onClick={() => setEditing(false)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <dl className="grid gap-3 sm:grid-cols-2">
          {profileFields.map(([key, label]) => <div key={key} className="rounded-lg border border-line p-4">
            <dt className="text-xs text-muted">{label}</dt>
            <dd className="mt-1 font-medium">{String(profile[key] ?? "Not configured")}</dd>
          </div>)}
        </dl>
      )}
      {action.error && <Notice error>{action.error}</Notice>}
      {action.message && !editing && <Notice>{action.message}</Notice>}
    </section>
  );
}

function EmployeeHistory({ employee }: { employee: Employee }) {
  const runs = useQuery(listRuns, [], "runs-all");
  const [runId, setRunId] = useState("");
  const selected =
    runId ||
    (runs.data?.find((run) => run.pay_period <= month())?.payroll_run_code ??
      (runs.data?.[0]?.payroll_run_code || ""));
  const data = useQuery(
    () =>
      selected
        ? employeePayslips(selected, employee.employee_id)
        : Promise.resolve([]),
    [selected, employee.employee_id],
    "employee-payslips",
  );
  const [url, setUrl] = useState("");
  const action = useAction();
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  return (
    <div className="space-y-4">
      <Select
        label="Payroll period"
        value={selected}
        onChange={(e) => {
          setRunId(e.target.value);
          setUrl("");
        }}
      >
        <option value="">Select period</option>
        {runs.data?.map((run) => (
          <option key={run.payroll_run_code} value={run.payroll_run_code}>
            {run.pay_period}
          </option>
        ))}
      </Select>
      {runs.error && <Notice error>{runs.error}</Notice>}
      {data.error && <Notice error>{data.error}</Notice>}
      {action.error && <Notice error>{action.error}</Notice>}
      <Table headers={["Version", "Status", "Net pay", "Actions"]}>
        {data.data?.map((slip) => (
          <tr key={slip.payslip_code}>
            <td className={td}>{slip.version}</td>
            <td className={td}>
              <Badge status={slip.lifecycle_status} />
            </td>
            <td className={td}>{money(slip.net_pay)}</td>
            <td className={td}>
              {slip.lifecycle_status === "published" && !slip.can_view_pdf ? (
                <span className="text-xs text-muted">
                  Payroll Admin access
                </span>
              ) : (
                <div className="flex gap-1">
                  <Button
                    variant="ghost"
                    disabled={action.busy}
                    onClick={() =>
                      action.run(async () =>
                        setUrl(
                          await pdf(
                            "viewAdminPayslip?" +
                              query({ payslip_code: slip.payslip_code }),
                          ),
                        ),
                      )
                    }
                  >
                    View
                  </Button>
                  <Button
                    variant="ghost"
                    disabled={action.busy}
                    onClick={() =>
                      action.run(async () =>
                        download(
                          await pdf(
                            "downloadAdminPayslip?" +
                              query({ payslip_code: slip.payslip_code }),
                          ),
                          `payslip-${slip.pay_period}-v${slip.version}.pdf`,
                        ),
                      )
                    }
                  >
                    Download
                  </Button>
                </div>
              )}
            </td>
          </tr>
        ))}
      </Table>
      {!data.data?.length && (
        <Empty>
          {data.loading || runs.loading
            ? "Loading history..."
            : "No payslips for this employee in the selected period."}
        </Empty>
      )}
      {url && (
        <>
          <Button variant="secondary" onClick={() => setUrl("")}>
            Close preview
          </Button>
          <PdfPreview url={url} />
        </>
      )}
    </div>
  );
}

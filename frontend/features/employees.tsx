import { useState } from "react";
import { Plus, Search } from "lucide-react";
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
} from "../components/ui";
import { useAction, useQuery } from "../lib/hooks";
import { request, query } from "../lib/api";
import type { Employee, DirectoryEmployee } from "../lib/types";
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
  );
  const [modal, setModal] = useState<
    "directory" | "profile" | "compensation" | "items" | "tax" | null
  >(null);
  const [employee, setEmployee] = useState<Employee>();
  const [directory, setDirectory] = useState<DirectoryEmployee>();
  function open(item: Employee, mode: typeof modal) {
    setEmployee(item);
    setDirectory(undefined);
    setModal(mode);
  }
  return (
    <>
      <Heading
        title="Employees"
        description="Manage employee profiles, compensation and monthly payroll inputs."
        actions={
          <Button
            onClick={() => {
              setDirectory(undefined);
              setEmployee(undefined);
              setModal("directory");
            }}
          >
            <Plus size={18} /> Link employee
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
        {data.error && <Notice error>{data.error}</Notice>}
        <Table headers={["Employee", "Department", "Designation", "Actions"]}>
          {data.data?.employees.map((item) => (
            <tr key={item.employee_id}>
              <td className={td}>
                <div className="font-semibold">{item.full_name}</div>
                <div className="text-xs text-muted">{item.employee_code}</div>
              </td>
              <td className={td}>{item.department ?? "—"}</td>
              <td className={td}>{item.designation ?? "—"}</td>
              <td className={td}>
                <div className="flex flex-wrap gap-1">
                  <Button variant="ghost" onClick={() => open(item, "profile")}>
                    Profile
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() => open(item, "compensation")}
                  >
                    Pay details
                  </Button>
                  <Button variant="ghost" onClick={() => open(item, "items")}>
                    Monthly items
                  </Button>
                  <Button variant="ghost" onClick={() => open(item, "tax")}>
                    Tax
                  </Button>
                </div>
              </td>
            </tr>
          ))}
        </Table>
        {!data.data?.employees.length && (
          <Empty>
            {data.loading
              ? "Loading employees…"
              : "No employees found. Link an employee from Nucleus."}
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
      {modal && (
        <Modal
          title={
            modal === "directory"
              ? "Link a Nucleus employee"
              : modal === "profile"
                ? "Employee profile"
                : modal === "compensation"
                  ? "Pay details"
                  : modal === "items"
                    ? "Monthly optional items"
                    : "Employee tax profile"
          }
          onClose={() => setModal(null)}
        >
          {employee && (
            <p className="mb-5 text-sm font-medium text-muted">
              {employee.full_name} · {employee.employee_code}
            </p>
          )}
          {modal === "directory" && (
            <DirectoryPicker
              onSelect={(item) => {
                setDirectory(item);
                setModal("profile");
              }}
            />
          )}
          {modal === "profile" && (employee || directory) && (
            <ProfileForm
              employee={employee}
              directory={directory}
              onSaved={(item) => {
                data.refresh();
                setEmployee(item);
                setDirectory(undefined);
                setModal("compensation");
              }}
            />
          )}
          {modal === "compensation" && employee && (
            <CompensationForm employee={employee} />
          )}
          {modal === "items" && employee && (
            <MonthlyItems employeeId={employee.employee_id} />
          )}
          {modal === "tax" && employee && (
            <TaxProfileForm employee={employee} />
          )}
        </Modal>
      )}
    </>
  );
}
function DirectoryPicker({
  onSelect,
}: {
  onSelect: (employee: DirectoryEmployee) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [search, setSearch] = useState("");
  const data = useQuery(
    () =>
      request<{ employees: DirectoryEmployee[]; total: number }>(
        "employees/directory?" + query({ offset, limit: 50 }),
      ),
    [offset],
  );
  const items = data.data?.employees.filter((item) =>
    (item.employee_name + " " + item.employee_code)
      .toLowerCase()
      .includes(search.toLowerCase()),
  );
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-muted">
        <Search size={16} />
        <span className="text-sm">Search this directory page</span>
      </div>
      <Field
        label="Employee name or code"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      {data.error && <Notice error>{data.error}</Notice>}
      {items?.map((item) => (
        <button
          key={item.employee_code}
          onClick={() => onSelect(item)}
          className="flex w-full items-center justify-between rounded-lg border border-line p-3 text-left hover:border-brand"
        >
          <span className="font-medium">{item.employee_name}</span>
          <span className="text-sm text-muted">{item.employee_code}</span>
        </button>
      ))}
      {!items?.length && (
        <Empty>
          {data.loading
            ? "Loading directory…"
            : "No matching entries on this page."}
        </Empty>
      )}
      <div className="flex justify-end gap-2">
        <Button
          variant="secondary"
          disabled={!offset}
          onClick={() => setOffset((n) => n - 50)}
        >
          Previous
        </Button>
        <Button
          variant="secondary"
          disabled={offset + 50 >= (data.data?.total ?? 0)}
          onClick={() => setOffset((n) => n + 50)}
        >
          Next
        </Button>
      </div>
    </div>
  );
}
const profileFields = [
  ["department", "Department"],
  ["designation", "Designation"],
  ["work_location", "Location"],
  ["bank_name", "Bank name"],
  ["account_last_four", "Account last four digits"],
  ["pan_last_four", "PAN last four characters"],
  ["uan_last_four", "UAN last four digits"],
] as const;
function ProfileForm({
  employee,
  directory,
  onSaved,
}: {
  employee?: Employee;
  directory?: DirectoryEmployee;
  onSaved: (value: Employee) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      profileFields.map(([key]) => [
        key,
        String(employee?.[key as keyof Employee] ?? ""),
      ]),
    ),
  );
  const [touched, setTouched] = useState<string[]>([]);
  const action = useAction();
  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          const payload = Object.fromEntries(
            touched.map((key) => [key, values[key] || null]),
          );
          const result = await request<Employee>("employees", "POST", {
            employee_code: employee?.employee_code ?? directory?.employee_code,
            ...payload,
          });
          onSaved(result);
        });
      }}
    >
      {directory && (
        <p className="font-medium">
          {directory.employee_name} · {directory.employee_code}
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        {profileFields.map(([key, name]) => (
          <Field
            key={key}
            label={name}
            value={values[key]}
            maxLength={key.endsWith("four") ? 4 : 100}
            onChange={(e) => {
              setValues({ ...values, [key]: e.target.value });
              setTouched((keys) =>
                keys.includes(key) ? keys : [...keys, key],
              );
            }}
          />
        ))}
      </div>
      <Button type="submit" disabled={action.busy}>
        Save profile
      </Button>
      {action.error && <Notice error>{action.error}</Notice>}
    </form>
  );
}

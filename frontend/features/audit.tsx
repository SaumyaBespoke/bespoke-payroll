import { useState } from "react";
import {
  Card,
  Heading,
  Field,
  Notice,
  Table,
  td,
  Empty,
  Pagination,
  Button,
  Modal,
  Select,
} from "../components/ui";
import { query, request, label, today } from "../lib/api";
import { useQuery } from "../lib/hooks";
import { listRuns } from "../lib/payroll-data";
import type { AuditEvent } from "../lib/types";

type AuditRow = AuditEvent & {
  employeeDisplay: string;
  codeDisplay: string;
  periodDisplay: string;
  actorDisplay: string;
};
const unavailable = "Unavailable";

function detailText(event: AuditEvent, key: string) {
  const value = event.details[key];
  return typeof value === "string" ? value : undefined;
}
const categories = [
  { id: "payroll", label: "Payroll activity" },
  { id: "directory", label: "Employee synchronization" },
  { id: "security", label: "Security and access" },
  { id: "all", label: "All activity" },
] as const;

export function Audit() {
  const [from, setFrom] = useState(today().slice(0, 7) + "-01");
  const [to, setTo] = useState(today());
  const [runId, setRunId] = useState("");
  const [search, setSearch] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [category, setCategory] = useState<(typeof categories)[number]["id"]>("payroll");
  const [action, setAction] = useState("");
  const [offset, setOffset] = useState(0);
  const [event, setEvent] = useState<AuditRow>();
  const runs = useQuery(listRuns, [], "runs-all");
  const data = useQuery(
    () =>
      request<{ audit_events: AuditEvent[]; total: number; available_actions: string[] }>(
        "getPayrollAuditEvents?" +
          query({
            date_from: from,
            date_to: to,
            offset,
            limit: 25,
            category,
            ...(search.trim() ? { search: search.trim() } : {}),
            ...(action ? { action } : {}),
            ...(runId ? { payroll_run_code: runId } : {}),
          }),
      ),
    [from, to, offset, runId, category, search, action],
    "audit-events",
  );
  const rows: AuditRow[] = (data.data?.audit_events ?? []).map((item) => ({
    ...item,
    employeeDisplay: item.employee_name ?? (item.employee_user_id ? unavailable : item.payroll_run_code ? "Payroll run" : "Organization"),
    codeDisplay: item.employee_code ?? (
      typeof item.details.published_payslip_count === "number"
        ? `${item.details.published_payslip_count} payslip(s)`
        : "—"
    ),
    periodDisplay: item.pay_period ?? detailText(item, "tax_year") ?? "—",
    actorDisplay: item.actor_name ?? unavailable,
  }));
  return (
    <>
      <Heading
        title="Audit history"
        description="Read-only records of payroll, employee changes and access activity."
      />
      <Card>
        <div className="mb-5 flex flex-wrap gap-2 border-b border-line pb-4" aria-label="Audit activity category">
          {categories.map(({id, label}) => (
            <Button key={id} variant={category === id ? "primary" : "secondary"} aria-pressed={category === id}
              onClick={() => { setCategory(id); setAction(""); setOffset(0); }}>
              {label}
            </Button>
          ))}
        </div>
        <div className="mb-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <Field
            type="date"
            label="From"
            value={from}
            onChange={(e) => {
              setFrom(e.target.value);
              setAction("");
              setOffset(0);
            }}
          />
          <Field
            type="date"
            label="To"
            min={from}
            value={to}
            onChange={(e) => {
              setTo(e.target.value);
              setAction("");
              setOffset(0);
            }}
          />
          <Select
            label="Payroll period"
            value={runId}
            onChange={(e) => {
              setRunId(e.target.value);
              setAction("");
              setOffset(0);
            }}
          >
            <option value="">All periods</option>
            {runs.data?.map((run) => (
              <option key={run.payroll_run_code} value={run.payroll_run_code}>
                {run.pay_period}
              </option>
            ))}
          </Select>
          <form className="flex items-end gap-2" onSubmit={(e) => {
            e.preventDefault(); setSearch(searchInput); setAction(""); setOffset(0);
          }}>
            <div className="flex-1">
              <Field label="Search audit history" placeholder="Employee, code or administrator"
                value={searchInput} onChange={(e) => setSearchInput(e.target.value)} />
            </div>
            <Button variant="secondary" type="submit">Search</Button>
          </form>
          <Select
            label="Action"
            value={action}
            onChange={(e) => { setAction(e.target.value); setOffset(0); }}
          >
            <option value="">All actions</option>
            {(data.data?.available_actions ?? []).map((value) => (
              <option key={value} value={value}>
                {label(value)}
              </option>
            ))}
          </Select>
        </div>
        {data.error && <Notice error>{data.error}</Notice>}
        <Table
          headers={[
            "Date and time",
            "Performed by",
            "Employee",
            "Period / year",
            "Action",
            "",
          ]}
        >
          {rows.map((item) => (
            <tr key={item.audit_event_code}>
              <td className={td}>
                <div className="whitespace-nowrap">
                  {new Date(item.created_at).toLocaleDateString()}
                </div>
                <div className="text-xs text-muted">
                  {new Date(item.created_at).toLocaleTimeString()}
                </div>
              </td>
              <td className={td}>{item.actorDisplay}</td>
              <td className={td}>
                <div className="font-medium">{item.employeeDisplay}</div>
                <div className="text-xs text-muted">{item.codeDisplay}</div>
              </td>
              <td className={td}>{item.periodDisplay}</td>
              <td className={td + " capitalize"}>{label(item.action)}</td>
              <td className={td}>
                <Button variant="ghost" onClick={() => setEvent(item)}>
                  Details
                </Button>
              </td>
            </tr>
          ))}
        </Table>
        {!rows.length && (
          <Empty>
            {data.loading ? "Loading audit events…" : "No matching events."}
          </Empty>
        )}
        <Pagination
          offset={offset}
          limit={25}
          total={data.data?.total ?? 0}
          onChange={setOffset}
        />
      </Card>
      {event && (
        <Modal title="Audit event details" onClose={() => setEvent(undefined)}>
          <dl className="space-y-3">
            {Object.entries({
              Action: label(event.action),
              "Date and time": new Date(event.created_at).toLocaleString(),
              "Performed by": event.actorDisplay,
              Employee: event.employeeDisplay,
              "Employee code": event.codeDisplay,
              "Pay period": event.periodDisplay,
              "Payslip ID": event.payslip_code ?? "—",
              "Payslip version": event.payslip_version ?? "—",
              ...event.details,
            }).map(([key, value]) => (
              <div
                key={key}
                className="grid grid-cols-2 gap-3 border-b border-line pb-2 text-sm"
              >
                <dt className="capitalize text-muted">{label(key)}</dt>
                <dd className="break-words">
                  {typeof value === "object"
                    ? JSON.stringify(value)
                    : String(value ?? "—")}
                </dd>
              </div>
            ))}
          </dl>
        </Modal>
      )}
    </>
  );
}

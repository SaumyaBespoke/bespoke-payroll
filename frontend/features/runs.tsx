import { useEffect, useState } from "react";
import { FileText, Play, Check, RefreshCw } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  Empty,
  Field,
  Heading,
  Modal,
  Notice,
  Pagination,
  Select,
  Table,
  td,
} from "../components/ui";
import { download, month, money, pdf, query, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import type { Employee, Run, Slip } from "../lib/types";
import { MonthlyItems } from "./employee-forms";
type Queue = {
  payslips: Slip[];
  total: number;
  draft_count: number;
  reviewed_count: number;
  rejected_count: number;
  published_count: number;
};
type Generated = {
  payroll_run_code: string;
  generated_payslip_count: number;
  skipped_employees: { employee_user_id: string; reason: string }[];
};
export function Runs({ initialRun }: { initialRun?: string }) {
  const runs = useQuery(
    () => request<{ payroll_runs: Run[] }>("getPayrollRuns?limit=100"),
    [],
  );
  const [runId, setRunId] = useState(initialRun ?? "");
  const current = runId || runs.data?.payroll_runs[0]?.payroll_run_code || "";
  const [generate, setGenerate] = useState(false);
  const [revision, setRevision] = useState(0);
  return (
    <>
      <Heading
        title="Payroll runs"
        description="Generate drafts, verify employee payslips and publish selected records."
        actions={
          <Button onClick={() => setGenerate(true)}>
            <Play size={17} /> Generate drafts
          </Button>
        }
      />
      {runs.error && <Notice error>{runs.error}</Notice>}
      <Card className="mb-6">
        <div className="max-w-sm">
          <Select
            label="Payroll period"
            value={current}
            onChange={(e) => setRunId(e.target.value)}
          >
            <option value="">Select a run</option>
            {runs.data?.payroll_runs.map((run) => (
              <option key={run.payroll_run_code} value={run.payroll_run_code}>
                {run.pay_period}
              </option>
            ))}
          </Select>
        </div>
      </Card>
      {current ? (
        <RunQueue key={current + ":" + revision} id={current} />
      ) : (
        <Card>
          <Empty>
            {runs.loading
              ? "Loading runs…"
              : "Generate drafts to start a payroll run."}
          </Empty>
        </Card>
      )}
      {generate && (
        <Modal
          title="Generate payroll drafts"
          onClose={() => setGenerate(false)}
        >
          <GenerateForm
            onDone={(result) => {
              setRunId(result.payroll_run_code);
              setRevision((n) => n + 1);
              runs.refresh();
            }}
          />
        </Modal>
      )}
    </>
  );
}
function GenerateForm({ onDone }: { onDone: (result: Generated) => void }) {
  const [period, setPeriod] = useState(month());
  const [mode, setMode] = useState("all");
  const [employee, setEmployee] = useState("");
  const [result, setResult] = useState<Generated>();
  const action = useAction();
  const people = useQuery(
    () => request<{ employees: Employee[] }>("employees?limit=100"),
    [],
  );
  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        action.run(async () => {
          const response = await request<Generated>(
            "orchestration/payroll/generate",
            "POST",
            {
              pay_period: period,
              ...(mode === "employee" ? { employee_user_ids: [employee] } : {}),
            },
          );
          setResult(response);
          onDone(response);
        });
      }}
    >
      <Field
        label="Pay period"
        type="month"
        required
        value={period}
        onChange={(e) => setPeriod(e.target.value)}
      />
      <Select
        label="Employees"
        value={mode}
        onChange={(e) => setMode(e.target.value)}
      >
        <option value="all">All eligible employees</option>
        <option value="employee">One employee</option>
      </Select>
      {mode === "employee" && (
        <Select
          label="Select employee"
          required
          value={employee}
          onChange={(e) => setEmployee(e.target.value)}
        >
          <option value="">Choose employee</option>
          {people.data?.employees
            .filter((x) => x.active)
            .map((x) => (
              <option key={x.employee_id} value={x.employee_id}>
                {x.full_name} · {x.employee_code}
              </option>
            ))}
        </Select>
      )}
      {people.error && mode === "employee" && (
        <Notice error>{people.error}</Notice>
      )}
      <Button type="submit" disabled={action.busy}>
        {action.busy ? "Generating…" : "Generate drafts"}
      </Button>
      {action.error && <Notice error>{action.error}</Notice>}
      {result && (
        <Notice>
          {result.generated_payslip_count} drafts generated.{" "}
          {result.skipped_employees.length} skipped.
        </Notice>
      )}
      {result?.skipped_employees.map((item) => (
        <p key={item.employee_user_id} className="text-sm text-muted">
          {people.data?.employees.find(
            (e) => e.employee_id === item.employee_user_id,
          )?.full_name ?? item.employee_user_id}
          : {item.reason}
        </p>
      ))}
    </form>
  );
}
function RunQueue({ id }: { id: string }) {
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const [history, setHistory] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [active, setActive] = useState<Slip>();
  const [modal, setModal] = useState<
    "preview" | "reject" | "items" | "publish" | "delivery" | null
  >(null);
  const [url, setUrl] = useState("");
  const [reason, setReason] = useState("");
  const action = useAction();
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  const data = useQuery(
    () =>
      request<Queue>(
        "getAdminPayslips?" +
          query({
            payroll_run_code: id,
            offset,
            limit: 25,
            include_history: String(history),
            ...(filter ? { lifecycle_status: filter } : {}),
          }),
      ),
    [id, offset, filter, history],
  );
  function close() {
    setModal(null);
    setUrl("");
    setReason("");
  }
  function mutate(path: string, body: unknown, success: string) {
    return action.run(async () => {
      const result = await request<{
        generated_payslip_count?: number;
        skipped_employees?: { reason: string }[];
      }>(path, "POST", body);
      if (result.generated_payslip_count === 0)
        throw new Error(
          result.skipped_employees?.[0]?.reason ?? "No draft was generated",
        );
      if (path.includes("approve-and-publish")) setSelected([]);
      else if (path === "rejectPayslip" || path.endsWith("/regenerate")) {
        const code = path.endsWith("/regenerate")
          ? path.split("/")[1]
          : (body as { payslip_code: string }).payslip_code;
        setSelected((old) => old.filter((value) => value !== code));
      }
      data.refresh();
      close();
    }, success);
  }
  const eligible = (data.data?.payslips ?? []).filter(
    (s) => !history && ["draft", "reviewed"].includes(s.lifecycle_status),
  );
  function toggle(code: string) {
    setSelected((old) =>
      old.includes(code) ? old.filter((v) => v !== code) : [...old, code],
    );
  }
  function selectPage() {
    setSelected((old) =>
      eligible.every((s) => old.includes(s.payslip_code))
        ? old.filter((code) => !eligible.some((s) => s.payslip_code === code))
        : [...new Set([...old, ...eligible.map((s) => s.payslip_code)])],
    );
  }
  async function preview(s: Slip) {
    setActive(s);
    setModal("preview");
    setUrl("");
    await action.run(async () =>
      setUrl(
        await pdf(
          "viewAdminPayslip?" + query({ payslip_code: s.payslip_code }),
        ),
      ),
    );
  }
  return (
    <>
      <div className="mb-5 grid grid-cols-2 gap-3 xl:grid-cols-4">
        {(["draft", "reviewed", "rejected", "published"] as const).map(
          (status) => (
            <Card key={status}>
              <div className="text-sm capitalize text-muted">{status}</div>
              <div className="mt-2 text-2xl font-bold">
                {data.data?.[`${status}_count`] ?? "—"}
              </div>
            </Card>
          ),
        )}
      </div>
      <Card>
        <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-4">
            <Select
              label="Status"
              value={filter}
              onChange={(e) => {
                setFilter(e.target.value);
                setOffset(0);
                setSelected([]);
              }}
            >
              <option value="">All statuses</option>
              {["draft", "reviewed", "rejected", "published"].map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </Select>
            <label className="flex min-h-10 items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="accent-brand"
                checked={history}
                onChange={(e) => {
                  setHistory(e.target.checked);
                  setSelected([]);
                  setOffset(0);
                }}
              />{" "}
              Include previous versions
            </label>
          </div>
          <Button
            disabled={!selected.length || action.busy}
            onClick={() => setModal("publish")}
          >
            <Check size={16} /> Publish selected ({selected.length})
          </Button>
        </div>
        {data.error && <Notice error>{data.error}</Notice>}
        {action.error && !modal && <Notice error>{action.error}</Notice>}
        {action.message && <Notice>{action.message}</Notice>}
        <div className="mb-3">
          <Button
            variant="secondary"
            disabled={!eligible.length}
            onClick={selectPage}
          >
            {eligible.length &&
            eligible.every((s) => selected.includes(s.payslip_code))
              ? "Clear page selection"
              : "Select all on page"}
          </Button>
        </div>
        <Table headers={["Select", "Employee", "Status", "Net pay", "Actions"]}>
          {data.data?.payslips.map((s) => (
            <tr key={s.payslip_code}>
              <td className={td}>
                <input
                  aria-label={
                    "Select " +
                    s.employee_first_name +
                    " " +
                    s.employee_last_name
                  }
                  type="checkbox"
                  className="size-4 accent-brand"
                  disabled={
                    !eligible.some((x) => x.payslip_code === s.payslip_code)
                  }
                  checked={selected.includes(s.payslip_code)}
                  onChange={() => toggle(s.payslip_code)}
                />
              </td>
              <td className={td}>
                <div className="font-medium">
                  {s.employee_first_name} {s.employee_last_name}
                </div>
                <div className="text-xs text-muted">Version {s.version}</div>
                {s.rejection_reason && (
                  <div className="mt-1 text-xs text-danger">
                    {s.rejection_reason}
                  </div>
                )}
              </td>
              <td className={td}>
                <Badge status={s.lifecycle_status} />
              </td>
              <td className={td}>{money(s.net_pay)}</td>
              <td className={td}>
                <div className="flex flex-wrap gap-1">
                  {s.lifecycle_status !== "published" && (
                    <>
                      <Button variant="ghost" onClick={() => preview(s)}>
                        <FileText size={15} /> View
                      </Button>
                      <Button
                        variant="ghost"
                        disabled={action.busy}
                        onClick={() =>
                          action.run(async () =>
                            download(
                              await pdf(
                                "downloadAdminPayslip?" +
                                  query({ payslip_code: s.payslip_code }),
                              ),
                              `payslip-${s.pay_period}.pdf`,
                            ),
                          )
                        }
                      >
                        Download
                      </Button>
                      {!history && (
                        <Button
                          variant="ghost"
                          onClick={() => {
                            setActive(s);
                            setModal("items");
                          }}
                        >
                          Edit items
                        </Button>
                      )}
                      {!history && (
                        <Button
                          variant="ghost"
                          disabled={action.busy}
                          onClick={() =>
                            mutate(
                              `payslips/${s.payslip_code}/regenerate`,
                              {},
                              "Draft regenerated",
                            )
                          }
                        >
                          <RefreshCw size={14} /> Regenerate
                        </Button>
                      )}
                    </>
                  )}
                  {s.lifecycle_status === "draft" && !history && (
                    <Button
                      variant="ghost"
                      disabled={action.busy}
                      onClick={() =>
                        mutate(
                          "reviewPayslip",
                          { payslip_code: s.payslip_code },
                          "Payslip reviewed",
                        )
                      }
                    >
                      Approve
                    </Button>
                  )}
                  {["draft", "reviewed"].includes(s.lifecycle_status) &&
                    !history && (
                      <Button
                        variant="ghost"
                        onClick={() => {
                          setActive(s);
                          setModal("reject");
                        }}
                      >
                        Reject
                      </Button>
                    )}
                  {s.lifecycle_status === "published" && (
                    <Button
                      variant="ghost"
                      onClick={() => {
                        setActive(s);
                        setModal("delivery");
                      }}
                    >
                      Nucleus status
                    </Button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </Table>
        {!data.data?.payslips.length && (
          <Empty>
            {data.loading
              ? "Loading payslips…"
              : "No payslips match this selection."}
          </Empty>
        )}
        <Pagination
          offset={offset}
          limit={25}
          total={data.data?.total ?? 0}
          onChange={setOffset}
        />
      </Card>
      {modal && (
        <Modal
          title={
            modal === "preview"
              ? "Payslip preview"
              : modal === "reject"
                ? "Reject payslip"
                : modal === "items"
                  ? "Edit monthly items"
                  : modal === "delivery"
                    ? "Nucleus delivery status"
                    : "Publish selected payslips"
          }
          onClose={close}
          wide={modal === "preview"}
        >
          {active && modal !== "publish" && (
            <p className="mb-4 text-sm text-muted">
              {active.employee_first_name} {active.employee_last_name} ·{" "}
              {active.pay_period}
            </p>
          )}
          {modal === "preview" &&
            (url ? (
              <iframe
                className="h-[65vh] w-full rounded-lg border border-line"
                src={url}
                title="Payslip PDF"
              />
            ) : (
              <p className="text-sm text-muted">
                {action.busy ? "Loading PDF…" : "PDF unavailable"}
              </p>
            ))}
          {modal === "delivery" && active && (
            <DeliveryStatus code={active.payslip_code} />
          )}
          {modal === "items" && active && (
            <>
              <MonthlyItems
                employeeId={active.employee_user_id}
                period={active.pay_period}
              />
              <p className="mt-4 text-sm text-muted">
                Regenerate the draft after saving to apply changes.
              </p>
            </>
          )}
          {modal === "reject" && active && (
            <form
              className="space-y-4"
              onSubmit={(e) => {
                e.preventDefault();
                mutate(
                  "rejectPayslip",
                  {
                    payslip_code: active.payslip_code,
                    rejection_reason: reason,
                  },
                  "Payslip rejected",
                );
              }}
            >
              <Field
                label="Reason for rejection"
                minLength={3}
                maxLength={500}
                required
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
              <Button variant="danger" type="submit" disabled={action.busy}>
                Reject payslip
              </Button>
            </form>
          )}
          {modal === "publish" && (
            <div className="space-y-5">
              <p>
                Publish {selected.length} selected payslips and send their
                availability to Nucleus?
              </p>
              <div className="flex justify-end gap-3">
                <Button variant="secondary" onClick={close}>
                  Cancel
                </Button>
                <Button
                  disabled={action.busy}
                  onClick={() =>
                    mutate(
                      "orchestration/payroll/approve-and-publish",
                      { payroll_run_code: id, payslip_codes: selected },
                      "Selected payslips published",
                    )
                  }
                >
                  Confirm publication
                </Button>
              </div>
            </div>
          )}
          {action.error && <Notice error>{action.error}</Notice>}
        </Modal>
      )}
    </>
  );
}

function DeliveryStatus({ code }: { code: string }) {
  const result = useQuery(
    () =>
      request<{
        status: string;
        attempts: number;
        nucleus_payslip_code: string | null;
        last_error: string | null;
      }>(`payslips/${code}/nucleus-sync`),
    [code],
  );
  return (
    <div className="space-y-4">
      {result.loading && (
        <p className="text-sm text-muted">Loading delivery status�</p>
      )}
      {result.error && <Notice error>{result.error}</Notice>}
      {result.data && (
        <>
          <Badge status={result.data.status} />
          <p className="text-sm text-muted">Attempts: {result.data.attempts}</p>
          {result.data.last_error && (
            <Notice error>{result.data.last_error}</Notice>
          )}
        </>
      )}
      <Button variant="secondary" onClick={result.refresh}>
        Refresh status
      </Button>
    </div>
  );
}

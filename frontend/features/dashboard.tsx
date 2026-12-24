import {
  ArrowRight,
  CalendarDays,
  CheckCircle2,
  Clock3,
  FileText,
  Users,
  ArrowUpRight,
  AlertCircle,
} from "lucide-react";
import {
  Card,
  Heading,
  Badge,
  Button,
  Empty,
  Notice,
  Table,
  td,
} from "../components/ui";
import { dayName, savedNextRun } from "../lib/schedule";
import type { Section } from "../components/shell";
import { request, label, month, query } from "../lib/api";
import { useQuery } from "../lib/hooks";
import type { Snapshot, Schedule } from "../lib/types";

function monthLabel(value: string) {
  const date = new Date(value + "-01T12:00:00");
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat("en-IN", {
        month: "long",
        year: "numeric",
      }).format(date);
}
function dateLabel(value: string | null | undefined) {
  return value
    ? new Date(value + "T12:00:00").toLocaleDateString("en-IN", {
        day: "numeric",
        month: "long",
        year: "numeric",
      })
    : "Not scheduled";
}

export function Dashboard({
  navigate,
}: {
  navigate: (section: Section, run?: string) => void;
}) {
  const { data, loading, error } = useQuery(
    async () => {
      const snapshot = await request<Snapshot>("orchestration/payroll");
      const preferred = snapshot.runs.find((run) => run.pay_period <= month());
      return preferred &&
        snapshot.run?.payroll_run_code !== preferred.payroll_run_code
        ? request<Snapshot>(
            "orchestration/payroll?" +
              query({ payroll_run_code: preferred.payroll_run_code }),
          )
        : snapshot;
    },
    [],
    "dashboard",
  );
  const schedule = useQuery(
    () => request<Schedule>("payroll/schedule"),
    [],
    "schedule",
  );
  const current = data?.run;
  const counts = data?.counts ?? {};
  const metrics = [
    {
      label: "Employees",
      value: data?.eligible_employee_count,
      icon: Users,
      tint: "bg-neutral-soft text-neutral",
      section: "employees" as const,
    },
    {
      label: "Drafts",
      value: data ? (counts.draft ?? 0) : undefined,
      icon: FileText,
      tint: "bg-warning-soft text-warning",
      section: "runs" as const,
    },
    {
      label: "Approved",
      value: data ? (counts.reviewed ?? 0) : undefined,
      icon: CheckCircle2,
      tint: "bg-success-soft text-success",
      section: "runs" as const,
    },
    {
      label: "Published",
      value: data ? (counts.published ?? 0) : undefined,
      icon: Clock3,
      tint: "bg-info-soft text-brand-strong",
      section: "runs" as const,
    },
  ];
  const published = data?.published_employee_count ?? 0;
  const expected = data?.expected_employee_count ?? 0;
  const currentStatus = current?.lifecycle_status === "published" && published < expected
    ? "partially_published"
    : current?.lifecycle_status;
  return (
    <>
      <Heading
        title="Dashboard"
        description="See where this month’s payslips are and what to do next."
      />
      {error && (
        <div className="mb-4">
          <Notice error>{error}</Notice>
        </div>
      )}
      <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {metrics.map(({ label, value, icon: Icon, tint, section }) => (
          <button
            key={label}
            onClick={() =>
              navigate(
                section,
                section === "runs" ? current?.payroll_run_code : undefined,
              )
            }
            className="group rounded-xl border border-line bg-surface p-4 text-left shadow-card transition-colors hover:border-brand/45"
          >
            <div className="flex items-center justify-between gap-3">
              <div className={"grid size-10 place-items-center rounded-xl " + tint}>
                <Icon size={18} strokeWidth={1.8} />
              </div>
              <ArrowUpRight
                size={16}
                className="text-muted opacity-0 transition-opacity group-hover:opacity-100"
              />
            </div>
            <p className="mt-3 text-sm font-medium text-muted">{label}</p>
            {loading ? (
              <div className="mt-2 h-8 w-16 animate-pulse rounded bg-canvas motion-reduce:animate-none" />
            ) : (
              <p className="text-2xl font-bold tracking-tight tabular-nums">
                {value ?? 0}
              </p>
            )}
          </button>
        ))}
      </div>
      <div className="grid gap-5 xl:grid-cols-3">
        <section className="rounded-xl border border-line bg-surface p-5 shadow-card sm:p-6 xl:col-span-2">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-sm font-medium text-muted">This month</p>
              <h2 className="mt-1 text-2xl font-bold">
                {current
                  ? monthLabel(current.pay_period)
                  : loading
                    ? "Loading period..."
                    : "Start a payroll run"}
              </h2>
            </div>
            {currentStatus && <Badge status={currentStatus} />}
          </div>
          {current ? (
            <>
              <div className="mt-6 flex items-center justify-between gap-4 text-sm">
                <span className="font-medium">Payslips published</span>
                <span className="text-muted tabular-nums">
                  {published} of {expected} employees
                </span>
              </div>
              <progress
                className="mt-2 block h-2 w-full overflow-hidden rounded-full bg-hover appearance-none [&::-webkit-progress-bar]:rounded-full [&::-webkit-progress-bar]:bg-transparent [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-brand [&::-moz-progress-bar]:bg-brand"
                value={Math.min(published, expected)}
                max={Math.max(1, expected)}
              />
              <div className="mt-5 grid grid-cols-2 gap-4 border-t border-line pt-4 sm:grid-cols-4">
                <div>
                  <div className="text-xs text-muted">Not created yet</div>
                  <div className="mt-1 text-xl font-bold">
                    {data?.not_generated_count ?? 0}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted">To review</div>
                  <div className="mt-1 text-xl font-bold">
                    {counts.draft ?? 0}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted">To fix</div>
                  <div className="mt-1 text-xl font-bold">
                    {counts.rejected ?? 0}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-muted">Ready to publish</div>
                  <div className="mt-1 text-xl font-bold">
                    {counts.reviewed ?? 0}
                  </div>
                </div>
              </div>
            </>
          ) : (
            <p className="mt-4 text-sm text-muted">
              Generate draft payslips for a selected month to begin review.
            </p>
          )}
          <div className="mt-6">
            <Button onClick={() => navigate("runs", current?.payroll_run_code)}>
              {current ? "Continue payslips" : "Generate payslips"}
              <ArrowRight size={16} />
            </Button>
          </div>
        </section>
        <Card>
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-medium text-muted">Automation</span>
            {schedule.data && (
              <Badge status={schedule.data.enabled ? "enabled" : "disabled"} />
            )}
          </div>
          <div className="mt-5 flex items-center gap-3">
            <span className="grid size-10 place-items-center rounded-lg bg-brand-soft text-brand-strong">
              <CalendarDays size={21} />
            </span>
            <h2 className="text-lg font-semibold">Next generation</h2>
          </div>
          {schedule.loading ? (
            <div className="mt-5 h-7 w-32 animate-pulse rounded bg-canvas motion-reduce:animate-none" />
          ) : (
            <div className="mt-5 text-xl font-semibold">
              {dateLabel(schedule.data?.enabled ? savedNextRun(schedule.data).date : null)}
            </div>
          )}
          <p className="mt-2 text-sm text-muted">
            {schedule.data?.enabled
              ? `Drafts are created on the ${dayName(schedule.data.day_of_month)} of each month, just after midnight.`
              : "Automatic draft generation is disabled."}
          </p>
          {schedule.error && (
            <div className="mt-3">
              <Notice error>{schedule.error}</Notice>
            </div>
          )}
          <Button
            className="mt-5"
            variant="secondary"
            onClick={() => navigate("settings")}
          >
            Manage schedule
          </Button>
        </Card>
      </div>
      <div className="mt-6 grid gap-5 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <div className="mb-4 flex items-center justify-between gap-3">
            <h2 className="text-lg font-semibold">Recent months</h2>
            <Button variant="ghost" onClick={() => navigate("runs")}>
              View all <ArrowRight size={15} />
            </Button>
          </div>
          <Table headers={["Pay period", "Status", ""]}>
            {data?.runs.slice(0, 5).map((run) => (
              <tr key={run.payroll_run_code}>
                <td className={td}>
                  <span className="font-medium">
                    {monthLabel(run.pay_period)}
                  </span>
                </td>
                <td className={td}>
                  <Badge status={run.payroll_run_code === current?.payroll_run_code && currentStatus ? currentStatus : run.lifecycle_status} />
                </td>
                <td className={td}>
                  <Button
                    variant="ghost"
                    onClick={() => navigate("runs", run.payroll_run_code)}
                  >
                    Open <ArrowRight size={14} />
                  </Button>
                </td>
              </tr>
            ))}
          </Table>
          {!data?.runs.length && (
            <Empty>
              {loading ? "Loading runs..." : "No payroll runs available."}
            </Empty>
          )}
        </Card>
        <Card>
          <div className="mb-4 flex items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">Activity</h2>
            <Button variant="ghost" onClick={() => navigate("audit")}>
              History
            </Button>
          </div>
          {data?.activity.slice(0, 4).map((item, i) => (
            <div
              key={item.created_at + i}
              className="flex gap-3 border-b border-line py-3 last:border-0"
            >
              <span className="mt-1 grid size-7 shrink-0 place-items-center rounded-full bg-brand-soft text-brand-strong">
                <AlertCircle size={14} />
              </span>
              <div>
                <p className="text-sm font-medium capitalize">
                  {label(item.action)}
                </p>
                <p className="mt-1 text-xs text-muted">
                  {new Date(item.created_at).toLocaleString("en-IN")}
                </p>
              </div>
            </div>
          ))}
          {!data?.activity.length && (
            <Empty>
              {loading ? "Loading activity..." : "No recent activity."}
            </Empty>
          )}
        </Card>
      </div>
    </>
  );
}

import {
  ArrowRight,
  CalendarDays,
  CheckCircle2,
  FileText,
  Users,
} from "lucide-react";
import { Card, Heading, Badge, Button, Empty, Notice } from "../components/ui";
import type { Section } from "../components/shell";
import { request, label } from "../lib/api";
import { useQuery } from "../lib/hooks";
import type { Snapshot, Schedule } from "../lib/types";

export function Dashboard({
  navigate,
}: {
  navigate: (section: Section, run?: string) => void;
}) {
  const { data, loading, error } = useQuery(
    () => request<Snapshot>("orchestration/payroll"),
    [],
  );
  const schedule = useQuery(() => request<Schedule>("payroll/schedule"), []);
  const current = data?.run;
  const metrics = [
    {
      label: "Registered employees",
      value: data?.eligible_employee_count,
      icon: Users,
    },
    {
      label: "Drafts awaiting review",
      value: data?.counts.draft,
      icon: FileText,
    },
    {
      label: "Published this run",
      value: data?.counts.published,
      icon: CheckCircle2,
    },
  ];
  return (
    <>
      <Heading
        title="Payroll overview"
        description="Manage your monthly payroll from preparation to publication."
        actions={
          <Button onClick={() => navigate("runs")}>
            <CalendarDays size={17} /> Manage payroll
          </Button>
        }
      />
      {error && <Notice error>{error}</Notice>}
      <div className="mb-6 grid gap-4 sm:grid-cols-3">
        {metrics.map(({ label, value, icon: Icon }) => (
          <Card key={label}>
            <div className="mb-4 flex items-center justify-between text-sm text-muted">
              {label}
              <Icon size={19} className="text-brand" />
            </div>
            <strong className="text-3xl tracking-tight">
              {loading ? "—" : (value ?? 0)}
            </strong>
          </Card>
        ))}
      </div>
      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div className="text-sm text-muted">Latest payroll run</div>
              <h2 className="mt-2 text-2xl font-semibold">
                {current?.pay_period ?? "No payroll run yet"}
              </h2>
            </div>
            {current && <Badge status={current.lifecycle_status} />}
          </div>
          {current ? (
            <>
              <div className="mt-7 grid grid-cols-3 gap-3">
                {["draft", "reviewed", "published"].map((key) => (
                  <div key={key} className="rounded-lg bg-canvas p-4">
                    <div className="text-sm capitalize text-muted">{key}</div>
                    <div className="mt-2 text-xl font-bold">
                      {data.counts[key] ?? 0}
                    </div>
                  </div>
                ))}
              </div>
              <div className="mt-6">
                <Button
                  onClick={() => navigate("runs", current.payroll_run_code)}
                >
                  Open payroll run <ArrowRight size={16} />
                </Button>
              </div>
            </>
          ) : (
            <div className="mt-6">
              <Button onClick={() => navigate("runs")}>
                Generate payroll drafts
              </Button>
            </div>
          )}
        </Card>
        <Card>
          <div className="mb-4 grid size-10 place-items-center rounded-lg bg-brand-soft text-brand">
            <CalendarDays size={20} />
          </div>
          <h2 className="text-lg font-semibold">Monthly schedule</h2>
          <p className="mt-3 text-sm text-muted">
            {schedule.data?.enabled
              ? "Automatic draft generation is enabled."
              : "Automatic draft generation is disabled."}
          </p>
          <div className="my-5 text-2xl font-semibold">
            {schedule.data?.next_date ?? "—"}
          </div>
          {schedule.error && <Notice error>{schedule.error}</Notice>}
          <Button variant="secondary" onClick={() => navigate("settings")}>
            Manage schedule
          </Button>
        </Card>
      </div>
      <Card className="mt-6">
        <h2 className="mb-4 text-lg font-semibold">Recent payroll runs</h2>
        {!data?.runs.length ? (
          <Empty>{loading ? "Loading…" : "No payroll runs available"}</Empty>
        ) : (
          data.runs.slice(0, 5).map((run) => (
            <button
              key={run.payroll_run_code}
              onClick={() => navigate("runs", run.payroll_run_code)}
              className="flex w-full items-center justify-between gap-3 border-b border-line py-4 text-left last:border-0 hover:text-brand"
            >
              <span className="flex items-center gap-3">
                <CalendarDays size={18} className="text-muted" />
                <span className="font-medium">{run.pay_period}</span>
              </span>
              <span className="flex items-center gap-3">
                <Badge status={run.lifecycle_status} />
                <ArrowRight size={16} />
              </span>
            </button>
          ))
        )}
      </Card>
      {data?.activity.length ? (
        <Card className="mt-6">
          <h2 className="text-lg font-semibold">Recent activity</h2>
          {data.activity.slice(0, 4).map((item, i) => (
            <div
              key={i}
              className="flex justify-between gap-4 border-b border-line py-3 text-sm last:border-0"
            >
              <span className="capitalize">{label(item.action)}</span>
              <span className="text-muted">
                {new Date(item.created_at).toLocaleString()}
              </span>
            </div>
          ))}
        </Card>
      ) : null}
    </>
  );
}

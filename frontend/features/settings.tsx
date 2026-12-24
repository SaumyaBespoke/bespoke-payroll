import { useState } from "react";
import { Button, Card, Heading, Notice, Select } from "../components/ui";
import { monthName, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import { dayName, fullDate, nextRun, savedNextRun } from "../lib/schedule";
import type { Schedule } from "../lib/types";
export function SettingsPage() {
  const query = useQuery(
    () => request<Schedule>("payroll/schedule"),
    [],
    "schedule",
  );
  const action = useAction();
  const [day, setDay] = useState<number>();
  const [enabled, setEnabled] = useState<boolean>();
  const saved = query.data;
  const on = enabled ?? saved?.enabled ?? false;
  const chosenDay = day ?? saved?.day_of_month ?? 1;
  const changed = Boolean(saved) && (on !== saved!.enabled || chosenDay !== saved!.day_of_month);
  const next = saved && on ? (changed ? nextRun(chosenDay, saved.last_period) : savedNextRun(saved)) : undefined;
  return (
    <>
      <Heading
        title="Payroll settings"
        description="Choose when draft payslips are created each month."
      />
      <Card className="max-w-2xl">
        <h2 className="text-lg font-semibold">Create draft payslips automatically</h2>
        {query.error && <Notice error>{query.error}</Notice>}
        {query.data && (
          <form
            className="mt-6 space-y-6"
            onSubmit={(e) => {
              e.preventDefault();
              action.run(async () => {
                await request("payroll/schedule", "PUT", {
                  enabled: enabled ?? query.data!.enabled,
                  day_of_month: day ?? query.data!.day_of_month,
                });
                await query.refresh();
                setDay(undefined);
                setEnabled(undefined);
              }, "Timing saved");
            }}
          >
            <label className="flex items-center gap-3 font-medium">
              <input
                type="checkbox"
                className="size-5 accent-brand"
                checked={on}
                onChange={(e) => setEnabled(e.target.checked)}
              />{" "}
              Create drafts automatically every month
            </label>
            <Select
              label="Which day of the month?"
              disabled={!on}
              value={chosenDay}
              onChange={(e) => setDay(Number(e.target.value))}
            >
              {Array.from({ length: 31 }, (_, i) => i + 1).map((value) => (
                <option key={value} value={value}>
                  {value === 31 ? "Last day of the month" : dayName(value)}
                </option>
              ))}
            </Select>
            <div className="rounded-lg border border-line bg-canvas p-4" aria-live="polite">
              {next ? (
                <>
                  <p className="text-sm text-muted">{changed ? "If you save, the next drafts will be created on" : "Next drafts will be created on"}</p>
                  <p className="mt-1 text-lg font-bold">{fullDate(next.date)}</p>
                  <p className="mt-1 text-sm">
                    {next.isToday ? `Today, within a few minutes${changed ? " of saving" : ""}` : "Just after 12:00 midnight, India time"} · for {monthName(next.date.slice(0, 7))} payslips
                  </p>
                </>
              ) : (
                <>
                  <p className="font-bold">Automatic drafts are off</p>
                  <p className="mt-1 text-sm text-muted">{changed ? "Save to turn them off. " : ""}Create payslips yourself from Payslips, step 1 (Generate).</p>
                </>
              )}
            </div>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted">
              {on && <li>Repeats on the {dayName(chosenDay)} of every month.{(chosenDay === 29 || chosenDay === 30) && " If a month is shorter, its last day is used."}</li>}
              <li>Only drafts are created. Nothing goes to employees until you approve and publish.</li>
              <li>{saved?.last_period ? `Last automatic run: ${monthName(saved.last_period)} payslips.` : "No automatic run yet."}</li>
            </ul>
            <Button type="submit" disabled={action.busy || !changed}>
              {action.busy ? "Saving..." : "Save timing"}
            </Button>
          </form>
        )}
        {action.error && <Notice error>{action.error}</Notice>}
        {action.message && <Notice>{action.message}</Notice>}
      </Card>
    </>
  );
}

import { useState } from "react";
import { Button, Card, Field, Heading, Notice } from "../components/ui";
import { request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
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
  return (
    <>
      <Heading
        title="Payroll settings"
        description="Configure when monthly payroll drafts are automatically generated."
      />
      <Card className="max-w-2xl">
        <h2 className="text-lg font-semibold">Monthly generation</h2>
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
                query.refresh();
              }, "Schedule saved");
            }}
          >
            <label className="flex items-center gap-3 font-medium">
              <input
                type="checkbox"
                className="size-5 accent-brand"
                checked={enabled ?? query.data.enabled}
                onChange={(e) => setEnabled(e.target.checked)}
              />{" "}
              Enable automatic draft generation
            </label>
            <Field
              label="Day of the month"
              type="number"
              min={1}
              max={31}
              required
              value={day ?? query.data.day_of_month}
              onChange={(e) => setDay(Number(e.target.value))}
            />
            <p className="text-sm text-muted">
              Short months use the last calendar day. Drafts require review
              before publication.
            </p>
            <dl className="grid grid-cols-2 gap-3 rounded-lg bg-canvas p-4 text-sm">
              <dt className="text-muted">Timezone</dt>
              <dd>{query.data.timezone}</dd>
              <dt className="text-muted">Next generation</dt>
              <dd>{query.data.next_date ?? "Disabled"}</dd>
              <dt className="text-muted">Last generation</dt>
              <dd>{query.data.last_period ?? "—"}</dd>
            </dl>
            <Button type="submit" disabled={action.busy}>
              {action.busy ? "Saving..." : "Save schedule"}
            </Button>
          </form>
        )}
        {action.error && <Notice error>{action.error}</Notice>}
        {action.message && <Notice>{action.message}</Notice>}
      </Card>
    </>
  );
}

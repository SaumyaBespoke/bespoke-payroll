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
} from "../components/ui";
import { query, request, label, today } from "../lib/api";
import { useQuery } from "../lib/hooks";
import type { AuditEvent } from "../lib/types";
export function Audit() {
  const [from, setFrom] = useState(today().slice(0, 7) + "-01");
  const [to, setTo] = useState(today());
  const [offset, setOffset] = useState(0);
  const [event, setEvent] = useState<AuditEvent>();
  const data = useQuery(
    () =>
      request<{ audit_events: AuditEvent[]; total: number }>(
        "getPayrollAuditEvents?" +
          query({ date_from: from, date_to: to, offset, limit: 25 }),
      ),
    [from, to, offset],
  );
  return (
    <>
      <Heading
        title="Audit history"
        description="Read-only activity records for payroll runs and payslip changes."
      />
      <Card>
        <div className="mb-5 flex flex-wrap gap-4">
          <Field
            type="date"
            label="From"
            value={from}
            onChange={(e) => {
              setFrom(e.target.value);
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
              setOffset(0);
            }}
          />
        </div>
        {data.error && <Notice error>{data.error}</Notice>}
        <Table headers={["Event", "Time", "Details"]}>
          {data.data?.audit_events.map((item) => (
            <tr key={item.audit_event_code}>
              <td className={td + " capitalize font-medium"}>
                {label(item.action)}
              </td>
              <td className={td}>
                {new Date(item.created_at).toLocaleString()}
              </td>
              <td className={td}>
                <Button variant="ghost" onClick={() => setEvent(item)}>
                  View details
                </Button>
              </td>
            </tr>
          ))}
        </Table>
        {!data.data?.audit_events.length && (
          <Empty>
            {data.loading
              ? "Loading audit events…"
              : "No events in this date range."}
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
        <Modal title={label(event.action)} onClose={() => setEvent(undefined)}>
          <p className="mb-4 text-sm text-muted">
            {new Date(event.created_at).toLocaleString()}
          </p>
          <dl className="space-y-3">
            {Object.entries(event.details).map(([key, value]) => (
              <div
                className="grid grid-cols-2 gap-3 border-b border-line pb-2 text-sm"
                key={key}
              >
                <dt className="capitalize text-muted">{label(key)}</dt>
                <dd className="break-words">
                  {typeof value === "object"
                    ? JSON.stringify(value)
                    : String(value)}
                </dd>
              </div>
            ))}
          </dl>
        </Modal>
      )}
    </>
  );
}

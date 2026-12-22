import { useState } from "react";
import { AlertTriangle, Download, FileSpreadsheet, RefreshCw } from "lucide-react";
import { Badge, Button, Card, Empty, Field, Notice, Pagination, Select, Table, td } from "../components/ui";
import { DocumentPanel, DocumentWorkspace } from "../components/document-workspace";
import { dateTime, download, fileUrl, monthName, pdf, query, request } from "../lib/api";
import { useAction, useQuery } from "../lib/hooks";
import { slipName, slipPath } from "../lib/payroll-data";
import type { Run, Slip } from "../lib/types";
import { DeliveryStatus, PayslipPdf } from "./publication";

export function PublishedPayslips({ runs }: { runs: Run[] }) {
  const [period, setPeriod] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [chosen, setActive] = useState<Slip>();
  const action = useAction();
  const retryAll = useAction();
  const filters = { ...(period ? { pay_period: period } : {}), ...(search ? { search } : {}) };
  const data = useQuery(() => request<{ total: number; failed_delivery_count: number; pending_delivery_count: number; payslips: Slip[] }>("getPublishedPayslips?" + query({ offset, limit: 25, ...filters })), [period, search, offset], "published-payslips", page => page?.pending_delivery_count ? 5000 : false);
  const failed = data.data?.failed_delivery_count ?? 0;
  const pending = data.data?.pending_delivery_count ?? 0;
  const rows = data.data?.payslips ?? [];
  const active = rows.find(slip => slip.payslip_code === chosen?.payslip_code) ?? chosen;
  const index = rows.findIndex(slip => slip.payslip_code === active?.payslip_code);
  const run = runs.find(item => item.pay_period === period);
  function exportMetadata(format: "csv" | "xlsx") {
    if (!run) return;
    action.run(async () => download(await fileUrl("exportPayrollReport?" + query({ payroll_run_code: run.payroll_run_code, file_format: format })), `payslip-metadata-${period}.${format}`));
  }
  return <section className="space-y-4">
    <Card>
      <h2 className="text-lg font-semibold">Published payslips</h2>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <Select label="Payroll month" value={period} onChange={e => { setPeriod(e.target.value); setOffset(0); setActive(undefined); }}><option value="">All months</option>{runs.map(run => <option key={run.payroll_run_code} value={run.pay_period}>{monthName(run.pay_period)}</option>)}</Select>
        <Field label="Find employee" value={search} onChange={e => { setSearch(e.target.value); setOffset(0); setActive(undefined); }} />
        <Button variant="secondary" disabled={!run || action.busy} onClick={() => exportMetadata("csv")}><Download size={16} /> Export CSV</Button>
        <Button variant="secondary" disabled={!run || action.busy} onClick={() => exportMetadata("xlsx")}><FileSpreadsheet size={16} /> Export Excel</Button>
      </div>
      {!period && <p className="mt-2 text-xs text-muted">Choose a month to export its list.</p>}
    </Card>
    {data.error && <Notice error>{data.error}</Notice>}{action.error && <Notice error>{action.error}</Notice>}
    {failed > 0 && <div role="status" className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-danger-soft px-4 py-3 text-sm">
      <AlertTriangle size={18} className="shrink-0 text-danger" aria-hidden="true" />
      <p className="text-ink">{failed === 1 ? "1 payslip has" : `${failed} payslips have`} not reached Nucleus.</p>
      <Button variant="secondary" className="ml-auto" disabled={retryAll.busy} onClick={() => void retryAll.run(async () => {
        await request("retryFailedDeliveries?" + query(filters), "POST");
        await data.refresh(true);
      })}><RefreshCw size={15} /> {retryAll.busy ? "Retrying..." : failed === 1 ? "Retry" : `Retry all (${failed})`}</Button>
    </div>}
    {!failed && pending > 0 && <Notice>{pending === 1 ? "1 payslip is" : `${pending} payslips are`} being sent to Nucleus. This list updates by itself.</Notice>}
    {retryAll.error && <Notice error>{retryAll.error}</Notice>}
    <DocumentWorkspace list={<>
      <Table headers={["Employee", "Month", "Version", "Nucleus delivery"]}>{rows.map(slip => <tr key={slip.payslip_code} className={active?.payslip_code === slip.payslip_code ? "bg-brand-soft" : ""}>
        <td className={td}><button className="text-left font-semibold hover:text-brand-strong" onClick={() => setActive(slip)}>{slipName(slip)}</button></td>
        <td className={td}>{monthName(slip.pay_period)}</td><td className={td}>{slip.version}</td><td className={td}><Badge status={slip.delivery_status ?? "No record"} />{slip.delivery_sent_at && <span className="mt-1 block text-xs text-muted">{dateTime(slip.delivery_sent_at)}</span>}</td>
      </tr>)}</Table>
      {!rows.length && <Empty>{data.loading ? "Loading history..." : "No published payslips found."}</Empty>}
      <Pagination total={data.data?.total ?? 0} offset={offset} limit={25} onChange={value => { setOffset(value); setActive(undefined); }} />
    </>} preview={active && <DocumentPanel title={slipName(active)} subtitle={`Published · ${monthName(active.pay_period)} · Version ${active.version}`} onClose={() => setActive(undefined)}
      onPrevious={index > 0 ? () => setActive(rows[index - 1]) : undefined} onNext={index < rows.length - 1 ? () => setActive(rows[index + 1]) : undefined}
      actions={<Button variant="ghost" onClick={() => action.run(async () => download(await pdf(slipPath(active, "downloadAdminPayslip")), `payslip-${active.pay_period}-v${active.version}.pdf`))} aria-label="Download PDF"><Download size={16}/></Button>}>
      <div className="mb-3"><DeliveryStatus key={active.payslip_code} slip={active} onRetried={() => data.refresh(true)} /></div>
      <PayslipPdf key={active.payslip_code} slip={active} />
    </DocumentPanel>} />
  </section>;
}

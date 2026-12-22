import { useState } from "react";
import { Eye, History } from "lucide-react";
import { Badge, Button, Modal, Notice } from "../components/ui";
import { money, monthName } from "../lib/api";
import { useQuery } from "../lib/hooks";
import { employeePayslips, slipName, slipStatus } from "../lib/payroll-data";
import type { Slip } from "../lib/types";
import { PayslipPdf } from "./publication";

/** Every edit makes a new version; the earlier ones stay here to look at. */
export function PayslipVersions({ slip, runId, open = false }: { slip: Slip; runId: string; open?: boolean }) {
  const [viewing, setViewing] = useState<Slip>();
  const data = useQuery(() => slip.version > 1 ? employeePayslips(runId, slip.employee_user_id) : Promise.resolve([]), [runId, slip.employee_user_id, slip.payslip_code], "payslip-versions");
  if (slip.version < 2) return null;
  const versions = [...(data.data ?? [])].sort((a, b) => b.version - a.version);
  return <details open={open} className="rounded-lg border border-line bg-surface text-sm">
    <summary className="flex cursor-pointer items-center gap-2 px-3 py-2.5 font-semibold">
      <History size={16} className="text-brand-strong" aria-hidden="true" /> Earlier versions kept ({slip.version - 1})
    </summary>
    {data.error && <Notice error>{data.error}</Notice>}
    {data.loading && <p className="border-t border-line px-3 py-3 text-muted">Loading versions...</p>}
    <ul className="divide-y divide-line border-t border-line">
      {versions.map(version => <li key={version.payslip_code} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
        <span className="font-semibold">Version {version.version}</span>
        <span className="tabular-nums">{money(version.net_pay)}</span>
        {version.version === slip.version ? <Badge status={slipStatus(slip)} /> : <span className="text-xs text-muted">Replaced</span>}
        {version.version !== slip.version && version.can_view_pdf && <Button variant="ghost" className="ml-auto" aria-label={`View version ${version.version}`} onClick={() => setViewing(version)}><Eye size={15} /> View</Button>}
      </li>)}
    </ul>
    {viewing && <Modal title={`${slipName(viewing)} · ${monthName(viewing.pay_period)} · Version ${viewing.version}`} wide stable onClose={() => setViewing(undefined)}>
      <div className="mb-3"><Notice>This is an earlier version, kept for your records. It has been replaced and can&apos;t be edited.</Notice></div>
      <PayslipPdf key={viewing.payslip_code} slip={viewing} />
    </Modal>}
  </details>;
}

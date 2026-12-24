import { query, request } from "./api";
import type { Employee, Run, Slip, PayrollReadinessResponse } from "./types";

export function getPayrollReadiness(period: string) {
  return request<PayrollReadinessResponse>("orchestration/payroll/readiness?" + query({ pay_period: period }));
}

export const readinessLabels: Record<string, string> = {
  ready: "Ready",
  already_generated: "Payslip created",
  tax_profile_required: "Needs tax profile",
  salary_required: "Needs salary",
  tax_statement_required: "Needs tax statement",
  tax_policy_required: "Needs tax policy",
  outside_employment: "Not employed",
  employment_date_mismatch: "Check joining date",
};

export async function listEmployees(): Promise<Employee[]> {
  const employees: Employee[] = [];
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await request<{ employees: Employee[] }>(
      "employees?" + query({ offset, limit }),
    );
    employees.push(...page.employees);
    if (page.employees.length < limit) return employees;
  }
}

export async function listRuns(): Promise<Run[]> {
  const runs: Run[] = [];
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await request<{ payroll_runs: Run[]; total: number }>(
      "getPayrollRuns?" + query({ offset, limit }),
    );
    runs.push(...page.payroll_runs);
    if (
      offset + page.payroll_runs.length >= page.total ||
      !page.payroll_runs.length
    )
      return runs;
  }
}

export async function employeePayslips(
  runId: string,
  employeeId: string,
): Promise<Slip[]> {
  const slips: Slip[] = [];
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await request<{ payslips: Slip[]; total: number }>(
      "getAdminPayslips?" +
        query({
          payroll_run_code: runId,
          employee_user_id: employeeId,
          include_history: "true",
          offset,
          limit,
        }),
    );
    slips.push(
      ...page.payslips.filter((slip) => slip.employee_user_id === employeeId),
    );
    if (offset + page.payslips.length >= page.total || !page.payslips.length)
      return slips;
  }
}

export const slipName = (slip: Slip) => [slip.employee_first_name, slip.employee_last_name].filter(Boolean).join(" ");
export const slipPath = (slip: Pick<Slip, "payslip_code">, action = "viewAdminPayslip") => action + "?" + query({ payslip_code: slip.payslip_code });
export const slipStatus = (slip: Slip) =>
  slip.lifecycle_status === "reviewed" ? "Approved"
    : slip.lifecycle_status === "draft" && slip.version > 1 ? "Edited"
      : slip.lifecycle_status;
/** Only approved payslips can be published; the API enforces the same rule. */
export const canPublish = (slip: Slip) => slip.lifecycle_status === "reviewed";
/** Drafts can be ticked to approve, approved ones to publish. */
export const canSelect = (slip: Slip) => slip.lifecycle_status === "draft" || canPublish(slip);

/** Every approved payslip in a month, across all pages. */
export async function approvedPayslips(runId: string): Promise<Slip[]> {
  const slips: Slip[] = [];
  const limit = 100;
  for (let offset = 0; ; offset += limit) {
    const page = await request<{ payslips: Slip[]; total: number }>("getAdminPayslips?" + query({
      payroll_run_code: runId, include_history: "false", offset, limit, lifecycle_status: "reviewed",
    }));
    slips.push(...page.payslips);
    if (offset + page.payslips.length >= page.total || !page.payslips.length) return slips.filter(canPublish);
  }
}

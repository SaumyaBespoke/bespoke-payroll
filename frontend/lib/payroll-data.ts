import { query, request } from "./api";
import type { Employee, Run, Slip, PayrollReadinessResponse } from "./types";

export function getPayrollReadiness(period: string) {
  return request<PayrollReadinessResponse>("orchestration/payroll/readiness?" + query({ pay_period: period }));
}

export const readinessLabels: Record<string, string> = {
  ready: "Ready to generate",
  already_generated: "Payslip already exists",
  tax_profile_required: "Tax profile required",
  salary_required: "Salary structure required",
  tax_statement_required: "Tax statement required",
  tax_policy_required: "Tax policy required",
  outside_employment: "Outside employment period",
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

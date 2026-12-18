export type Employee = {
  employee_id: string;
  employee_code: string;
  full_name: string;
  designation: string | null;
  department: string | null;
  work_location: string | null;
  active: boolean;
};
export type DirectoryEmployee = {
  employee_code: string;
  employee_name: string;
  work_email?: string;
};
export type Run = {
  payroll_run_code: string;
  pay_period: string;
  lifecycle_status: string;
  created_at?: string;
  published_at?: string;
};
export type Slip = {
  payslip_code: string;
  employee_user_id: string;
  employee_first_name: string;
  employee_last_name: string;
  pay_period: string;
  version: number;
  lifecycle_status: string;
  net_pay: string | null;
  rejection_reason?: string;
};
export type Schedule = {
  enabled: boolean;
  day_of_month: number;
  next_date: string | null;
  last_period: string | null;
  timezone: string;
  last_result?: {
    generated_payslip_count?: number;
    skipped_employees?: unknown[];
  };
};
export type OptionalItem = {
  label: string;
  kind: "earning" | "deduction" | "reimbursement" | "display";
  amount?: string | null;
  value?: string | null;
};
export type Snapshot = {
  runs: Run[];
  run: Run | null;
  counts: Record<string, number>;
  eligible_employee_count: number;
  missing_employee_count: number;
  expected_employee_count: number;
  activity: { action: string; created_at: string; actor_name?: string }[];
};
export type AuditEvent = {
  audit_event_code: string;
  action: string;
  created_at: string;
  employee_user_id?: string;
  details: Record<string, unknown>;
};
export type TaxResult = {
  tax_computation_code: string;
  tax_year: string;
  version: number;
  lifecycle_status: string;
  projected_annual_tax: string;
  recommended_monthly_tds: string;
  taxable_income: string;
};

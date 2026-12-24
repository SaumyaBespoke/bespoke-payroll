export type Employee = {
  employee_id: string;
  employee_code: string;
  full_name: string;
  work_email?: string | null;
  bank_name?: string | null;
  account_number?: string | null;
  pan_number?: string | null;
  uan_number?: string | null;
  designation: string | null;
  department: string | null;
  work_location: string | null;
  active: boolean;
};
export type EmployeeSyncResult = {
  added: number;
  updated: number;
  deactivated: number;
  reactivated: number;
  unchanged: number;
  failed: number;
  total: number;
  status: "success" | "partial" | "failed";
  errors: { employee_code: string; reason: string }[];
  error?: string;
};
export type EmployeeSyncStatus = {
  last_attempt_at: string | null;
  last_successful_at: string | null;
  last_result: EmployeeSyncResult | null;
};
export type PayrollReadiness = {
  employee_id: string;
  employee_code: string;
  full_name: string;
  status: string;
  reason: string | null;
};
export type GenerationIssue = { employee_user_id: string; reason: string };
export type GenerationResult = {
  failed_employees?: GenerationIssue[];
};
export type GenerationJob = {
  job_id: string;
  status: "queued" | "completed" | "failed";
  employee_user_ids: string[];
  generated_employee_ids: string[];
  payment_date: string;
  result: GenerationResult | null;
};
export type PayrollReadinessResponse = {
  pay_period: string;
  employees: PayrollReadiness[];
  ready_count: number;
  can_generate: boolean;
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
  gross_earnings?: string | null;
  total_deductions?: string | null;
  rejection_reason?: string;
  delivery_status?: string | null;
  delivery_attempts?: number | null;
  delivery_error?: string | null;
  delivery_last_attempt_at?: string | null;
  delivery_sent_at?: string | null;
  can_view_pdf?: boolean;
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
  kind: "earning" | "deduction";
  amount: string;
};
export type Snapshot = {
  runs: Run[];
  run: Run | null;
  counts: Record<string, number>;
  eligible_employee_count: number;
  missing_employee_count: number;
  not_generated_count: number;
  published_employee_count: number;
  expected_employee_count: number;
  activity: { action: string; created_at: string; actor_name?: string }[];
};
export type AuditEvent = {
  audit_event_code: string;
  action: string;
  created_at: string;
  employee_user_id?: string;
  payroll_run_code?: string;
  payslip_code?: string;
  actor_user_id?: string;
  actor_name?: string;
  employee_name?: string;
  employee_code?: string;
  pay_period?: string;
  payslip_version?: number;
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
export type Policy = {
  tax_policy_code: string;
  tax_regime: string;
  version: string;
  lifecycle_status: string;
  effective_from: string;
  effective_to: string | null;
  created_at: string | null;
  approved_at: string | null;
  rules: {
    standard_deduction: string;
    cess_rate: string;
    slabs: { up_to: string | null; rate: string }[];
    rebate: { income_limit: string; maximum_amount: string; marginal_relief: boolean } | null;
    surcharge_slabs: { over: string; rate: string; marginal_relief: boolean }[];
  };
};

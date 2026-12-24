import { NextRequest, NextResponse } from "next/server";
import { backendUrl, sameOrigin } from "../../../../lib/server-api";
import { payrollAccessToken } from "../../../../lib/auth";

const readRoutes = new Set([
  "employees",
  "employees/sync-status",
  "getPayrollRuns",
  "getAdminPayslips",
  "getPublishedPayslips",
  "exportPayrollReport",
  "getActiveCompensation",
  "getCompensationHistory",
  "getPayrollAuditEvents",
  "getPayrollRunCompleteness",
  "getEmployeeAnnualTax",
  "getPublishedAnnualTaxStatements",
  "previewAnnualTaxStatement",
  "getTaxOverview",
  "getEmployeeTaxProfile",
  "downloadAnnualTaxStatement",
  "viewAdminPayslip",
  "downloadAdminPayslip",
  "orchestration/payroll",
  "orchestration/payroll/readiness",
  "orchestration/payroll/generation",
  "payroll/schedule",
]);
const writeRoutes = new Set([
  "employees/sync",
  "userlogout",
  "createCompensationVersion",
  "saveEmployeeTaxProfile",
  "createTaxPolicy",
  "activateTaxPolicy",
  "calculateAnnualTax",
  "reviewAnnualTax",
  "publishAnnualTax",
  "publishPayrollRun",
  "orchestration/payroll/generate",
  "reviewPayslip",
  "rejectPayslip",
  "publishPayslip",
  "correctPayslip",
  "replaceRejectedPayslip",
]);
const profile = /^employees\/[0-9a-f-]+$/i;
const monthly = /^employees\/[0-9a-f-]+\/monthly-inputs\/\d{4}-\d{2}$/i;
const status = /^payslips\/[0-9a-f-]+\/nucleus-sync$/i;
const retryDelivery = /^payslips\/[0-9a-f-]+\/nucleus-sync\/retry$/i;
const regenerate = /^payslips\/[0-9a-f-]+\/(regenerate|edit|recover-pdf)$/i;
const slipLines = /^payslips\/[0-9a-f-]+\/lines$/i;
const components = /^payroll\/monthly-inputs\/\d{4}-\d{2}$/;
async function proxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const path = (await context.params).path.join("/");
  const method = request.method;
  const allowed =
    method === "GET"
      ? readRoutes.has(path) ||
        profile.test(path) ||
        monthly.test(path) ||
        status.test(path) ||
        slipLines.test(path) ||
        components.test(path)
      : method === "PUT"
        ? path === "payroll/schedule" ||
          profile.test(path) ||
          monthly.test(path)
        : writeRoutes.has(path) ||
          regenerate.test(path) ||
          retryDelivery.test(path) ||
          components.test(path);
  if (!allowed)
    return NextResponse.json(
      { detail: "Unknown Payroll route" },
      { status: 404 },
    );
  if (method !== "GET" && !sameOrigin(request))
    return NextResponse.json(
      { detail: "Invalid request origin" },
      { status: 403 },
    );
  const token = await payrollAccessToken(request);
  if (!token)
    return NextResponse.json({ detail: "Please sign in" }, { status: 401 });
  try {
    const url = backendUrl(path);
    url.search = request.nextUrl.search;
    const upstream = await fetch(url, {
      method,
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: method === "GET" ? undefined : await request.text(),
      cache: "no-store",
      redirect: "error",
    });
    const headers = new Headers({
      "Cache-Control": "no-store, private",
      "X-Content-Type-Options": "nosniff",
    });
    for (const name of ["content-type", "content-disposition"]) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }
    const reply = new NextResponse(upstream.body, {
      status: upstream.status,
      headers,
    });
    return reply;
  } catch {
    return NextResponse.json(
      { detail: "Payroll backend is unavailable" },
      { status: 503 },
    );
  }
}
export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;

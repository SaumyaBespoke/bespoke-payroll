import { NextRequest, NextResponse } from "next/server";
import {
  backendUrl,
  sameOrigin,
  sessionCookie,
} from "../../../../lib/server-api";

const readRoutes = new Set([
  "employees",
  "employees/directory",
  "getPayrollRuns",
  "getAdminPayslips",
  "getActiveCompensation",
  "getCompensationHistory",
  "getPayrollAuditEvents",
  "getPayrollRunCompleteness",
  "getEmployeeAnnualTax",
  "downloadAnnualTaxStatement",
  "viewAdminPayslip",
  "downloadAdminPayslip",
  "orchestration/payroll",
  "payroll/schedule",
]);
const writeRoutes = new Set([
  "employees",
  "createCompensationVersion",
  "saveEmployeeTaxProfile",
  "createTaxPolicy",
  "activateTaxPolicy",
  "calculateAnnualTax",
  "reviewAnnualTax",
  "publishAnnualTax",
  "orchestration/payroll/generate",
  "orchestration/payroll/approve-and-publish",
  "reviewPayslip",
  "rejectPayslip",
  "publishPayslip",
  "correctPayslip",
  "replaceRejectedPayslip",
]);
const monthly = /^employees\/[0-9a-f-]+\/monthly-inputs\/\d{4}-\d{2}$/i;
const status = /^payslips\/[0-9a-f-]+\/nucleus-sync$/i;
const regenerate = /^payslips\/[0-9a-f-]+\/regenerate$/i;
async function proxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const path = (await context.params).path.join("/");
  const method = request.method;
  const allowed =
    method === "GET"
      ? readRoutes.has(path) || monthly.test(path) || status.test(path)
      : method === "PUT"
        ? path === "payroll/schedule" || monthly.test(path)
        : writeRoutes.has(path) || regenerate.test(path);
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
  const token = request.cookies.get(sessionCookie)?.value;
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
    if (upstream.status === 401) reply.cookies.delete(sessionCookie);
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

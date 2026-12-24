import { notFound, redirect } from "next/navigation";
import { PayrollPage, type PayrollSearchParams } from "../../../components/payroll-page";
import { workspaceSection } from "../../../lib/workspace-routes";

export const dynamic = "force-dynamic";

export default async function DashboardRoute({ params, searchParams }: {
  params: Promise<{ screen?: string[] }>;
  searchParams: Promise<PayrollSearchParams>;
}) {
  const { screen = [] } = await params;
  const query = await searchParams;
  if (!screen.length) return <PayrollPage section="dashboard" params={query} />;
  const path = `/${screen.join("/")}`;
  const section = workspaceSection(path);
  if (!section || section === "dashboard") notFound();
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (typeof value === "string") search.set(key, value);
  }
  redirect(path + (search.size ? `?${search}` : ""));
}

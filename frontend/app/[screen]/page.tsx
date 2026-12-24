import { notFound } from "next/navigation";
import { PayrollPage, type PayrollSearchParams } from "../../components/payroll-page";
import { workspaceSection } from "../../lib/workspace-routes";

export const dynamic = "force-dynamic";

export default async function WorkspaceRoute({ params, searchParams }: {
  params: Promise<{ screen: string }>;
  searchParams: Promise<PayrollSearchParams>;
}) {
  const { screen } = await params;
  const section = workspaceSection(`/${screen}`);
  if (!section) notFound();
  return <PayrollPage section={section} params={await searchParams} />;
}

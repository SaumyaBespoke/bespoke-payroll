import { redirect } from "next/navigation";
import { PayrollPage, type PayrollSearchParams } from "../components/payroll-page";
import { workspacePaths } from "../lib/workspace-routes";
import type { Section } from "../components/shell";

export const dynamic = "force-dynamic";

export default async function Home({ searchParams }: { searchParams: Promise<PayrollSearchParams> }) {
  const params = await searchParams;
  const legacy = params.section;
  if (legacy && Object.hasOwn(workspacePaths, legacy)) {
    const section = legacy as Section;
    const query = new URLSearchParams();
    if (section === "runs") {
      if (typeof params.run === "string") query.set("run", params.run);
      if (typeof params.period === "string") query.set("period", params.period);
    }
    if (typeof params.error === "string") query.set("error", params.error);
    redirect(workspacePaths[section] + (query.size ? `?${query}` : ""));
  }
  return <PayrollPage params={params} />;
}

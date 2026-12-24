import { headers } from "next/headers";
import { NextRequest } from "next/server";
import { redirect } from "next/navigation";
import type { Section } from "./shell";
import { workspacePaths } from "../lib/workspace-routes";
import { authConfigured, googleConfigured, payrollSession } from "../lib/auth";
import { Workspace } from "./workspace";

export type PayrollSearchParams = { error?: string; section?: string; run?: string; period?: string };

export async function PayrollPage({ section, params }: { section?: Section; params: PayrollSearchParams }) {
  const request = new NextRequest(
    process.env.NEXTAUTH_URL || "http://localhost:3001",
    { headers: await headers() },
  );
  const session = await payrollSession(request);
  const { error, run } = params;
  if (session && !section) redirect(workspacePaths.dashboard);
  return (
    <Workspace
      key={session?.displayName ?? "session"}
      authenticated={Boolean(session)}
      configured={authConfigured()}
      googleConfigured={googleConfigured()}
      displayName={session?.displayName ?? null}
      expiresAt={session?.expiresAt ?? null}
      loginError={Boolean(error)}
      initialSection={section}
      initialRun={run}
    />
  );
}

import { headers } from "next/headers";
import { NextRequest } from "next/server";
import { authConfigured, googleConfigured, payrollSession } from "../lib/auth";
import { Workspace } from "../components/workspace";

export const dynamic = "force-dynamic";

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; section?: string; run?: string }>;
}) {
  const request = new NextRequest(
    process.env.NEXTAUTH_URL || "http://localhost:3001",
    { headers: await headers() },
  );
  const session = await payrollSession(request);
  const { error, section, run } = await searchParams;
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

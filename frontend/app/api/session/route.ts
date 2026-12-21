import { NextRequest, NextResponse } from "next/server";
import { authConfigured, payrollAccessToken } from "../../../lib/auth";

export async function GET(request: NextRequest) {
  return NextResponse.json(
    {
      authenticated: Boolean(await payrollAccessToken(request)),
      configured: authConfigured(),
    },
    { headers: { "Cache-Control": "no-store" } },
  );
}

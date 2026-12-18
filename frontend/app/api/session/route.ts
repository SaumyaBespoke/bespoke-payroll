import { NextRequest, NextResponse } from "next/server";
import { backendUrl, sameOrigin, sessionCookie } from "../../../lib/server-api";

export async function GET(request: NextRequest) {
  return NextResponse.json(
    { authenticated: Boolean(request.cookies.get(sessionCookie)) },
    { headers: { "Cache-Control": "no-store" } },
  );
}
export async function POST(request: NextRequest) {
  if (!sameOrigin(request))
    return NextResponse.json(
      { detail: "Invalid request origin" },
      { status: 403 },
    );
  try {
    const body = await request.json();
    const response = await fetch(backendUrl("userlogin/google"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id_token: body.id_token }),
      cache: "no-store",
    });
    const result = await response.json();
    if (!response.ok)
      return NextResponse.json(result, { status: response.status });
    const reply = NextResponse.json({ authenticated: true });
    reply.cookies.set(sessionCookie, result.access_token, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      maxAge: 30 * 60,
      path: "/",
    });
    reply.headers.set("Cache-Control", "no-store");
    return reply;
  } catch {
    return NextResponse.json(
      { detail: "Sign-in service unavailable" },
      { status: 503 },
    );
  }
}
export async function DELETE(request: NextRequest) {
  if (!sameOrigin(request))
    return NextResponse.json(
      { detail: "Invalid request origin" },
      { status: 403 },
    );
  const reply = NextResponse.json({ authenticated: false });
  reply.cookies.delete(sessionCookie);
  return reply;
}

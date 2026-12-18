import "server-only";

export const sessionCookie = "payroll_session";
export function backendUrl(path: string) {
  return new URL(
    "/api/1.0/" + path,
    process.env.PAYROLL_API_URL || "http://127.0.0.1:8001",
  );
}
export function sameOrigin(request: Request) {
  const origin = request.headers.get("origin");
  const host = request.headers.get("host");
  if (!origin || !host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

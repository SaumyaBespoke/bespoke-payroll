export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export async function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch("/api/payroll/" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
    ...(method === "GET" ? { signal: AbortSignal.timeout(20000) } : {}),
  });
  if (!response.ok) {
    if (response.status === 401)
      window.dispatchEvent(new Event("payroll-session-expired"));
    const error = await response.json().catch(() => ({}));
    const detail =
      typeof error.detail === "string"
        ? error.detail
        : Array.isArray(error.detail)
          ? error.detail.map((item: { msg: string }) => item.msg).join(", ")
          : "Request failed";
    throw new ApiError(response.status, detail);
  }
  const result = await response.json();
  if (method !== "GET") window.dispatchEvent(new Event("payroll-data-changed"));
  return result;
}
async function fileResponse(path: string, signal?: AbortSignal) {
  const response = await fetch("/api/payroll/" + path, { cache: "no-store", signal });
  if (!response.ok) {
    if (response.status === 401)
      window.dispatchEvent(new Event("payroll-session-expired"));
    const error = await response.json().catch(() => ({}));
    throw new ApiError(response.status, error.detail || "Unable to retrieve file");
  }
  return response;
}
export async function fileUrl(path: string) {
  return URL.createObjectURL(await (await fileResponse(path)).blob());
}
export async function pdfBytes(path: string, signal?: AbortSignal) {
  return (await fileResponse(path, signal)).arrayBuffer();
}
export const pdf = fileUrl;
export function download(url: string, name: string) {
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export const query = (values: Record<string, string | number>) =>
  new URLSearchParams(
    Object.entries(values).map(([key, value]) => [key, String(value)]),
  ).toString();
export function today() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
export const month = () => today().slice(0, 7);
export const label = (text: string) => text.replaceAll("_", " ");
export const money = (value: string | null | undefined) =>
  value == null
    ? "—"
    : Number.isFinite(Number(value))
      ? new Intl.NumberFormat("en-IN", {
          style: "currency",
          currency: "INR",
          maximumFractionDigits: 2,
        }).format(Number(value))
      : value;
export const dateTime = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
export const monthName = (period: string) =>
  new Date(period + "-01T12:00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });

"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { signOut } from "next-auth/react";
import { Shell, type Section } from "./shell";
import { workspacePaths, workspaceSection } from "../lib/workspace-routes";
import { Login } from "./login";
import { Dashboard } from "../features/dashboard";
import { Employees } from "../features/employees";
import { Runs } from "../features/runs";
import { Audit } from "../features/audit";
import { AnnualTax } from "../features/tax";
import { SettingsPage } from "../features/settings";

const PAY_PERIOD_KEY = "bespoke-payroll.pay-period";

export function Workspace({
  authenticated: initialAuth,
  configured,
  googleConfigured,
  displayName,
  expiresAt,
  loginError,
  initialSection,
  initialRun,
}: {
  authenticated: boolean;
  configured: boolean;
  googleConfigured: boolean;
  displayName: string | null;
  expiresAt: number | null;
  loginError: boolean;
  initialSection?: Section;
  initialRun?: string;
}) {
  const [authenticated, setAuthenticated] = useState(initialAuth);
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 60_000,
            gcTime: 15 * 60_000,
            retry: 0,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );
  const [section, setSection] = useState<Section>(initialSection ?? "dashboard");
  const [run, setRun] = useState<string | undefined>(initialSection === "runs" && typeof initialRun === "string" ? initialRun : undefined);
  const [payPeriod, setPayPeriod] = useState<string>();
  const [payPeriodRestored, setPayPeriodRestored] = useState(false);
  const [employeeSearch, setEmployeeSearch] = useState("");
  const [sessionError, setSessionError] = useState("");
  const channelRef = useRef<BroadcastChannel | null>(null);
  useEffect(() => {
    function restoreSection() {
      const url = new URL(window.location.href);
      const next = workspaceSection(url.pathname) ?? "dashboard";
      setSection(next);
      const runCode = next === "runs" ? url.searchParams.get("run") ?? undefined : undefined;
      setRun(runCode);
      if (next === "runs") {
        const legacyPeriod = url.searchParams.get("period");
        if (legacyPeriod) {
          window.sessionStorage.setItem(PAY_PERIOD_KEY, legacyPeriod);
          url.searchParams.delete("period");
          url.searchParams.delete("run");
          window.history.replaceState(window.history.state, "", url);
          setRun(undefined);
        }
        setPayPeriod(legacyPeriod ?? (runCode ? undefined : window.sessionStorage.getItem(PAY_PERIOD_KEY) ?? undefined));
      }
      setPayPeriodRestored(true);
    }
    restoreSection();
    window.addEventListener("popstate", restoreSection);
    return () => window.removeEventListener("popstate", restoreSection);
  }, []);
  useEffect(() => {
    if (!authenticated) return;
    const channel =
      typeof BroadcastChannel === "undefined"
        ? null
        : new BroadcastChannel("bespoke-payroll-session");
    channelRef.current = channel;
    const clear = () => {
      queryClient.clear();
      setAuthenticated(false);
      setSection("dashboard");
    };
    const expire = () => {
      clear();
      channel?.postMessage("logout");
      void signOut({ redirect: false }).catch(() => {});
    };
    const refresh = () => {
      void queryClient.invalidateQueries(
        { queryKey: ["payroll"] },
        { cancelRefetch: false },
      );
    };
    if (channel)
      channel.onmessage = (event) => {
        if (event.data === "logout") clear();
      };
    const timer = expiresAt
      ? window.setTimeout(expire, Math.max(0, expiresAt - Date.now()))
      : undefined;
    window.addEventListener("payroll-session-expired", expire);
    window.addEventListener("payroll-data-changed", refresh);
    return () => {
      if (timer !== undefined) window.clearTimeout(timer);
      channel?.close();
      channelRef.current = null;
      window.removeEventListener("payroll-session-expired", expire);
      window.removeEventListener("payroll-data-changed", refresh);
    };
  }, [queryClient, authenticated, expiresAt]);
  function navigate(section: Section, run?: string, search = "") {
    setEmployeeSearch(search);
    const url = new URL(window.location.href);
    url.searchParams.delete("error");
    url.pathname = workspacePaths[section];
    url.searchParams.delete("section");
    if (section === "runs" && run) url.searchParams.set("run", run);
    else url.searchParams.delete("run");
    url.searchParams.delete("period");
    if (section === "runs") setPayPeriod(run ? undefined : window.sessionStorage.getItem(PAY_PERIOD_KEY) ?? undefined);
    if (url.href !== window.location.href) window.history.pushState(null, "", url);
    setSection(section);
    setRun(run);
    window.scrollTo(0, 0);
  }
  function selectPayPeriod(period: string) {
    const url = new URL(window.location.href);
    window.sessionStorage.setItem(PAY_PERIOD_KEY, period);
    if (url.searchParams.has("run")) {
      url.searchParams.delete("run");
      window.history.replaceState(window.history.state, "", url);
    }
    setPayPeriod(period);
    setRun(undefined);
  }
  async function logout() {
    try {
      const response = await fetch("/api/payroll/userlogout", { method: "POST", cache: "no-store" });
      if (!response.ok && response.status !== 401 && response.status !== 403) {
        throw new Error("Payroll sign-out is unavailable");
      }
      await signOut({ redirect: false });
      channelRef.current?.postMessage("logout");
      queryClient.clear();
      setAuthenticated(false);
      setSection("dashboard");
      setRun(undefined);
      setPayPeriod(undefined);
      window.sessionStorage.removeItem(PAY_PERIOD_KEY);
      window.history.replaceState(null, "", "/");
    } catch {
      setSessionError("Could not sign out. Please try again.");
    }
  }
  if (!authenticated)
    return <Login configured={configured} googleConfigured={googleConfigured} initialError={loginError} />;
  return (
    <QueryClientProvider client={queryClient}>
      <Shell
        section={section}
        navigate={navigate}
        logout={logout}
        displayName={displayName}
      >
        {sessionError && (
          <p role="alert" className="mb-4 text-danger">
            {sessionError}
          </p>
        )}
        {section === "dashboard" && <Dashboard navigate={navigate} />}
        {section === "employees" && <Employees key={employeeSearch} initialSearch={employeeSearch} />}
        {section === "runs" && payPeriodRestored && <Runs key={run ?? "runs"} initialRun={run} selectedPeriod={payPeriod} onPeriodChange={selectPayPeriod} onSetup={person => navigate(["tax_statement_required", "tax_policy_required"].includes(person.status) ? "tax" : "employees", undefined, person.employee_code)} />}
        {section === "tax" && <AnnualTax key={employeeSearch} initialSearch={employeeSearch} />}
        {section === "audit" && <Audit />}
        {section === "settings" && <SettingsPage />}
      </Shell>
    </QueryClientProvider>
  );
}

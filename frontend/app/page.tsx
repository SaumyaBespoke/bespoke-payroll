"use client";
import { useEffect, useState } from "react";
import { Shell, type Section } from "../components/shell";
import { Login } from "../components/login";
import { Dashboard } from "../features/dashboard";
import { Employees } from "../features/employees";
import { Runs } from "../features/runs";
import { Audit } from "../features/audit";
import { AnnualTax } from "../features/tax";
import { SettingsPage } from "../features/settings";
export default function Home() {
  const [authenticated, setAuthenticated] = useState<boolean>();
  const [section, setSection] = useState<Section>("dashboard");
  const [run, setRun] = useState<string>();
  const [sessionError, setSessionError] = useState("");
  useEffect(() => {
    let active = true;
    fetch("/api/session", { cache: "no-store" })
      .then((r) => r.json())
      .then((data) => {
        if (active) setAuthenticated(data.authenticated);
      })
      .catch(() => {
        if (active) setAuthenticated(false);
      });
    const expire = () => {
      setAuthenticated(false);
      setSection("dashboard");
    };
    window.addEventListener("payroll-session-expired", expire);
    return () => {
      active = false;
      window.removeEventListener("payroll-session-expired", expire);
    };
  }, []);
  function navigate(section: Section, run?: string) {
    setSection(section);
    setRun(run);
  }
  async function logout() {
    try {
      const res = await fetch("/api/session", { method: "DELETE" });
      if (!res.ok) throw new Error();
      setAuthenticated(false);
      setSection("dashboard");
    } catch {
      setSessionError("Could not sign out. Please try again.");
    }
  }
  if (authenticated === undefined)
    return (
      <div className="grid min-h-screen place-items-center text-sm text-muted">
        Checking session…
      </div>
    );
  if (!authenticated) return <Login onLogin={() => setAuthenticated(true)} />;
  return (
    <Shell section={section} navigate={navigate} logout={logout}>
      {sessionError && (
        <p role="alert" className="mb-4 text-danger">
          {sessionError}
        </p>
      )}
      {section === "dashboard" && <Dashboard navigate={navigate} />}
      {section === "employees" && <Employees />}
      {section === "runs" && <Runs key={run ?? "runs"} initialRun={run} />}
      {section === "tax" && <AnnualTax />}
      {section === "audit" && <Audit />}
      {section === "settings" && <SettingsPage />}
    </Shell>
  );
}

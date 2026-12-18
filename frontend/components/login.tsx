import Script from "next/script";
import { useRef, useState } from "react";
import { Wallet, ShieldCheck } from "lucide-react";
import { Notice } from "./ui";

type Google = {
  accounts: {
    id: {
      initialize: (options: {
        client_id: string;
        callback: (value: { credential: string }) => void;
      }) => void;
      renderButton: (
        element: HTMLElement,
        options: Record<string, string>,
      ) => void;
    };
  };
};
export function Login({ onLogin }: { onLogin: () => void }) {
  const element = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
  function init() {
    const google = (window as Window & { google?: Google }).google;
    if (!google || !element.current || !clientId) return;
    google.accounts.id.initialize({
      client_id: clientId,
      callback: async (value) => {
        setBusy(true);
        setError("");
        try {
          const res = await fetch("/api/session", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ id_token: value.credential }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "Sign-in failed");
          onLogin();
        } catch (e) {
          setError(e instanceof Error ? e.message : "Sign-in failed");
        } finally {
          setBusy(false);
        }
      },
    });
    google.accounts.id.renderButton(element.current, {
      theme: "outline",
      size: "large",
      text: "signin_with",
      shape: "rectangular",
    });
  }
  return (
    <main className="grid min-h-screen lg:grid-cols-2">
      <section className="hidden flex-col justify-between bg-ink p-14 text-white lg:flex">
        <div className="flex items-center gap-3 text-xl font-bold">
          <Wallet size={28} /> Bespoke Payroll
        </div>
        <div>
          <h1 className="max-w-md text-5xl leading-tight font-semibold tracking-tight">
            Payroll, organized around your team.
          </h1>
          <p className="mt-6 max-w-sm text-lg text-white/70">
            Manage compensation, review monthly payroll and publish secure
            employee payslips.
          </p>
        </div>
        <div className="flex items-center gap-2 text-sm text-white/70">
          <ShieldCheck size={19} /> Restricted to authorized Payroll staff
        </div>
      </section>
      <section className="flex items-center justify-center p-8">
        <div className="w-full max-w-sm">
          <div className="mb-9 flex items-center gap-3 lg:hidden">
            <Wallet className="text-brand" /> <strong>Bespoke Payroll</strong>
          </div>
          <h2 className="text-3xl font-bold tracking-tight">Welcome back</h2>
          <p className="mt-3 mb-8 text-muted">
            Sign in with your company Google account.
          </p>
          {clientId ? (
            <>
              <Script
                src="https://accounts.google.com/gsi/client"
                onReady={init}
              />
              <div ref={element} />
            </>
          ) : (
            <Notice error>
              Google sign-in requires a configured Payroll OAuth client ID.
            </Notice>
          )}
          {busy && <p className="mt-4 text-sm text-muted">Signing in…</p>}
          {error && (
            <div className="mt-4">
              <Notice error>{error}</Notice>
            </div>
          )}
        </div>
      </section>
    </main>
  );
}

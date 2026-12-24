import { signIn } from "next-auth/react";
import { useState } from "react";
import { Wallet, ShieldCheck } from "lucide-react";
import { Button, Field, Notice } from "./ui";

function loginDestination() {
  const url = new URL(window.location.href);
  url.searchParams.delete("error");
  return url.pathname + url.search;
}

export function Login({
  configured,
  googleConfigured,
  initialError = false,
}: {
  configured: boolean;
  googleConfigured: boolean;
  initialError?: boolean;
}) {
  const [error, setError] = useState(() =>
    initialError
      ? "Sign-in was refused. Check that your work account is registered in Payroll."
      : "",
  );
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  async function signInWithPassword(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const destination = loginDestination();
      const result = await signIn("credentials", { email, password, redirect: false, callbackUrl: destination });
      if (result?.ok && !result.error) {
        window.location.assign(destination);
        return;
      }
      setError(result?.error === "TooManyAttempts"
        ? "Too many sign-in attempts. Please try again later."
        : result?.error === "CredentialsSignin"
          ? "Invalid email or password."
          : "Sign-in is temporarily unavailable. Please try again later.");
    } catch {
      setError("Sign-in is temporarily unavailable.");
    } finally {
      setPassword("");
      setBusy(false);
    }
  }
  async function startSignIn() {
    setBusy(true);
    setError("");
    try {
      await signIn("google", { callbackUrl: loginDestination() });
    } catch {
      setError("Unable to start Google sign-in. Please try again.");
      setBusy(false);
    }
  }
  return (
    <main className="sign-in grid min-h-screen place-items-center bg-linear-to-br from-black via-zinc-900 to-black p-6 text-ink">
      <div className="w-full max-w-md">
        <div className="mb-7 flex items-center justify-center gap-3">
          <span className="grid size-11 place-items-center rounded-xl bg-linear-to-tr from-[#1d4ed8] via-[#3b82f6] to-[#2dd4bf] text-white">
            <Wallet size={23} />
          </span>
          <span className="text-lg font-semibold tracking-tight text-ink">
            Bespoke Payroll
          </span>
        </div>
        <section className="rounded-2xl border border-white/10 bg-zinc-900/70 p-7 shadow-xl backdrop-blur sm:p-9">
          <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
          <p className="mt-2 mb-7 text-sm text-muted">
            Sign in with your authorized payroll account.
          </p>
          {configured ? (
            <>
              <form className="space-y-4" onSubmit={signInWithPassword}>
                <Field label="Work email" type="email" autoComplete="username" required
                  value={email} onChange={(e) => setEmail(e.target.value)} />
                <Field label="Password" type="password" autoComplete="current-password" required
                  value={password} onChange={(e) => setPassword(e.target.value)} />
                <Button className="w-full" type="submit" disabled={busy}>
                  {busy ? "Signing in..." : "Sign in"}
                </Button>
              </form>
              {googleConfigured && (
                <>
                  <div className="my-5 flex items-center gap-3 text-xs text-muted">
                    <span className="h-px flex-1 bg-line" /> or <span className="h-px flex-1 bg-line" />
                  </div>
                  <Button className="w-full" variant="secondary" disabled={busy} onClick={startSignIn}>
                    Sign in with Google
                  </Button>
                </>
              )}
            </>
          ) : (
            <Notice error>Payroll authentication is not configured.</Notice>
          )}
          {error && (
            <div className="mt-4">
              <Notice error>{error}</Notice>
            </div>
          )}
        </section>
        <p className="mt-5 flex items-center justify-center gap-2 text-xs text-muted">
          <ShieldCheck size={15} /> Authorized Payroll staff only
        </p>
      </div>
    </main>
  );
}

import "server-only";
import type { AuthOptions } from "next-auth";
import GoogleProvider from "next-auth/providers/google";
import CredentialsProvider from "next-auth/providers/credentials";
import { getToken } from "next-auth/jwt";
import type { NextRequest } from "next/server";
import { backendUrl } from "./server-api";

const sessionSeconds = 30 * 60;
const secureCookies = process.env.NEXTAUTH_URL?.startsWith("https://") ?? false;
const cookiePrefix = secureCookies ? "__Secure-" : "";
const payrollSessionCookie = `${cookiePrefix}bespoke-payroll.session-token`;
const cookieOptions = {
  httpOnly: true,
  sameSite: "lax" as const,
  path: "/",
  secure: secureCookies,
};

export function authConfigured() {
  return Boolean(process.env.NEXTAUTH_URL && (process.env.NEXTAUTH_SECRET?.length ?? 0) >= 32);
}

export function googleConfigured() {
  return authConfigured() && Boolean(process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET);
}

type PayrollLogin = { accessToken: string; expiresAt: number; userId?: string; displayName?: string };

async function exchangeLogin(path: string, body: Record<string, string>): Promise<PayrollLogin | null> {
  let response: Response;
  try {
    response = await fetch(backendUrl(path), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(15000),
    });
  } catch {
    throw new Error("PayrollUnavailable");
  }
  if (response.status === 429) throw new Error("TooManyAttempts");
  if (response.status >= 500 || response.status === 404) throw new Error("PayrollUnavailable");
  if (!response.ok) return null;
  const data: unknown = await response.json().catch(() => null);
  if (!data || typeof data !== "object" || !("access_token" in data) ||
      typeof data.access_token !== "string" || !data.access_token) throw new Error("PayrollUnavailable");
  return {
    accessToken: data.access_token,
    expiresAt: Date.now() + sessionSeconds * 1000,
    userId: "user_id" in data && typeof data.user_id === "string" ? data.user_id : undefined,
    displayName: "display_name" in data && typeof data.display_name === "string" ? data.display_name : undefined,
  };
}

export const authOptions: AuthOptions = {
  secret: process.env.NEXTAUTH_SECRET,
  providers: authConfigured() ? [
    ...(googleConfigured() ? [GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID!,
      clientSecret: process.env.GOOGLE_CLIENT_SECRET!,
    })] : []),
    CredentialsProvider({
      name: "Email and password",
      credentials: {
        email: { label: "Work email", type: "email" },
        password: { label: "Password", type: "password" },
      },
      async authorize(credentials) {
        if (!credentials?.email || !credentials.password) return null;
        const login = await exchangeLogin("userlogin", {
          member_email: credentials.email,
          member_password: credentials.password,
        });
        if (!login?.userId) return null;
        return { id: login.userId, name: login.displayName, payrollLogin: login };
      },
    }),
  ] : [],
  useSecureCookies: secureCookies,
  cookies: {
    sessionToken: { name: payrollSessionCookie, options: cookieOptions },
    callbackUrl: { name: `${cookiePrefix}bespoke-payroll.callback-url`, options: cookieOptions },
    csrfToken: { name: `${secureCookies ? "__Host-" : ""}bespoke-payroll.csrf-token`, options: cookieOptions },
    pkceCodeVerifier: { name: `${cookiePrefix}bespoke-payroll.pkce.code-verifier`, options: { ...cookieOptions, maxAge: 900 } },
    state: { name: `${cookiePrefix}bespoke-payroll.state`, options: { ...cookieOptions, maxAge: 900 } },
    nonce: { name: `${cookiePrefix}bespoke-payroll.nonce`, options: cookieOptions },
  },
  session: { strategy: "jwt", maxAge: sessionSeconds },
  jwt: { maxAge: sessionSeconds },
  pages: { signIn: "/", error: "/" },
  callbacks: {
    async signIn({ account }) {
      if (account?.provider === "credentials") return true;
      if (account?.provider !== "google" || !account.id_token) return false;
      const login = await exchangeLogin("userlogin/google", { id_token: account.id_token });
      if (!login) return false;
      account.payrollLogin = login;
      return true;
    },
    async jwt({ token, account, user }) {
      if (account?.provider === "google" || account?.provider === "credentials") {
        const login = account.provider === "google"
          ? account.payrollLogin as PayrollLogin | undefined
          : (user as typeof user & { payrollLogin?: PayrollLogin })?.payrollLogin;
        if (!login) throw new Error("Payroll login refused");
        return {
          payrollAccessToken: login.accessToken,
          payrollExpiresAt: login.expiresAt,
          payrollName: user?.name || undefined,
        };
      }
      return token;
    },
    async session({ session }) {
      // Backend credentials remain in NextAuth's encrypted, HttpOnly session cookie.
      return { expires: session.expires, user: undefined };
    },
  },
};

export async function payrollSession(request: NextRequest) {
  if (!authConfigured()) return null;
  const token = await getToken({
    req: request,
    secret: process.env.NEXTAUTH_SECRET,
    cookieName: payrollSessionCookie,
    secureCookie: secureCookies,
  });
  if (
    typeof token?.payrollAccessToken !== "string" ||
    typeof token.payrollExpiresAt !== "number" ||
    token.payrollExpiresAt <= Date.now()
  )
    return null;
  return {
    accessToken: token.payrollAccessToken,
    expiresAt: token.payrollExpiresAt,
    displayName:
      typeof token.payrollName === "string" ? token.payrollName : null,
  };
}

export async function payrollAccessToken(
  request: NextRequest,
): Promise<string | null> {
  return (await payrollSession(request))?.accessToken ?? null;
}

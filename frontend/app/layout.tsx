import type { Metadata } from "next";
import { cookies } from "next/headers";
import { Nunito } from "next/font/google";
import "./globals.css";
import { THEME_COOKIE, themeClass } from "../lib/theme";

// The same typeface as Nucleus, served from this app.
const nunito = Nunito({ variable: "--font-nunito", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Bespoke Payroll",
  description: "Payroll administration workspace",
};
export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const theme = themeClass((await cookies()).get(THEME_COOKIE)?.value);
  return (
    <html lang="en" className={`${nunito.variable} ${theme} [scrollbar-gutter:stable]`}>
      <body className="min-h-screen bg-canvas font-sans text-ink antialiased">
        {children}
      </body>
    </html>
  );
}

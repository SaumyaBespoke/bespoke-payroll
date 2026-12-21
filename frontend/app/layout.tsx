import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bespoke Payroll",
  description: "Payroll administration workspace",
};
export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="[scrollbar-gutter:stable]">
      <body className="min-h-screen bg-canvas font-sans text-ink antialiased">
        {children}
      </body>
    </html>
  );
}

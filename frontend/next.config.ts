import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  ...(process.env.PAYROLL_STANDALONE_BUILD === "true" ? { output: "standalone" } : {}),
  // Hides the local development badge, which covers the Sign out button. Build errors still show.
  devIndicators: false,
};

export default nextConfig;

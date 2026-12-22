import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  ...(process.env.PAYROLL_STANDALONE_BUILD === "true" ? { output: "standalone" } : {}),
};

export default nextConfig;

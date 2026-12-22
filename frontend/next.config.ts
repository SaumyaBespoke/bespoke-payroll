import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Hides the local development badge, which covers the Sign out button. Build errors still show.
  devIndicators: false,
};

export default nextConfig;

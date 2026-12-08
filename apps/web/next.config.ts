import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // Emit a self-contained server in .next/standalone for the container image.
  output: "standalone",
};

export default nextConfig;

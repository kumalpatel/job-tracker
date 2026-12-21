import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  // The browser tests build to their own folder (e2e/global-setup.mts), so yours stays as it is.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  cacheComponents: true,
  // Keeps the Next.js dev badge out of screenshots.
  devIndicators: false,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;

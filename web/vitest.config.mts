import path from "node:path"

import { defineConfig } from "vitest/config"

export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } },
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname),
      // Next swaps this guard for the real one; in tests lib/data.ts runs like a server module.
      "server-only": path.resolve(import.meta.dirname, "tests/server-only-stub.ts"),
    },
  },
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.{ts,tsx}"],
    setupFiles: ["./tests/setup.ts"],
    // Saving a job to To apply starts the tailor queue's worker: in tests that must never be the
    // real uv (it would tailor with Claude). Tests that spawn on purpose set their own fake.
    env: { JOB_TRACKER_UV: "/usr/bin/true", TAILOR_RESUME_DIR: "/nonexistent" },
  },
})

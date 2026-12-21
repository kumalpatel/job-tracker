import { defineConfig, devices } from "@playwright/test"

/**
 * Browser tests (`npm run test:e2e`): the real app, built and started by e2e/global-setup.mts on its
 * own port against a throwaway database. Chromium only (Dia, the browser this app is used in, is
 * Chromium). One worker: the tests share that database and change it. A short window (450px), so
 * every control can be well down the page: a jump to the top always shows.
 */
export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/global-setup.mts",
  workers: 1,
  timeout: 60_000,
  reporter: [["list"]],
  use: { baseURL: "http://127.0.0.1:3217", viewport: { width: 1280, height: 450 }, trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 450 } } }],
})

import { defineConfig } from "@playwright/test";

// E2E runs against a real backend in MOCK_MODE (see docs/DEVELOPMENT_GUIDE.md). Set E2E_BASE_URL if the
// app is already running; set PLAYWRIGHT_CHROME_PATH to use a system Chrome instead of a downloaded browser.
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROME_PATH || undefined, args: ["--no-sandbox"] },
  },
});

import { defineConfig, devices } from "@playwright/test";

// E2E against the running dev stack: `docker compose -f compose.dev.yml up -d` (API on
// 127.0.0.1:8000, Nginx on NGINX_HOST_PORT) plus `npm run dev` (Vite on :5173).
// One throwaway account per run, shared by both projects (set before workers spawn).
// Registration is rate-limited per IP (10/hour); to re-run inside that window, reuse a
// previous run's account with E2E_STAMP=<stamp> E2E_SKIP_REGISTER=1.
process.env.E2E_STAMP ??= Date.now().toString(36);

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  outputDir: "test-results",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:5173",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1360, height: 900 } }, grepInvert: /@mobile/ },
    { name: "mobile", use: { ...devices["Pixel 7"] }, grep: /@mobile/ },
  ],
});

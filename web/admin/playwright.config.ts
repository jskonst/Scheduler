import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 2 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: "http://127.0.0.1:15173",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    {
      name: "chromium-dark",
      use: { ...devices["Desktop Chrome"], colorScheme: "dark" },
      testMatch: [
        "**/admin.spec.ts",
        "**/release.spec.ts",
        "**/service-logs.spec.ts",
        "**/user-restrictions.spec.ts",
        "**/support.spec.ts",
        "**/broadcasts.spec.ts",
        "**/personal*.spec.ts",
      ],
    },
  ],
  webServer: {
    command: "npm run dev -- --host 127.0.0.1",
    url: "http://127.0.0.1:15173",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});

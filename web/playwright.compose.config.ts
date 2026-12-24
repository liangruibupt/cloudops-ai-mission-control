import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e/compose",
  workers: 1,
  timeout: 60_000,
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
  },
});

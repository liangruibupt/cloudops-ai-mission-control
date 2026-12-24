import { defineConfig, devices } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { tmpdir } from "node:os";
import { join } from "node:path";

process.env.CLOUDOPS_E2E_DIR ||= join(tmpdir(), `cloudops-e2e-${randomUUID()}`);

export default defineConfig({
  testDir: "./e2e",
  testIgnore: "**/compose/**",
  fullyParallel: false,
  workers: 1,
  reporter: [["html", { open: "never" }], ["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: "http://127.0.0.1:31742",
    trace: "retain-on-failure",
  },
  webServer: {
    command: "PYTHONPATH=.. python e2e/server.py",
    url: "http://127.0.0.1:31742",
    timeout: 180_000,
    reuseExistingServer: false,
    gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
  },
});

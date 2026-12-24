import { chromium, expect, test } from "@playwright/test";
import { execFileSync, spawnSync } from "node:child_process";
import { resolve } from "node:path";

const root = resolve(__dirname, "../../..");
const api = "http://localhost:8000";
const compose = (...args: string[]) => execFileSync("docker", ["compose", ...args], {
  cwd: root, encoding: "utf8", timeout: 120_000,
}).trim();
const token = (user: string) => compose("exec", "-T", "api", "python", "-m", "app.auth.dev_token", "--user", user);
const headers = (value: string) => ({ Authorization: "Bearer " + value });

test.beforeAll(async ({ request }) => {
  try {
    execFileSync("docker", ["info"], { stdio: "ignore", timeout: 15_000 });
    for (const service of ["postgres", "redis", "api", "worker", "web"]) {
      if (!compose("ps", "--status", "running", "-q", service)) throw new Error(`${service} is not running`);
    }
    await expect.poll(async () => (await request.get(`${api}/health`)).status(), { timeout: 30_000 }).toBe(200);
  } catch (error) {
    throw new Error(`BLOCKED: Compose stack unavailable; run docker compose up -d --build. ${error}`);
  }
  try {
    const browser = await chromium.launch();
    await browser.close();
  } catch (error) {
    throw new Error(`BLOCKED: Playwright Chromium unavailable; run npx playwright install --with-deps chromium. ${error}`);
  }
});

test("Compose configuration, production guard, CORS and non-eager worker", async ({ request }) => {
  const tenantMap = '{"external-one":1,"external-two":2}';
  const config = JSON.parse(execFileSync("docker", ["compose", "config", "--format", "json"], {
    cwd: root, encoding: "utf8", env: { ...process.env, ENTRA_TENANT_MAP: tenantMap },
  }));
  expect(config.services.api.environment.ENTRA_TENANT_MAP).toBe(tenantMap);
  expect(compose("exec", "-T", "web", "printenv", "NEXT_PUBLIC_DEMO_AUTH")).toBe("true");
  expect(compose("exec", "-T", "api", "python", "-c",
    "from app.workflows.celery_app import celery_app as c; print(c.conf.task_always_eager); print(c.conf.broker_url)"
  )).toBe("False\nredis://redis:6379/0");
  const init = JSON.parse(compose("ps", "--all", "--format", "json", "init"));
  expect(init.State).toBe("exited");
  expect(init.ExitCode).toBe(0);
  expect(compose("exec", "-T", "postgres", "psql", "-U", "cloudops", "-d", "cloudops", "-tAc",
    "select count(*) from users where external_id like 'demo:%'")).toBe("5");

  const production = spawnSync("docker", ["compose", "exec", "-T", "-e", "APP_ENV=production",
    "-e", "AUTH_MODE=dev", "api", "python", "-c", "import app.main"], { cwd: root, encoding: "utf8" });
  expect(production.status).not.toBe(0);
  expect(production.stderr).toContain("Development authentication is not allowed in production");

  for (const [origin, allowed] of [["http://localhost:3000", true], ["http://unapproved.invalid", false]] as const) {
    const response = await request.fetch(`${api}/api/v1/resources`, {
      method: "OPTIONS",
      headers: { Origin: origin, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization" },
    });
    expect(response.status()).toBe(allowed ? 200 : 400);
    expect(response.headers()["access-control-allow-origin"]).toBe(allowed ? origin : undefined);
  }
});

test("built web authenticates, loads data and runs a real investigation", async ({ page, request }) => {
  const operator = token("operator");
  const question = `Compose investigation ${Date.now()}`;
  await page.goto("/settings");
  const session = page.getByRole("region", { name: "Local-demo session" });
  await session.getByLabel("Demo token").fill(operator);
  await session.getByRole("button", { name: "Start session" }).click();
  await expect(page.getByText("Session active")).toBeVisible();
  await expect(page.getByText("operator", { exact: true })).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByRole("heading", { name: "Total resources" })).toBeVisible();
  await nav.getByRole("link", { name: "Resources", exact: true }).click();
  await expect(page.getByRole("link", { name: "synthetic-azure-1-0", exact: true })).toBeVisible();
  await nav.getByRole("link", { name: "AI Agent" }).click();
  await page.getByLabel("Ask a question").fill(question);
  const createdResponse = page.waitForResponse((response) =>
    response.url().endsWith("/api/investigations") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Start investigation" }).click();
  const created = await createdResponse;
  expect(created.status()).toBe(202);
  const { id } = await created.json();
  await expect.poll(async () => (await (await request.get(`${api}/api/investigations/${id}`, { headers: headers(operator) })).json()).status,
    { timeout: 45_000 }).toMatch(/^(completed|failed|timed_out|cancelled|interrupted)$/);
  const result = await (await request.get(`${api}/api/investigations/${id}`, { headers: headers(operator) })).json();
  expect(result.status, `Investigation error: ${result.error}`).toBe("completed");
  expect(result.result).toBeTruthy();
  await expect(page.getByText("Status: completed", { exact: false })).toBeVisible({ timeout: 15_000 });
});

test("switching identity clears tenant data", async ({ page, request }) => {
  const operator = token("operator");
  await page.goto("/settings");
  const session = page.getByRole("region", { name: "Local-demo session" });
  await session.getByLabel("Demo token").fill(operator);
  await session.getByRole("button", { name: "Start session" }).click();
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("link", { name: "Resources", exact: true }).click();
  await expect(page.getByRole("link", { name: "synthetic-azure-1-0", exact: true })).toBeVisible();
  await nav.getByRole("link", { name: "Settings" }).click();
  await session.getByRole("button", { name: "Switch identity" }).click();
  await expect(page.getByText("No active demo session.")).toBeVisible();
  await session.getByLabel("Demo token").fill(token("tenant2"));
  await session.getByRole("button", { name: "Start session" }).click();
  await expect(page.getByText("viewer", { exact: true })).toBeVisible();
  await nav.getByRole("link", { name: "Resources", exact: true }).click();
  await expect(page.getByRole("link", { name: "synthetic-azure-1-0", exact: true })).toHaveCount(0);
  expect((await request.get(`${api}/api/v1/resources/1`, { headers: headers(token("tenant2")) })).status()).toBe(404);
});

test("approval restrictions, worker execution and restart persistence", async ({ request }) => {
  test.setTimeout(180_000);
  const requester = headers(token("requester"));
  const admin = headers(token("approval-admin"));
  const viewer = headers(token("viewer"));
  const otherTenant = headers(token("tenant2"));
  const body = { operation: "restart_vm", target_resource_id: 1, params: {} };
  const create = async (auth: typeof admin) => {
    const response = await request.post(`${api}/api/approvals`, { headers: auth, data: body });
    expect(response.status()).toBe(201);
    return response.json();
  };
  const approval = await create(requester);
  const decide = (id: number, auth: typeof admin) => request.post(`${api}/api/approvals/${id}/approve`, {
    headers: auth, data: { comment: "Compose acceptance" },
  });
  expect((await decide(approval.id, viewer)).status()).toBe(403);
  expect((await decide(approval.id, requester)).status()).toBe(403);
  expect((await request.get(`${api}/api/approvals/${approval.id}`, { headers: otherTenant })).status()).toBe(404);
  expect((await request.get(`${api}/api/v1/resources/1`, { headers: otherTenant })).status()).toBe(404);
  const self = await create(admin);
  expect((await decide(self.id, admin)).status()).toBe(403);
  expect((await decide(approval.id, admin)).status()).toBe(200);
  const executions = `${api}/api/automation/executions?approval_request_id=${approval.id}`;
  await expect.poll(async () => {
    const rows = await (await request.get(executions, { headers: admin })).json();
    return rows[0]?.status;
  }, { timeout: 60_000 }).toBe("succeeded");
  const audit = async () => (await (await request.get(`${api}/api/audit-logs?event_type=automation.execution&page_size=100`, { headers: admin })).json()).items;
  expect((await audit()).some((item: { resource_id: string }) => item.resource_id === String(approval.id))).toBe(true);

  const counts = () => compose("exec", "-T", "postgres", "psql", "-U", "cloudops", "-d", "cloudops", "-tAc",
    "select (select count(*) from resources), (select count(*) from users)");
  const before = counts();
  compose("restart", "postgres", "redis", "api", "worker", "web");
  await expect.poll(async () => {
    try { return (await request.get(`${api}/health`)).status(); } catch { return 0; }
  }, { timeout: 60_000 }).toBe(200);
  expect(compose("exec", "-T", "api", "python", "-m", "app.simulation", "seed", "--seed", "42", "--if-empty"))
    .toContain("existing data was left unchanged");
  expect(counts()).toBe(before);
  expect((await (await request.get(executions, { headers: admin })).json())[0].status).toBe("succeeded");
  expect((await audit()).some((item: { resource_id: string }) => item.resource_id === String(approval.id))).toBe(true);
});

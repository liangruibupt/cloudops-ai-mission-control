import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const api = "http://127.0.0.1:31743";

function token(role: "admin" | "operator" | "viewer"): string {
  const tokens = JSON.parse(readFileSync(join(process.env.CLOUDOPS_E2E_DIR!, "tokens.json"), "utf8"));
  return tokens[role] as string;
}

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Demo token").fill(token("admin"));
  await page.getByLabel("Keep for this tab").check();
  await page.getByRole("button", { name: "Set token" }).click();
  await expect(page.getByText("Session active")).toBeVisible();
});

test("resource explorer searches, filters, and opens a resource", async ({ page }) => {
  await page.goto("/resources");
  await page.getByLabel("Search", { exact: true }).fill("synthetic-azure-1-0");
  await page.getByLabel("Provider").selectOption("azure");
  await page.getByLabel("Type", { exact: true }).fill("vm");
  const resource = page.getByRole("link", { name: "synthetic-azure-1-0", exact: true });
  await expect(resource).toBeVisible();
  await resource.click();
  await expect(page.getByRole("heading", { name: "synthetic-azure-1-0" })).toBeVisible();
  await expect(page.getByText("deallocated", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Recent activity" })).toBeVisible();
});

test("investigates the deallocated VM and displays its evidence", async ({ page }) => {
  await page.goto("/incidents/1");
  await expect(page.getByText("Synthetic: Azure VM unexpectedly deallocated at 04:30 UTC")).toBeVisible();
  await page.getByLabel("Investigation time (UTC)").fill("2025-01-01T04:30");
  await page.getByRole("button", { name: "Investigate", exact: true }).click();
  const timeline = page.getByRole("region", { name: "Timeline" });
  const evidence = page.getByRole("region", { name: "Evidence", exact: true });
  await expect(timeline.getByText(/deallocate/i).first()).toBeVisible();
  await expect(evidence.getByText(/deallocate/i).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Confidence: high" })).toBeVisible();
});

test("approval gates restart and records execution", async ({ page, request }) => {
  const operator = { Authorization: "Bearer " + token("operator") };
  const admin = { Authorization: "Bearer " + token("admin") };
  const created = await request.post(`${api}/api/approvals`, {
    headers: operator,
    data: { operation: "restart_vm", target_resource_id: 1, params: {} },
  });
  expect(created.status()).toBe(201);
  const approval = await created.json();
  const executions = `${api}/api/automation/executions?approval_request_id=${approval.id}`;
  expect(await (await request.get(executions, { headers: admin })).json()).toEqual([]);
  await page.goto("/approvals");
  await page.getByRole("button", { name: new RegExp(`Approval ${approval.id}: restart_vm`) }).click();
  await page.getByLabel("Decision comment").fill("Approved for simulated restart");
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect.poll(async () => (await (await request.get(executions, { headers: admin })).json()).length).toBe(1);
  const result = await (await request.get(executions, { headers: admin })).json();
  expect(result[0].status).toBe("succeeded");
  await page.goto("/automation");
  await expect(page.getByRole("heading", { name: `Execution ${result[0].id} · succeeded` })).toBeVisible();
  await page.goto("/audit-logs");
  await expect(page.getByText("automation.execution").first()).toBeVisible();
});

test("viewer cannot approve and another tenant's resource is hidden", async ({ page, request }) => {
  const operator = { Authorization: "Bearer " + token("operator") };
  const viewer = { Authorization: "Bearer " + token("viewer") };
  const created = await request.post(`${api}/api/approvals`, {
    headers: operator,
    data: { operation: "restart_vm", target_resource_id: 6, params: {} },
  });
  expect(created.status()).toBe(201);
  const approval = await created.json();
  const denied = await request.post(`${api}/api/approvals/${approval.id}/approve`, {
    headers: viewer, data: { comment: "Not permitted" },
  });
  expect(denied.status()).toBe(403);
  expect((await request.get(`${api}/api/v1/resources/101`, { headers: viewer })).status()).toBe(404);
  await page.getByLabel("Demo token").fill(token("viewer"));
  await page.getByLabel("Keep for this tab").check();
  await page.getByRole("button", { name: "Set token" }).click();
  await page.goto("/resources/101");
  await expect(page.getByRole("alert").getByText("Could not load resource (404)")).toBeVisible();
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByRole("alert").getByText("Could not load resource (404)")).toBeVisible();
});

import { expect, test } from "@playwright/test";

test("built web exposes demo authentication in Settings", async ({ page }) => {
  await page.goto("/settings");
  await expect(page.getByRole("region", { name: "Local-demo session" }).getByLabel("Demo token")).toBeVisible();
});

import { expect, test } from "@playwright/test";

import { configureBrowser, registerApi } from "../../support/browser-auth.js";

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a new user finds the connections tab and every platform is listed by kind", async ({
  page,
}) => {
  await registerApi(page);

  await page.goto("/settings/profile");
  await page
    .getByRole("navigation", { name: "Account settings" })
    .getByRole("link", { name: "Connections" })
    .click();

  await expect(page).toHaveURL(/\/settings\/connections$/);
  await expect(page.getByRole("heading", { name: "Connections", level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: "No accounts connected yet" })).toBeVisible();
  for (const kind of ["Video platforms", "Social networks", "Blogs and articles"]) {
    await expect(page.getByRole("heading", { name: kind, level: 2 })).toBeVisible();
  }
  for (const platform of [
    "YouTube",
    "TikTok",
    "Instagram",
    "Facebook Pages",
    "LinkedIn",
    "Threads",
    "X",
    "Blogger",
    "DEV Community",
    "Hashnode",
    "WordPress",
    "Ghost",
  ]) {
    await expect(page.getByRole("article", { name: platform, exact: true })).toBeVisible();
  }
});

test("platforms that are not switched on say Coming soon and cannot be connected", async ({
  page,
}) => {
  await registerApi(page);

  await page.goto("/settings/connections");

  const tiktok = page.getByRole("article", { name: "TikTok", exact: true });
  await expect(tiktok.getByText("Coming soon")).toBeVisible();
  await expect(tiktok.getByRole("button")).toHaveCount(0);
});

test("a failed connection returns to the page with a clear message that can be dismissed", async ({
  page,
}) => {
  await registerApi(page);

  await page.goto(
    "/settings/connections?result=failed&platform=instagram&code=instagram_professional_required",
  );

  const alert = page.getByRole("alert").filter({ hasText: "Instagram was not connected." });
  await expect(alert).toBeVisible();
  await expect(alert).toContainText("Only Instagram professional accounts can be connected.");

  await alert.getByRole("button", { name: "Dismiss message" }).click();

  await expect(page).toHaveURL(/\/settings\/connections$/);
  await expect(
    page.getByRole("alert").filter({ hasText: "Instagram was not connected." }),
  ).toHaveCount(0);
});

test("a denied connection says nothing was connected", async ({ page }) => {
  await registerApi(page);

  await page.goto("/settings/connections?result=denied&platform=tiktok");

  await expect(page.getByRole("status")).toContainText(
    "You chose not to give Motionile access to TikTok, so nothing was connected.",
  );
});

test("the data deletion page shows the confirmation code from a platform status link", async ({
  page,
}) => {
  await page.goto("/legal/data-deletion?code=mo_del_7Gk2-pQ9x");

  await expect(page.getByRole("heading", { name: "Data Deletion", level: 1 })).toBeVisible();
  const status = page.getByRole("region", { name: "Deletion request status" });
  await expect(status).toBeVisible();
  await expect(status.getByText("mo_del_7Gk2-pQ9x")).toBeVisible();
  await expect(page.getByRole("link", { name: "Settings → Connections" }).first()).toHaveAttribute(
    "href",
    "/settings/connections",
  );
});

test("the data deletion page without a code shows no status", async ({ page }) => {
  await page.goto("/legal/data-deletion");

  await expect(page.getByRole("heading", { name: "Checking a deletion request" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Deletion request status" })).toHaveCount(0);
});

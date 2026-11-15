import { expect, test } from "@playwright/test";

import { expectAccessible, settle, wcagViolations } from "../../support/accessibility.js";
import { configureBrowser } from "../../support/browser-auth.js";

interface CatalogPaths {
  items: { path: string }[];
}

const STATIC_PUBLIC_PAGES = [
  "/",
  "/pricing",
  "/explore",
  "/integrations/mcp",
  "/legal/terms",
  "/legal/privacy",
  "/legal/refund-policy",
  "/legal/data-deletion",
];

const AUTH_PAGES = [
  "/login",
  "/login/mfa",
  "/register",
  "/verify",
  "/forgot-password",
  "/reset-password",
];

const CATALOG_DEPTHS = { category: 2, subcategory: 3, topic: 4 } as const;

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

for (const path of [...STATIC_PUBLIC_PAGES, ...AUTH_PAGES]) {
  test(`${path} has no WCAG 2.2 AA violations`, async ({ page }) => {
    await expectAccessible(page, path);
  });
}

for (const [level, depth] of Object.entries(CATALOG_DEPTHS)) {
  test(`a catalog ${level} page has no WCAG 2.2 AA violations`, async ({ page, request }) => {
    const response = await request.get("/v1/catalog/paths");
    expect(response.status()).toBe(200);
    const catalog = (await response.json()) as CatalogPaths;
    const entry = catalog.items.find(
      (item) => item.path.split("/").filter(Boolean).length === depth,
    );
    expect(entry, `the seeded catalog has a ${level}`).toBeDefined();
    await expectAccessible(page, entry?.path ?? "/explore");
  });
}

test("the not-found page has no WCAG 2.2 AA violations", async ({ page }) => {
  const response = await page.goto("/this-page-does-not-exist");
  expect(response?.status()).toBe(404);
  await settle(page);
  expect(await wcagViolations(page)).toEqual([]);
});

test("the home page has no WCAG 2.2 AA violations on a phone-sized screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await expectAccessible(page, "/");
});

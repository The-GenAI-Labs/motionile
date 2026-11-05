import { expect, type Page, type Response, test } from "@playwright/test";

import { configureBrowser, registerApi } from "../../support/browser-auth.js";

declare global {
  interface Window {
    cspViolations?: string[];
  }
}

const NONCE_SOURCE = /^'nonce-[A-Za-z0-9+/]{22}=='$/;

function scriptSources(response: Response | null): string[] {
  const policy = response?.headers()["content-security-policy"] ?? "";
  return (
    policy
      .split(";")
      .map((directive) => directive.trim().split(/\s+/))
      .find(([name]) => name === "script-src")
      ?.slice(1) ?? []
  );
}

async function recordViolations(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.cspViolations = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      window.cspViolations?.push(`${event.effectiveDirective} ${event.blockedURI}`);
    });
  });
}

async function scriptViolations(page: Page): Promise<string[]> {
  const violations = await page.evaluate(() => window.cspViolations ?? []);
  return violations.filter((violation) => violation.startsWith("script-src"));
}

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("signed-in pages run under a fresh nonce policy without script violations", async ({
  page,
}) => {
  await recordViolations(page);
  await registerApi(page);

  const dashboard = await page.goto("/dashboard");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Browser user");
  const first = scriptSources(dashboard);

  expect(first).not.toContain("'unsafe-inline'");
  expect(first).not.toContain("'strict-dynamic'");
  expect(first.filter((source) => NONCE_SOURCE.test(source))).toHaveLength(1);
  expect(await scriptViolations(page)).toEqual([]);

  const security = await page.goto("/settings/security");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const second = scriptSources(security);

  expect(second.find((source) => NONCE_SOURCE.test(source))).not.toBe(
    first.find((source) => NONCE_SOURCE.test(source)),
  );
  expect(await scriptViolations(page)).toEqual([]);
});

test("public pages keep the static policy", async ({ page }) => {
  const pricing = await page.goto("/pricing");
  const sources = scriptSources(pricing);

  expect(sources).toContain("'unsafe-inline'");
  expect(sources.some((source) => source.startsWith("'nonce-"))).toBe(false);
});

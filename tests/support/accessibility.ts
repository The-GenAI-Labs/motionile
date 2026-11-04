import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export const WCAG_22_AA_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

const SETTLE_TIMEOUT_MS = 30000;

export interface ViolationSummary {
  rule: string;
  impact: string | null;
  help: string;
  targets: string[];
}

export async function settle(page: Page): Promise<void> {
  await expect(page.getByRole("main")).toBeVisible({ timeout: SETTLE_TIMEOUT_MS });
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible({
    timeout: SETTLE_TIMEOUT_MS,
  });
  await expect(page.getByRole("status", { name: /^Loading/ })).toHaveCount(0, {
    timeout: SETTLE_TIMEOUT_MS,
  });
}

export async function wcagViolations(page: Page): Promise<ViolationSummary[]> {
  const results = await new AxeBuilder({ page }).withTags(WCAG_22_AA_TAGS).analyze();
  return results.violations.map((violation) => ({
    rule: violation.id,
    impact: violation.impact ?? null,
    help: violation.help,
    targets: violation.nodes.map((node) => node.target.join(" ")),
  }));
}

export async function expectAccessible(page: Page, path: string): Promise<void> {
  const response = await page.goto(path);
  expect(response?.status(), `${path} responds`).toBeLessThan(400);
  await settle(page);
  expect(await wcagViolations(page), `${path} has no WCAG 2.2 A or AA violations`).toEqual([]);
}

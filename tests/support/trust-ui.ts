import { expect, type Locator, type Page } from "@playwright/test";

import type { Platform } from "./publishing.js";
import { targetSection } from "./publishing-ui.js";

export const DEVTO_LOCK_REASON =
  "DEV requires articles created with AI to say so, so the disclosure line cannot be removed.";
export const ARTICLE_LINE_LABEL = "Add a made with AI line to the article";
export const PLATFORM_LABEL = "Label as made with AI";

export function disclosureGroup(page: Page, platform: Platform): Locator {
  return targetSection(page, platform).getByRole("group", { name: "AI disclosure", exact: true });
}

export function disclosureSwitch(page: Page, platform: Platform, label: string): Locator {
  return disclosureGroup(page, platform).getByRole("switch", { name: label });
}

export function heldPanel(page: Page): Locator {
  return page.getByRole("region", { name: "Waiting for a safety review" });
}

export function madeWithAiPanel(page: Page): Locator {
  return page.getByRole("region", { name: "Made with AI" });
}

export async function resolveReviewInAdmin(
  page: Page,
  reviewId: string,
  outcome: "Approve" | "Reject",
  notes: string,
): Promise<void> {
  await page.goto(`/admin/safety/reviews/${reviewId}`);
  await page.getByRole("button", { name: outcome, exact: true }).click();
  const dialog = page.getByRole("alertdialog", { name: `${outcome} this content?` });
  await dialog.getByLabel("Notes (optional)", { exact: true }).fill(notes);
  await dialog.getByRole("button", { name: outcome, exact: true }).click();
  await expect(dialog).toBeHidden({ timeout: 30000 });
  await expect(
    page.getByText(
      new RegExp(`^This review was ${outcome === "Approve" ? "approved" : "rejected"}`),
    ),
  ).toBeVisible({ timeout: 30000 });
}

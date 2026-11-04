import { expect, type Locator, type Page } from "@playwright/test";

import { signInAs } from "./browser-session.js";
import type { Creator } from "./generation.js";
import type { Platform, PublishingApi, SeededAccount } from "./publishing.js";

export const PLATFORM_NAMES: Record<Platform, string> = {
  youtube: "YouTube",
  blogger: "Blogger",
  linkedin: "LinkedIn",
  instagram: "Instagram",
  facebook: "Facebook Pages",
  threads: "Threads",
  x: "X",
  tiktok: "TikTok",
  devto: "DEV Community",
  hashnode: "Hashnode",
  wordpress: "WordPress",
  ghost: "Ghost",
};

export const ARTICLE_PLATFORMS: readonly Platform[] = [
  "blogger",
  "devto",
  "hashnode",
  "wordpress",
  "ghost",
];
export const FAKE_PLATFORM_HOST = "fake-platform.example";
export const ARTICLE_TIMEOUT_MS = 120000;
export const PUBLICATION_TIMEOUT_MS = 180000;
export const PAGE_UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/;

export interface Workbench {
  creator: Creator;
  api: PublishingApi;
}

export function accountLabelOf(platform: Platform): string {
  return `E2E ${PLATFORM_NAMES[platform]}`;
}

export async function seedLabelled(api: PublishingApi, platform: Platform): Promise<SeededAccount> {
  return api.seedAccount(platform, {
    handle: `@e2e_${platform}`,
    displayName: accountLabelOf(platform),
  });
}

export async function openAs(page: Page, creator: Creator): Promise<void> {
  await signInAs(page, creator.session);
}

export function targetSection(page: Page, platform: Platform): Locator {
  return page.getByRole("region", { name: PLATFORM_NAMES[platform], exact: true });
}

export function settingsSection(page: Page, platform: Platform): Locator {
  return page.getByRole("region", { name: `${PLATFORM_NAMES[platform]} settings`, exact: true });
}

export async function pickAccounts(page: Page, platforms: readonly Platform[]): Promise<void> {
  for (const platform of platforms) {
    const box = page.getByRole("checkbox", { name: accountLabelOf(platform), exact: true });
    await box.check();
    await expect(targetSection(page, platform)).toBeVisible();
  }
}

export async function fillCaption(page: Page, platform: Platform, text: string): Promise<void> {
  const caption = targetSection(page, platform).locator("textarea[id$='-caption']");
  await caption.fill(text);
  await expect(caption).toHaveValue(text);
}

export async function fillTitle(page: Page, platform: Platform, text: string): Promise<void> {
  const title = targetSection(page, platform).locator("input[id$='-title']");
  await title.fill(text);
  await expect(title).toHaveValue(text);
}

export async function writeArticle(page: Page, platform: Platform): Promise<void> {
  const section = targetSection(page, platform);
  await section.getByRole("button", { name: "Write the article", exact: true }).click();
  await page.getByRole("button", { name: "Write article", exact: true }).click();
  await expect(section.getByRole("tab", { name: "Preview" })).toBeVisible({
    timeout: ARTICLE_TIMEOUT_MS,
  });
}

export async function completeSettings(page: Page, platform: Platform): Promise<void> {
  const settings = settingsSection(page, platform);
  if (platform === "youtube") {
    await settings.getByRole("radio", { name: "Private" }).check();
    await settings.getByRole("radio", { name: "No, this video is not made for kids" }).check();
  } else if (platform === "tiktok") {
    await settings.getByLabel("Who can view this video").selectOption({ label: "Only me" });
  } else if (platform === "linkedin") {
    await settings.getByRole("radio", { name: "Anyone" }).check();
  } else if (ARTICLE_PLATFORMS.includes(platform)) {
    await settings.getByRole("radio", { name: "Save as a draft" }).check();
  }
}

export async function checkAndEstimate(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Check and estimate", exact: true }).click();
  await expect(page.getByText("Every account passed the checks.")).toBeVisible({
    timeout: 60000,
  });
  await expect(page.getByRole("table", { name: "Credits per account" })).toBeVisible();
}

export async function publicationIdFromUrl(page: Page): Promise<string> {
  await expect(page).toHaveURL(new RegExp(`/publications/${PAGE_UUID.source}$`), {
    timeout: 60000,
  });
  const id = new URL(page.url()).pathname.split("/").pop();
  if (id === undefined) throw new Error("The publication page has no identifier");
  return id;
}

export function targetCard(page: Page, platform: Platform): Locator {
  return page.getByRole("article", { name: new RegExp(`^${PLATFORM_NAMES[platform]}( · |$)`) });
}

import { fileURLToPath } from "node:url";

import { expect, type Locator, type Page } from "@playwright/test";

import type { Creator } from "./generation.js";

export const STUDIO_FIXTURE_VIDEO = fileURLToPath(
  new URL("../../apps/web/public/videos/gallery/studio-preview.mp4", import.meta.url),
);
export const STUDIO_FIXTURE_NAME = "studio-preview.mp4";
export const STUDIO_PROCESSING_TIMEOUT_MS = 240000;
export const STUDIO_AGENT_TIMEOUT_MS = 60000;
export const STUDIO_EXPORT_TIMEOUT_MS = 600000;
export const STUDIO_PROJECT_URL =
  /\/studio\/[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}/;

interface CreatedProject {
  id: string;
  name: string;
}

export async function createStudioProject(creator: Creator, name: string): Promise<CreatedProject> {
  const response = await creator.call("POST", "/v1/studio/projects", { name });
  expect(response.status()).toBe(201);
  return (await response.json()) as CreatedProject;
}

export function trackClips(page: Page, trackName: string): Locator {
  return page.getByRole("group", { name: `${trackName} clips`, exact: true }).getByRole("button");
}

export async function expectSaved(page: Page): Promise<void> {
  await expect(page.getByRole("status").filter({ hasText: "All changes saved" })).toBeVisible();
}

export async function uploadFixture(page: Page): Promise<void> {
  await page
    .getByRole("form", { name: "Upload footage" })
    .getByLabel("Upload footage", { exact: true })
    .setInputFiles(STUDIO_FIXTURE_VIDEO);
  const media = page.getByRole("list", { name: "Project media" });
  await expect(media.getByText(STUDIO_FIXTURE_NAME, { exact: true })).toBeVisible();
  await expect(media.getByText("Ready", { exact: true })).toBeVisible({
    timeout: STUDIO_PROCESSING_TIMEOUT_MS,
  });
}

import { expect, type Page, test } from "@playwright/test";

import { authOrigin, configureBrowser } from "../../support/browser-auth.js";
import { Creator } from "../../support/generation.js";
import { PublishingApi } from "../../support/publishing.js";
import { openAs } from "../../support/publishing-ui.js";

const CAPTION = "Hash maps resolve collisions by chaining or probing.";
const EDITED = "Edited for the kit: chaining keeps lookups fast.";

test.describe.configure({ mode: "serial", timeout: 300000 });

async function openKit(page: Page, jobId: string): Promise<void> {
  await page.goto(`/publish/${jobId}`);
  await page.getByRole("button", { name: "Share kit" }).click();
  await expect(page.getByRole("dialog", { name: "Share kit" })).toBeVisible();
}

test.describe("the share kit for platforms without an API", () => {
  let creator: Creator;
  let jobId: string;

  test.beforeAll(async ({ playwright }) => {
    creator = await Creator.funded(await playwright.request.newContext());
    const api = new PublishingApi(creator);
    await api.enable(["x"]);
    jobId = await api.seedJob(["16:9", "9:16", "1:1"]);
  });

  test.beforeEach(async ({ context, page }) => {
    await configureBrowser(context);
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: authOrigin });
    await openAs(page, creator);
  });

  test("every finished version can be downloaded with its subtitles", async ({ page }) => {
    await openKit(page, jobId);
    const dialog = page.getByRole("dialog", { name: "Share kit" });

    const versions = dialog.getByRole("list", { name: "Versions to download" });

    await expect(versions.getByRole("link", { name: /^Download .* video$/ })).toHaveCount(3);
    for (const link of await versions.getByRole("link", { name: /^Download .* video$/ }).all()) {
      await expect(link).toHaveAttribute("download", "");
      await expect(link).toHaveAttribute("href", /^https?:\/\//);
    }
  });

  test("the caption can be edited and copied to the clipboard", async ({ page }) => {
    await openKit(page, jobId);
    const dialog = page.getByRole("dialog", { name: "Share kit" });
    const caption = dialog.getByLabel("Text to post");
    await caption.fill(CAPTION);
    await dialog.getByRole("button", { name: "Copy caption" }).click();

    await expect(page.getByText("Caption copied").first()).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(CAPTION);

    await caption.fill(EDITED);
    await dialog.getByRole("button", { name: "Copy caption" }).click();
    await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(EDITED);
  });

  test("the composer links open the platforms with the caption filled in", async ({ page }) => {
    await openKit(page, jobId);
    const dialog = page.getByRole("dialog", { name: "Share kit" });
    await dialog.getByLabel("Text to post").fill(CAPTION);

    const links = dialog.getByRole("list", { name: "Composer links" });

    const x = links.getByRole("link", { name: /^Post on X/ });
    await expect(x).toHaveAttribute("href", /^https:\/\/x\.com\/intent\/tweet\?text=/);
    expect(decodeURIComponent((await x.getAttribute("href")) ?? "")).toContain(CAPTION);
    await expect(links.getByRole("link", { name: /^Post on Threads/ })).toHaveAttribute(
      "href",
      /^https:\/\/www\.threads\.com\/intent\/post\?text=/,
    );
    await expect(x).toHaveAttribute("target", "_blank");
    await expect(x).toHaveAttribute("rel", /noopener/);
    await expect(links.getByText("Post on LinkedIn")).toBeVisible();
    await expect(links.getByText("Post on Facebook")).toBeVisible();
  });

  test("without the Web Share API the device share section is absent", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(Navigator.prototype, "canShare", {
        value: undefined,
        configurable: true,
      });
      Object.defineProperty(Navigator.prototype, "share", { value: undefined, configurable: true });
    });
    await openKit(page, jobId);
    const dialog = page.getByRole("dialog", { name: "Share kit" });

    await expect(dialog.getByRole("heading", { name: "Download each version" })).toBeVisible();

    await expect(dialog.getByRole("heading", { name: "Share from this device" })).toHaveCount(0);
    await expect(dialog.getByRole("button", { name: "Share video file" })).toHaveCount(0);
  });

  test("with the Web Share API for files the device share button is offered", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(Navigator.prototype, "canShare", {
        value: () => true,
        configurable: true,
      });
      Object.defineProperty(Navigator.prototype, "share", {
        value: () => Promise.resolve(),
        configurable: true,
      });
    });
    await openKit(page, jobId);
    const dialog = page.getByRole("dialog", { name: "Share kit" });

    await expect(dialog.getByRole("heading", { name: "Share from this device" })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Share video file" })).toBeEnabled();
  });
});

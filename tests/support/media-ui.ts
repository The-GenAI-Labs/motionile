import { expect, type Locator, type Page } from "@playwright/test";

import { PEXELS_ATTRIBUTION, PIXABAY_ATTRIBUTION } from "./scene-media.js";

export interface MediaCardAddress {
  scene: number;
  role: string;
  number: number;
}

export function storyboardEditor(page: Page): Locator {
  return page.getByRole("form", { name: "Storyboard editor" });
}

export function mediaCard(scope: Locator, address: MediaCardAddress): Locator {
  return scope
    .getByRole("region", { name: `Images for scene ${String(address.scene)}` })
    .getByRole("listitem", {
      name: `${address.role} ${String(address.number)} for scene ${String(address.scene)}`,
    });
}

function suffixOf(address: MediaCardAddress): string {
  return `for scene ${String(address.scene)}, ${address.role.toLowerCase()} ${String(address.number)}`;
}

export async function chooseStockPhoto(
  page: Page,
  scope: Locator,
  address: MediaCardAddress,
  query: string,
): Promise<string> {
  await mediaCard(scope, address)
    .getByRole("button", { name: `Choose stock media ${suffixOf(address)}` })
    .click();
  const dialog = page.getByRole("dialog", {
    name: `Choose a stock photo for scene ${String(address.scene)}`,
  });
  await dialog.getByLabel("Search stock media", { exact: true }).fill(query);
  await dialog.getByRole("button", { name: "Search", exact: true }).click();
  const results = dialog.getByRole("list", { name: "Stock results" });
  await expect(results.getByRole("listitem").first()).toBeVisible({ timeout: 60000 });
  await expect(dialog.getByRole("link", { name: PIXABAY_ATTRIBUTION })).toHaveAttribute(
    "href",
    /^https:\/\/pixabay\.com\/?$/,
  );
  await expect(dialog.getByRole("link", { name: PEXELS_ATTRIBUTION })).toHaveAttribute(
    "href",
    /^https:\/\/www\.pexels\.com\/?$/,
  );
  const first = results.getByRole("listitem").first();
  const attribution = (
    await first
      .getByRole("paragraph")
      .filter({ hasText: / (from Pixabay|on Pexels)$/ })
      .innerText()
  ).trim();
  await first.getByRole("button", { name: /^Use this photo by / }).click();
  await expect(dialog).toBeHidden({ timeout: 60000 });
  return attribution;
}

export async function uploadSceneImageInDialog(
  page: Page,
  scope: Locator,
  address: MediaCardAddress,
  image: Buffer,
): Promise<void> {
  await mediaCard(scope, address)
    .getByRole("button", { name: `Upload your own ${suffixOf(address)}` })
    .click();
  const dialog = page.getByRole("dialog", {
    name: `Upload an image for scene ${String(address.scene)}`,
  });
  await dialog
    .getByLabel("Image file", { exact: true })
    .setInputFiles({ name: "scene.png", mimeType: "image/png", buffer: image });
  await dialog.getByRole("button", { name: "Upload image", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText(
    "Confirm that you have the rights to use this image.",
  );
  await dialog.getByRole("checkbox", { name: /^I own this image or have permission/ }).check();
  await dialog.getByRole("button", { name: "Upload image", exact: true }).click();
  await expect(dialog).toBeHidden({ timeout: 60000 });
}

export function mediaCreditsSection(page: Page): Locator {
  return page.getByRole("region", { name: "Media credits" });
}

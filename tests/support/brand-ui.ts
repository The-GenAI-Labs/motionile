import { expect, type Locator, type Page } from "@playwright/test";

import type { BrandPalette } from "./brand.js";
import { chooseCardRadio } from "./formats-ui.js";

export const brandEditUrl =
  /\/brand\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

const ROLE_LABELS: Record<keyof BrandPalette, string> = {
  background: "Background colour",
  surface: "Surface colour",
  text: "Text colour",
  mutedText: "Muted text colour",
  accent: "Accent colour",
  secondary: "Secondary colour",
};

export function brandForm(page: Page, name: string): Locator {
  return page.getByRole("form", { name });
}

export function brandIdOf(page: Page): string {
  const id = new URL(page.url()).pathname.split("/").pop();
  if (id === undefined || id === "") throw new Error(`${page.url()} is not a brand profile page`);
  return id;
}

export async function fillPalette(form: Locator, palette: BrandPalette): Promise<void> {
  for (const [role, label] of Object.entries(ROLE_LABELS) as [keyof BrandPalette, string][]) {
    const field = form.getByLabel(label, { exact: true });
    await field.fill(palette[role]);
    await expect(field).toHaveValue(palette[role]);
  }
}

export async function chooseFont(form: Locator, legend: string, family: string): Promise<void> {
  const font = form
    .getByRole("group", { name: legend, exact: true })
    .getByRole("radio", { name: new RegExp(`^${family}\\b`) });
  await chooseCardRadio(font);
}

export async function createProfileInEditor(
  page: Page,
  name: string,
  palette: BrandPalette,
  fonts: { heading: string; body: string },
): Promise<string> {
  await page.goto("/brand/new");
  const form = brandForm(page, "New brand profile");
  await form.getByLabel("Profile name", { exact: true }).fill(name);
  await fillPalette(form, palette);
  await chooseFont(form, "Heading font", fonts.heading);
  await chooseFont(form, "Body font", fonts.body);
  await form.getByRole("button", { name: "Create profile", exact: true }).click();
  await expect(page).toHaveURL(brandEditUrl, { timeout: 60000 });
  return brandIdOf(page);
}

export async function uploadLogoInEditor(form: Locator, logo: Buffer): Promise<void> {
  await form.getByLabel("Logo file", { exact: true }).setInputFiles({
    name: "logo.png",
    mimeType: "image/png",
    buffer: logo,
  });
  await form.getByRole("button", { name: "Upload logo", exact: true }).click();
  await expect(form.getByRole("button", { name: "Replace logo", exact: true })).toBeVisible({
    timeout: 60000,
  });
}

export async function switchOn(form: Locator, label: string): Promise<void> {
  const toggle = form.getByRole("switch", { name: label, exact: true });
  await expect(toggle).toBeEnabled();
  if ((await toggle.getAttribute("aria-checked")) !== "true") await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "true");
}

export async function saveProfile(form: Locator): Promise<void> {
  await form.getByRole("button", { name: "Save changes", exact: true }).click();
  await expect(form.getByRole("status").filter({ hasText: "Brand profile saved." })).toBeAttached({
    timeout: 60000,
  });
}

import { expect, type Locator, type Page } from "@playwright/test";

export interface ProductFieldsInput {
  productName: string;
  ctaText: string;
  keyFeatures?: readonly string[];
  offer?: string;
}

export async function chooseCardRadio(radio: Locator): Promise<void> {
  await radio.focus();
  await radio.press("Space");
  await expect(radio).toBeChecked();
}

export function createForm(page: Page): Locator {
  return page.getByRole("form", { name: "Create a video" });
}

export async function chooseVideoType(form: Locator, title: string): Promise<void> {
  const type = form
    .getByRole("group", { name: "Video type", exact: true })
    .getByRole("radio", { name: new RegExp(`^${title}\\b`) });
  await chooseCardRadio(type);
}

export async function fillProductFields(form: Locator, fields: ProductFieldsInput): Promise<void> {
  await form.getByLabel("Product name", { exact: true }).fill(fields.productName);
  await form.getByLabel("Call to action", { exact: true }).fill(fields.ctaText);
  if (fields.keyFeatures !== undefined) {
    await form.getByLabel(/^Key features/).fill(fields.keyFeatures.join("\n"));
  }
  if (fields.offer !== undefined) {
    await form.getByLabel("Offer (optional)", { exact: true }).fill(fields.offer);
  }
}

export async function chooseSuggestedLength(form: Locator, seconds: number): Promise<void> {
  const length = form
    .getByRole("group", { name: "Suggested lengths for this video type" })
    .getByRole("button", { name: `${String(seconds)} s`, exact: true });
  await length.click();
  await expect(length).toHaveAttribute("aria-pressed", "true");
}

export async function chooseBrandProfile(form: Locator, name: string): Promise<void> {
  const select = form.getByLabel("Brand profile", { exact: true });
  await select.selectOption({ label: name });
}

export async function chooseImagesOption(form: Locator, label: string): Promise<void> {
  const option = form
    .getByRole("group", { name: "Images in scenes", exact: true })
    .getByRole("radio", { name: new RegExp(`^${label}\\b`) });
  await chooseCardRadio(option);
}

export function claimsSection(page: Page): Locator {
  return page.getByRole("region", { name: "Claims and their sources" });
}

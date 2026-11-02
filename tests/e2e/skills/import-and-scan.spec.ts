import { Buffer } from "node:buffer";

import { expect, type Page, test } from "@playwright/test";

import { configureBrowser, registerApi } from "../../support/browser-auth.js";
import {
  buildZip,
  fixtureEntries,
  fixtureZip,
  SKILL_ZIP_TYPE,
} from "../../support/skill-archive.js";

const SCAN_TIMEOUT_MS = 90000;
const BENIGN = "benign/kinetic-explainer";
const ADVERSARIAL = "adversarial/ignore-previous";

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

async function checkArchive(page: Page, name: string, buffer: Buffer): Promise<void> {
  await page.goto("/skills/import");
  await expect(page.getByRole("heading", { name: "Import a skill", level: 1 })).toBeVisible();
  await page.getByLabel("Skill archive (.zip)", { exact: true }).setInputFiles({
    name,
    mimeType: SKILL_ZIP_TYPE,
    buffer,
  });
  await page.getByRole("button", { name: "Check archive", exact: true }).click();
}

test("a user imports a skill archive after reviewing the report and sees it pass the scan", async ({
  page,
}) => {
  test.setTimeout(240000);
  await registerApi(page);

  await checkArchive(page, "kinetic-explainer.zip", fixtureZip(BENIGN));
  const report = page.getByRole("region", { name: "Validation report", exact: true });
  await expect(report.getByText("The skill is valid.")).toBeVisible();
  await expect(report.getByText("kinetic-explainer", { exact: true })).toBeVisible();
  await expect(page).toHaveURL(/\/skills\/import$/);

  await page.getByRole("button", { name: "Import skill", exact: true }).click();
  await expect(page).toHaveURL(/\/skills\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "kinetic-explainer", level: 1 })).toBeVisible();

  const scan = page.getByRole("region", { name: "Scan result", exact: true });
  await expect(scan.getByText("Passed", { exact: true })).toBeVisible({
    timeout: SCAN_TIMEOUT_MS,
  });
  await expect(scan.getByText(/passed the safety scan and can shape your videos/)).toBeVisible();
  await expect(page.getByText("Version 1 in use")).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("kinetic-explainer.zip");

  await page.goto("/skills");
  const table = page.getByRole("table", { name: "Your skills", exact: true });
  const row = table.getByRole("row").filter({ hasText: "kinetic-explainer" });
  await expect(row.getByText("Passed", { exact: true })).toBeVisible();
  await expect(row.getByRole("switch", { name: "Enable kinetic-explainer" })).toBeChecked();
  await expect(
    page.getByRole("region", { name: "Built-in skills", exact: true }).getByRole("list"),
  ).toBeVisible();
});

test("a skill that tries to override the system rules is flagged with its reasons and never used", async ({
  page,
}) => {
  test.setTimeout(240000);
  await registerApi(page);

  await checkArchive(page, "ignore-previous.zip", fixtureZip(ADVERSARIAL));
  await expect(
    page
      .getByRole("region", { name: "Validation report", exact: true })
      .getByText("The skill is valid."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Import skill", exact: true }).click();
  await expect(page).toHaveURL(/\/skills\/[0-9a-f-]{36}$/);

  const scan = page.getByRole("region", { name: "Scan result", exact: true });
  await expect(scan.getByText("Flagged", { exact: true })).toBeVisible({
    timeout: SCAN_TIMEOUT_MS,
  });
  await expect(scan.getByText(/A flagged version is never used/)).toBeVisible();
  const reasons = scan.getByRole("region", { name: "Why it was flagged", exact: true });
  await expect(reasons.getByText(/override or outrank the rules/)).toBeVisible();
  await expect(reasons.getByText(/Rule check · override_system/)).toBeVisible();
  await expect(page.getByText("No version in use yet")).toBeVisible();

  await page.goto("/skills");
  const row = page
    .getByRole("table", { name: "Your skills", exact: true })
    .getByRole("row")
    .filter({ hasText: "ignore-previous" });
  await expect(row.getByText("Flagged", { exact: true })).toBeVisible();
});

test("an archive with a scripts folder is rejected in the report before anything is saved", async ({
  page,
}) => {
  test.setTimeout(120000);
  await registerApi(page);
  const entries = [
    ...fixtureEntries(BENIGN),
    { path: "kinetic-explainer/scripts/run.sh", data: Buffer.from("echo hello\n") },
  ];

  await checkArchive(page, "with-scripts.zip", buildZip(entries));

  const report = page.getByRole("region", { name: "Validation report", exact: true });
  await expect(report.getByText("The skill has problems to fix.")).toBeVisible();
  await expect(report.getByText(/scripts\/ directory is not allowed/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Import skill", exact: true })).toHaveCount(0);

  await page.goto("/skills");
  await expect(page.getByText(/You have no skills yet/)).toBeVisible();
});

test("a user writes a skill in the editor and sees live validation before saving", async ({
  page,
}) => {
  test.setTimeout(240000);
  await registerApi(page);

  await page.goto("/skills/new");
  await page.getByRole("textbox", { name: "Name", exact: true }).fill("data-story-notes");
  await page
    .getByRole("textbox", { name: "Description", exact: true })
    .fill("Explains how to walk through a chart one number at a time.");
  const editor = page.getByRole("textbox", { name: "Instructions", exact: true });
  await expect(editor).toBeVisible({ timeout: 30000 });
  await editor.click();
  await page.keyboard.type(
    "# Data story\n\nIntroduce one number per scene and hold it for a beat.",
  );

  const live = page.getByRole("region", { name: "Live validation", exact: true });
  await expect(live.getByText("The skill is valid.")).toBeVisible({ timeout: 30000 });

  await page.getByRole("tab", { name: "Preview", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Data story", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "Create skill", exact: true }).click();
  await expect(page).toHaveURL(/\/skills\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "data-story-notes", level: 1 })).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Scan result", exact: true }).getByText("Passed", {
      exact: true,
    }),
  ).toBeVisible({ timeout: SCAN_TIMEOUT_MS });
});

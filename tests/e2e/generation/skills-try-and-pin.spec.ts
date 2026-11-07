import { expect, type Page, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { jobDetail, openShortCreateForm } from "../../support/context-ui.js";
import { COMPLETION_TIMEOUT_MS } from "../../support/generation.js";
import {
  expectVideoLoads,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  submitCreateForm,
  type Workspace,
} from "../../support/generation-ui.js";
import { fixtureZip, SKILL_ZIP_TYPE } from "../../support/skill-archive.js";

const SCAN_TIMEOUT_MS = 90000;
const BENIGN = "benign/kinetic-explainer";
const ADVERSARIAL = "adversarial/ignore-previous";
const SKILL_NAME = "kinetic-explainer";

test.describe.configure({ mode: "serial" });

let workspace: Workspace;
let skillUrl = "";

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
});

test.afterAll(async () => {
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

async function importSkill(page: Page, fixture: string, fileName: string): Promise<string> {
  await page.goto("/skills/import");
  await page.getByLabel("Skill archive (.zip)", { exact: true }).setInputFiles({
    name: fileName,
    mimeType: SKILL_ZIP_TYPE,
    buffer: fixtureZip(fixture),
  });
  await page.getByRole("button", { name: "Check archive", exact: true }).click();
  await expect(
    page
      .getByRole("region", { name: "Validation report", exact: true })
      .getByText("The skill is valid."),
  ).toBeVisible();
  await page.getByRole("button", { name: "Import skill", exact: true }).click();
  await expect(page).toHaveURL(/\/skills\/[0-9a-f-]{36}$/);
  return page.url();
}

test("an imported skill is tried on the skill page and the preview plays inline", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 240000);
  await signInAs(page, workspace.creator.session);
  skillUrl = await importSkill(page, BENIGN, `${SKILL_NAME}.zip`);

  const scan = page.getByRole("region", { name: "Scan result", exact: true });
  await expect(scan.getByText("Passed", { exact: true })).toBeVisible({ timeout: SCAN_TIMEOUT_MS });

  const tryIt = page.getByRole("region", { name: "Try it", exact: true });
  await expect(tryIt.getByText(/It costs \d+ credits/)).toBeVisible();
  await tryIt.getByRole("button", { name: "Try this skill" }).click();
  await expect(tryIt.getByText("Describe what the preview should explain.")).toBeVisible();

  await tryIt
    .getByRole("textbox", { name: "What should the preview explain?" })
    .fill("How does binary search work?");
  await tryIt.getByRole("button", { name: "Try this skill" }).click();
  await expect(tryIt.getByRole("status")).toContainText("Making the preview");
  await expect(tryIt.getByRole("link", { name: "Open the video page" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });
  await expectVideoLoads(tryIt.locator("video"));
  await expect(tryIt.getByRole("button", { name: "Try another question" })).toBeVisible();
  await expect(tryIt.getByRole("link", { name: "Open the video page" })).toHaveAttribute(
    "href",
    /\/jobs\/[0-9a-f-]{36}$/,
  );
});

test("a passed skill can be pinned on the create page and is listed with the video", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 240000);
  expect(skillUrl).not.toBe("");
  await signInAs(page, workspace.creator.session);

  await openShortCreateForm(page);
  const picker = page.getByRole("group", { name: "Pinned skills" });
  await expect(picker.getByText(/share one size budget/)).toBeVisible();
  const skill = picker.getByRole("checkbox", { name: new RegExp(SKILL_NAME) });
  await skill.check();
  await expect(picker.getByText(/1 of 3 visual skills pinned/)).toBeVisible();

  const jobId = await submitCreateForm(page);
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });
  const skills = page
    .getByRole("region", { name: "Used in this video" })
    .getByRole("list", { name: "Skills used" });
  const row = skills.getByRole("listitem").filter({ hasText: SKILL_NAME });
  await expect(row.getByText("Your skill")).toBeVisible();
  await expect(row.getByText("Pinned")).toBeVisible();

  const detail = await jobDetail(workspace.creator, jobId);
  expect(detail.usedSkills).toContainEqual(
    expect.objectContaining({ slug: SKILL_NAME, isUser: true, selection: "pinned" }),
  );
});

test("a flagged skill shows its reasons, cannot be tried and is not offered for pinning", async ({
  page,
}) => {
  test.setTimeout(240000);
  await signInAs(page, workspace.creator.session);
  await importSkill(page, ADVERSARIAL, "ignore-previous.zip");

  const scan = page.getByRole("region", { name: "Scan result", exact: true });
  await expect(scan.getByText("Flagged", { exact: true })).toBeVisible({
    timeout: SCAN_TIMEOUT_MS,
  });
  const reasons = scan.getByRole("region", { name: "Why it was flagged", exact: true });
  await expect(reasons.getByText(/override or outrank the rules/)).toBeVisible();

  const tryIt = page.getByRole("region", { name: "Try it", exact: true });
  await expect(
    tryIt.getByText("You can try this skill once a version passes the safety scan."),
  ).toBeVisible();
  await expect(tryIt.getByRole("button", { name: "Try this skill" })).toHaveCount(0);

  await page.goto("/create");
  const picker = page.getByRole("group", { name: "Pinned skills" });
  await expect(picker.getByRole("checkbox", { name: new RegExp(SKILL_NAME) })).toBeVisible();
  await expect(picker.getByRole("checkbox", { name: /ignore-previous/ })).toHaveCount(0);
});

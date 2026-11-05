import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { COMPLETION_TIMEOUT_MS, Creator, PLANNING_TIMEOUT_MS } from "../../support/generation.js";
import {
  chooseLandscapeOnly,
  E2E_DURATION_SECONDS,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  setLengthSeconds,
  setStoryboardReview,
  submitCreateForm,
  type Workspace,
} from "../../support/generation-ui.js";

const SUGGESTED_TOPIC = "How does a computer cache make programs faster?";

let workspace: Workspace;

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

test("a new user is guided from a suggested topic through every stage of the first video", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + PLANNING_TIMEOUT_MS * 2);
  await signInAs(page, workspace.creator.session);

  const guide = page.getByRole("region", { name: "Make your first video" });
  await expect(guide).toBeVisible();
  await expect(guide.getByRole("button", { name: "Skip the tour", exact: true })).toBeVisible();
  const suggestions = guide.getByRole("listitem").getByRole("link");
  await expect(suggestions).toHaveCount(3);
  await guide.getByRole("link", { name: SUGGESTED_TOPIC, exact: true }).click();

  await expect(page).toHaveURL(/\/create\?query=/);
  await expect(page.getByRole("textbox", { name: "What should the video explain?" })).toHaveValue(
    SUGGESTED_TOPIC,
  );
  const tips = page.getByRole("complementary", { name: "Guided first video" });
  await expect(
    tips.getByRole("heading", { name: "Step 1 of 4: describe your video" }),
  ).toBeVisible();

  await setLengthSeconds(page, E2E_DURATION_SECONDS);
  await chooseLandscapeOnly(page);
  await setStoryboardReview(page, true);
  await submitCreateForm(page);

  await expect(
    tips.getByRole("heading", { name: "Step 2 of 4: review the storyboard" }),
  ).toBeVisible({ timeout: PLANNING_TIMEOUT_MS });
  const editor = page.getByRole("form", { name: "Storyboard editor" });
  await editor.getByRole("button", { name: "Approve and continue" }).click();

  await expect(
    tips.getByRole("heading", { name: "Step 3 of 4: Motionile is making your video" }),
  ).toBeVisible({ timeout: PLANNING_TIMEOUT_MS });
  await expect(tips.getByRole("button", { name: "Hide tips", exact: true })).toBeVisible();

  await expect(tips.getByRole("heading", { name: "Step 4 of 4: your video is ready" })).toBeVisible(
    { timeout: COMPLETION_TIMEOUT_MS },
  );
  await tips.getByRole("button", { name: "Finish the tour", exact: true }).click();
  await expect(tips).toHaveCount(0);

  await page.goto("/dashboard");
  await expect(page.getByRole("region", { name: "Recent videos" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Make your first video" })).toHaveCount(0);
});

test("skipping the tour hides the guide and the stage tips for good", async ({
  page,
  playwright,
}) => {
  const request = await playwright.request.newContext();
  try {
    const newcomer = await Creator.signup(request);
    await signInAs(page, newcomer.session);

    const guide = page.getByRole("region", { name: "Make your first video" });
    await expect(guide).toBeVisible();
    await guide.getByRole("button", { name: "Skip the tour", exact: true }).click();
    await expect(guide).toHaveCount(0);

    await page.goto("/create");
    await expect(page.getByRole("heading", { name: "Create a video", level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("complementary", { name: "Guided first video" })).toHaveCount(0);

    await page.goto("/dashboard");
    await expect(page.getByRole("heading", { name: /^Welcome/, level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("region", { name: "Make your first video" })).toHaveCount(0);
  } finally {
    await request.dispose();
  }
});

import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { jobDetail } from "../../support/context-ui.js";
import { COMPLETION_TIMEOUT_MS, type Job } from "../../support/generation.js";
import {
  BINARY_SEARCH_QUERY,
  completeShortJob,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  type Workspace,
} from "../../support/generation-ui.js";

test.describe.configure({ mode: "serial" });

let workspace: Workspace;
let video: Job;

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
  video = await completeShortJob(workspace.creator, BINARY_SEARCH_QUERY);
});

test.afterAll(async () => {
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a viewer rates a finished video, tags it and comments, then sees it again after a reload", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS);
  await signInAs(page, workspace.creator.session);
  await page.goto(`/jobs/${video.id}`);
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible();

  const form = page.getByRole("form", { name: "Video feedback" });
  await form.getByRole("button", { name: "Send feedback" }).click();
  await expect(form.getByText("Choose a rating from 1 to 5.")).toBeVisible();

  await form.locator("label").filter({ hasText: "5 out of 5" }).click();
  await expect(form.getByRole("radio", { name: "5 out of 5" })).toBeChecked();
  await form.getByRole("button", { name: "Clear", exact: true }).click();
  await form.getByRole("button", { name: "Well paced", exact: true }).click();
  await form.getByRole("textbox", { name: "Comment (optional)" }).fill("Clear and well paced.");
  await form.getByRole("button", { name: "Send feedback" }).click();
  await expect(form.getByText("Thanks, your feedback was saved.")).toBeVisible();

  const saved = (await jobDetail(workspace.creator, video.id)).feedback;
  expect(saved).toMatchObject({ rating: 5, comment: "Clear and well paced." });
  expect(saved?.tags.toSorted()).toEqual(["clear", "well_paced"]);

  await page.reload();
  const again = page.getByRole("form", { name: "Video feedback" });
  await expect(page.getByText(/You rated this video 5 out of 5/)).toBeVisible();
  await expect(again.getByRole("radio", { name: "5 out of 5" })).toBeChecked();
  await expect(again.getByRole("button", { name: "Clear", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(again.getByRole("textbox", { name: "Comment (optional)" })).toHaveValue(
    "Clear and well paced.",
  );
});

test("the rating can be changed and the update replaces the earlier feedback", async ({ page }) => {
  await signInAs(page, workspace.creator.session);
  await page.goto(`/jobs/${video.id}`);

  const form = page.getByRole("form", { name: "Video feedback" });
  await expect(form.getByRole("radio", { name: "5 out of 5" })).toBeChecked();
  await form.locator("label").filter({ hasText: "3 out of 5" }).click();
  await expect(form.getByRole("radio", { name: "3 out of 5" })).toBeChecked();
  await form.getByRole("button", { name: "Update feedback" }).click();
  await expect(form.getByText("Thanks, your feedback was saved.")).toBeVisible();

  const saved = (await jobDetail(workspace.creator, video.id)).feedback;
  expect(saved?.rating).toBe(3);
});

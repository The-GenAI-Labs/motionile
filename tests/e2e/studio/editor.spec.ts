import { expect, type Page, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { FIXTURE_TIMEOUT_MS, openWorkspace, type Workspace } from "../../support/generation-ui.js";
import {
  expectSaved,
  STUDIO_AGENT_TIMEOUT_MS,
  STUDIO_EXPORT_TIMEOUT_MS,
  STUDIO_FIXTURE_NAME,
  STUDIO_PROCESSING_TIMEOUT_MS,
  STUDIO_PROJECT_URL,
  trackClips,
  uploadFixture,
} from "../../support/studio.js";

const PROJECT_NAME = "Studio journey";
const TITLE_TEXT = "Launch day";

test.describe.configure({ mode: "serial" });

let workspace: Workspace;
let projectPath = "";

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

async function openProject(page: Page): Promise<void> {
  await signInAs(page, workspace.creator.session);
  await page.goto(projectPath);
  await expect(page.getByRole("heading", { level: 1, name: PROJECT_NAME })).toBeVisible();
  await expect(page.getByRole("region", { name: "Timeline" })).toBeVisible();
}

test("a user creates a project, uploads footage, adds it to the timeline, splits it and undoes the split", async ({
  page,
}) => {
  test.setTimeout(STUDIO_PROCESSING_TIMEOUT_MS * 2);
  await signInAs(page, workspace.creator.session);
  await page.goto("/studio");

  await page
    .getByRole("region", { name: "No Studio projects yet" })
    .getByRole("button", { name: "Upload footage", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "New Studio project" });
  await dialog.getByRole("textbox", { name: "Project name" }).fill(PROJECT_NAME);
  await dialog.getByRole("button", { name: "Create project", exact: true }).click();
  await expect(page).toHaveURL(STUDIO_PROJECT_URL);
  projectPath = new URL(page.url()).pathname;
  await expect(page.getByRole("heading", { level: 1, name: PROJECT_NAME })).toBeVisible();

  await uploadFixture(page);
  await page
    .getByRole("list", { name: "Project media" })
    .getByRole("button", { name: `Add ${STUDIO_FIXTURE_NAME} to the timeline`, exact: true })
    .click();
  const clips = trackClips(page, "Video 1");
  await expect(clips).toHaveCount(1);
  await expectSaved(page);

  const playhead = page.getByRole("slider", { name: "Playhead" });
  await playhead.focus();
  await page.keyboard.press("Shift+ArrowRight");
  await page.keyboard.press("Shift+ArrowRight");
  await expect(playhead).toHaveAttribute("aria-valuenow", "2000");
  await page.keyboard.press("ControlOrMeta+k");
  await expect(clips).toHaveCount(2);
  await expectSaved(page);

  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(clips).toHaveCount(1);
  await expectSaved(page);

  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: PROJECT_NAME })).toBeVisible();
  await expect(trackClips(page, "Video 1")).toHaveCount(1);
});

test("the assistant adds a title from chat and the change can be undone", async ({ page }) => {
  test.setTimeout(STUDIO_AGENT_TIMEOUT_MS * 3);
  await openProject(page);
  const assistant = page.getByRole("complementary", { name: "Assistant" });

  await assistant.getByRole("button", { name: "Add a title", exact: true }).click();
  const message = assistant.getByRole("textbox", { name: "Message the assistant" });
  await expect(message).toHaveValue("Add a title: ");
  await message.pressSequentially(TITLE_TEXT);
  await assistant.getByRole("button", { name: "Send", exact: true }).click();

  const log = assistant.getByRole("log", { name: "Conversation with the assistant" });
  await expect(log.getByText("I added the title at the start.")).toBeVisible({
    timeout: STUDIO_AGENT_TIMEOUT_MS,
  });
  await expect(log.getByText("Added a title")).toBeVisible();
  await expect(log.getByText(/^Charged \d+ credits?/)).toBeVisible();
  await expect(trackClips(page, "Title")).toHaveCount(1);
  await expect(
    page.getByRole("figure", { name: /Preview frame/ }).getByText(TITLE_TEXT),
  ).toBeVisible();

  await log.getByRole("button", { name: "Undo this change", exact: true }).click();
  await expect(page.getByRole("group", { name: "Title clips", exact: true })).toHaveCount(0);
  await expectSaved(page);
});

test("the project exports to a signed video that can be downloaded", async ({ page }) => {
  test.setTimeout(STUDIO_EXPORT_TIMEOUT_MS + STUDIO_AGENT_TIMEOUT_MS);
  await openProject(page);

  await page.getByRole("button", { name: "Export", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Export the video" });
  await dialog.getByRole("radio", { name: "720p, smaller file" }).check();
  const submit = dialog.getByRole("button", { name: /^Export for \d+ credits?$/ });
  await expect(submit).toBeEnabled();
  await submit.click();

  await expect(dialog.getByRole("progressbar", { name: "Export progress" })).toBeVisible();
  const download = dialog.getByRole("link", { name: "Download the video" });
  await expect(download).toBeVisible({ timeout: STUDIO_EXPORT_TIMEOUT_MS });
  await expect(download).toHaveAttribute("href", /^https?:\/\//);
  await expect(dialog.getByText(/Content Credentials/)).toBeVisible();
  await expect(
    dialog.getByRole("region", { name: "Past exports" }).getByText("Ready", { exact: true }),
  ).toBeVisible();
});

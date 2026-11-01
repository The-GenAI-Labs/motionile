import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import {
  jobDetail,
  MEMORY_TEXT,
  openShortCreateForm,
  PROPOSED_MEMORY_TEXT,
  seedMemory,
} from "../../support/context-ui.js";
import { COMPLETION_TIMEOUT_MS } from "../../support/generation.js";
import {
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  submitCreateForm,
  type Workspace,
} from "../../support/generation-ui.js";

test.describe.configure({ mode: "serial" });

let workspace: Workspace;
let jobId = "";

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
  await seedMemory(workspace.creator, MEMORY_TEXT);
});

test.afterAll(async () => {
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a saved memory is announced on the create page and listed under what the video used", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 240000);
  await signInAs(page, workspace.creator.session);

  await openShortCreateForm(page);
  const memory = page.getByRole("region", { name: "Memory", exact: true });
  await expect(memory.getByText("Using your memories")).toBeVisible();
  await expect(memory.getByText("1 active memory")).toBeVisible();
  await memory.getByRole("button", { name: "Peek at memories" }).click();
  const peek = page.getByRole("dialog", { name: "Your memories" });
  await expect(peek.getByText(MEMORY_TEXT)).toBeVisible();
  await expect(peek.getByRole("link", { name: "Manage memories" })).toHaveAttribute(
    "href",
    "/settings/memory",
  );
  await page.keyboard.press("Escape");
  await expect(peek).toBeHidden();

  jobId = await submitCreateForm(page);
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });

  const used = page.getByRole("region", { name: "Used in this video" });
  await expect(
    used.getByRole("list", { name: "Memories used" }).getByText(MEMORY_TEXT),
  ).toBeVisible();

  const detail = await jobDetail(workspace.creator, jobId);
  expect(detail.usedMemories.map((item) => item.content)).toContain(MEMORY_TEXT);
});

test("a memory suggested after a video appears in the inbox and can be approved", async ({
  page,
}) => {
  expect(jobId).not.toBe("");
  await signInAs(page, workspace.creator.session);
  await page.goto("/settings/memory");

  const suggestions = page.getByRole("table", { name: "Memory suggestions" });
  await expect
    .poll(
      async () => {
        await page.reload();
        return suggestions.getByText(PROPOSED_MEMORY_TEXT).count();
      },
      { timeout: 120000, intervals: [2000, 5000] },
    )
    .toBeGreaterThan(0);

  await suggestions.getByRole("button", { name: /^Approve memory:/ }).click();
  await expect(suggestions.getByText(PROPOSED_MEMORY_TEXT)).toHaveCount(0);
  await expect(
    page.getByRole("table", { name: "Memories", exact: true }).getByText(PROPOSED_MEMORY_TEXT),
  ).toBeVisible();
});

test("turning memory off shows it on the create page and the next video uses no memories", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 240000);
  await signInAs(page, workspace.creator.session);
  await page.goto("/settings/memory");
  const toggle = page.getByRole("switch", { name: "Use memory in my videos" });
  await toggle.click();
  await expect(toggle).not.toBeChecked();

  await openShortCreateForm(page);
  const memory = page.getByRole("region", { name: "Memory", exact: true });
  await expect(memory.getByText(/Memory is off/)).toBeVisible();
  await expect(page.getByText("Using your memories")).toHaveCount(0);

  const nextJobId = await submitCreateForm(page);
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });
  await expect(
    page.getByRole("region", { name: "Used in this video" }).getByText("No memories were used."),
  ).toBeVisible();
  expect((await jobDetail(workspace.creator, nextJobId)).usedMemories).toHaveLength(0);
});

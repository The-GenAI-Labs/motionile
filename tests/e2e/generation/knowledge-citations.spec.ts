import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import {
  addReadySource,
  jobDetail,
  openShortCreateForm,
  type SourceRecord,
} from "../../support/context-ui.js";
import { COMPLETION_TIMEOUT_MS } from "../../support/generation.js";
import {
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  submitCreateForm,
  type Workspace,
} from "../../support/generation-ui.js";
import { KNOWLEDGE_FIXTURE_PAGE, KNOWLEDGE_FIXTURE_TITLE } from "../../support/knowledge.js";

test.describe.configure({ mode: "serial" });

let workspace: Workspace;
let source: SourceRecord;

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
  source = await addReadySource(workspace.creator);
});

test.afterAll(async () => {
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a video grounded in a library source shows its citations and the source it used", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 240000);
  await signInAs(page, workspace.creator.session);

  await openShortCreateForm(page);
  const sources = page.getByRole("group", { name: "Your sources" });
  await expect(sources.getByRole("link", { name: "knowledge library" })).toHaveAttribute(
    "href",
    "/knowledge",
  );
  await sources.getByRole("checkbox", { name: new RegExp(KNOWLEDGE_FIXTURE_TITLE) }).check();
  await expect(sources.getByText("1 of 10 selected")).toBeVisible();
  await page.getByRole("radio", { name: /Never/ }).check({ force: true });
  await expect(page.getByRole("switch", { name: "Add a sources card" })).toBeEnabled();

  const jobId = await submitCreateForm(page);
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });

  const used = page.getByRole("region", { name: "Used in this video" });
  const library = used.getByRole("list", { name: "Library sources used" });
  await expect(library.getByRole("link", { name: KNOWLEDGE_FIXTURE_TITLE })).toHaveAttribute(
    "href",
    KNOWLEDGE_FIXTURE_PAGE,
  );
  await expect(used.getByText("Web search was off.")).toBeVisible();

  const citations = page.getByRole("region", { name: "Sources by scene" });
  await expect(citations).toBeVisible();
  await citations
    .getByRole("list", { name: "Citations by scene" })
    .getByRole("button", { name: KNOWLEDGE_FIXTURE_TITLE })
    .first()
    .click();
  const popover = page.getByRole("dialog", { name: `Source: ${KNOWLEDGE_FIXTURE_TITLE}` });
  await expect(popover.getByRole("link", { name: /^Open 127\.0\.0\.1/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(popover).toBeHidden();
  await expect(
    citations.getByRole("list", { name: "Sources cited" }).getByRole("link", {
      name: KNOWLEDGE_FIXTURE_TITLE,
    }),
  ).toBeVisible();

  const detail = await jobDetail(workspace.creator, jobId);
  expect(detail.options.sourceIds).toEqual([source.id]);
  expect(detail.usedSources.map((item) => item.sourceId)).toContain(source.id);
  expect(detail.citations.length).toBeGreaterThan(0);
});

test("a source deleted after the video leaves the video page intact", async ({ page }) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 240000);
  await signInAs(page, workspace.creator.session);
  await openShortCreateForm(page);
  const sources = page.getByRole("group", { name: "Your sources" });
  await sources.getByRole("checkbox", { name: new RegExp(KNOWLEDGE_FIXTURE_TITLE) }).check();
  const jobId = await submitCreateForm(page);
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });
  const deleted = await workspace.creator.call("DELETE", `/v1/knowledge/sources/${source.id}`);
  expect(deleted.status()).toBe(204);

  await page.reload();
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible();
  const used = page.getByRole("region", { name: "Used in this video" });
  await expect(
    used.getByRole("list", { name: "Library sources used" }).getByText("No longer in your library"),
  ).toBeVisible();
  expect((await jobDetail(workspace.creator, jobId)).status).toBe("completed");
});

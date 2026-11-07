import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { COMPLETION_TIMEOUT_MS } from "../../support/generation.js";
import {
  BINARY_SEARCH_QUERY,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  startShortJob,
  type Workspace,
} from "../../support/generation-ui.js";
import { PublishingApi, type SeededAccount } from "../../support/publishing.js";
import {
  checkAndEstimate,
  completeSettings,
  openAs,
  pickAccounts,
  PUBLICATION_TIMEOUT_MS,
  publicationIdFromUrl,
  seedLabelled,
  writeArticle,
} from "../../support/publishing-ui.js";
import { ASSISTED_ARTICLE_LINE } from "../../support/trust.js";
import {
  ARTICLE_LINE_LABEL,
  DEVTO_LOCK_REASON,
  disclosureGroup,
  disclosureSwitch,
  PLATFORM_LABEL,
} from "../../support/trust-ui.js";

let workspace: Workspace;
let api: PublishingApi;
let jobId: string;
let devto: SeededAccount;
let youtube: SeededAccount;

test.describe.configure({ mode: "serial", timeout: 600000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
  api = new PublishingApi(workspace.creator);
  await api.enable(["devto", "youtube"]);
  devto = await seedLabelled(api, "devto");
  youtube = await seedLabelled(api, "youtube");
  const started = await startShortJob(workspace.creator, BINARY_SEARCH_QUERY, {
    aspects: ["16:9"],
    media: "none",
  });
  jobId = (await workspace.creator.waitForJob(started.id, ["completed"], COMPLETION_TIMEOUT_MS)).id;
});

test.afterAll(async () => {
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a creator publishes with the required AI disclosure locked on and the optional one left to them", async ({
  page,
}) => {
  await openAs(page, workspace.creator);
  await page.goto(`/publish/${jobId}`);
  await expect(page.getByRole("heading", { name: "Publish your video", level: 1 })).toBeVisible();
  await pickAccounts(page, ["devto", "youtube"]);

  const required = disclosureSwitch(page, "devto", ARTICLE_LINE_LABEL);
  await expect(required).toBeChecked();
  await expect(required).toBeDisabled();
  await expect(disclosureGroup(page, "devto")).toContainText(DEVTO_LOCK_REASON);
  await expect(disclosureGroup(page, "devto")).toContainText(ASSISTED_ARTICLE_LINE);

  const optional = disclosureSwitch(page, "youtube", PLATFORM_LABEL);
  await expect(optional).toBeEnabled();
  await expect(optional).not.toBeChecked();
  await optional.click();
  await expect(optional).toBeChecked();
  await optional.click();
  await expect(optional).not.toBeChecked();

  await completeSettings(page, "devto");
  await completeSettings(page, "youtube");
  await writeArticle(page, "devto");
  await checkAndEstimate(page);
  await expect(required).toBeChecked();
  await page.getByRole("button", { name: "Publish now" }).click();

  const publicationId = await publicationIdFromUrl(page);
  await expect(page.getByRole("link", { name: /^View the post on / })).toHaveCount(2, {
    timeout: PUBLICATION_TIMEOUT_MS,
  });
  const publication = await api.get(publicationId);
  expect(publication.status).toBe("completed");
  const devtoTarget = publication.targets.find((target) => target.platform === "devto");
  expect(devtoTarget?.settings["aiDisclosure"]).toBe(true);
  expect(devtoTarget?.settings["ai_disclosure_line"]).toBe(ASSISTED_ARTICLE_LINE);
  const article = (await api.calls("devto", devto.id)).find(
    (call) => call.stage === "publish" && !call.failed,
  );
  expect(article?.articleText ?? "").toContain(ASSISTED_ARTICLE_LINE);
  const video = (await api.calls("youtube", youtube.id)).find(
    (call) => call.stage === "publish" && !call.failed,
  );
  expect(video?.settings["contains_synthetic_media"]).toBe(false);
});

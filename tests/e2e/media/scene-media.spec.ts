import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { COMPLETION_TIMEOUT_MS, type Job, QUESTION } from "../../support/generation.js";
import {
  E2E_DURATION_SECONDS,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  PAGE_STEP_TIMEOUT_MS,
  type Workspace,
} from "../../support/generation-ui.js";
import {
  chooseStockPhoto,
  mediaCard,
  type MediaCardAddress,
  mediaCreditsSection,
  storyboardEditor,
  uploadSceneImageInDialog,
} from "../../support/media-ui.js";
import {
  jobMedia,
  mediaRequest,
  PEXELS_ATTRIBUTION,
  PIXABAY_ATTRIBUTION,
  storyboardV3,
  type StoryboardV3Content,
  withMediaRequest,
} from "../../support/scene-media.js";
import { madeWithAiPanel } from "../../support/trust-ui.js";
import { scenePng } from "../../support/upload-samples.js";

const STOCK_REQUEST = "stock-photo";
const UPLOAD_REQUEST = "own-photo";
const STOCK_CARD: MediaCardAddress = { scene: 1, role: "Photo", number: 1 };
const UPLOAD_CARD: MediaCardAddress = { scene: 1, role: "Photo", number: 2 };

let workspace: Workspace;
let job: Job;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
  const { creator } = workspace;
  job = await creator.awaitingApproval(QUESTION, {
    durationSeconds: E2E_DURATION_SECONDS,
    aspects: ["16:9"],
  });
  const view = await creator.storyboardView(job.id);
  let content: StoryboardV3Content = storyboardV3(view);
  content = withMediaRequest(
    content,
    mediaRequest(STOCK_REQUEST, "a calm forest lake at sunrise", ["16:9"], {
      altText: "A calm forest lake at sunrise",
    }),
  );
  content = withMediaRequest(
    content,
    mediaRequest(UPLOAD_REQUEST, "a quiet mountain trail in soft light", ["16:9"], {
      altText: "A quiet mountain trail",
    }),
  );
  const planned = await creator.putStoryboard(job.id, view.version, content);
  expect(planned.status(), await planned.text()).toBe(200);
});

test.afterAll(async () => {
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

test("a creator replaces one scene image from stock and another with an upload, and the video credits both", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + PAGE_STEP_TIMEOUT_MS);
  const { creator } = workspace;
  await signInAs(page, creator.session);
  await page.goto(`/jobs/${job.id}`);
  await expect(page.getByRole("heading", { name: "Review the storyboard" })).toBeVisible({
    timeout: PAGE_STEP_TIMEOUT_MS,
  });
  const editor = storyboardEditor(page);
  const opened = await creator.storyboardView(job.id);
  await expect(mediaCard(editor, STOCK_CARD)).toContainText("Motionile chooses an image");

  const attribution = await chooseStockPhoto(page, editor, STOCK_CARD, "forest lake");
  await expect(mediaCard(editor, STOCK_CARD)).toContainText(`Stock media chosen: ${attribution}.`);
  await uploadSceneImageInDialog(page, editor, UPLOAD_CARD, scenePng());
  await expect(mediaCard(editor, UPLOAD_CARD)).toContainText("Your uploaded image is used.");

  await editor.getByRole("button", { name: "Save changes" }).click();
  await expect(editor.getByRole("button", { name: "Save changes" })).toBeDisabled({
    timeout: 30000,
  });
  await expect
    .poll(async () => (await creator.storyboardView(job.id)).version, { timeout: 30000 })
    .toBe(opened.version + 1);
  const saved = storyboardV3(await creator.storyboardView(job.id));
  const requests = saved.scenes.flatMap((scene) => scene.mediaRequests ?? []);
  expect(requests.find((item) => item.id === STOCK_REQUEST)?.selection.kind).toBe("stock");
  expect(requests.find((item) => item.id === UPLOAD_REQUEST)?.selection.kind).toBe("upload");

  await editor.getByRole("button", { name: "Approve and continue" }).click();
  await expect(page.getByRole("heading", { name: "Your video" })).toBeVisible({
    timeout: COMPLETION_TIMEOUT_MS,
  });

  const media = await jobMedia(creator, job.id);
  const stock = media.items.find((item) => item.requestId === STOCK_REQUEST);
  const upload = media.items.find((item) => item.requestId === UPLOAD_REQUEST);
  expect(stock).toEqual(
    expect.objectContaining({ status: "ready", source: "stock", aiGenerated: false }),
  );
  expect(upload).toEqual(
    expect.objectContaining({ status: "ready", source: "user_upload", aiGenerated: false }),
  );
  expect(media.credits).toContain(attribution);

  const credits = mediaCreditsSection(page);
  await expect(credits.getByRole("list", { name: "Stock media credits" })).toContainText(
    attribution,
  );
  await expect(credits.getByRole("list", { name: "Other scene media" })).toContainText(
    "1 image you uploaded",
  );
  const providerLink = attribution.endsWith("from Pixabay")
    ? PIXABAY_ATTRIBUTION
    : PEXELS_ATTRIBUTION;
  await expect(credits.getByRole("link", { name: providerLink })).toBeVisible();
  const facts = madeWithAiPanel(page).getByRole("list", { name: "How AI was used" });
  await expect(facts).toContainText("1 licensed stock photo or video");
  await expect(facts).toContainText("1 image you uploaded");
});

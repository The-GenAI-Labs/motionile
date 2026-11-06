import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import {
  chooseSuggestedLength,
  chooseVideoType,
  claimsSection,
  createForm,
  fillProductFields,
} from "../../support/formats-ui.js";
import { type JobProblem, SHORT_DURATION_SECONDS } from "../../support/generation.js";
import {
  chooseLandscapeOnly,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  PAGE_STEP_TIMEOUT_MS,
  setStoryboardReview,
  statusBadge,
  submitCreateForm,
  type Workspace,
} from "../../support/generation-ui.js";
import { storyboardEditor } from "../../support/media-ui.js";
import { storyboardV3, withClaim } from "../../support/scene-media.js";
import { trustJob } from "../../support/trust.js";

const PROMO_TOPIC = "A short promo for Motionile Studio";
const PRODUCT = {
  productName: "Motionile Studio",
  ctaText: "Start a free trial",
  keyFeatures: ["Narrated explainers from one question", "Brand colours on every scene"],
};
const PROMO_SECONDS = 15;
const INVENTED_FIGURE = "Trusted by 48,000 teams every single week.";

let workspace: Workspace;

test.describe.configure({ mode: "serial" });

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

test("a promo without its product fields is refused with the missing fields named", async () => {
  const response = await workspace.creator.createJob({
    query: PROMO_TOPIC,
    options: { durationSeconds: SHORT_DURATION_SECONDS, videoType: "promo-ad" },
  });
  const problem = (await response.json()) as JobProblem;

  expect(response.status()).toBe(422);
  expect(problem.code).toBe("format_fields_invalid");
  expect(problem.errors?.map((error) => error.type)).toContain("format_fields_required");
});

test("a creator makes a promo from product fields, and a figure the claim list does not record is refused", async ({
  page,
}) => {
  test.setTimeout(PAGE_STEP_TIMEOUT_MS * 3);
  const { creator } = workspace;
  await signInAs(page, creator.session);

  await page.goto("/create");
  const form = createForm(page);
  await form.getByRole("textbox", { name: "What should the video explain?" }).fill(PROMO_TOPIC);
  await chooseVideoType(form, "Promo ad");
  await fillProductFields(form, PRODUCT);
  await chooseSuggestedLength(form, PROMO_SECONDS);
  await chooseLandscapeOnly(page);
  await setStoryboardReview(page, true);
  const jobId = await submitCreateForm(page);

  await expect(statusBadge(page, "Waiting for your approval")).toBeVisible({
    timeout: PAGE_STEP_TIMEOUT_MS,
  });
  const job = await trustJob(creator, jobId);
  expect(job.videoType).toBe("promo-ad");
  const before = await creator.storyboardView(jobId);
  const content = storyboardV3(before);
  expect(content.videoType).toBe("promo-ad");
  await expect(claimsSection(page)).toBeVisible();

  const editor = storyboardEditor(page);
  const narration = editor.getByRole("textbox", { name: "Scene 1 narration" });
  const original = await narration.inputValue();
  await narration.fill(`${original} ${INVENTED_FIGURE}`);
  await editor.getByRole("button", { name: "Save changes" }).click();

  await expect(
    editor.getByRole("alert").filter({ hasText: "The storyboard has problems." }),
  ).toBeVisible();
  await expect(editor.getByRole("list", { name: "Problems with scene 1" })).toBeVisible();
  const unchanged = await creator.storyboardView(jobId);
  expect(unchanged.version).toBe(before.version);
  expect(JSON.stringify(unchanged.content)).not.toContain("48,000");
  await expect(claimsSection(page)).not.toContainText("48,000");

  await narration.fill(original);
  await expect(editor.getByRole("button", { name: "Save changes" })).toBeDisabled();
  expect((await creator.fetchJob(jobId)).status).toBe("awaiting_approval");
  expect((await creator.cancel(jobId)).status()).toBe(202);
});

test("a claim that cites a source the promo never had is refused", async () => {
  const { creator } = workspace;
  const started = await creator.createJob({
    query: PROMO_TOPIC,
    options: {
      durationSeconds: PROMO_SECONDS,
      aspects: ["16:9"],
      reviewStoryboard: true,
      videoType: "promo-ad",
      formatFields: { kind: "product", ...PRODUCT },
    },
  });
  expect(started.status(), await started.text()).toBe(202);
  const job = await creator.waitForJob(((await started.json()) as { id: string }).id, [
    "awaiting_approval",
  ]);
  const before = await creator.storyboardView(job.id);
  const content = storyboardV3(before);
  const [first] = content.scenes;
  if (first === undefined) throw new Error("The storyboard has no scenes");

  const response = await creator.putStoryboard(
    job.id,
    before.version,
    withClaim(content, {
      id: "claim-award",
      text: "Winner of the 2026 product of the year award",
      source: "knowledge_chunk",
      sourceRef: "a-review-site-the-job-never-used",
      sceneIds: [first.id],
    }),
  );
  const problem = (await response.json()) as JobProblem;

  expect(response.status()).toBe(422);
  expect(problem.code).toBe("storyboard_invalid");
  expect(problem.errors?.map((error) => error.type)).toContain("claim_source_unknown");
  expect((await creator.storyboardView(job.id)).version).toBe(before.version);
  expect((await creator.cancel(job.id)).status()).toBe(202);
});

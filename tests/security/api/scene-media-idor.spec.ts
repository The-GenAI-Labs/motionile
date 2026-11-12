import { type APIRequestContext, expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import { BrandApi } from "../../support/brand.js";
import {
  Creator,
  type Job,
  type JobProblem,
  prepareBuiltinVoice,
} from "../../support/generation.js";
import {
  CALM_SCENE,
  jobMedia,
  jobMediaResponse,
  mediaRequest,
  sceneUpload,
  type SceneUploadView,
  storyboardV3,
  waitForMediaItem,
  withMediaRequest,
} from "../../support/scene-media.js";
import { logoPng, part, PNG_TYPE, scenePng } from "../../support/upload-samples.js";

const UPLOAD_REQUEST = "own-photo";

let request: APIRequestContext;
let owner: Creator;
let stranger: Creator;
let ownerJob: Job;
let strangerJob: Job;
let ownerUpload: SceneUploadView;
let ownerLogoAssetId: string;

async function selectUpload(
  creator: Creator,
  job: Job,
  assetId: string,
): Promise<{
  status: number;
  problem: JobProblem | null;
  before: number;
  after: number;
}> {
  const view = await creator.storyboardView(job.id);
  const content = storyboardV3(view);
  const [aspect] = content.aspects;
  if (aspect === undefined) throw new Error("The storyboard renders no aspect");
  const edited = withMediaRequest(
    content,
    mediaRequest(UPLOAD_REQUEST, CALM_SCENE, [aspect], { selection: { kind: "upload", assetId } }),
  );
  const response = await creator.putStoryboard(job.id, view.version, edited);
  const body = await response.text();
  const after = await creator.storyboardView(job.id);
  return {
    status: response.status(),
    problem: response.status() === 200 ? null : (JSON.parse(body) as JobProblem),
    before: view.version,
    after: after.version,
  };
}

function expectUploadRefused(outcome: Awaited<ReturnType<typeof selectUpload>>): void {
  expect(outcome.status).toBe(422);
  expect(outcome.problem?.code).toBe("storyboard_invalid");
  expect(outcome.problem?.errors?.map((error) => error.type)).toContain("upload_not_found");
  expect(outcome.after).toBe(outcome.before);
}

test.describe.configure({ mode: "serial", timeout: 300000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(480000);
  request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  owner = await Creator.funded(request);
  stranger = await Creator.funded(request);
  [ownerJob, strangerJob] = await Promise.all([
    owner.awaitingApproval(),
    stranger.awaitingApproval(),
  ]);
  ownerUpload = await sceneUpload(owner, part("lake.png", PNG_TYPE, scenePng()));
  const brand = new BrandApi(owner);
  const profile = await brand.createProfile("Media owner");
  const uploaded = await brand.uploadLogo(profile.id, part("logo.png", PNG_TYPE, logoPng()));
  expect(uploaded.status(), await uploaded.text()).toBe(200);
  ownerLogoAssetId = (await brand.profile(profile.id)).logo?.assetId ?? "";
  expect(ownerLogoAssetId).not.toBe("");
});

test.afterAll(async () => {
  await Promise.all([owner.cancel(ownerJob.id), stranger.cancel(strangerJob.id)]);
  await request.dispose();
});

test("the preview of an uploaded scene image lives under the uploader's own media prefix", () => {
  expect(new URL(ownerUpload.previewUrl).pathname).toContain(`/u/${owner.userId}/`);
});

test("another user cannot list the scene media of a job", async () => {
  const response = await jobMediaResponse(stranger, ownerJob.id);

  await expectProblem(response, 404, "job_not_found");
  expect(await response.text()).not.toContain(ownerUpload.assetId);
});

test("another user's scene upload cannot be selected in a storyboard", async () => {
  expectUploadRefused(await selectUpload(stranger, strangerJob, ownerUpload.assetId));
});

test("a variant of another user's scene upload cannot be selected either", async () => {
  const variant = ownerUpload.variants["16:9"];
  if (variant === undefined) throw new Error("The upload has no landscape variant");

  expectUploadRefused(await selectUpload(stranger, strangerJob, variant));
});

test("a brand logo is not a scene upload, even for its owner", async () => {
  expectUploadRefused(await selectUpload(owner, ownerJob, ownerLogoAssetId));
});

test("another user cannot edit the storyboard of the job to point at media", async () => {
  const view = await owner.storyboardView(ownerJob.id);

  const response = await stranger.putStoryboard(ownerJob.id, view.version, view.content);

  await expectProblem(response, 404, "job_not_found");
  expect((await owner.storyboardView(ownerJob.id)).version).toBe(view.version);
});

test("the owner's own upload is resolved for the owner's job and stays invisible to everyone else", async () => {
  const selected = await selectUpload(owner, ownerJob, ownerUpload.assetId);
  expect(selected.status).toBe(200);
  expect(selected.after).toBe(selected.before + 1);

  const approved = await owner.approve(ownerJob.id, selected.after);
  expect(approved.status(), await approved.text()).toBe(202);
  const item = await waitForMediaItem(owner, ownerJob.id, UPLOAD_REQUEST, ["ready", "fallback"]);

  expect(item.status).toBe("ready");
  expect(item.source).toBe("user_upload");
  expect(item.aiGenerated).toBe(false);
  await expectProblem(await jobMediaResponse(stranger, ownerJob.id), 404, "job_not_found");
  const strangersOwn = await jobMedia(stranger, strangerJob.id);
  expect(JSON.stringify(strangersOwn)).not.toContain(ownerUpload.assetId);
  if (item.previewUrl !== null) {
    expect(new URL(item.previewUrl).pathname).toContain(`/u/${owner.userId}/`);
  }
});

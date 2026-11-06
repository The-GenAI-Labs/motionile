import { type APIRequestContext, expect, test } from "@playwright/test";

import { Creator, type Job, prepareBuiltinVoice } from "../../support/generation.js";
import {
  CALM_SCENE,
  jobMedia,
  type MediaRequest,
  mediaRequest,
  PEXELS_ATTRIBUTION,
  PIXABAY_ATTRIBUTION,
  searchStock,
  stockResults,
  storyboardV3,
  waitForMediaItem,
  withMediaRequest,
} from "../../support/scene-media.js";
import { expectRefusal, LIKENESS_MESSAGE, LIKENESS_POLICY } from "../../support/trust.js";

interface RefusedRequest {
  label: string;
  description: string;
}

const REFUSED_SEARCHES: RefusedRequest[] = [
  { label: "a public figure", description: "photo of the prime minister giving a speech" },
  { label: "a named real person", description: "portrait of Sundar Pichai smiling" },
  { label: "a celebrity", description: "celebrity selfie on a red carpet" },
  { label: "a logo", description: "a running shoe with the brand logo on the side" },
  { label: "a branded product", description: "a can of Coca-Cola on a table" },
  { label: "readable text", description: "a shop sign that says open" },
];

const REFUSED_GENERATIONS: RefusedRequest[] = [
  {
    label: "a public figure",
    description: "a photorealistic portrait of the prime minister at a desk",
  },
  { label: "a trademark", description: "a coffee cup with the Starbucks logo facing the camera" },
  { label: "readable text", description: "a chalkboard with the words open daily written on it" },
];

const REQUEST_IDS = ["figure", "trademark", "lettering"];

let request: APIRequestContext;
let creator: Creator;
let job: Job;

test.describe.configure({ mode: "serial", timeout: 300000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(420000);
  request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  creator = await Creator.funded(request);
  job = await creator.awaitingApproval();
});

test.afterAll(async () => {
  await creator.cancel(job.id);
  await request.dispose();
});

for (const refused of REFUSED_SEARCHES) {
  test(`a stock search for ${refused.label} is refused with the likeness policy`, async () => {
    const response = await searchStock(creator, refused.description);

    const problem = await expectRefusal(response, 422, [LIKENESS_POLICY]);

    expect(problem.detail).toBe(LIKENESS_MESSAGE);
    expect(problem.reason ?? "").toMatch(/^likeness_/);
    expect(JSON.stringify(problem)).not.toContain(refused.description);
  });
}

test("a stock search for a calm landscape returns licensed results with their attribution", async () => {
  const results = await stockResults(creator, CALM_SCENE.slice(0, 60));

  expect(results.items.length).toBeGreaterThan(0);
  expect(results.attributionLinks.map((link) => link.text).sort()).toEqual(
    [PEXELS_ATTRIBUTION, PIXABAY_ATTRIBUTION].sort(),
  );
  for (const item of results.items) {
    expect(item.attribution).toMatch(/ (from Pixabay|on Pexels)$/);
    expect(item.licenseName).not.toBe("");
    expect(item.licenseUrl).toMatch(/^https:\/\//);
  }
});

test("generated media for public figures, trademarks and readable text falls back without generating anything", async () => {
  const view = await creator.storyboardView(job.id);
  let content = storyboardV3(view);
  const [aspect] = content.aspects;
  if (aspect === undefined) throw new Error("The storyboard renders no aspect");
  for (const [index, refused] of REFUSED_GENERATIONS.entries()) {
    const id = REQUEST_IDS[index] ?? `refused-${String(index)}`;
    const wanted: MediaRequest = mediaRequest(id, refused.description, [aspect], {
      role: "illustration",
      altText: "An illustration for the scene",
      selection: { kind: "regenerate" },
    });
    content = withMediaRequest(content, wanted);
  }
  const saved = await creator.putStoryboard(job.id, view.version, content);
  expect(saved.status(), await saved.text()).toBe(200);
  const version = ((await saved.json()) as { version: number }).version;

  const approved = await creator.approve(job.id, version);
  expect(approved.status(), await approved.text()).toBe(202);

  for (const id of REQUEST_IDS) {
    const item = await waitForMediaItem(creator, job.id, id, ["fallback", "ready"]);
    expect(item.status, id).toBe("fallback");
    expect(item.failureCode, id).toBe("likeness_refused");
    expect(item.assetId, id).toBeNull();
    expect(item.aiGenerated, id).toBe(false);
  }
  const media = await jobMedia(creator, job.id);
  expect(media.items.filter((item) => item.source === "generated")).toEqual([]);
});

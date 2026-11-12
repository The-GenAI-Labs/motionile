import { type APIRequestContext, type APIResponse, expect, test } from "@playwright/test";

import { BillingSession } from "../../support/billing.js";
import { sendForm } from "../../support/forms.js";
import { MediaClient, type RenderBed } from "../../support/media.js";
import { sceneUpload, type SceneUploadView } from "../../support/scene-media.js";
import { HTML_TYPE, part, PNG_TYPE, scenePng, textBytes } from "../../support/upload-samples.js";
import { VoiceUser } from "../../support/voices.js";

interface ValidationIssue {
  code: string;
}

interface FinishedRender extends RenderBed {
  validationReport: { issues: ValidationIssue[] } | null;
}

const TESTBED_PATH = "/v1/admin/render/testbed";
const SCENE_ID = "main";
const ASPECT = "16:9";
const VARIANT = "16x9";
const ENCODED_TRAVERSAL = "%2e%2e%2f%2e%2e%2fv1.1%2fmotionile.js";
const NETWORK_VIOLATION = "network_violation";

let request: APIRequestContext;
let admin: MediaClient;
let voiceId: string;
let staged: SceneUploadView;
let foreign: SceneUploadView;
let ownRender: FinishedRender;

function composition(build: string): string {
  return `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <title>Asset route probe</title>
    <link rel="stylesheet" href="https://runtime.motionile.local/v1.1/base.css" />
    <script src="https://runtime.motionile.local/v1.1/gsap/gsap.min.js"></script>
    <script src="https://runtime.motionile.local/v1.1/motionile.js"></script>
  </head>
  <body>
    <main class="mo-stage">
      <section class="mo-scene mo-center" data-scene="${SCENE_ID}">
        <h1 class="mo-title" id="probe-title">Staged media only</h1>
      </section>
    </main>
    <script>
      Motionile.composition({
        aspects: ["${ASPECT}"],
        scenes: [
          {
            id: "${SCENE_ID}",
            build(ctx) {
              ${build}
              ctx.timeline.from("#probe-title", { opacity: 0, duration: 0.5 }, 0);
            },
          },
        ],
      });
    </script>
  </body>
</html>`;
}

function probe(renderExpression: string, assetId: string, variant: string): string {
  return `const probe = document.createElement("img");
              probe.src = ["https:", "", "runtime.motionile.local", "as" + "sets", ${renderExpression}, "${assetId}", "${variant}"].join("/");
              ctx.root.append(probe);`;
}

function ownImage(assetId: string): string {
  return `ctx.root.prepend(ctx.image("${assetId}"));`;
}

function imageRef(upload: SceneUploadView): Record<string, unknown> {
  return {
    assetId: upload.assetId,
    kind: "image",
    role: "background",
    altText: "A calm lake under a blue sky",
    variants: upload.variants,
  };
}

function renderOptions(assets: Record<string, unknown>[]): string {
  return JSON.stringify({
    aspects: [ASPECT],
    runtimeVersion: "1.1",
    assets,
    narration: {
      mode: "synthesize",
      voiceId,
      scenes: [
        { sceneId: SCENE_ID, text: "Only the media staged for this render may appear on screen." },
      ],
    },
  });
}

async function submit(html: string, assets: Record<string, unknown>[]): Promise<APIResponse> {
  return sendForm(admin.session, "POST", TESTBED_PATH, {
    composition: part("composition.html", HTML_TYPE, textBytes(html)),
    options: renderOptions(assets),
  });
}

async function rendered(html: string, assets: Record<string, unknown>[]): Promise<FinishedRender> {
  const response = await submit(html, assets);
  expect(response.status(), await response.text()).toBe(202);
  const created = (await response.json()) as { id: string };
  return (await admin.finished(created.id)) as FinishedRender;
}

function issueCodes(render: FinishedRender): string[] {
  return (render.validationReport?.issues ?? []).map((issue) => issue.code);
}

function expectRefusedRender(render: FinishedRender, code: string): void {
  expect(render.status).toBe("failed");
  expect(render.errorCode, render.errorMessage ?? "").toBe(code);
  expect(render.renditions).toEqual([]);
}

test.describe.configure({ mode: "serial", timeout: 900000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(900000);
  request = await playwright.request.newContext();
  admin = await MediaClient.signupAdmin(request);
  voiceId = await new VoiceUser(admin.session).readyBuiltinVoice();
  staged = await sceneUpload(admin.session, part("lake.png", PNG_TYPE, scenePng()));
  const other = new BillingSession(request);
  await other.signup();
  foreign = await sceneUpload(other, part("other.png", PNG_TYPE, scenePng()));
  ownRender = await rendered(composition(ownImage(staged.assetId)), [imageRef(staged)]);
});

test.afterAll(async () => {
  await request.dispose();
});

test("a render serves the scene image it staged and completes", () => {
  expect(ownRender.status, ownRender.errorMessage ?? "").toBe("completed");
  expect(ownRender.renditions.map((rendition) => rendition.aspect)).toEqual([ASPECT]);
});

test("a composition that requests the same asset under another render's ID fails with a network violation", async () => {
  const render = await rendered(composition(probe(`"${ownRender.id}"`, staged.assetId, VARIANT)), [
    imageRef(staged),
  ]);

  expectRefusedRender(render, NETWORK_VIOLATION);
});

test("a composition that requests an asset its render did not stage fails with a network violation", async () => {
  const render = await rendered(
    composition(probe("window.__media.renderId", foreign.assetId, VARIANT)),
    [imageRef(staged)],
  );

  expectRefusedRender(render, NETWORK_VIOLATION);
});

test("an encoded path traversal through the asset route fails with a network violation", async () => {
  const render = await rendered(
    composition(probe("window.__media.renderId", staged.assetId, ENCODED_TRAVERSAL)),
    [imageRef(staged)],
  );

  expectRefusedRender(render, NETWORK_VIOLATION);
});

test("ctx.image of an asset the render did not stage is reported by the validator and never fetched", async () => {
  const render = await rendered(composition(ownImage(foreign.assetId)), [imageRef(staged)]);

  expectRefusedRender(render, "validation_failed");
  expect(issueCodes(render)).toContain("asset_unknown");
});

test("another user's upload in the render options is never staged", async () => {
  const render = await rendered(composition(ownImage(foreign.assetId)), [imageRef(foreign)]);

  expectRefusedRender(render, "unsupported_composition");
});

test("an asset URL written into the markup is removed by the sanitizer before the page runs", async () => {
  const markup = composition(ownImage(staged.assetId)).replace(
    '<h1 class="mo-title"',
    `<img src="https://runtime.motionile.local/assets/${ownRender.id}/${staged.assetId}/${VARIANT}" alt="" /><h1 class="mo-title"`,
  );

  const render = await rendered(markup, [imageRef(staged)]);

  expectRefusedRender(render, "invalid_composition");
  expect(issueCodes(render)).toContain("forbidden_url");
});

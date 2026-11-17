import { randomUUID } from "node:crypto";

import { type APIResponse, expect, test } from "@playwright/test";

import { sendForm } from "../../support/forms.js";
import { Creator, type Job, prepareBuiltinVoice } from "../../support/generation.js";
import { part } from "../../support/upload-samples.js";
import { PROBLEM_JSON } from "./support.js";

interface StudioProject {
  id: string;
  version: number;
  document: { tracks: { id: string; kind: string }[] };
}

interface StudioAsset {
  id: string;
  status: string;
  durationMs: number | null;
}

interface StudioExport {
  id: string;
  status: string;
}

interface Problem {
  code: string;
}

type Attempt = readonly [label: string, run: (user: Creator) => Promise<APIResponse>];

const ASSET_READY_TIMEOUT_MS = 180000;
const POLL_INTERVAL_MS = 2000;

let owner: Creator;
let stranger: Creator;
let ownerJob: Job;
let project: StudioProject;
let strangerProject: StudioProject;
let asset: StudioAsset;
let exported: StudioExport;

async function json<T>(response: APIResponse, status: number): Promise<T> {
  expect(response.status(), await response.text()).toBe(status);
  return (await response.json()) as T;
}

async function createProject(user: Creator, name: string): Promise<StudioProject> {
  return json<StudioProject>(await user.call("POST", "/v1/studio/projects", { name }), 201);
}

async function readyAsset(user: Creator, projectId: string, assetId: string): Promise<StudioAsset> {
  const deadline = Date.now() + ASSET_READY_TIMEOUT_MS;
  let latest: StudioAsset | undefined;
  while (Date.now() < deadline) {
    latest = await json<StudioAsset>(
      await user.call("GET", `/v1/studio/projects/${projectId}/assets/${assetId}`),
      200,
    );
    if (latest.status === "ready" || latest.status === "failed") break;
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
  }
  expect(latest?.status).toBe("ready");
  if (latest === undefined) throw new Error("The asset was never read");
  return latest;
}

async function expectHidden(response: APIResponse, code: string): Promise<void> {
  expect(response.status(), await response.text()).toBe(404);
  expect(response.headers()["content-type"]).toBe(PROBLEM_JSON);
  expect(((await response.json()) as Problem).code).toBe(code);
}

const PROJECT_ATTEMPTS: Attempt[] = [
  ["read the project", (user) => user.call("GET", `/v1/studio/projects/${project.id}`)],
  [
    "rename the project",
    (user) =>
      user.call("PATCH", `/v1/studio/projects/${project.id}`, { name: "Taken", baseVersion: 1 }),
  ],
  ["list the revisions", (user) => user.call("GET", `/v1/studio/projects/${project.id}/revisions`)],
  ["read a revision", (user) => user.call("GET", `/v1/studio/projects/${project.id}/revisions/1`)],
  [
    "save a revision",
    (user) =>
      user.call("POST", `/v1/studio/projects/${project.id}/revisions`, {
        baseVersion: project.version,
        ops: [{ op: "set_project", aspect: "9:16" }],
      }),
  ],
  [
    "undo",
    (user) =>
      user.call("POST", `/v1/studio/projects/${project.id}/undo`, { baseVersion: project.version }),
  ],
  [
    "restore",
    (user) =>
      user.call("POST", `/v1/studio/projects/${project.id}/restore`, {
        baseVersion: project.version,
        number: 1,
      }),
  ],
  ["list the media", (user) => user.call("GET", `/v1/studio/projects/${project.id}/assets`)],
  [
    "follow the media events",
    (user) => user.call("GET", `/v1/studio/projects/${project.id}/assets/events`),
  ],
  [
    "read a media item",
    (user) => user.call("GET", `/v1/studio/projects/${project.id}/assets/${asset.id}`),
  ],
  [
    "upload to the project",
    (user) =>
      sendForm(user, "PUT", `/v1/studio/projects/${project.id}/assets/uploads`, {
        file: part("clip.mp4", "video/mp4", Buffer.from("not a video")),
      }),
  ],
  [
    "import into the project",
    (user) =>
      user.call("POST", `/v1/studio/projects/${project.id}/assets/imports`, { jobId: ownerJob.id }),
  ],
  [
    "ask the agent",
    (user) =>
      user.call("POST", `/v1/studio/projects/${project.id}/agent`, {
        message: "make it 9:16",
        baseVersion: project.version,
      }),
  ],
  [
    "estimate an export",
    (user) => user.call("POST", `/v1/studio/projects/${project.id}/exports/estimate`, {}),
  ],
  [
    "export the project",
    (user) =>
      user.call(
        "POST",
        `/v1/studio/projects/${project.id}/exports`,
        {},
        { "Idempotency-Key": randomUUID() },
      ),
  ],
  ["list the exports", (user) => user.call("GET", `/v1/studio/projects/${project.id}/exports`)],
  ["delete the project", (user) => user.call("DELETE", `/v1/studio/projects/${project.id}`)],
];

const EXPORT_ATTEMPTS: Attempt[] = [
  ["read the export", (user) => user.call("GET", `/v1/studio/exports/${exported.id}`)],
  ["follow the export", (user) => user.call("GET", `/v1/studio/exports/${exported.id}/events`)],
  ["cancel the export", (user) => user.call("POST", `/v1/studio/exports/${exported.id}/cancel`)],
];

test.describe.configure({ mode: "serial", timeout: 180000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(600000);
  const request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  owner = await Creator.funded(request);
  stranger = await Creator.funded(request);
  ownerJob = await owner.completedVideo();
  project = await createProject(owner, "Owner film");
  strangerProject = await createProject(stranger, "Stranger film");
  const imported = await json<StudioAsset>(
    await owner.call("POST", `/v1/studio/projects/${project.id}/assets/imports`, {
      jobId: ownerJob.id,
    }),
    202,
  );
  asset = await readyAsset(owner, project.id, imported.id);
  const track = project.document.tracks.find((item) => item.kind === "video");
  if (track === undefined) throw new Error("The project has no video track");
  const edited = await json<{ project: StudioProject }>(
    await owner.call("POST", `/v1/studio/projects/${project.id}/revisions`, {
      baseVersion: project.version,
      ops: [
        {
          op: "add_clip",
          trackId: track.id,
          clip: { assetId: asset.id, kind: "video", startMs: 0, durationMs: 2000 },
        },
      ],
    }),
    201,
  );
  project = edited.project;
  exported = await json<StudioExport>(
    await owner.call(
      "POST",
      `/v1/studio/projects/${project.id}/exports`,
      { resolution: "720p" },
      { "Idempotency-Key": randomUUID() },
    ),
    202,
  );
});

for (const [label, run] of PROJECT_ATTEMPTS) {
  test(`another user cannot ${label} of a Studio project`, async () => {
    await expectHidden(await run(stranger), "studio_project_not_found");
  });
}

for (const [label, run] of EXPORT_ATTEMPTS) {
  test(`another user cannot ${label} of a Studio export`, async () => {
    await expectHidden(await run(stranger), "studio_export_not_found");
  });
}

test("another user cannot import the owner's video into their own project", async () => {
  await expectHidden(
    await stranger.call("POST", `/v1/studio/projects/${strangerProject.id}/assets/imports`, {
      jobId: ownerJob.id,
    }),
    "studio_job_not_found",
  );
});

test("the owner's project and export are untouched by every attempt", async () => {
  const after = await json<StudioProject>(
    await owner.call("GET", `/v1/studio/projects/${project.id}`),
    200,
  );
  const exportAfter = await json<StudioExport>(
    await owner.call("GET", `/v1/studio/exports/${exported.id}`),
    200,
  );

  expect(after.version).toBe(project.version);
  expect(exportAfter.status).not.toBe("cancelled");
});

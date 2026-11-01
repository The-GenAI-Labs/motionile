import { Buffer } from "node:buffer";
import { randomUUID } from "node:crypto";

import { type APIResponse, expect, test } from "@playwright/test";

import { AuthApi } from "../../support/auth.js";
import { expectProblem } from "../../support/billing.js";
import {
  Creator,
  type JobProblem,
  prepareBuiltinVoice,
  withoutVolatileFields,
} from "../../support/generation.js";
import { formBody, postRaw } from "../../support/upload-transport.js";
import {
  canary,
  containsAny,
  notesText,
  readySource,
  type SourceRecord,
  startWorkspaceJob,
  workspaceJobBody,
} from "../../support/workspace-api.js";
import { PROBLEM_JSON } from "./support.js";

type Attempt = readonly [label: string, run: (user: Creator, id: string) => Promise<APIResponse>];

const WRITE_LIMIT = 30;
const MAX_URL_CHARS = 2048;
const MAX_TITLE_CHARS = 200;
const QUESTION = "How does a hash map handle collisions?";

const ATTEMPTS: Attempt[] = [
  ["read the source", (user, id) => user.call("GET", `/v1/knowledge/sources/${id}`)],
  [
    "preview the extracted passages of the source",
    (user, id) => user.call("GET", `/v1/knowledge/sources/${id}/preview`),
  ],
  [
    "preview a later page of the source",
    (user, id) => user.call("GET", `/v1/knowledge/sources/${id}/preview?offset=1&limit=20`),
  ],
  ["refresh the source", (user, id) => user.call("POST", `/v1/knowledge/sources/${id}/refresh`)],
  ["delete the source", (user, id) => user.call("DELETE", `/v1/knowledge/sources/${id}`)],
];

const ANONYMOUS_REQUESTS: readonly (readonly [string, string, Record<string, unknown>?])[] = [
  ["GET", "/v1/knowledge/sources"],
  ["POST", "/v1/knowledge/sources/urls", { url: "https://example.com/page" }],
  ["GET", "/v1/knowledge/sources/{id}"],
  ["GET", "/v1/knowledge/sources/{id}/preview"],
  ["POST", "/v1/knowledge/sources/{id}/refresh"],
  ["DELETE", "/v1/knowledge/sources/{id}"],
];

let owner: Creator;
let stranger: Creator;
let source: SourceRecord;
const titleCanary = canary("title");
const textCanary = canary("text");
const missingId = randomUUID();

async function problemOf(response: APIResponse): Promise<JobProblem> {
  return (await response.json()) as JobProblem;
}

test.describe.configure({ mode: "serial", timeout: 240000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(300000);
  const request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  owner = await Creator.funded(request);
  stranger = await Creator.funded(request);
  source = await readySource(
    owner,
    notesText("Hash map notes", textCanary),
    `Private notes ${titleCanary}`,
  );
});

test("the owner reads, previews and lists the source", async () => {
  const read = await owner.call("GET", `/v1/knowledge/sources/${source.id}`);
  const preview = await owner.call("GET", `/v1/knowledge/sources/${source.id}/preview`);
  const listed = (await (await owner.call("GET", "/v1/knowledge/sources?limit=100")).json()) as {
    items: SourceRecord[];
  };

  expect(read.status()).toBe(200);
  expect(preview.status()).toBe(200);
  expect(containsAny(await preview.text(), [textCanary])).toEqual([textCanary]);
  expect(listed.items.map((item) => item.id)).toContain(source.id);
});

for (const [label, run] of ATTEMPTS) {
  test(`another user cannot ${label} and gets the same 404 as for a missing source`, async () => {
    const foreign = await run(stranger, source.id);
    const missing = await run(stranger, missingId);

    await expectProblem(foreign, 404, "knowledge_source_not_found");
    expect(missing.status()).toBe(404);
    expect(foreign.headers()["content-type"]).toBe(PROBLEM_JSON);
    expect(withoutVolatileFields(await problemOf(foreign))).toEqual(
      withoutVolatileFields(await problemOf(missing)),
    );
    expect(containsAny(await foreign.text(), [titleCanary, textCanary])).toEqual([]);
  });
}

test("another user cannot attach the source to a job and gets the same 404 as for a missing source", async () => {
  const foreign = await stranger.createJob(workspaceJobBody(QUESTION, { sourceIds: [source.id] }));
  const missing = await stranger.createJob(workspaceJobBody(QUESTION, { sourceIds: [missingId] }));
  const mixed = await stranger.createJob(
    workspaceJobBody(QUESTION, { sourceIds: [missingId, source.id] }),
  );

  await expectProblem(foreign, 404, "knowledge_source_not_found");
  expect(missing.status()).toBe(404);
  expect(mixed.status()).toBe(404);
  expect(withoutVolatileFields(await problemOf(foreign))).toEqual(
    withoutVolatileFields(await problemOf(missing)),
  );
  expect(containsAny(await foreign.text(), [titleCanary, textCanary])).toEqual([]);
  expect((await stranger.jobs()).items).toEqual([]);
  expect((await stranger.session.wallet()).reserved).toBe(0);
});

test("another user cannot estimate a job with the source", async () => {
  const response = await stranger.call("POST", "/v1/jobs/estimate", {
    options: { durationSeconds: 20, sourceIds: [source.id] },
  });

  await expectProblem(response, 404, "knowledge_source_not_found");
});

test("the owner attaches the same source to a job and the job reports it", async () => {
  const job = await startWorkspaceJob(owner, QUESTION, { sourceIds: [source.id] });

  const read = await owner.fetchJob(job.id);
  const cancelled = await owner.cancel(job.id);

  expect(read.id).toBe(job.id);
  expect(cancelled.status()).toBe(202);
  await owner.waitForJob(job.id, ["cancelled"]);
});

test("the source of the owner is untouched by every attempt of the other user", async () => {
  const after = await owner.call("GET", `/v1/knowledge/sources/${source.id}`);
  const preview = await owner.call("GET", `/v1/knowledge/sources/${source.id}/preview`);

  expect(((await after.json()) as SourceRecord).status).toBe("ready");
  expect(((await preview.json()) as { totalChunks: number }).totalChunks).toBeGreaterThan(0);
});

test("the lists and filters of another user never contain the source", async () => {
  const lists = await Promise.all(
    ["", "?kind=document", "?status=ready", "?limit=100"].map((query) =>
      stranger.call("GET", `/v1/knowledge/sources${query}`),
    ),
  );

  for (const response of lists) {
    const text = await response.text();
    expect(response.status()).toBe(200);
    expect(containsAny(text, [titleCanary, source.id])).toEqual([]);
    expect((JSON.parse(text) as { items: unknown[] }).items).toEqual([]);
  }
});

test("a source id that is not a UUID answers 422, never a lookup", async () => {
  const response = await stranger.call("GET", "/v1/knowledge/sources/not-a-uuid");

  await expectProblem(response, 422, "validation_failed");
});

for (const [method, template, body] of ANONYMOUS_REQUESTS) {
  const path = template.replace("{id}", missingId);
  test(`${method} ${template} answers 401 without a session`, async ({ request }) => {
    const anonymous = new AuthApi(request);

    const response = await anonymous.send(method, path, body);

    await expectProblem(response, 401, "unauthenticated");
  });
}

for (const [label, body, field] of [
  [
    "a URL longer than 2048 characters",
    { url: `https://example.com/${"a".repeat(MAX_URL_CHARS)}` },
    "url",
  ],
  ["a missing URL", {}, "url"],
  ["an extra user id", { url: "https://example.com/page", userId: randomUUID() }, "userId"],
  ["a URL that is not text", { url: 7 }, "url"],
] as const) {
  test(`adding a URL source with ${label} is rejected with 422`, async () => {
    const response = await stranger.call("POST", "/v1/knowledge/sources/urls", body);

    await expectProblem(response, 422, "validation_failed");
    expect(((await response.json()) as JobProblem).errors?.map((e) => e.field).join(" ")).toContain(
      field,
    );
  });
}

test("a source title longer than 200 characters is rejected as a form field and nothing is stored", async () => {
  const boundary = "titleboundary";
  const body = formBody(
    boundary,
    { name: "notes.md", mimeType: "text/markdown", buffer: Buffer.from("# Notes\n\nText.\n") },
    { title: "t".repeat(MAX_TITLE_CHARS + 1) },
  );

  const response = await postRaw(
    stranger.auth,
    "/v1/knowledge/sources/uploads",
    `multipart/form-data; boundary=${boundary}`,
    body,
  );

  expect(response.status, response.body).toBe(422);
  expect(JSON.parse(response.body)).toMatchObject({ code: "validation_failed" });
  const listed = (await (await stranger.call("GET", "/v1/knowledge/sources")).json()) as {
    items: unknown[];
  };
  expect(listed.items).toEqual([]);
});

test("a title of exactly 200 characters sent as a form field is accepted and used", async () => {
  const boundary = "okboundary";
  const title = "t".repeat(MAX_TITLE_CHARS);
  const body = formBody(
    boundary,
    {
      name: "notes.md",
      mimeType: "text/markdown",
      buffer: Buffer.from(notesText("Titled notes", canary("titled"))),
    },
    { title },
  );

  const response = await postRaw(
    owner.auth,
    "/v1/knowledge/sources/uploads",
    `multipart/form-data; boundary=${boundary}`,
    body,
  );

  expect(response.status, response.body).toBe(201);
  expect((JSON.parse(response.body) as SourceRecord).title).toBe(title);
});

test("knowledge.write answers 429 with Retry-After after 30 writes in an hour and spares other users", async ({
  playwright,
}) => {
  const request = await playwright.request.newContext();
  const writer = await Creator.signup(request);
  const bystander = await Creator.signup(request);

  const statuses: number[] = [];
  for (let attempt = 0; attempt < WRITE_LIMIT; attempt += 1) {
    const response = await writer.call("POST", `/v1/knowledge/sources/${randomUUID()}/refresh`);
    statuses.push(response.status());
  }
  const limited = await writer.call("POST", "/v1/knowledge/sources/urls", {
    url: "https://example.com/limited",
  });
  const other = await bystander.call("POST", `/v1/knowledge/sources/${randomUUID()}/refresh`);

  expect(new Set(statuses)).toEqual(new Set([404]));
  await expectProblem(limited, 429, "rate_limited");
  expect(Number(limited.headers()["retry-after"])).toBeGreaterThanOrEqual(1);
  expect(limited.headers()["ratelimit-limit"]).toBe(String(WRITE_LIMIT));
  expect(other.status()).toBe(404);
  const listed = (await (await writer.call("GET", "/v1/knowledge/sources")).json()) as {
    items: unknown[];
  };
  expect(listed.items).toEqual([]);
});

import { randomUUID } from "node:crypto";

import { type APIResponse, expect, test } from "@playwright/test";

import { AuthApi } from "../../support/auth.js";
import { expectProblem } from "../../support/billing.js";
import {
  Creator,
  type Job,
  type JobProblem,
  prepareBuiltinVoice,
  withoutVolatileFields,
} from "../../support/generation.js";
import {
  canary,
  containsAny,
  createMemory,
  notesText,
  readDetail,
  readySource,
  startWorkspaceJob,
} from "../../support/workspace-api.js";
import { PROBLEM_JSON } from "./support.js";

const FEEDBACK_LIMIT = 30;
const MAX_COMMENT_CHARS = 1000;
const NINE_TAGS = [
  "accurate",
  "clear",
  "engaging",
  "well_paced",
  "good_visuals",
  "good_voice",
  "inaccurate",
  "confusing",
  "too_fast",
];
const QUESTION = "How does a hash map handle collisions?";

const INVALID_FEEDBACK: readonly (readonly [string, Record<string, unknown>, string])[] = [
  ["a rating of 0", { rating: 0 }, "rating"],
  ["a rating of 6", { rating: 6 }, "rating"],
  ["a rating that is text", { rating: "5" }, "rating"],
  ["a missing rating", { tags: ["clear"] }, "rating"],
  ["nine tags", { rating: 4, tags: NINE_TAGS }, "tags"],
  ["a repeated tag", { rating: 4, tags: ["clear", "clear"] }, "tags"],
  ["an unknown tag", { rating: 4, tags: ["delightful"] }, "tags"],
  [
    "a comment of 1001 characters",
    { rating: 4, comment: "c".repeat(MAX_COMMENT_CHARS + 1) },
    "comment",
  ],
  ["a client supplied user id", { rating: 4, userId: randomUUID() }, "userId"],
  ["a client supplied job id", { rating: 4, jobId: randomUUID() }, "jobId"],
];

let owner: Creator;
let stranger: Creator;
let job: Job;
const memoryCanary = canary("memory");
const sourceCanary = canary("source");
const sourceTitleCanary = canary("title");
const missingId = randomUUID();

async function problemOf(response: APIResponse): Promise<JobProblem> {
  return (await response.json()) as JobProblem;
}

test.describe.configure({ mode: "serial", timeout: 300000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(420000);
  const request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  owner = await Creator.funded(request);
  stranger = await Creator.funded(request);
  await createMemory(owner, `Greet the audience with the ${memoryCanary} phrase`);
  const source = await readySource(
    owner,
    notesText("Collision notes", sourceCanary),
    `Collision notes ${sourceTitleCanary}`,
  );
  const started = await startWorkspaceJob(owner, QUESTION, { sourceIds: [source.id] });
  job = await owner.waitForJob(started.id, ["awaiting_approval"]);
});

test("the owner sees what the job used", async () => {
  const detail = await readDetail(owner, job.id);

  expect(detail.usedMemories.map((memory) => memory.content).join(" ")).toContain(memoryCanary);
  expect(detail.usedSources.map((used) => used.title).join(" ")).toContain(sourceTitleCanary);
  expect(detail.feedback).toBeNull();
});

test("another user cannot read the job and its used memories, sources and skills", async () => {
  const foreign = await stranger.call("GET", `/v1/jobs/${job.id}`);
  const missing = await stranger.call("GET", `/v1/jobs/${missingId}`);

  await expectProblem(foreign, 404, "job_not_found");
  expect(withoutVolatileFields(await problemOf(foreign))).toEqual(
    withoutVolatileFields(await problemOf(missing)),
  );
  expect(
    containsAny(await foreign.text(), [memoryCanary, sourceCanary, sourceTitleCanary]),
  ).toEqual([]);
});

test("another user cannot leave feedback on the job and gets the same 404 as for a missing job", async () => {
  const body = { rating: 1, tags: ["inaccurate"], comment: "Overwritten by someone else" };

  const foreign = await stranger.call("POST", `/v1/jobs/${job.id}/feedback`, body);
  const missing = await stranger.call("POST", `/v1/jobs/${missingId}/feedback`, body);

  await expectProblem(foreign, 404, "job_not_found");
  expect(missing.status()).toBe(404);
  expect(foreign.headers()["content-type"]).toBe(PROBLEM_JSON);
  expect(withoutVolatileFields(await problemOf(foreign))).toEqual(
    withoutVolatileFields(await problemOf(missing)),
  );
});

test("another user cannot read feedback of the job and gets the same 404 as for a missing job", async () => {
  const foreign = await stranger.call("GET", `/v1/jobs/${job.id}/feedback`);
  const missing = await stranger.call("GET", `/v1/jobs/${missingId}/feedback`);

  await expectProblem(foreign, 404, "job_not_found");
  expect(withoutVolatileFields(await problemOf(foreign))).toEqual(
    withoutVolatileFields(await problemOf(missing)),
  );
});

test("the owner cannot rate a video that is not finished and nothing is stored", async () => {
  const rejected = await owner.call("POST", `/v1/jobs/${job.id}/feedback`, {
    rating: 5,
    comment: "Looks great already",
  });
  const read = await owner.call("GET", `/v1/jobs/${job.id}/feedback`);

  await expectProblem(rejected, 409, "feedback_not_allowed");
  await expectProblem(read, 404, "feedback_not_found");
  expect((await readDetail(owner, job.id)).feedback).toBeNull();
});

test("the job and the list of another user never contain the used material", async () => {
  const jobs = await stranger.call("GET", "/v1/jobs?limit=100");
  const library = await stranger.call("GET", "/v1/library?limit=100");

  expect(
    containsAny(await jobs.text(), [memoryCanary, sourceCanary, sourceTitleCanary, job.id]),
  ).toEqual([]);
  expect(containsAny(await library.text(), [memoryCanary, sourceCanary, job.id])).toEqual([]);
});

test("another user cannot open the event stream of the job", async () => {
  const foreign = await stranger.events(job.id);
  const missing = await stranger.events(missingId);

  await expectProblem(foreign, 404, "job_not_found");
  expect(missing.status()).toBe(404);
});

for (const [label, body, field] of INVALID_FEEDBACK) {
  test(`feedback with ${label} is rejected with 422 before any lookup`, async () => {
    const response = await owner.call("POST", `/v1/jobs/${missingId}/feedback`, body);

    await expectProblem(response, 422, "validation_failed");
    expect((await problemOf(response)).errors?.map((error) => error.field).join(" ")).toContain(
      field,
    );
  });
}

test("a comment of exactly 1000 characters and eight tags pass validation", async () => {
  const response = await owner.call("POST", `/v1/jobs/${job.id}/feedback`, {
    rating: 5,
    tags: NINE_TAGS.slice(0, 8),
    comment: "c".repeat(MAX_COMMENT_CHARS),
  });

  await expectProblem(response, 409, "feedback_not_allowed");
});

test("a job id that is not a UUID answers 422 for both feedback routes", async () => {
  const posted = await owner.call("POST", "/v1/jobs/not-a-uuid/feedback", { rating: 4 });
  const read = await owner.call("GET", "/v1/jobs/not-a-uuid/feedback");

  await expectProblem(posted, 422, "validation_failed");
  await expectProblem(read, 422, "validation_failed");
});

for (const [method, path, body] of [
  ["POST", `/v1/jobs/${missingId}/feedback`, { rating: 4 }],
  ["GET", `/v1/jobs/${missingId}/feedback`, undefined],
] as const) {
  test(`${method} /v1/jobs/{id}/feedback answers 401 without a session`, async ({ request }) => {
    const anonymous = new AuthApi(request);

    const response = await anonymous.send(method, path, body);

    await expectProblem(response, 401, "unauthenticated");
  });
}

test("feedback.write answers 429 with Retry-After after 30 writes in an hour and spares other users", async ({
  playwright,
}) => {
  const request = await playwright.request.newContext();
  const writer = await Creator.signup(request);
  const bystander = await Creator.signup(request);

  const statuses: number[] = [];
  for (let attempt = 0; attempt < FEEDBACK_LIMIT; attempt += 1) {
    const response = await writer.call("POST", `/v1/jobs/${randomUUID()}/feedback`, { rating: 3 });
    statuses.push(response.status());
  }
  const limited = await writer.call("POST", `/v1/jobs/${randomUUID()}/feedback`, { rating: 3 });
  const other = await bystander.call("POST", `/v1/jobs/${randomUUID()}/feedback`, { rating: 3 });

  expect(new Set(statuses)).toEqual(new Set([404]));
  await expectProblem(limited, 429, "rate_limited");
  expect(Number(limited.headers()["retry-after"])).toBeGreaterThanOrEqual(1);
  expect(limited.headers()["ratelimit-limit"]).toBe(String(FEEDBACK_LIMIT));
  expect(other.status()).toBe(404);
});

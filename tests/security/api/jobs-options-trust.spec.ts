import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import { Creator, type JobProblem, prepareBuiltinVoice } from "../../support/generation.js";

interface PricedEstimate {
  credits: number;
  webSearch: string;
  webSearchCredits: number;
  preview: boolean;
  previewCredits: number;
  parameters: { webSearchCredits: number; previewCredits: number };
}

const DURATION_SECONDS = 20;
const MAX_SOURCES = 10;
const MAX_PINNED = 6;

const INVALID_OPTIONS: readonly (readonly [string, Record<string, unknown>, string])[] = [
  [
    "eleven source ids",
    { sourceIds: Array.from({ length: MAX_SOURCES + 1 }, () => randomUUID()) },
    "sourceIds",
  ],
  [
    "a repeated source id",
    {
      sourceIds: [
        randomUUID(),
        "00000000-0000-4000-8000-000000000001",
        "00000000-0000-4000-8000-000000000001",
      ],
    },
    "options",
  ],
  [
    "seven pinned skill ids",
    { pinnedSkillIds: Array.from({ length: MAX_PINNED + 1 }, () => randomUUID()) },
    "pinnedSkillIds",
  ],
  ["a source id that is not a UUID", { sourceIds: ["not-a-uuid"] }, "sourceIds"],
  ["an unknown web search mode", { webSearch: "sometimes" }, "webSearch"],
  ["a client supplied web search price", { webSearchCredits: 0 }, "webSearchCredits"],
  ["a client supplied preview price", { previewCredits: 0 }, "previewCredits"],
  ["a client supplied total", { credits: 1 }, "credits"],
  ["a client supplied user id", { userId: randomUUID() }, "userId"],
  ["a preview flag that is not a boolean", { preview: "yes" }, "preview"],
];

let user: Creator;

async function estimateWith(options: Record<string, unknown>): Promise<PricedEstimate> {
  const response = await user.call("POST", "/v1/jobs/estimate", {
    options: { durationSeconds: DURATION_SECONDS, ...options },
  });
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()) as PricedEstimate;
}

test.describe.configure({ mode: "serial", timeout: 180000 });

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  user = await Creator.signup(request);
});

test("the default estimate includes exactly the published web search premium", async () => {
  const automatic = await estimateWith({});
  const off = await estimateWith({ webSearch: "off" });

  expect(automatic.webSearch).toBe("auto");
  expect(automatic.webSearchCredits).toBe(automatic.parameters.webSearchCredits);
  expect(automatic.webSearchCredits).toBeGreaterThan(0);
  expect(automatic.credits - off.credits).toBe(automatic.parameters.webSearchCredits);
});

test("searching on every video costs the same as letting Motionile decide and turning it off removes the premium", async () => {
  const always = await estimateWith({ webSearch: "on" });
  const automatic = await estimateWith({ webSearch: "auto" });
  const off = await estimateWith({ webSearch: "off" });

  expect(always.credits).toBe(automatic.credits);
  expect(off.webSearch).toBe("off");
  expect(off.webSearchCredits).toBe(0);
  expect(off.preview).toBe(false);
  expect(off.previewCredits).toBe(0);
});

test("an estimate naming a source the user does not own is refused with 404", async () => {
  const response = await user.call("POST", "/v1/jobs/estimate", {
    options: { durationSeconds: DURATION_SECONDS, sourceIds: [randomUUID()] },
  });

  await expectProblem(response, 404, "knowledge_source_not_found");
});

for (const [label, options, field] of INVALID_OPTIONS) {
  test(`an estimate with ${label} is rejected with 422 and a field error`, async () => {
    const response = await user.call("POST", "/v1/jobs/estimate", {
      options: { durationSeconds: DURATION_SECONDS, ...options },
    });

    await expectProblem(response, 422, "validation_failed");
    const problem = (await response.json()) as JobProblem;
    expect(problem.errors?.map((error) => error.field).join(" ")).toContain(field);
  });
}

test("creating a job with invalid options is rejected with 422 and reserves nothing", async () => {
  for (const [, options] of INVALID_OPTIONS.slice(0, 3)) {
    const response = await user.createJob({
      query: "How does a hash map handle collisions?",
      options: { durationSeconds: DURATION_SECONDS, ...options },
    });

    await expectProblem(response, 422, "validation_failed");
  }
  expect((await user.session.wallet()).reserved).toBe(0);
  expect((await user.jobs()).items).toEqual([]);
});

test("a client cannot ask for a preview price on an estimate or on a job", async () => {
  const estimate = await user.call("POST", "/v1/jobs/estimate", {
    options: {
      durationSeconds: DURATION_SECONDS,
      preview: true,
      pinnedSkillIds: [randomUUID()],
    },
  });
  const created = await user.createJob({
    query: "How does a hash map handle collisions?",
    options: {
      durationSeconds: DURATION_SECONDS,
      preview: true,
      pinnedSkillIds: [randomUUID()],
    },
  });

  for (const response of [estimate, created]) {
    await expectProblem(response, 422, "validation_failed");
    const problem = (await response.json()) as JobProblem;
    expect(problem.errors?.map((error) => error.field).join(" ")).toContain("preview");
  }
  expect((await user.session.wallet()).reserved).toBe(0);
  expect((await user.jobs()).items).toEqual([]);
});

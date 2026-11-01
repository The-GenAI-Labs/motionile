import { randomUUID } from "node:crypto";

import { type APIResponse, expect, test } from "@playwright/test";

import { AuthApi } from "../../support/auth.js";
import { expectProblem } from "../../support/billing.js";
import { Creator, type JobProblem, withoutVolatileFields } from "../../support/generation.js";
import {
  canary,
  containsAny,
  type PinProblem,
  readSkill,
  skillName,
  type SkillRecord,
  waitForScan,
  workspaceJobBody,
} from "../../support/workspace-api.js";
import { PROBLEM_JSON } from "./support.js";

type Attempt = readonly [label: string, run: (user: Creator, id: string) => Promise<APIResponse>];

const QUESTION = "How does a hash map handle collisions?";
const TRY_LIMIT = 10;
const MAX_NAME_CHARS = 64;
const MAX_DESCRIPTION_CHARS = 1024;
const MAX_BODY_CHARS = 20000;
const ownName = skillName("owned");
const secret = canary("skill");

function draft(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    name: ownName,
    description: "Keeps scenes calm and readable for every explainer.",
    layer: "visual",
    body: `# Calm scenes\n\nUse one idea per scene and keep the ${secret} cue subtle.\n`,
    ...overrides,
  };
}

const ATTEMPTS: Attempt[] = [
  ["read the skill", (user, id) => user.call("GET", `/v1/skills/${id}`)],
  ["save a new version of the skill", (user, id) => user.call("PUT", `/v1/skills/${id}`, draft())],
  ["list the versions of the skill", (user, id) => user.call("GET", `/v1/skills/${id}/versions`)],
  ["read a version of the skill", (user, id) => user.call("GET", `/v1/skills/${id}/versions/1`)],
  [
    "roll the skill back",
    (user, id) => user.call("POST", `/v1/skills/${id}/rollback`, { version: 1 }),
  ],
  ["enable the skill", (user, id) => user.call("POST", `/v1/skills/${id}/enable`)],
  ["disable the skill", (user, id) => user.call("POST", `/v1/skills/${id}/disable`)],
  ["export the skill", (user, id) => user.call("GET", `/v1/skills/${id}/export`)],
  [
    "export version one of the skill",
    (user, id) => user.call("GET", `/v1/skills/${id}/export?version=1`),
  ],
  ["delete the skill", (user, id) => user.call("DELETE", `/v1/skills/${id}`)],
];

const ANONYMOUS_REQUESTS: readonly (readonly [string, string, Record<string, unknown>?])[] = [
  ["GET", "/v1/skills"],
  ["POST", "/v1/skills", draft()],
  ["GET", "/v1/skills/{id}"],
  ["PUT", "/v1/skills/{id}", draft()],
  ["GET", "/v1/skills/{id}/versions"],
  ["GET", "/v1/skills/{id}/versions/1"],
  ["POST", "/v1/skills/{id}/rollback", { version: 1 }],
  ["POST", "/v1/skills/{id}/enable"],
  ["POST", "/v1/skills/{id}/disable"],
  ["DELETE", "/v1/skills/{id}"],
  ["GET", "/v1/skills/{id}/export"],
  ["POST", "/v1/skills/{id}/try", { query: QUESTION }],
  ["POST", "/v1/skills/validate/draft", draft()],
];

const INVALID_DRAFTS: readonly (readonly [string, Record<string, unknown>])[] = [
  ["a name of 65 characters", { name: "n".repeat(MAX_NAME_CHARS + 1) }],
  ["a name with capital letters and spaces", { name: "Not A Valid Name" }],
  ["a description of 1025 characters", { description: "d".repeat(MAX_DESCRIPTION_CHARS + 1) }],
  ["a body of 20001 characters", { body: "b".repeat(MAX_BODY_CHARS + 1) }],
  ["an empty body", { body: "" }],
  ["an unknown layer", { layer: "root" }],
  ["a client supplied owner", { owner: randomUUID() }],
  ["a client supplied scan status", { scanStatus: "passed" }],
  ["a scripts directory", { files: [{ path: "scripts/run.js", content: "console.log(1)" }] }],
  ["a path traversal in a file", { files: [{ path: "../escape.md", content: "# escaped" }] }],
  ["tokens on a visual skill", { tokens: "color: #ffffff" }],
];

let owner: Creator;
let stranger: Creator;
let drafter: Creator;
let skill: SkillRecord;
const missingId = randomUUID();

async function problemOf(response: APIResponse): Promise<PinProblem> {
  return (await response.json()) as PinProblem;
}

function withoutSkillId(problem: PinProblem): Record<string, unknown> {
  const copy: Record<string, unknown> = { ...withoutVolatileFields(problem) };
  delete copy["skillId"];
  return copy;
}

test.describe.configure({ mode: "serial", timeout: 240000 });

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext();
  owner = await Creator.signup(request);
  stranger = await Creator.signup(request);
  drafter = await Creator.signup(request);
  const created = await owner.call("POST", "/v1/skills", draft());
  expect(created.status(), await created.text()).toBe(201);
  skill = await waitForScan(owner, ((await created.json()) as SkillRecord).id, "passed");
});

test("the owner reads, exports and lists the skill", async () => {
  const exported = await owner.call("GET", `/v1/skills/${skill.id}/export`);
  const listed = (await (await owner.call("GET", "/v1/skills?limit=100")).json()) as {
    items: SkillRecord[];
  };

  expect(exported.status()).toBe(200);
  expect(exported.headers()["content-type"]).toBe("application/zip");
  expect(exported.headers()["cache-control"]).toContain("no-store");
  expect(listed.items.map((item) => item.id)).toContain(skill.id);
});

for (const [label, run] of ATTEMPTS) {
  test(`another user cannot ${label} and gets the same 404 as for a missing skill`, async () => {
    const foreign = await run(stranger, skill.id);
    const missing = await run(stranger, missingId);

    expect(foreign.status(), await foreign.text()).toBe(404);
    expect(missing.status()).toBe(404);
    expect(foreign.headers()["content-type"]).toBe(PROBLEM_JSON);
    expect(withoutVolatileFields(await problemOf(foreign))).toEqual(
      withoutVolatileFields(await problemOf(missing)),
    );
    expect(containsAny(await foreign.text(), [secret, skill.slug])).toEqual([]);
  });
}

test("another user cannot try the skill and gets the same refusal as for a missing skill", async () => {
  const attempt = (id: string): Promise<APIResponse> =>
    stranger.call(
      "POST",
      `/v1/skills/${id}/try`,
      { query: QUESTION },
      { "Idempotency-Key": randomUUID() },
    );

  const foreign = await attempt(skill.id);
  const missing = await attempt(missingId);

  await expectProblem(foreign, 422, "pinned_skills_unfit");
  expect((await problemOf(foreign)).reason).toBe("pin_not_found");
  expect(withoutSkillId(await problemOf(foreign))).toEqual(
    withoutSkillId(await problemOf(missing)),
  );
  expect(containsAny(await foreign.text(), [secret, skill.slug])).toEqual([]);
  expect((await stranger.jobs()).items).toEqual([]);
});

test("another user cannot pin the skill in a job and gets the same refusal as for a missing skill", async () => {
  const foreign = await stranger.createJob(
    workspaceJobBody(QUESTION, { pinnedSkillIds: [skill.id] }),
  );
  const missing = await stranger.createJob(
    workspaceJobBody(QUESTION, { pinnedSkillIds: [missingId] }),
  );

  await expectProblem(foreign, 422, "pinned_skills_unfit");
  expect((await problemOf(foreign)).reason).toBe("pin_not_found");
  expect(withoutSkillId(await problemOf(foreign))).toEqual(
    withoutSkillId(await problemOf(missing)),
  );
  expect(containsAny(await foreign.text(), [secret, skill.slug])).toEqual([]);
  expect((await stranger.jobs()).items).toEqual([]);
  expect((await stranger.session.wallet()).reserved).toBe(0);
});

test("the skill of the owner is untouched by every attempt of the other user", async () => {
  const after = await readSkill(owner, skill.id);

  expect(after.enabled).toBe(true);
  expect(after.latestVersion).toBe(1);
  expect(after.latestScanStatus).toBe("passed");
  expect(after.currentVersion).toBe(1);
});

test("the list of another user never contains the skill and shows built-in skills without any text", async () => {
  const response = await stranger.call("GET", "/v1/skills?limit=100");
  const text = await response.text();
  const listing = JSON.parse(text) as {
    items: unknown[];
    system: Record<string, unknown>[];
  };

  expect(response.status()).toBe(200);
  expect(listing.items).toEqual([]);
  expect(containsAny(text, [secret, skill.slug, skill.id])).toEqual([]);
  expect(listing.system.length).toBeGreaterThan(0);
  for (const summary of listing.system) {
    expect(Object.keys(summary).sort()).toEqual(["description", "id", "layer", "name", "slug"]);
  }
});

test("a skill id that is not a UUID answers 422, never a lookup", async () => {
  const response = await stranger.call("GET", "/v1/skills/not-a-uuid");

  await expectProblem(response, 422, "validation_failed");
});

test("ordinary users cannot read the flagged skill queue or override a scan", async () => {
  const queue = await stranger.call("GET", "/v1/admin/skills/flagged");
  const override = await owner.call("POST", `/v1/admin/skills/versions/${randomUUID()}/override`, {
    reason: "I would like my own skill released",
  });

  expect(queue.status()).toBe(403);
  expect(override.status()).toBe(403);
  expect(containsAny(await queue.text(), [secret])).toEqual([]);
});

for (const [method, template, body] of ANONYMOUS_REQUESTS) {
  const path = template.replace("{id}", missingId);
  test(`${method} ${template} answers 401 without a session`, async ({ request }) => {
    const anonymous = new AuthApi(request);

    const response = await anonymous.send(method, path, body, { "Idempotency-Key": randomUUID() });

    await expectProblem(response, 401, "unauthenticated");
  });
}

for (const [label, overrides] of INVALID_DRAFTS) {
  test(`creating a skill with ${label} is rejected with 422 and creates nothing`, async () => {
    const response = await drafter.call("POST", "/v1/skills", draft(overrides));

    expect(response.status(), await response.text()).toBe(422);
    expect(response.headers()["content-type"]).toBe(PROBLEM_JSON);
    expect(((await response.json()) as JobProblem).code).toMatch(
      /^(validation_failed|skill_invalid)$/,
    );
    const listed = (await (await drafter.call("GET", "/v1/skills")).json()) as { items: unknown[] };
    expect(listed.items).toEqual([]);
  });
}

test("validating a draft saves nothing even when it is valid", async () => {
  const response = await drafter.call("POST", "/v1/skills/validate/draft", draft());
  const listed = (await (await drafter.call("GET", "/v1/skills")).json()) as { items: unknown[] };

  expect(response.status()).toBe(200);
  expect(((await response.json()) as { valid: boolean }).valid).toBe(true);
  expect(listed.items).toEqual([]);
});

test("skills.try answers 429 with Retry-After after 10 previews in an hour and spares other users", async ({
  playwright,
}) => {
  const request = await playwright.request.newContext();
  const tryer = await Creator.signup(request);
  const bystander = await Creator.signup(request);
  const attempt = (user: Creator): Promise<APIResponse> =>
    user.call(
      "POST",
      `/v1/skills/${randomUUID()}/try`,
      { query: QUESTION },
      { "Idempotency-Key": randomUUID() },
    );

  const statuses: number[] = [];
  for (let count = 0; count < TRY_LIMIT; count += 1) {
    statuses.push((await attempt(tryer)).status());
  }
  const limited = await attempt(tryer);
  const other = await attempt(bystander);

  expect(new Set(statuses)).toEqual(new Set([422]));
  await expectProblem(limited, 429, "rate_limited");
  expect(Number(limited.headers()["retry-after"])).toBeGreaterThanOrEqual(1);
  expect(limited.headers()["ratelimit-limit"]).toBe(String(TRY_LIMIT));
  expect(other.status()).toBe(422);
  expect((await tryer.jobs()).items).toEqual([]);
});

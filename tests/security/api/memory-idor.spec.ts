import { randomUUID } from "node:crypto";

import { type APIResponse, expect, test } from "@playwright/test";

import { AuthApi } from "../../support/auth.js";
import { expectProblem } from "../../support/billing.js";
import { Creator, type JobProblem, withoutVolatileFields } from "../../support/generation.js";
import {
  canary,
  containsAny,
  createMemory,
  type MemoryRecord,
} from "../../support/workspace-api.js";
import { PROBLEM_JSON } from "./support.js";

type Attempt = readonly [label: string, run: (user: Creator, id: string) => Promise<APIResponse>];

const MAX_CONTENT = 500;
const WRITE_LIMIT = 60;

const ATTEMPTS: Attempt[] = [
  ["read the memory", (user, id) => user.call("GET", `/v1/memory/${id}`)],
  [
    "edit the memory",
    (user, id) => user.call("PATCH", `/v1/memory/${id}`, { content: "hijacked" }),
  ],
  [
    "change the kind of the memory",
    (user, id) => user.call("PATCH", `/v1/memory/${id}`, { kind: "fact" }),
  ],
  ["delete the memory", (user, id) => user.call("DELETE", `/v1/memory/${id}`)],
  ["approve the memory", (user, id) => user.call("POST", `/v1/memory/${id}/approve`)],
  [
    "approve the memory with replacement text",
    (user, id) => user.call("POST", `/v1/memory/${id}/approve`, { content: "replaced" }),
  ],
  ["reject the memory", (user, id) => user.call("POST", `/v1/memory/${id}/reject`)],
];

const ANONYMOUS_REQUESTS: readonly (readonly [string, string, Record<string, unknown>?])[] = [
  ["GET", "/v1/memory"],
  ["POST", "/v1/memory", { kind: "preference", content: "anything" }],
  ["DELETE", "/v1/memory"],
  ["GET", "/v1/memory/summary"],
  ["GET", "/v1/memory/{id}"],
  ["PATCH", "/v1/memory/{id}", { content: "anything" }],
  ["DELETE", "/v1/memory/{id}"],
  ["POST", "/v1/memory/{id}/approve"],
  ["POST", "/v1/memory/{id}/reject"],
];

const INVALID_BODIES: readonly (readonly [string, Record<string, unknown>, string])[] = [
  ["content of 501 characters", { kind: "fact", content: "m".repeat(MAX_CONTENT + 1) }, "content"],
  ["empty content", { kind: "fact", content: "" }, "content"],
  ["whitespace only content", { kind: "fact", content: "     " }, "content"],
  ["an unknown kind", { kind: "secret", content: "valid text" }, "kind"],
  ["a client supplied status", { kind: "fact", content: "valid text", status: "active" }, "status"],
  [
    "a client supplied user id",
    { kind: "fact", content: "valid text", userId: randomUUID() },
    "userId",
  ],
  ["a client supplied source", { kind: "fact", content: "valid text", source: "job" }, "source"],
  ["content that is not text", { kind: "fact", content: 12 }, "content"],
];

let owner: Creator;
let stranger: Creator;
let validator: Creator;
let memory: MemoryRecord;
const secret = canary("memory");
const missingId = randomUUID();

async function problemOf(response: APIResponse): Promise<JobProblem> {
  return (await response.json()) as JobProblem;
}

test.describe.configure({ mode: "serial", timeout: 180000 });

test.beforeAll(async ({ playwright }) => {
  const request = await playwright.request.newContext();
  owner = await Creator.signup(request);
  stranger = await Creator.signup(request);
  validator = await Creator.signup(request);
  memory = await createMemory(owner, `Always open with the ${secret} greeting`, "preference");
});

test("the owner reads, lists and counts the memory", async () => {
  const read = await owner.call("GET", `/v1/memory/${memory.id}`);
  const listed = (await (await owner.call("GET", "/v1/memory?limit=100")).json()) as {
    items: MemoryRecord[];
  };
  const summary = (await (await owner.call("GET", "/v1/memory/summary")).json()) as {
    counts: { active: number };
  };

  expect(read.status()).toBe(200);
  expect(listed.items.map((item) => item.id)).toContain(memory.id);
  expect(summary.counts.active).toBe(1);
});

for (const [label, run] of ATTEMPTS) {
  test(`another user cannot ${label} and gets the same 404 as for a missing memory`, async () => {
    const foreign = await run(stranger, memory.id);
    const missing = await run(stranger, missingId);

    await expectProblem(foreign, 404, "memory_not_found");
    expect(missing.status()).toBe(404);
    expect(foreign.headers()["content-type"]).toBe(PROBLEM_JSON);
    expect(withoutVolatileFields(await problemOf(foreign))).toEqual(
      withoutVolatileFields(await problemOf(missing)),
    );
    expect(containsAny(await foreign.text(), [secret])).toEqual([]);
  });
}

test("the memory of the owner is untouched by every attempt of the other user", async () => {
  const after = (await (await owner.call("GET", `/v1/memory/${memory.id}`)).json()) as MemoryRecord;

  expect(after.content).toBe(memory.content);
  expect(after.kind).toBe(memory.kind);
  expect(after.status).toBe("active");
  expect(after.updatedAt).toBe(memory.updatedAt);
});

test("the lists, filters and summary of another user never contain the memory", async () => {
  const lists = await Promise.all(
    ["", "?status=active", "?kind=preference", "?status=proposed", "?limit=100"].map((query) =>
      stranger.call("GET", `/v1/memory${query}`),
    ),
  );
  const summary = await stranger.call("GET", "/v1/memory/summary");

  for (const response of lists) {
    expect(response.status()).toBe(200);
    const text = await response.text();
    expect(containsAny(text, [secret, memory.id])).toEqual([]);
    expect((JSON.parse(text) as { items: unknown[] }).items).toEqual([]);
  }
  expect(((await summary.json()) as { counts: Record<string, number> }).counts).toEqual({
    active: 0,
    proposed: 0,
    rejected: 0,
  });
});

test("clearing the memories of another user deletes nothing of the owner", async () => {
  const cleared = await stranger.call("DELETE", "/v1/memory");
  const clearedActive = await stranger.call("DELETE", "/v1/memory?status=active");

  expect(((await cleared.json()) as { deleted: number }).deleted).toBe(0);
  expect(((await clearedActive.json()) as { deleted: number }).deleted).toBe(0);
  expect((await owner.call("GET", `/v1/memory/${memory.id}`)).status()).toBe(200);
});

test("a memory id that is not a UUID answers 422, never a lookup", async () => {
  const response = await stranger.call("GET", "/v1/memory/not-a-uuid");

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

for (const [label, body, field] of INVALID_BODIES) {
  test(`creating a memory with ${label} is rejected with 422 and creates nothing`, async () => {
    const response = await validator.call("POST", "/v1/memory", body);

    await expectProblem(response, 422, "validation_failed");
    const problem = (await response.json()) as JobProblem;
    expect(problem.errors?.map((error) => error.field).join(" ")).toContain(field);
    const summary = (await (await validator.call("GET", "/v1/memory/summary")).json()) as {
      counts: { active: number };
    };
    expect(summary.counts.active).toBe(0);
  });
}

test("a memory of exactly 500 characters is accepted and one of 501 is not", async ({
  playwright,
}) => {
  const user = await Creator.signup(await playwright.request.newContext());
  const exact = `${canary("limit")} ${"x".repeat(MAX_CONTENT)}`.slice(0, MAX_CONTENT);

  const accepted = await user.call("POST", "/v1/memory", { kind: "fact", content: exact });
  const rejected = await user.call("POST", "/v1/memory", {
    kind: "fact",
    content: `${exact}y`,
  });

  expect(accepted.status(), await accepted.text()).toBe(201);
  expect(((await accepted.json()) as MemoryRecord).content).toHaveLength(MAX_CONTENT);
  await expectProblem(rejected, 422, "validation_failed");
});

for (const [label, body] of [
  ["an empty body", {}],
  ["a null content", { content: null }],
  ["a client supplied status", { content: "valid text", status: "active" }],
  ["a client supplied user id", { content: "valid text", userId: randomUUID() }],
  ["content of 501 characters", { content: "m".repeat(MAX_CONTENT + 1) }],
] as const) {
  test(`editing a memory with ${label} is rejected and leaves the memory unchanged`, async () => {
    const response = await owner.call("PATCH", `/v1/memory/${memory.id}`, body);

    await expectProblem(response, 422, "validation_failed");
    const after = (await (
      await owner.call("GET", `/v1/memory/${memory.id}`)
    ).json()) as MemoryRecord;
    expect(after.content).toBe(memory.content);
  });
}

test("memory.write answers 429 with Retry-After after 60 writes in an hour and spares other users", async ({
  playwright,
}) => {
  const request = await playwright.request.newContext();
  const writer = await Creator.signup(request);
  const bystander = await Creator.signup(request);

  const statuses: number[] = [];
  for (let attempt = 0; attempt < WRITE_LIMIT; attempt += 1) {
    const response = await writer.call("PATCH", `/v1/memory/${randomUUID()}`, { content: "probe" });
    statuses.push(response.status());
  }
  const limited = await writer.call("POST", "/v1/memory", {
    kind: "fact",
    content: `${canary("limited")} should never be stored`,
  });
  const cleared = await writer.call("DELETE", "/v1/memory");
  const other = await bystander.call("POST", "/v1/memory", {
    kind: "fact",
    content: `${canary("bystander")} is still allowed`,
  });

  expect(new Set(statuses)).toEqual(new Set([404]));
  await expectProblem(limited, 429, "rate_limited");
  expect(Number(limited.headers()["retry-after"])).toBeGreaterThanOrEqual(1);
  expect(limited.headers()["ratelimit-limit"]).toBe(String(WRITE_LIMIT));
  expect(cleared.status()).toBe(429);
  expect(other.status(), await other.text()).toBe(201);
  const summary = (await (await writer.call("GET", "/v1/memory/summary")).json()) as {
    counts: { active: number };
  };
  expect(summary.counts.active).toBe(0);
});

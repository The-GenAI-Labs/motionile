import { expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import { publishingUser, targetFor } from "../../support/publishing.js";

const PUBLISH_LIMIT = 30;
const OAUTH_LIMIT = 20;
const WRITE_LIMIT = 60;

test.describe.configure({ timeout: 300000 });

test("publishing is limited per user and the limit answers 429 with a retry hint", async ({
  playwright,
}) => {
  const user = await publishingUser(await playwright.request.newContext(), ["x"]);
  const other = await publishingUser(await playwright.request.newContext(), ["x"]);
  const account = await user.api.seedAccount("x");
  const jobId = await user.api.seedJob(["16:9"]);
  const draft = await user.api.draft(jobId, [targetFor(account, { aspect: "16:9" })]);

  const statuses: number[] = [];
  for (let attempt = 0; attempt < PUBLISH_LIMIT; attempt += 1) {
    statuses.push((await user.api.publishRequest(draft.id)).status());
  }
  const limited = await user.api.publishRequest(draft.id);

  expect(statuses[0]).toBe(202);
  expect(statuses.filter((status) => status === 429)).toEqual([]);
  expect(statuses.slice(1).every((status) => status === 409)).toBe(true);
  await expectProblem(limited, 429, "rate_limited");
  expect(limited.headers()["ratelimit-limit"]).toBe(String(PUBLISH_LIMIT));
  expect(Number(limited.headers()["retry-after"])).toBeGreaterThanOrEqual(1);
  const otherAccount = await other.api.seedAccount("x");
  const otherJob = await other.api.seedJob(["16:9"]);
  const otherDraft = await other.api.draft(otherJob, [targetFor(otherAccount, { aspect: "16:9" })]);
  expect((await other.api.publishRequest(otherDraft.id)).status()).toBe(202);
});

test("retrying a target is limited by the same publishing budget", async ({ playwright }) => {
  const user = await publishingUser(await playwright.request.newContext(), ["x"]);
  const account = await user.api.seedAccount("x");
  const jobId = await user.api.seedJob(["16:9"]);
  const draft = await user.api.draft(jobId, [targetFor(account, { aspect: "16:9" })]);
  const target = draft.targets[0];
  if (target === undefined) throw new Error("The draft has no target");

  const statuses: number[] = [];
  for (let attempt = 0; attempt <= PUBLISH_LIMIT; attempt += 1) {
    statuses.push((await user.api.retry(draft.id, target.id)).status());
  }

  expect(statuses.slice(0, PUBLISH_LIMIT).filter((status) => status === 429)).toEqual([]);
  expect(statuses[PUBLISH_LIMIT]).toBe(429);
});

test("starting OAuth is limited per user", async ({ playwright }) => {
  const user = await publishingUser(await playwright.request.newContext(), ["youtube"]);

  const statuses: number[] = [];
  for (let attempt = 0; attempt <= OAUTH_LIMIT; attempt += 1) {
    statuses.push((await user.api.startOAuth("youtube")).status());
  }

  expect(statuses.slice(0, OAUTH_LIMIT).every((status) => status === 200)).toBe(true);
  expect(statuses[OAUTH_LIMIT]).toBe(429);
});

test("guessing API keys is limited per user", async ({ playwright }) => {
  const user = await publishingUser(await playwright.request.newContext(), ["devto"]);

  const statuses: number[] = [];
  for (let attempt = 0; attempt <= WRITE_LIMIT; attempt += 1) {
    statuses.push((await user.api.connectWithKey("devto", "invalid")).status());
  }

  expect(statuses.slice(0, WRITE_LIMIT).every((status) => status === 422)).toBe(true);
  expect(statuses[WRITE_LIMIT]).toBe(429);
  expect(await user.api.accounts(true)).toEqual([]);
});

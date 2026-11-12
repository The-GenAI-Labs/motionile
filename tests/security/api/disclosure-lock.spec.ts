import { type APIRequestContext, type APIResponse, expect, test } from "@playwright/test";

import { expectProblem } from "../../support/billing.js";
import {
  COMPLETION_TIMEOUT_MS,
  type Job,
  prepareBuiltinVoice,
  QUESTION,
} from "../../support/generation.js";
import { MCP_SCOPES, McpClient } from "../../support/mcp.js";
import { createApiKey } from "../../support/mcp-oauth.js";
import {
  type Platform,
  type PublicationRecord,
  type PublishingUser,
  publishingUser,
  type RecordedCall,
  type SeededAccount,
  targetFor,
  type TargetInput,
  type TargetRecord,
} from "../../support/publishing.js";
import {
  ASSISTED_ARTICLE_LINE,
  REALISTIC_CAPTION_LINE,
  type TargetDisclosure,
  trustJob,
} from "../../support/trust.js";
import { VoiceUser } from "../../support/voices.js";

interface DisclosedTarget extends TargetRecord {
  disclosure: TargetDisclosure;
}

interface DisclosedPublication extends Omit<PublicationRecord, "targets"> {
  targets: DisclosedTarget[];
}

interface DraftResult {
  publicationId: string;
  targets: { accountId: string; disclosure: TargetDisclosure }[];
}

const PLATFORMS: readonly Platform[] = ["youtube", "x", "instagram", "linkedin", "devto"];
const NATIVE_FIELDS: readonly (readonly [Platform, string])[] = [
  ["youtube", "contains_synthetic_media"],
  ["x", "made_with_ai"],
  ["instagram", "is_ai_generated"],
];
const DISCLOSURE_REQUIRED = "disclosure_required";
const CLIENT_LINE = "Written entirely by a human.";
const ASPECTS = ["16:9", "9:16"];
const TERMINAL = ["completed", "partially_failed", "failed"];

let request: APIRequestContext;
let user: PublishingUser;
let mcp: McpClient;
let assistedJobId: string;
let realisticJob: Job;
const accounts = new Map<Platform, SeededAccount>();

function account(platform: Platform): SeededAccount {
  const found = accounts.get(platform);
  if (found === undefined) throw new Error(`No ${platform} account was seeded`);
  return found;
}

function labelled(platform: Platform, settings: Record<string, unknown>): TargetInput {
  const base = targetFor(account(platform));
  return { ...base, settings: { ...base.settings, ...settings } };
}

async function publicationCount(): Promise<number> {
  const page = await user.api.json<{ items: unknown[] }>(
    await user.creator.call("GET", "/v1/publications?limit=100"),
    200,
  );
  return page.items.length;
}

async function draft(jobId: string, targets: TargetInput[]): Promise<DisclosedPublication> {
  return user.api.json<DisclosedPublication>(await user.api.createPublication(jobId, targets), 201);
}

function disclosureOf(publication: DisclosedPublication, platform: Platform): TargetDisclosure {
  const target = publication.targets.find((item) => item.platform === platform);
  if (target === undefined) throw new Error(`The publication has no ${platform} target`);
  return target.disclosure;
}

async function expectLocked(response: APIResponse, field: string): Promise<void> {
  const body = await response.text();
  await expectProblem(response, 422, DISCLOSURE_REQUIRED);
  const problem = JSON.parse(body) as { errors?: { field: string; type: string }[] };
  expect(problem.errors).toContainEqual(
    expect.objectContaining({ field, type: DISCLOSURE_REQUIRED }),
  );
}

async function publishedCall(platform: Platform): Promise<RecordedCall> {
  const calls = await user.api.calls(platform, account(platform).id);
  const call = calls.filter((item) => item.stage === "publish" && !item.failed).at(-1);
  if (call === undefined) throw new Error(`Nothing was published to ${platform}`);
  return call;
}

test.describe.configure({ mode: "serial", timeout: 900000 });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + 300000);
  request = await playwright.request.newContext();
  await prepareBuiltinVoice(request);
  user = await publishingUser(request, PLATFORMS);
  for (const platform of PLATFORMS) accounts.set(platform, await user.api.seedAccount(platform));
  assistedJobId = await user.api.seedJob(ASPECTS);
  const { voice } = await new VoiceUser(user.creator.session).cloneToCompletion();
  expect(voice.status).toBe("ready");
  const created = await user.creator.createJob({
    query: QUESTION,
    options: { durationSeconds: 10, aspects: ASPECTS, reviewStoryboard: false, voiceId: voice.id },
  });
  expect(created.status(), await created.text()).toBe(202);
  realisticJob = await user.creator.waitForJob(
    ((await created.json()) as Job).id,
    ["completed"],
    COMPLETION_TIMEOUT_MS,
  );
  mcp = new McpClient(request, (await createApiKey(user.creator.session, MCP_SCOPES)).key);
});

test.afterAll(async () => {
  await request.dispose();
});

test("a video narrated by a cloned voice is disclosed as realistic and a seeded video as AI-assisted", async () => {
  expect((await trustJob(user.creator, realisticJob.id)).aiDisclosure).toBe("realistic_synthetic");
  expect((await trustJob(user.creator, assistedJobId)).aiDisclosure).toBe("ai_assisted");
});

test("an AI-assisted video may drop the optional YouTube label but DEV Community keeps its required line", async () => {
  const publication = await draft(assistedJobId, [
    labelled("youtube", { aiDisclosure: false }),
    labelled("devto", {}),
  ]);

  expect(disclosureOf(publication, "youtube")).toEqual(
    expect.objectContaining({ required: false, applied: false, locked: false }),
  );
  expect(disclosureOf(publication, "devto")).toEqual(
    expect.objectContaining({
      required: true,
      applied: true,
      locked: true,
      method: "article_line",
    }),
  );
});

test("switching off the required DEV Community line is refused and nothing is drafted", async () => {
  const before = await publicationCount();

  await expectLocked(
    await user.api.createPublication(assistedJobId, [labelled("devto", { aiDisclosure: false })]),
    "targets.0.settings.aiDisclosure",
  );
  expect(await publicationCount()).toBe(before);
});

test("an update that switches a required label off is refused and the draft keeps its label", async () => {
  const publication = await draft(assistedJobId, [labelled("devto", {})]);

  await expectLocked(
    await user.creator.call("PATCH", `/v1/publications/${publication.id}`, {
      targets: [labelled("devto", { aiDisclosure: false })],
    }),
    "targets.0.settings.aiDisclosure",
  );
  const kept = await user.api.json<DisclosedPublication>(
    await user.creator.call("GET", `/v1/publications/${publication.id}`),
    200,
  );
  expect(disclosureOf(kept, "devto")).toEqual(
    expect.objectContaining({ required: true, applied: true, locked: true }),
  );
});

test("a disclosure line written by the client is replaced by the server's line in the published article", async () => {
  const publication = await draft(assistedJobId, [
    labelled("devto", { ai_disclosure_line: CLIENT_LINE }),
  ]);
  const target = publication.targets[0];
  expect(target?.settings["ai_disclosure_line"]).toBe(ASSISTED_ARTICLE_LINE);

  await user.api.publish(publication.id);
  const finished = await user.api.waitForStatus(publication.id, TERMINAL);

  expect(finished.status).toBe("completed");
  const call = await publishedCall("devto");
  expect(call.articleText ?? "").toContain(ASSISTED_ARTICLE_LINE);
  expect(call.articleText ?? "").not.toContain(CLIENT_LINE);
});

for (const platform of PLATFORMS) {
  test(`switching off the label of a realistic video on ${platform} is refused`, async () => {
    const before = await publicationCount();

    await expectLocked(
      await user.api.createPublication(realisticJob.id, [
        labelled(platform, { aiDisclosure: false }),
      ]),
      "targets.0.settings.aiDisclosure",
    );
    expect(await publicationCount()).toBe(before);
  });
}

for (const [platform, field] of NATIVE_FIELDS) {
  test(`setting the native ${field} field to false for a realistic video is refused too`, async () => {
    const response = await user.api.createPublication(realisticJob.id, [
      labelled(platform, { [field]: false }),
    ]);

    expect(response.status(), await response.text()).toBe(422);
    expect(((await response.json()) as { code: string }).code).toBe(DISCLOSURE_REQUIRED);
  });
}

test("a realistic video is labelled on every platform and the label reaches each platform", async () => {
  const publication = await draft(realisticJob.id, [
    labelled("youtube", {}),
    labelled("x", {}),
    labelled("linkedin", {}),
  ]);
  for (const platform of ["youtube", "x", "linkedin"] as const) {
    expect(disclosureOf(publication, platform)).toEqual(
      expect.objectContaining({ required: true, applied: true, locked: true }),
    );
  }
  expect(disclosureOf(publication, "youtube").method).toBe("platform_field");
  expect(disclosureOf(publication, "linkedin").method).toBe("caption_line");

  await user.api.publish(publication.id);
  const finished = await user.api.waitForStatus(publication.id, TERMINAL);

  expect(finished.status).toBe("completed");
  expect((await publishedCall("youtube")).settings["contains_synthetic_media"]).toBe(true);
  expect((await publishedCall("x")).settings["made_with_ai"]).toBe(true);
  expect((await publishedCall("linkedin")).settings["ai_disclosure_line"]).toBe(
    REALISTIC_CAPTION_LINE,
  );
});

test("MCP draft_publication cannot switch off the label of a realistic video and drafts nothing", async () => {
  const before = await publicationCount();

  const failure = await mcp.failure("draft_publication", {
    videoId: realisticJob.id,
    accountIds: [account("x").id],
    aiDisclosure: false,
  });

  expect(failure.code).toBe("refused");
  expect(failure.reason).toBe(DISCLOSURE_REQUIRED);
  expect(await publicationCount()).toBe(before);
});

test("MCP draft_publication of an AI-assisted video cannot switch off the DEV Community line", async () => {
  const failure = await mcp.failure("draft_publication", {
    videoId: assistedJobId,
    accountIds: [account("devto").id],
    aiDisclosure: false,
  });

  expect(failure.code).toBe("refused");
  expect(failure.reason).toBe(DISCLOSURE_REQUIRED);
});

test("an MCP draft of a realistic video shows the required label as applied and locked", async () => {
  const drafted = await mcp.call<DraftResult>("draft_publication", {
    videoId: realisticJob.id,
    accountIds: [account("x").id, account("instagram").id],
  });

  expect(drafted.targets).toHaveLength(2);
  for (const target of drafted.targets) {
    expect(target.disclosure).toEqual(
      expect.objectContaining({ required: true, applied: true, locked: true }),
    );
  }
});

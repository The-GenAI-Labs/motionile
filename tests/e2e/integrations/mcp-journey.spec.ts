import { randomUUID } from "node:crypto";

import { type APIRequestContext, expect, type Page, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { signInAs } from "../../support/browser-session.js";
import { COMPLETION_TIMEOUT_MS, PLANNING_TIMEOUT_MS, QUESTION } from "../../support/generation.js";
import {
  E2E_DURATION_SECONDS,
  expectVideoLoads,
  FIXTURE_TIMEOUT_MS,
  openAnonymousVisitor,
  openWorkspace,
  slugOf,
  type Workspace,
} from "../../support/generation-ui.js";
import { INGESTION_TIMEOUT_MS, KNOWLEDGE_FIXTURE_PAGE } from "../../support/knowledge.js";
import {
  authoredStoryboard,
  challengeOf,
  MCP_SCOPES,
  McpClient,
  type McpScope,
  pollTool,
  sceneModulesFor,
  scopesExcept,
  type StoryboardDocument,
  toolsFor,
} from "../../support/mcp.js";
import { connectInBrowser } from "../../support/mcp-browser.js";
import { OAuthClient } from "../../support/mcp-oauth.js";
import { PublishingApi, type SeededAccount } from "../../support/publishing.js";
import { type MemoryRecord, readSource, type SourceRecord } from "../../support/workspace-api.js";

interface EstimateResult {
  credits: number;
  fitsDailyLimit: boolean;
  remainingDailyCredits: number | null;
}

interface CreditBalance {
  available: number;
  dailyLimit: { limit: number | null; remaining: number | null };
}

interface VideoJob {
  id: string;
  status: string;
  kind: string;
  reviewStoryboard: boolean;
  estimatedCredits: number;
  reservedCredits: number;
  parentVideoId: string | null;
  pollAfterSeconds: number | null;
}

interface VideoDetail {
  id: string;
  title: string;
  status: string;
  terminal: boolean;
  error: { code: string; message: string | null } | null;
  renditions: { aspect: string; url: string }[];
  parentVideoId: string | null;
  credits: { estimated: number; reserved: number; charged: number | null };
}

interface StoryboardDetail {
  videoId: string;
  version: number;
  approved: boolean;
  editable: boolean;
  valid: boolean;
  content: StoryboardDocument;
}

interface Report {
  valid: boolean;
  errors: unknown[];
}

interface ShareLink {
  videoId: string;
  url: string;
  aspect: string;
}

interface AddMemoryResult {
  outcome: string;
  memory: { id: string; content: string; status: string } | null;
  reviewUrl: string | null;
}

interface AccountList {
  accounts: { id: string; platform: string; usable: boolean }[];
}

interface PublicationDraft {
  publicationId: string;
  status: string;
  valid: boolean;
  targets: { accountId: string; platform: string; valid: boolean; caption: string | null }[];
  estimate: { totalCredits: number };
}

interface PublicationStatus {
  publicationId: string;
  status: string;
  terminal: boolean;
  targets: { platform: string; status: string; postUrl: string | null }[];
  creditsCharged: number;
}

const DENIED_SCOPES: McpScope[] = ["knowledge:read", "memory:read"];
const APPROVED_SCOPES = scopesExcept(...DENIED_SCOPES);
const DAILY_CREDIT_LIMIT = 1000;
const MEMORY_TEXT = "Keep the narration friendly and under ninety seconds";
const EDITED_GOAL = "Open with a sharper question";
const VIDEO_OPTIONS = {
  durationSeconds: E2E_DURATION_SECONDS,
  aspects: ["16:9"],
  reviewStoryboard: true,
};

let workspace: Workspace;
let api: APIRequestContext;
let mcp: McpClient;
let account: SeededAccount;
let clientName: string;
let original: VideoDetail;
let custom: VideoDetail;
let revision: VideoDetail;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ playwright }) => {
  test.setTimeout(FIXTURE_TIMEOUT_MS);
  workspace = await openWorkspace(playwright);
  api = await playwright.request.newContext();
  await workspace.creator.fund();
  const publishing = new PublishingApi(workspace.creator);
  await publishing.enable(["x"]);
  account = await publishing.seedAccount("x", { handle: "@mcp_journey" });
});

test.afterAll(async () => {
  await api.dispose();
  await workspace.close();
});

test.beforeEach(async ({ context }) => {
  await configureBrowser(context);
});

async function waitForVideo(
  status: string,
  videoId: string,
  timeout = COMPLETION_TIMEOUT_MS,
): Promise<VideoDetail> {
  const video = await pollTool<VideoDetail>(
    mcp,
    "get_video",
    { videoId },
    (detail) => detail.status === status || detail.terminal,
    timeout,
  );
  expect(video.status, JSON.stringify(video)).toBe(status);
  return video;
}

async function displayedTitleOf(videoId: string): Promise<string> {
  const { items } = await workspace.creator.library();
  const item = items.find((candidate) => candidate.jobId === videoId);
  if (item === undefined) throw new Error(`The video ${videoId} is missing from the library`);
  return item.title;
}

async function confirmInBrowser(
  page: Page,
  confirmationUrl: string,
  title: string,
  answer: "Confirm" | "Decline",
): Promise<void> {
  await page.goto(new URL(confirmationUrl).pathname);
  const pending = page.getByRole("region", { name: title });
  await expect(pending).toBeVisible();
  await expect(pending.getByText(`Requested by ${clientName}.`)).toBeVisible();
  await pending.getByRole("button", { name: answer, exact: true }).click();
  await expect(
    page.getByRole("status", { name: answer === "Confirm" ? "Done" : "Declined" }),
  ).toBeVisible({ timeout: 60000 });
}

test("an assistant connects through the consent screen with permissions unticked and a daily limit, and sees only the permitted tools", async ({
  page,
}) => {
  clientName = `Journey assistant ${randomUUID().slice(0, 8)}`;
  await signInAs(page, workspace.creator.session);

  const connection = await connectInBrowser(page, new OAuthClient(api), {
    clientName,
    requested: MCP_SCOPES,
    approved: APPROVED_SCOPES,
    dailyCreditLimit: DAILY_CREDIT_LIMIT,
  });
  expect(connection.tokens.token_type.toLowerCase()).toBe("bearer");
  expect(connection.tokens.scope.split(" ").sort()).toEqual([...APPROVED_SCOPES].sort());

  mcp = new McpClient(api, connection.tokens.access_token);
  expect(await mcp.toolNames()).toEqual(toolsFor(APPROVED_SCOPES));

  const balance = await mcp.call<CreditBalance>("get_credits");
  expect(balance.dailyLimit).toEqual({ limit: DAILY_CREDIT_LIMIT, remaining: DAILY_CREDIT_LIMIT });

  const refused = await mcp.send("tools/call", { name: "list_sources", arguments: {} });
  expect(refused.status).toBe(403);
  expect(challengeOf(refused.headers)).toMatchObject({
    error: "insufficient_scope",
    scope: "knowledge:read",
  });

  await page.goto("/settings/integrations");
  const clients = page.getByRole("table", { name: "Connected assistants" });
  await expect(clients.getByText(clientName, { exact: true })).toBeVisible();
  await expect(
    clients.getByRole("list", { name: `Permissions of ${clientName}` }).getByRole("listitem"),
  ).toHaveCount(APPROVED_SCOPES.length);
});

test("a video made with Motionile AI goes through storyboard review over MCP and appears in the library", async ({
  page,
}) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + PLANNING_TIMEOUT_MS * 2);
  const quote = await mcp.call<EstimateResult>("estimate", {
    request: { kind: "create", options: VIDEO_OPTIONS },
  });
  expect(quote.fitsDailyLimit).toBe(true);
  const key = `journey-create-${randomUUID()}`;
  const arguments_ = {
    query: QUESTION,
    options: VIDEO_OPTIONS,
    maxCredits: quote.credits,
    idempotencyKey: key,
  };

  const started = await mcp.call<VideoJob>("create_video", arguments_);
  expect(started.kind).toBe("motionile_ai");
  expect(started.reviewStoryboard).toBe(true);
  expect(started.reservedCredits).toBe(quote.credits);
  expect((await mcp.call<VideoJob>("create_video", arguments_)).id).toBe(started.id);

  const reserved = await mcp.call<CreditBalance>("get_credits");
  expect(reserved.dailyLimit.remaining).toBe(DAILY_CREDIT_LIMIT - started.reservedCredits);

  await waitForVideo("awaiting_approval", started.id, PLANNING_TIMEOUT_MS);
  const storyboard = await mcp.call<StoryboardDetail>("get_storyboard", { videoId: started.id });
  expect(storyboard.editable).toBe(true);
  expect(storyboard.approved).toBe(false);
  const edited = structuredClone(storyboard.content);
  const [first] = edited.scenes;
  if (first === undefined) throw new Error("The storyboard has no scenes");
  first.goal = EDITED_GOAL;

  const updated = await mcp.call<StoryboardDetail>("update_storyboard", {
    videoId: started.id,
    expectedVersion: storyboard.version,
    content: edited,
  });
  expect(updated.version).toBe(storyboard.version + 1);
  expect(updated.content.scenes[0]?.goal).toBe(EDITED_GOAL);

  const stale = await mcp.failure("approve_storyboard", {
    videoId: started.id,
    expectedVersion: storyboard.version,
  });
  expect(stale.code).toBe("refused");
  await mcp.call<VideoJob>("approve_storyboard", {
    videoId: started.id,
    expectedVersion: updated.version,
  });

  original = await waitForVideo("completed", started.id);
  expect(original.renditions.map((rendition) => rendition.aspect)).toEqual(["16:9"]);
  expect(original.credits.charged).toBeGreaterThan(0);
  expect(original.credits.charged ?? 0).toBeLessThanOrEqual(started.reservedCredits);

  const title = await displayedTitleOf(original.id);
  await signInAs(page, workspace.creator.session);
  await page.goto("/library");
  await expect(page.getByRole("heading", { name: title, level: 3 })).toBeVisible();
  await expect(page.getByRole("link", { name: `Revise ${title}`, exact: true })).toHaveAttribute(
    "href",
    `/jobs/${original.id}`,
  );
});

test("a custom video written by the assistant is validated for free and rendered", async () => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + PLANNING_TIMEOUT_MS);
  const { content: planned } = await mcp.call<StoryboardDetail>("get_storyboard", {
    videoId: original.id,
  });
  const storyboard = authoredStoryboard(planned);
  const scenes = sceneModulesFor(storyboard);
  const before = await mcp.call<CreditBalance>("get_credits");

  const storyboardReport = await mcp.call<Report>("validate_storyboard", { storyboard });
  expect(storyboardReport.valid, JSON.stringify(storyboardReport)).toBe(true);
  const scenesReport = await mcp.call<Report>("validate_scenes", {
    storyboard,
    scenes,
    aspect: "16:9",
  });
  expect(scenesReport.valid, JSON.stringify(scenesReport)).toBe(true);
  expect((await mcp.call<CreditBalance>("get_credits")).available).toBe(before.available);

  const quote = await mcp.call<EstimateResult>("estimate", {
    request: {
      kind: "custom",
      options: {
        durationSeconds: Math.ceil(storyboard.targetDurationMs / 1000),
        aspects: storyboard.aspects,
      },
    },
  });
  const started = await mcp.call<VideoJob>("render_custom_video", {
    storyboard,
    scenes,
    maxCredits: quote.credits,
    idempotencyKey: `journey-custom-${randomUUID()}`,
  });
  expect(started.kind).toBe("custom");
  expect(started.reservedCredits).toBe(quote.credits);

  custom = await waitForVideo("completed", started.id);
  expect(custom.renditions).toHaveLength(1);
  expect(custom.credits.charged ?? 0).toBeLessThanOrEqual(quote.credits);
});

test("a revision is made over MCP and shared on a public page", async ({ browser }) => {
  test.setTimeout(COMPLETION_TIMEOUT_MS + PLANNING_TIMEOUT_MS);
  const quote = await mcp.call<EstimateResult>("estimate", {
    request: { kind: "revise", parentJobId: original.id },
  });
  const started = await mcp.call<VideoJob>("revise_video", {
    videoId: original.id,
    instructions: "Use a calmer pace in the opening scene.",
    maxCredits: quote.credits,
    idempotencyKey: `journey-revise-${randomUUID()}`,
  });
  expect(started.kind).toBe("revision");
  expect(started.parentVideoId).toBe(original.id);
  expect(started.reviewStoryboard).toBe(true);

  await waitForVideo("awaiting_approval", started.id, PLANNING_TIMEOUT_MS);
  const storyboard = await mcp.call<StoryboardDetail>("get_storyboard", { videoId: started.id });
  await mcp.call<VideoJob>("approve_storyboard", {
    videoId: started.id,
    expectedVersion: storyboard.version,
  });

  revision = await waitForVideo("completed", started.id);
  expect(revision.parentVideoId).toBe(original.id);

  const share = await mcp.call<ShareLink>("create_share_link", {
    videoId: revision.id,
    aspect: "16:9",
  });
  expect(share.videoId).toBe(revision.id);
  const title = await displayedTitleOf(revision.id);
  const visitor = await openAnonymousVisitor(browser);
  try {
    const response = await visitor.page.goto(`/v/${slugOf(share.url)}`);
    expect(response?.status()).toBe(200);
    await expect(visitor.page.getByRole("heading", { name: title, level: 1 })).toBeVisible();
    await expectVideoLoads(visitor.page.locator("video"));
  } finally {
    await visitor.close();
  }
});

test("deleting a video waits for the user to confirm in Motionile, and a declined request changes nothing", async ({
  page,
}) => {
  await signInAs(page, workspace.creator.session);
  const declined = await mcp.failure("delete_video", { videoId: original.id });
  expect(declined.code).toBe("confirmation_required");
  expect(typeof declined.confirmationUrl).toBe("string");
  await confirmInBrowser(page, declined.confirmationUrl ?? "", "Delete a video", "Decline");
  expect((await mcp.call<VideoDetail>("get_video", { videoId: original.id })).status).toBe(
    "completed",
  );

  const pending = await mcp.failure("delete_video", { videoId: custom.id });
  expect(pending.code).toBe("confirmation_required");
  expect(pending.message).toContain("Nothing has happened yet");
  expect((await mcp.call<VideoDetail>("get_video", { videoId: custom.id })).status).toBe(
    "completed",
  );

  await confirmInBrowser(page, pending.confirmationUrl ?? "", "Delete a video", "Confirm");

  expect((await mcp.failure("get_video", { videoId: custom.id })).code).toBe("not_found");
  expect((await workspace.creator.call("GET", `/v1/jobs/${custom.id}`)).status()).toBe(404);
});

test("a web page is added as a knowledge source and a memory is saved as a proposal", async () => {
  const added = await mcp.call<{ id: string; status: string }>("add_source_url", {
    url: KNOWLEDGE_FIXTURE_PAGE,
  });
  let source: SourceRecord | undefined;
  await expect
    .poll(
      async () => {
        source = await readSource(workspace.creator, added.id);
        return source.status;
      },
      { timeout: INGESTION_TIMEOUT_MS, intervals: [500, 1000, 2000] },
    )
    .toMatch(/^(ready|failed)$/);
  expect(source?.status, JSON.stringify(source)).toBe("ready");

  const remembered = await mcp.call<AddMemoryResult>("add_memory", {
    content: MEMORY_TEXT,
    kind: "preference",
  });
  expect(remembered.outcome).toBe("proposed");
  expect(remembered.reviewUrl).toMatch(/\/settings\/memory$/);
  const memoryId = remembered.memory?.id ?? "";
  const stored = await workspace.creator.session.json<MemoryRecord>(
    await workspace.creator.call("GET", `/v1/memory/${memoryId}`),
    200,
  );
  expect(stored.status).toBe("proposed");
  expect(stored.content).toBe(MEMORY_TEXT);

  const listing = await mcp.send("tools/call", { name: "list_memories", arguments: {} });
  expect(listing.status).toBe(403);
});

test("a publication is drafted over MCP and posted to a fake platform only after confirmation", async ({
  page,
}) => {
  const accounts = await mcp.call<AccountList>("list_connected_accounts");
  expect(accounts.accounts).toContainEqual(
    expect.objectContaining({ id: account.id, platform: "x", usable: true }),
  );

  const draft = await mcp.call<PublicationDraft>("draft_publication", {
    videoId: revision.id,
    accountIds: [account.id],
  });
  expect(draft.status).toBe("draft");
  expect(draft.valid, JSON.stringify(draft)).toBe(true);
  expect(draft.targets).toHaveLength(1);
  expect(draft.targets[0]?.caption ?? "").not.toBe("");

  const pending = await mcp.failure("publish", {
    publicationId: draft.publicationId,
    maxCredits: draft.estimate.totalCredits,
    idempotencyKey: `journey-publish-${randomUUID()}`,
  });
  expect(pending.code).toBe("confirmation_required");
  const untouched = await mcp.call<PublicationStatus>("get_publication", {
    publicationId: draft.publicationId,
  });
  expect(untouched.status).toBe("draft");

  await signInAs(page, workspace.creator.session);
  await confirmInBrowser(page, pending.confirmationUrl ?? "", "Publish a video", "Confirm");

  const published = await pollTool<PublicationStatus>(
    mcp,
    "get_publication",
    { publicationId: draft.publicationId },
    (publication) => publication.terminal,
    PLANNING_TIMEOUT_MS,
  );
  expect(published.status, JSON.stringify(published)).toBe("completed");
  expect(published.targets).toEqual([
    expect.objectContaining({ platform: "x", status: "published" }),
  ]);
  expect(published.targets[0]?.postUrl).toMatch(/^https:\/\//);
});

test("disconnecting the assistant in settings stops its token at once", async ({ page }) => {
  await signInAs(page, workspace.creator.session);
  await page.goto("/settings/integrations");
  const clients = page.getByRole("table", { name: "Connected assistants" });
  await clients.getByRole("button", { name: `Disconnect ${clientName}`, exact: true }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Disconnect", exact: true })
    .click();
  await expect(clients.getByText(clientName, { exact: true })).toHaveCount(0);

  await expect
    .poll(async () => (await mcp.send("tools/list")).status, { timeout: 30000 })
    .toBe(401);
});

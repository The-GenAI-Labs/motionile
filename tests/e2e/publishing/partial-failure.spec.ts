import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { Creator } from "../../support/generation.js";
import {
  type Platform,
  PublishingApi,
  RETRY_WAIT_SECONDS,
  type SeededAccount,
  targetFor,
} from "../../support/publishing.js";
import { openAs, seedLabelled, targetCard } from "../../support/publishing-ui.js";

const PLATFORMS: Platform[] = ["youtube", "x", "linkedin", "threads"];
const REFUSAL = "The video is not accepted by this account.";

test.describe.configure({ mode: "serial", timeout: 300000 });

test.describe("publications where a platform fails", () => {
  let creator: Creator;
  let api: PublishingApi;
  let jobId: string;
  const accounts = new Map<Platform, SeededAccount>();

  function account(platform: Platform): SeededAccount {
    const found = accounts.get(platform);
    if (found === undefined) throw new Error(`No ${platform} account was seeded`);
    return found;
  }

  async function publishTo(platforms: Platform[]): Promise<string> {
    const draft = await api.draft(
      jobId,
      platforms.map((platform) => targetFor(account(platform), { aspect: "16:9" })),
    );
    await api.publish(draft.id);
    return draft.id;
  }

  test.beforeAll(async ({ playwright }) => {
    creator = await Creator.funded(await playwright.request.newContext());
    api = new PublishingApi(creator);
    await api.enable(PLATFORMS);
    for (const platform of PLATFORMS) accounts.set(platform, await seedLabelled(api, platform));
    jobId = await api.seedJob(["16:9", "9:16", "1:1"]);
  });

  test.beforeEach(async ({ context }) => {
    await configureBrowser(context);
  });

  test("a platform that refuses the video fails alone, releases its credits and can be retried", async ({
    page,
  }) => {
    await api.queueFailures("x", {
      accountId: account("x").id,
      stage: "publish",
      kind: "validation",
      message: REFUSAL,
    });
    const publicationId = await publishTo(["youtube", "x", "linkedin"]);
    const settled = await api.waitForStatus(publicationId, ["partially_failed"]);
    expect(settled.summary).toMatchObject({ published: 2, failed: 1 });
    expect((await creator.session.wallet()).reserved).toBe(0);

    await openAs(page, creator);
    await page.goto(`/publications/${publicationId}`);

    await expect(page.getByText("Partly published", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("2 of 3 posts are live", { exact: false })).toBeVisible();
    const failed = targetCard(page, "x");
    await expect(failed.getByText("Failed", { exact: true })).toBeVisible();
    await expect(failed.getByText(REFUSAL)).toBeVisible();
    await expect(
      targetCard(page, "youtube").getByRole("link", { name: /^View the post on / }),
    ).toBeVisible();

    await failed.getByRole("button", { name: "Retry X" }).click();

    await expect(failed.getByRole("link", { name: /^View the post on X/ })).toBeVisible({
      timeout: 120000,
    });
    await expect(page.getByText("Completed", { exact: true }).first()).toBeVisible();
    const final = await api.get(publicationId);
    expect(final.targets.every((target) => target.status === "published")).toBe(true);
    expect((await creator.session.wallet()).reserved).toBe(0);
  });

  test("an authorization failure marks the account expired and asks to reconnect", async ({
    page,
  }) => {
    const linkedin = account("linkedin");
    await api.queueFailures("linkedin", { accountId: linkedin.id, stage: "publish", kind: "auth" });
    const publicationId = await publishTo(["linkedin"]);
    await api.waitForStatus(publicationId, ["failed"]);

    await openAs(page, creator);
    await page.goto(`/publications/${publicationId}`);

    await expect(
      targetCard(page, "linkedin").getByRole("link", { name: "Reconnect LinkedIn" }),
    ).toBeVisible();
    await expect(page.getByText("Nothing was published", { exact: false })).toBeVisible();
    expect((await api.accounts()).find((item) => item.id === linkedin.id)?.status).toBe("expired");
  });

  test("a rate limited platform is tried again at the time it names and then publishes", async () => {
    const threads = account("threads");
    await api.queueFailures("threads", {
      accountId: threads.id,
      stage: "publish",
      kind: "rate_limited",
      retryAfterSeconds: RETRY_WAIT_SECONDS,
    });

    const publicationId = await publishTo(["threads"]);

    const published = await api.waitForStatus(publicationId, ["completed"]);
    expect(published.targets.map((target) => target.status)).toEqual(["published"]);
    const calls = (await api.calls("threads", threads.id)).filter(
      (call) => call.stage === "publish",
    );
    expect(calls.map((call) => call.failed)).toEqual([true, false]);
  });
});

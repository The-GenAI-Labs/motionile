import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { Creator } from "../../support/generation.js";
import {
  type Platform,
  PublishingApi,
  type SeededAccount,
  targetFor,
} from "../../support/publishing.js";
import { openAs, seedLabelled, targetCard } from "../../support/publishing-ui.js";

const PLATFORMS: Platform[] = ["x", "linkedin", "threads"];
const POST_URL = "https://x.com/e2e_x/status/4242";
const FOUND_URL = "https://www.linkedin.com/feed/update/urn:li:share:1234/";

test.describe.configure({ mode: "serial", timeout: 300000 });

test.describe("a post whose outcome could not be confirmed", () => {
  let creator: Creator;
  let api: PublishingApi;
  let jobId: string;
  const accounts = new Map<Platform, SeededAccount>();

  function account(platform: Platform): SeededAccount {
    const found = accounts.get(platform);
    if (found === undefined) throw new Error(`No ${platform} account was seeded`);
    return found;
  }

  async function publishAmbiguously(
    platform: Platform,
    owner: PublishingApi = api,
  ): Promise<{ publication: string; target: string }> {
    await api.queueFailures(platform, {
      accountId: account(platform).id,
      stage: "publish",
      kind: "timeout",
    });
    const draft = await owner.draft(jobId, [targetFor(account(platform), { aspect: "16:9" })]);
    await owner.publish(draft.id);
    const target = draft.targets[0];
    if (target === undefined) throw new Error("The draft has no target");
    return { publication: draft.id, target: target.id };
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

  test("a timeout after the post was created is settled by looking the post up", async () => {
    await api.scriptStatus("linkedin", {
      accountId: account("linkedin").id,
      state: "published",
      externalPostId: "urn:li:share:1234",
      externalUrl: FOUND_URL,
    });

    const { publication, target } = await publishAmbiguously("linkedin");

    const settled = await api.waitForTarget(publication, target, ["published"]);
    expect(settled.externalUrl).toBe(FOUND_URL);
    expect(settled.resolution).not.toBe("user_marked_published");
    expect((await creator.session.wallet()).reserved).toBe(0);
  });

  test("a post that cannot be found stays unknown and the user marks it as published with its link", async ({
    page,
  }) => {
    await api.scriptStatus("x", { accountId: account("x").id, state: "not_found" });
    const { publication, target } = await publishAmbiguously("x");
    await api.waitForTarget(publication, target, ["unknown"]);

    await openAs(page, creator);
    await page.goto(`/publications/${publication}`);

    const card = targetCard(page, "x");
    await expect(
      card.getByText("Motionile could not confirm whether the post went live on X."),
    ).toBeVisible();
    await card.getByRole("button", { name: "Resolve the X outcome" }).click();
    const dialog = page.getByRole("dialog", { name: "What happened to your X post?" });
    await dialog.getByLabel("Link to the post").fill(POST_URL);
    await dialog.getByRole("button", { name: "Mark as published" }).click();

    await expect(dialog).toBeHidden();
    await expect(
      card.getByText("You marked this post as published.", { exact: false }),
    ).toBeVisible();
    await expect(card.getByRole("link", { name: /^View the post on X/ })).toHaveAttribute(
      "href",
      POST_URL,
    );
    const resolved = await api.waitForTarget(publication, target, ["published"]);
    expect(resolved.externalUrl).toBe(POST_URL);
    expect(resolved.resolution).toBe("user_marked_published");
  });

  test("a post the user finds missing is published again from the same dialog", async ({
    page,
  }) => {
    const threads = account("threads");
    await api.scriptStatus("threads", { accountId: threads.id, state: "not_found" });
    const { publication, target } = await publishAmbiguously("threads");
    await api.waitForTarget(publication, target, ["unknown"]);

    await openAs(page, creator);
    await page.goto(`/publications/${publication}`);
    const card = targetCard(page, "threads");
    await card.getByRole("button", { name: "Resolve the Threads outcome" }).click();
    await page
      .getByRole("dialog", { name: "What happened to your Threads post?" })
      .getByRole("button", { name: "Retry publishing" })
      .click();

    await expect(card.getByRole("link", { name: /^View the post on Threads/ })).toBeVisible({
      timeout: 120000,
    });
    const calls = (await api.calls("threads", threads.id)).filter(
      (call) => call.stage === "publish",
    );
    expect(calls.map((call) => call.failed)).toEqual([true, false]);
  });

  test("an unknown post of another user cannot be settled", async ({ playwright }) => {
    const stranger = await Creator.funded(await playwright.request.newContext());
    await api.scriptStatus("x", { accountId: account("x").id, state: "not_found" });
    const { publication, target } = await publishAmbiguously("x");
    await api.waitForTarget(publication, target, ["unknown"]);

    const response = await new PublishingApi(stranger).resolve(publication, target, {
      outcome: "published",
      url: POST_URL,
    });

    expect(response.status()).toBe(404);
    expect((await api.get(publication)).targets[0]?.status).toBe("unknown");
  });
});

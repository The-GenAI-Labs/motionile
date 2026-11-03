import { expect, test } from "@playwright/test";

import { configureBrowser } from "../../support/browser-auth.js";
import { COMPLETION_TIMEOUT_MS, type Creator } from "../../support/generation.js";
import {
  BINARY_SEARCH_QUERY,
  FIXTURE_TIMEOUT_MS,
  openWorkspace,
  startShortJob,
  type Workspace,
} from "../../support/generation-ui.js";
import {
  ALL_PLATFORMS,
  type Platform,
  PublishingApi,
  type SeededAccount,
} from "../../support/publishing.js";
import {
  ARTICLE_PLATFORMS,
  checkAndEstimate,
  completeSettings,
  fillCaption,
  fillTitle,
  openAs,
  pickAccounts,
  PLATFORM_NAMES,
  PUBLICATION_TIMEOUT_MS,
  publicationIdFromUrl,
  seedLabelled,
  settingsSection,
  targetCard,
  writeArticle,
} from "../../support/publishing-ui.js";

const MASTER_CAPTION = "Binary search halves the range at every step.";
const YOUTUBE_TITLE = "Binary search in two minutes";
const YOUTUBE_DESCRIPTION = "An edited description written for YouTube only.";
const X_CAPTION = "Edited for X: halve the range, find the target.";
const ASPECTS = ["16:9", "9:16", "1:1"];

test.describe.configure({ mode: "serial", timeout: 900000 });

test.describe("composing one publication for every platform", () => {
  let workspace: Workspace;
  let creator: Creator;
  let api: PublishingApi;
  let jobId: string;
  const accounts = new Map<Platform, SeededAccount>();

  test.beforeAll(async ({ playwright }) => {
    test.setTimeout(FIXTURE_TIMEOUT_MS);
    workspace = await openWorkspace(playwright);
    creator = workspace.creator;
    api = new PublishingApi(creator);
    await api.enable(ALL_PLATFORMS);
    for (const platform of ALL_PLATFORMS) accounts.set(platform, await seedLabelled(api, platform));
    const started = await startShortJob(creator, BINARY_SEARCH_QUERY, { aspects: ASPECTS });
    const finished = await creator.waitForJob(started.id, ["completed"], COMPLETION_TIMEOUT_MS);
    jobId = finished.id;
  });

  test.afterAll(async () => {
    await workspace.close();
  });

  test.beforeEach(async ({ context }) => {
    await configureBrowser(context);
  });

  test("the composer lists every connected account and keeps publishing disabled until a check passed", async ({
    page,
  }) => {
    await openAs(page, creator);
    await page.goto(`/publish/${jobId}`);

    await expect(page.getByRole("heading", { name: "Publish your video", level: 1 })).toBeVisible();
    for (const platform of ALL_PLATFORMS) {
      await expect(
        page.getByRole("checkbox", { name: `E2E ${PLATFORM_NAMES[platform]}`, exact: true }),
      ).toBeEnabled();
    }
    await expect(page.getByRole("button", { name: "Publish now" })).toHaveCount(0);

    await pickAccounts(page, ["youtube"]);

    await expect(page.getByRole("button", { name: "Publish now" })).toBeDisabled();
  });

  test("the TikTok panel names the creator and offers only the privacy options the creator allows", async ({
    page,
  }) => {
    const tiktok = accounts.get("tiktok");
    if (tiktok === undefined) throw new Error("No TikTok account was seeded");
    await api.scriptLimits("tiktok", {
      accountId: tiktok.id,
      details: {
        creatorNickname: "Motionile Creator",
        creatorUsername: "motionile_creator",
        creatorPrivacyOptions: ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
      },
    });
    await openAs(page, creator);
    await page.goto(`/publish/${jobId}`);
    await pickAccounts(page, ["tiktok"]);

    const settings = settingsSection(page, "tiktok");
    await expect(settings.getByText(/Posting to/)).toContainText("Motionile");
    const privacy = settings.getByLabel("Who can view this video");
    await expect(privacy).toBeEnabled();
    await expect(privacy).toHaveValue("");
    await expect(privacy.getByRole("option")).toHaveText([
      "Choose who can view this video",
      "Everyone",
      "Friends",
      "Only me",
    ]);
  });

  test("a publication to every platform with edited captions goes live with a link on each", async ({
    page,
  }) => {
    await openAs(page, creator);
    await page.goto(`/publish/${jobId}`);
    await pickAccounts(page, ALL_PLATFORMS);

    await page.getByLabel("Text for every video platform").fill(MASTER_CAPTION);
    await page.getByRole("button", { name: "Apply to all" }).click();
    await fillTitle(page, "youtube", YOUTUBE_TITLE);
    await fillCaption(page, "youtube", YOUTUBE_DESCRIPTION);
    await fillCaption(page, "x", X_CAPTION);
    for (const platform of ALL_PLATFORMS) await completeSettings(page, platform);
    for (const platform of ARTICLE_PLATFORMS) await writeArticle(page, platform);

    await checkAndEstimate(page);
    await page.getByRole("button", { name: "Publish now" }).click();

    const publicationId = await publicationIdFromUrl(page);
    await expect(page.getByRole("heading", { name: "Posts", level: 2 })).toBeVisible();
    await expect(page.getByRole("link", { name: /^View the post on / })).toHaveCount(
      ALL_PLATFORMS.length,
      { timeout: PUBLICATION_TIMEOUT_MS },
    );
    await expect(page.getByText("Completed", { exact: true }).first()).toBeVisible();
    for (const platform of ALL_PLATFORMS) {
      const link = targetCard(page, platform).getByRole("link", { name: /^View the post on / });
      await expect(link).toHaveAttribute("href", /^https:\/\/fake-platform\.example\//);
    }

    const publication = await api.get(publicationId);
    expect(publication.status).toBe("completed");
    expect(publication.targets.every((target) => target.status === "published")).toBe(true);
    const youtube = accounts.get("youtube");
    const x = accounts.get("x");
    const devto = accounts.get("devto");
    if (youtube === undefined || x === undefined || devto === undefined) {
      throw new Error("The accounts were not seeded");
    }
    const youtubeCall = (await api.calls("youtube", youtube.id)).find(
      (call) => call.stage === "publish" && !call.failed,
    );
    const xCall = (await api.calls("x", x.id)).find(
      (call) => call.stage === "publish" && !call.failed,
    );
    const devtoCall = (await api.calls("devto", devto.id)).find(
      (call) => call.stage === "publish" && !call.failed,
    );
    expect(youtubeCall?.title).toBe(YOUTUBE_TITLE);
    expect(youtubeCall?.caption).toBe(YOUTUBE_DESCRIPTION);
    expect(youtubeCall?.settings).toMatchObject({
      privacy_status: "private",
      made_for_kids: false,
    });
    expect(xCall?.caption).toBe(X_CAPTION);
    expect(devtoCall?.hasArticle).toBe(true);
    const youtubeTarget = publication.targets.find((target) => target.platform === "youtube");
    const videoUrl = youtubeTarget?.externalUrl ?? "";
    expect(videoUrl).toMatch(/^https:\/\/fake-platform\.example\//);
    expect(devtoCall?.articleText ?? "").toContain(videoUrl);
  });

  test("each video platform received the orientation it publishes", async () => {
    const landscape: Platform[] = ["youtube"];
    const portrait: Platform[] = ["tiktok", "instagram", "facebook", "threads"];
    for (const platform of [...landscape, ...portrait]) {
      const account = accounts.get(platform);
      if (account === undefined) throw new Error(`No ${platform} account was seeded`);
      const call = (await api.calls(platform, account.id)).find(
        (item) => item.stage === "publish" && !item.failed,
      );
      const wide = (call?.videoWidth ?? 0) > (call?.videoHeight ?? 0);
      expect(call?.videoWidth, platform).toBeGreaterThan(0);
      expect(wide, platform).toBe(landscape.includes(platform));
    }
  });
});

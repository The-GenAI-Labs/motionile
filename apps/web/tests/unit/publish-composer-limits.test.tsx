import { configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Composer } from "@/features/publish-composer/components/composer";
import { ApiError } from "@/lib/api/api-error";

import { job, JOB_ID, RENDER_ID, storyboardView } from "./generation-fixtures";
import { landscape, portrait } from "./library-fixtures";
import {
  accountIds,
  estimateFor,
  instagramAccount,
  limitsFor,
  platformsResponse,
  publicationFor,
  targetIdFor,
  tiktokAccount,
  tiktokCreator,
  tiktokLimits,
  validationFor,
  xAccount,
  youtubeAccount,
  youtubeLimits,
} from "./publish-composer-fixtures";
import { renderWithQuery } from "./render-with-query";

const composerApi = vi.hoisted(() => ({
  listPlatforms: vi.fn(),
  createPublication: vi.fn(),
  updatePublication: vi.fn(),
  validatePublication: vi.fn(),
  estimatePublication: vi.fn(),
  publishPublication: vi.fn(),
  generateCaption: vi.fn(),
  generateArticle: vi.fn(),
  renderArticle: vi.fn(),
}));
const publishingApi = vi.hoisted(() => ({
  listAccounts: vi.fn(),
  connectWithKey: vi.fn(),
  validateAccount: vi.fn(),
  disconnectAccount: vi.fn(),
  startOAuth: vi.fn(),
  getSelection: vi.fn(),
  chooseSelection: vi.fn(),
  readAccountLimits: vi.fn(),
}));
const generationApi = vi.hoisted(() => ({ getJob: vi.fn(), getStoryboard: vi.fn() }));
const libraryApi = vi.hoisted(() => ({ listRenditions: vi.fn() }));
const platformApi = vi.hoisted(() => ({ evaluatedFlags: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));

vi.mock("@/features/publish-composer/api/composer.api", () => composerApi);
vi.mock("@/features/publishing/api/publishing.api", () => publishingApi);
vi.mock("@/features/generation/api/generation.api", () => generationApi);
vi.mock("@/features/library/api/library.api", () => libraryApi);
vi.mock("@/features/platform/api/platform.api", () => platformApi);
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

configure({ asyncUtilTimeout: 10_000 });
vi.setConfig({ testTimeout: 60_000 });

const platforms = ["youtube", "tiktok", "instagram", "x", "devto", "linkedin"] as const;

const setup = () => {
  platformApi.evaluatedFlags.mockResolvedValue({ flags: { "publishing.enabled": true } });
  generationApi.getJob.mockResolvedValue(job({ status: "completed", renderId: RENDER_ID }));
  generationApi.getStoryboard.mockResolvedValue(storyboardView());
  libraryApi.listRenditions.mockResolvedValue({ items: [landscape, portrait] });
  composerApi.listPlatforms.mockResolvedValue(platformsResponse(platforms));
  publishingApi.listAccounts.mockResolvedValue({
    items: [youtubeAccount, tiktokAccount, instagramAccount],
    nextCursor: null,
  });
  publishingApi.readAccountLimits.mockImplementation((accountId: string) => {
    if (accountId === accountIds.tiktok) {
      return Promise.resolve(tiktokLimits());
    }
    if (accountId === accountIds.instagram) {
      return Promise.resolve(
        limitsFor(accountIds.instagram, "instagram", {
          remainingPosts: 47,
          quota: { usage: 3, total: 50, durationSeconds: 86_400 },
        }),
      );
    }
    return Promise.resolve(youtubeLimits({ audited: true }));
  });
};

const problem = (status: number, code: string, extensions: Record<string, number> = {}) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null, extensions });

const open = async (firstAccount = "Explainers Channel") => {
  renderWithQuery(<Composer jobId={JOB_ID} />);
  await screen.findByRole("heading", { level: 2, name: "Where to publish" });
  await screen.findByRole("checkbox", { name: firstAccount });
};

const target = (name: string) => within(screen.getByRole("region", { name }));

const choose = async (user: ReturnType<typeof userEvent.setup>, label: string) => {
  await user.click(await screen.findByRole("checkbox", { name: label }));
};

const readyTikTok = async (user: ReturnType<typeof userEvent.setup>) => {
  await choose(user, "Explainer Kid");
  const tiktok = target("TikTok");
  const privacy = await tiktok.findByRole("combobox", { name: "Who can view this video" });
  await waitFor(() => {
    expect(privacy).toBeEnabled();
  });
  await user.selectOptions(privacy, "PUBLIC_TO_EVERYONE");
  await user.type(tiktok.getByRole("textbox", { name: "Caption" }), "Hash maps");
  return tiktok;
};

const reviewableTikTok = () => {
  const draft = publicationFor([
    { id: targetIdFor("tiktok"), accountId: accountIds.tiktok, platform: "tiktok" },
  ]);
  composerApi.createPublication.mockResolvedValue(draft);
  composerApi.validatePublication.mockResolvedValue(validationFor(["tiktok"]));
  composerApi.estimatePublication.mockResolvedValue(estimateFor(["tiktok"]));
};

const check = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getByRole("button", { name: "Check and estimate" }));
};

beforeEach(() => {
  vi.clearAllMocks();
  setup();
});

describe("platform limits from the API", () => {
  it("counts and limits with the numbers the API returned", async () => {
    const response = platformsResponse(platforms);
    composerApi.listPlatforms.mockResolvedValue({
      items: response.items.map((item) =>
        item.platform === "youtube" ? { ...item, captionMaxChars: 40, hashtagMax: 2 } : item,
      ),
    });
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");
    const youtube = target("YouTube");

    expect(await youtube.findByText("0 / 40 bytes")).toBeInTheDocument();
    expect(youtube.getByText("0 of 2")).toBeInTheDocument();
  });

  it("offers only the aspects the API lists", async () => {
    const response = platformsResponse(platforms);
    composerApi.listPlatforms.mockResolvedValue({
      items: response.items.map((item) =>
        item.platform === "youtube" ? { ...item, aspects: ["9:16"] } : item,
      ),
    });
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");

    const youtube = target("YouTube");
    expect(youtube.queryByRole("combobox", { name: "Video version" })).not.toBeInTheDocument();
    expect(youtube.getByText(/uses the 9:16/)).toBeInTheDocument();
  });

  it("requires the settings the API lists for the platform", async () => {
    const response = platformsResponse(platforms);
    composerApi.listPlatforms.mockResolvedValue({
      items: response.items.map((item) =>
        item.platform === "x" ? { ...item, requiredSettings: ["made_with_ai", "region"] } : item,
      ),
    });
    const user = userEvent.setup();
    publishingApi.listAccounts.mockResolvedValue({ items: [xAccount], nextCursor: null });
    await open("Explainers on X");
    await choose(user, "Explainers on X");
    await user.type(target("X").getByRole("textbox", { name: "Post text" }), "Hello");
    await check(user);

    expect(await screen.findByText("region is required for this platform.")).toBeInTheDocument();
    expect(composerApi.createPublication).not.toHaveBeenCalled();
  });
});

describe("TikTok creator information", () => {
  it("announces while the creator information loads and keeps the privacy control disabled", async () => {
    publishingApi.readAccountLimits.mockReturnValue(new Promise(() => undefined));
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainer Kid");
    const tiktok = target("TikTok");

    expect(
      (await tiktok.findByText("Checking what TikTok allows for Explainer Kid.")).closest(
        '[role="status"]',
      ),
    ).not.toBeNull();
    expect(tiktok.getByRole("combobox", { name: "Who can view this video" })).toBeDisabled();
  });

  it("falls back to initials when the avatar cannot be shown and names the creator", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainer Kid");
    const tiktok = target("TikTok");

    expect(await tiktok.findByText("Explainer Kid Official")).toBeInTheDocument();
    expect(tiktok.getAllByText("EK")).toHaveLength(2);
  });

  it("locks the interactions the creator turned off and sends them disabled", async () => {
    const user = userEvent.setup();
    reviewableTikTok();
    await open();
    const tiktok = await readyTikTok(user);

    await user.click(tiktok.getByRole("switch", { name: "Comment" }));
    expect(tiktok.getByRole("switch", { name: "Comment" })).toBeChecked();
    expect(tiktok.getByRole("switch", { name: "Duet" })).toBeDisabled();
    expect(tiktok.getByRole("switch", { name: "Duet" })).not.toBeChecked();
    expect(tiktok.getByText(/Turned off in your TikTok settings/)).toBeInTheDocument();

    await check(user);
    await screen.findByText("Every account passed the checks.");

    const settings = (
      composerApi.createPublication.mock.calls[0] as [
        { targets: { settings: Record<string, unknown> }[] },
      ]
    )[0].targets[0]?.settings;
    expect(settings).toMatchObject({
      privacy_level: "PUBLIC_TO_EVERYONE",
      disable_comment: false,
      disable_duet: true,
      disable_stitch: true,
    });
  });

  it("warns that posts stay private until the audit when TikTok is not audited", async () => {
    publishingApi.readAccountLimits.mockImplementation((accountId: string) =>
      Promise.resolve(
        accountId === accountIds.tiktok
          ? tiktokLimits({ audited: false })
          : youtubeLimits({ audited: true }),
      ),
    );
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainer Kid");

    expect(await target("TikTok").findByText(/Until TikTok has audited Motionile/)).toBeVisible();
  });

  it("blocks publishing when the video is longer than the creator allows", async () => {
    publishingApi.readAccountLimits.mockImplementation((accountId: string) =>
      Promise.resolve(
        accountId === accountIds.tiktok
          ? tiktokLimits({ creator: { ...tiktokCreator, maxVideoPostDurationSec: 30 } })
          : youtubeLimits(),
      ),
    );
    const user = userEvent.setup();
    reviewableTikTok();
    await open();
    const tiktok = await readyTikTok(user);

    expect(
      await tiktok.findByText(
        "This video lasts 42 seconds, but this account can post videos of up to 30 seconds.",
      ),
    ).toHaveAttribute("role", "alert");
    await check(user);
    await screen.findByText("Every account passed the checks.");

    expect(screen.getByText("Publishing is blocked until")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
  });

  it("asks to reconnect when TikTok answers that the account needs it", async () => {
    publishingApi.readAccountLimits.mockImplementation((accountId: string) =>
      accountId === accountIds.tiktok
        ? Promise.reject(problem(409, "account_needs_reconnect"))
        : Promise.resolve(youtubeLimits()),
    );
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainer Kid");
    const tiktok = target("TikTok");

    const alert = await tiktok.findByText(
      "TikTok needs you to reconnect Explainer Kid before you can publish.",
    );
    expect(alert.closest('[role="alert"]')).not.toBeNull();
    expect(tiktok.getByRole("link", { name: "Reconnect Explainer Kid" })).toHaveAttribute(
      "href",
      "/settings/connections",
    );
    expect(tiktok.getByRole("combobox", { name: "Who can view this video" })).toBeDisabled();
    expect(screen.getByText("Publishing is blocked until")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
  });

  it("explains a failed lookup and loads the options again on request", async () => {
    publishingApi.readAccountLimits.mockImplementation((accountId: string) =>
      accountId === accountIds.tiktok
        ? Promise.reject(problem(502, "platform_unavailable"))
        : Promise.resolve(youtubeLimits()),
    );
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainer Kid");
    const tiktok = target("TikTok");

    expect(await tiktok.findByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(tiktok.getByRole("combobox", { name: "Who can view this video" })).toBeDisabled();

    publishingApi.readAccountLimits.mockResolvedValue(tiktokLimits());
    await user.click(tiktok.getByRole("button", { name: "Try again" }));

    await waitFor(() => {
      expect(tiktok.getByRole("combobox", { name: "Who can view this video" })).toBeEnabled();
    });
  });

  it("shows validation errors and notes next to the privacy control", async () => {
    const user = userEvent.setup();
    reviewableTikTok();
    composerApi.validatePublication.mockResolvedValue({
      valid: false,
      issues: [],
      targets: [
        {
          targetId: targetIdFor("tiktok"),
          platform: "tiktok",
          valid: false,
          issues: [
            {
              code: "privacy_not_allowed",
              message: "This privacy option is not available for the account.",
              field: "settings.privacy_level",
              severity: "error",
            },
            {
              code: "privacy_limited_until_audit",
              message:
                "Until the platform finishes reviewing Motionile, this post is published privately.",
              field: "settings.privacy_level",
              severity: "warning",
            },
          ],
        },
      ],
    });
    await open();
    await readyTikTok(user);
    await check(user);

    await screen.findByText("Fix these before publishing");
    const tiktok = target("TikTok");
    const error = await tiktok.findByText("This privacy option is not available for the account.");
    expect(error).toHaveAttribute("role", "alert");
    expect(
      tiktok.getByText(
        "Note: Until the platform finishes reviewing Motionile, this post is published privately.",
      ),
    ).toHaveAttribute("role", "status");
    expect(screen.queryByRole("list", { name: "Problems with TikTok" })).not.toBeInTheDocument();
    expect(
      tiktok.getByRole("combobox", { name: "Who can view this video" }),
    ).toHaveAccessibleDescription(/This privacy option is not available/);
  });
});

describe("YouTube and Instagram limits", () => {
  it("says nothing about the audit once YouTube is audited", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");
    const youtube = target("YouTube");

    await waitFor(() => {
      expect(publishingApi.readAccountLimits).toHaveBeenCalledWith(accountIds.youtube);
    });
    expect(youtube.queryByText(/Until Google has audited/)).not.toBeInTheDocument();
  });

  it("shows the private-until-audit notice from the API", async () => {
    publishingApi.readAccountLimits.mockResolvedValue(youtubeLimits({ audited: false }));
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");

    expect(await target("YouTube").findByText(/Until Google has audited/)).toBeVisible();
  });

  it("shows the audit note from validation next to the YouTube privacy choice", async () => {
    const user = userEvent.setup();
    const draft = publicationFor([
      { id: targetIdFor("youtube"), accountId: accountIds.youtube, platform: "youtube" },
    ]);
    composerApi.createPublication.mockResolvedValue(draft);
    composerApi.estimatePublication.mockResolvedValue(estimateFor(["youtube"]));
    composerApi.validatePublication.mockResolvedValue({
      valid: true,
      issues: [],
      targets: [
        {
          targetId: targetIdFor("youtube"),
          platform: "youtube",
          valid: true,
          issues: [
            {
              code: "privacy_limited_until_audit",
              message:
                "Until the platform finishes reviewing Motionile, this post is published privately.",
              field: "settings.privacy_status",
              severity: "warning",
            },
          ],
        },
      ],
    });
    await open();
    await choose(user, "Explainers Channel");
    const youtube = target("YouTube");
    await user.type(youtube.getByRole("textbox", { name: "Description" }), "How hash maps work");
    await user.click(youtube.getByRole("radio", { name: "No, this video is not made for kids" }));
    await check(user);

    await screen.findByText("Every account passed the checks.");
    const note = await target("YouTube").findByText(
      "Note: Until the platform finishes reviewing Motionile, this post is published privately.",
    );
    expect(note).toHaveAttribute("role", "status");
    expect(screen.queryByRole("list", { name: "Problems with YouTube" })).not.toBeInTheDocument();
  });

  it("shows the remaining Instagram quota", async () => {
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Reels");

    const quota = await target("Instagram").findByText("47 posts left of 50 in the past 24 hours.");
    expect(quota).toHaveAttribute("role", "status");
  });

  it("asks to reconnect a YouTube account that needs it without blocking other text", async () => {
    publishingApi.readAccountLimits.mockRejectedValue(problem(409, "account_needs_reconnect"));
    const user = userEvent.setup();
    await open();
    await choose(user, "Explainers Channel");
    const youtube = target("YouTube");

    expect(
      await youtube.findByText(
        "YouTube needs you to reconnect Explainers Channel before you can publish.",
      ),
    ).toBeInTheDocument();
    expect(youtube.getByRole("link", { name: "Reconnect Explainers Channel" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
  });
});

describe("held and expected credits", () => {
  it("shows the expected charge and the held amount and blocks publishing on the held shortfall", async () => {
    const user = userEvent.setup();
    reviewableTikTok();
    composerApi.estimatePublication.mockResolvedValue({
      ...estimateFor(["tiktok"], { availableCredits: 20 }),
      heldCredits: 50,
      totalCredits: 12,
      targets: [
        {
          ...estimateFor(["tiktok"]).targets[0],
          totalCredits: 12,
          heldCredits: 50,
        },
      ],
    });
    await open();
    await readyTikTok(user);
    await check(user);

    const table = await screen.findByRole("table", { name: "Credits per account" });
    expect(within(table).getByRole("columnheader", { name: "Expected charge" })).toBeVisible();
    expect(
      within(table).getByRole("columnheader", { name: "Held while publishing" }),
    ).toBeVisible();
    expect(
      within(within(table).getByRole("row", { name: /Total/ }))
        .getAllByRole("cell")
        .map((cell) => cell.textContent),
    ).toEqual(["12", "50"]);
    expect(
      screen.getByText("You need 30 more credits to cover what is held while publishing."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Buy credits" })).toHaveAttribute(
      "href",
      "/billing/credits",
    );
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
  });

  it("blocks publishing when the held amount exceeds the balance even if the server says affordable", async () => {
    const user = userEvent.setup();
    reviewableTikTok();
    composerApi.estimatePublication.mockResolvedValue(
      estimateFor(["tiktok"], { affordable: true, availableCredits: 5, heldCredits: 12 }),
    );
    await open();
    await readyTikTok(user);
    await check(user);

    expect(await screen.findByText(/You need 7 more credits/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Publish now" })).toBeDisabled();
  });

  it("reports the amounts when publishing is refused for credits", async () => {
    const user = userEvent.setup();
    reviewableTikTok();
    composerApi.publishPublication.mockRejectedValue(
      problem(402, "insufficient_credits", { available: 5, required: 12, shortfall: 7 }),
    );
    await open();
    await readyTikTok(user);
    await check(user);
    await screen.findByText("Every account passed the checks.");

    await user.click(screen.getByRole("button", { name: "Publish now" }));

    const alert = await screen.findByText("You need 7 more credits to publish this.");
    const failure = alert.closest('[role="alert"]');
    expect(failure).not.toBeNull();
    expect(failure).toHaveTextContent("Needed to reserve12");
    expect(failure).toHaveTextContent("Available5");
    expect(failure).toHaveTextContent("Short by7");
  });
});

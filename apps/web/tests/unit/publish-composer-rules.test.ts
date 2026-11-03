import { describe, expect, it } from "vitest";

import {
  limitBlockers,
  longestDurationMs,
  needsAccountLimits,
} from "@/features/publish-composer/limits";
import { rulesFromEntry, rulesMapFrom, withUsableLimits } from "@/features/publish-composer/rules";
import type { PlatformEntry } from "@/features/publish-composer/types/composer.types";
import type { AccountLimitsState } from "@/features/publishing/hooks/use-account-limits";
import { creditShortfall, insufficientCreditsOf } from "@/features/publishing/publication-errors";
import { ApiError } from "@/lib/api/api-error";

import {
  accountIds,
  platformsResponse,
  tiktokAccount,
  tiktokCreator,
  tiktokLimits,
  youtubeAccount,
} from "./publish-composer-fixtures";

const entry = (platform: PlatformEntry["platform"]): PlatformEntry => {
  const found = platformsResponse().items.find((item) => item.platform === platform);
  if (found === undefined) {
    throw new Error(`No fixture for ${platform}`);
  }
  return found;
};

const state = (overrides: Partial<AccountLimitsState>): AccountLimitsState => ({
  accountId: accountIds.tiktok,
  data: undefined,
  error: null,
  isPending: false,
  isError: false,
  isFetching: false,
  refetch: () => undefined,
  ...overrides,
});

const http = (status: number, code: string, extensions: Record<string, number> = {}) =>
  new ApiError({ kind: "http", status, code, title: code, detail: null, extensions });

describe("rules from the platform list", () => {
  it("maps every limit the API returns and keeps the local labels", () => {
    expect(rulesFromEntry(entry("youtube"))).toEqual({
      kind: "video",
      aspects: ["16:9", "9:16", "1:1"],
      captionMax: 5000,
      titleMax: 100,
      hashtagMax: 60,
      counting: "bytes",
      minDurationMs: 0,
      maxDurationMs: 900_000,
      maxSizeBytes: 274_877_906_944,
      requiredSettings: ["privacy_status", "made_for_kids", "category_id"],
      captionLabel: "Description",
      titleLabel: "Video title",
    });
  });

  it("treats missing optional limits as no limit", () => {
    expect(rulesFromEntry(entry("tiktok"))).toMatchObject({ titleMax: null, hashtagMax: null });
    expect(
      rulesFromEntry({ ...entry("x"), hashtagMax: undefined, titleMaxChars: undefined }),
    ).toMatchObject({ titleMax: null, hashtagMax: null });
  });

  it("gives nothing for a platform whose limits are unknown", () => {
    expect(rulesFromEntry({ ...entry("x"), captionMaxChars: null })).toBeNull();
    expect(rulesFromEntry({ ...entry("x"), countingMethod: null })).toBeNull();
    expect(rulesFromEntry({ ...entry("x"), aspects: [] })).toBeNull();
  });

  it("builds a map without the platforms that have no limits", () => {
    const map = rulesMapFrom([entry("x"), { ...entry("youtube"), captionMaxChars: null }]);

    expect(Object.keys(map)).toEqual(["x"]);
  });

  it("marks an available platform without limits as unavailable", () => {
    const [x, youtube] = withUsableLimits([
      { ...entry("x"), available: true },
      { ...entry("youtube"), available: true, captionMaxChars: null },
    ]);

    expect(x?.available).toBe(true);
    expect(youtube?.available).toBe(false);
  });
});

describe("limits of the connected accounts", () => {
  const targets = [
    { accountId: accountIds.tiktok, platform: "tiktok" as const },
    { accountId: accountIds.youtube, platform: "youtube" as const },
  ];
  const accounts = [tiktokAccount, youtubeAccount];

  it("asks only for the platforms that have account limits", () => {
    expect(needsAccountLimits("tiktok")).toBe(true);
    expect(needsAccountLimits("youtube")).toBe(true);
    expect(needsAccountLimits("instagram")).toBe(true);
    expect(needsAccountLimits("x")).toBe(false);
  });

  it("finds the longest rendition", () => {
    expect(longestDurationMs([{ durationMs: 1000 }, { durationMs: null }, {}])).toBe(1000);
    expect(longestDurationMs([{ durationMs: 1000 }, { durationMs: 42_000 }])).toBe(42_000);
    expect(longestDurationMs([])).toBeNull();
  });

  it("blocks a TikTok video that is longer than the creator allows", () => {
    const blockers = limitBlockers({
      targets,
      accounts,
      limits: [
        state({
          data: tiktokLimits({ creator: { ...tiktokCreator, maxVideoPostDurationSec: 30 } }),
        }),
      ],
      videoDurationMs: 42_000,
    });

    expect(blockers).toEqual([
      {
        accountId: accountIds.tiktok,
        kind: "duration",
        label: "TikTok (Explainer Kid)",
        message:
          "This video lasts 42 seconds, but this account can post videos of up to 30 seconds.",
      },
    ]);
  });

  it("allows a video at exactly the limit and one without a known duration", () => {
    const limits = [state({ data: tiktokLimits() })];

    expect(limitBlockers({ targets, accounts, limits, videoDurationMs: 600_000 })).toEqual([]);
    expect(limitBlockers({ targets, accounts, limits, videoDurationMs: null })).toEqual([]);
  });

  it("blocks an account that needs reconnecting on any limited platform", () => {
    const blockers = limitBlockers({
      targets,
      accounts,
      limits: [
        state({ isError: true, error: http(409, "account_needs_reconnect") }),
        state({
          accountId: accountIds.youtube,
          isError: true,
          error: http(409, "account_needs_reconnect"),
        }),
      ],
      videoDurationMs: null,
    });

    expect(blockers.map((blocker) => blocker.kind)).toEqual(["reconnect", "reconnect"]);
  });

  it("blocks TikTok when its settings could not be loaded but not YouTube", () => {
    const blockers = limitBlockers({
      targets,
      accounts,
      limits: [
        state({ isError: true, error: http(502, "platform_unavailable") }),
        state({
          accountId: accountIds.youtube,
          isError: true,
          error: http(502, "platform_unavailable"),
        }),
      ],
      videoDurationMs: null,
    });

    expect(blockers.map((blocker) => [blocker.accountId, blocker.kind])).toEqual([
      [accountIds.tiktok, "unavailable"],
    ]);
  });

  it("does not block while the limits are loading", () => {
    expect(
      limitBlockers({
        targets,
        accounts,
        limits: [state({ isPending: true })],
        videoDurationMs: 1,
      }),
    ).toEqual([]);
  });
});

describe("credit shortfall details", () => {
  it("reads the amounts from the problem", () => {
    expect(
      insufficientCreditsOf(
        http(402, "insufficient_credits", { available: 5, required: 12, shortfall: 7 }),
      ),
    ).toEqual({ available: 5, required: 12, shortfall: 7 });
  });

  it("works out the shortfall when the server leaves it out", () => {
    expect(
      insufficientCreditsOf(http(402, "insufficient_credits", { available: 5, required: 12 })),
    ).toEqual({ available: 5, required: 12, shortfall: 7 });
  });

  it("reads a lone shortfall", () => {
    expect(creditShortfall(http(402, "insufficient_credits", { shortfall: 7 }))).toBe(7);
    expect(creditShortfall(http(402, "insufficient_credits"))).toBeNull();
  });

  it("gives nothing for other problems or missing amounts", () => {
    expect(insufficientCreditsOf(http(409, "target_not_retryable"))).toBeNull();
    expect(insufficientCreditsOf(http(402, "insufficient_credits"))).toBeNull();
  });
});

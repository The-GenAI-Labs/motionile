import { rulesMapFrom } from "@/features/publish-composer/rules";
import type {
  Estimate,
  Publication,
  Validation,
} from "@/features/publish-composer/types/composer.types";
import type {
  AccountLimits,
  Platform,
  PublishingAccount,
} from "@/features/publishing/types/publishing.types";

export const PUBLICATION_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc001";

export const accountIds = {
  youtube: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc101",
  x: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc102",
  tiktok: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc103",
  devto: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc104",
  linkedin: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc105",
  instagram: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc106",
} as const;

const connected = (
  platform: Platform,
  id: string,
  displayName: string,
  overrides: Partial<PublishingAccount> = {},
): PublishingAccount => ({
  id,
  platform,
  externalAccountId: `external-${platform}`,
  handle: null,
  displayName,
  avatarUrl: null,
  accountType: null,
  status: "active",
  scopes: [],
  lastValidatedAt: null,
  lastError: null,
  tokenExpiresAt: null,
  createdAt: "2026-10-30T08:30:00.000Z",
  updatedAt: "2026-11-01T08:30:00.000Z",
  ...overrides,
});

export const youtubeAccount = connected("youtube", accountIds.youtube, "Explainers Channel");
export const xAccount = connected("x", accountIds.x, "Explainers on X", { handle: "@explainers" });
export const tiktokAccount = connected("tiktok", accountIds.tiktok, "Explainer Kid", {
  handle: "@explainerkid",
});
export const devtoAccount = connected("devto", accountIds.devto, "Ada Lovelace");
export const instagramAccount = connected("instagram", accountIds.instagram, "Explainers Reels");
export const linkedinAccount = connected("linkedin", accountIds.linkedin, "Acme Learning", {
  status: "expired",
});

type Aspects = readonly ("16:9" | "9:16" | "1:1")[];

interface LimitSeed {
  aspects: Aspects;
  minDurationMs: number;
  maxDurationMs: number;
  maxSizeBytes: number;
  captionMaxChars: number;
  titleMaxChars: number | null;
  hashtagMax: number | null;
  countingMethod: "characters" | "utf16" | "bytes" | "x_weighted";
  requiredSettings: readonly string[];
}

const articleSeed = (
  captionMaxChars: number,
  titleMaxChars: number,
  hashtagMax: number,
): LimitSeed => ({
  aspects: ["16:9"],
  minDurationMs: 0,
  maxDurationMs: 120_000,
  maxSizeBytes: 1_048_576,
  captionMaxChars,
  titleMaxChars,
  hashtagMax,
  countingMethod: "characters",
  requiredSettings: ["status"],
});

const reelSeed = (captionMaxChars: number, hashtagMax: number): LimitSeed => ({
  aspects: ["9:16"],
  minDurationMs: 3000,
  maxDurationMs: 90_000,
  maxSizeBytes: 300_000_000,
  captionMaxChars,
  titleMaxChars: null,
  hashtagMax,
  countingMethod: "characters",
  requiredSettings: [],
});

export const limitSeeds: Readonly<Record<Platform, LimitSeed>> = {
  youtube: {
    aspects: ["16:9", "9:16", "1:1"],
    minDurationMs: 0,
    maxDurationMs: 900_000,
    maxSizeBytes: 274_877_906_944,
    captionMaxChars: 5000,
    titleMaxChars: 100,
    hashtagMax: 60,
    countingMethod: "bytes",
    requiredSettings: ["privacy_status", "made_for_kids", "category_id"],
  },
  tiktok: {
    aspects: ["9:16", "1:1", "16:9"],
    minDurationMs: 0,
    maxDurationMs: 600_000,
    maxSizeBytes: 4_000_000_000,
    captionMaxChars: 2200,
    titleMaxChars: null,
    hashtagMax: null,
    countingMethod: "utf16",
    requiredSettings: [
      "privacy_level",
      "disable_comment",
      "disable_duet",
      "disable_stitch",
      "brand_content_toggle",
      "brand_organic_toggle",
    ],
  },
  instagram: { ...reelSeed(2200, 30), maxDurationMs: 900_000 },
  facebook: reelSeed(2200, 30),
  linkedin: {
    aspects: ["16:9", "1:1", "9:16"],
    minDurationMs: 3000,
    maxDurationMs: 1_800_000,
    maxSizeBytes: 500_000_000,
    captionMaxChars: 3000,
    titleMaxChars: 200,
    hashtagMax: null,
    countingMethod: "characters",
    requiredSettings: ["visibility"],
  },
  threads: { ...reelSeed(500, 1), maxDurationMs: 300_000 },
  x: {
    aspects: ["16:9", "9:16", "1:1"],
    minDurationMs: 500,
    maxDurationMs: 1_200_000,
    maxSizeBytes: 8_000_000_000,
    captionMaxChars: 280,
    titleMaxChars: null,
    hashtagMax: null,
    countingMethod: "x_weighted",
    requiredSettings: [],
  },
  blogger: { ...articleSeed(500, 300, 20), requiredSettings: [] },
  devto: articleSeed(150, 120, 4),
  hashnode: articleSeed(300, 120, 15),
  wordpress: articleSeed(300, 120, 10),
  ghost: articleSeed(300, 120, 10),
};

const everyPlatform: readonly [Platform, string, "video" | "article", "oauth" | "key"][] = [
  ["youtube", "YouTube", "video", "oauth"],
  ["tiktok", "TikTok", "video", "oauth"],
  ["instagram", "Instagram", "video", "oauth"],
  ["facebook", "Facebook", "video", "oauth"],
  ["linkedin", "LinkedIn", "video", "oauth"],
  ["threads", "Threads", "video", "oauth"],
  ["x", "X", "video", "oauth"],
  ["blogger", "Blogger", "article", "oauth"],
  ["devto", "DEV Community", "article", "key"],
  ["hashnode", "Hashnode", "article", "key"],
  ["wordpress", "WordPress", "article", "key"],
  ["ghost", "Ghost", "article", "key"],
];

export const AVAILABLE: readonly Platform[] = ["youtube", "x", "tiktok", "devto", "linkedin"];

export const platformsResponse = (available: readonly Platform[] = AVAILABLE) => ({
  items: everyPlatform.map(([platform, displayName, kind, connection]) => {
    const seed = limitSeeds[platform];
    return {
      platform,
      displayName,
      kind,
      connection,
      selectsAccount: false,
      variants: ["default"],
      available: available.includes(platform),
      verifiedOn: "2026-11-02",
      aspects: [...seed.aspects],
      minDurationMs: seed.minDurationMs,
      maxDurationMs: seed.maxDurationMs,
      maxSizeBytes: seed.maxSizeBytes,
      captionMaxChars: seed.captionMaxChars,
      titleMaxChars: seed.titleMaxChars,
      hashtagMax: seed.hashtagMax,
      countingMethod: seed.countingMethod,
      requiredSettings: [...seed.requiredSettings],
    };
  }),
});

export const fixtureRules = rulesMapFrom(platformsResponse().items);

export const tiktokCreator = {
  nickname: "Explainer Kid Official",
  username: "explainerkid",
  avatarUrl: "https://cdn.example.com/avatar.jpg",
  privacyLevelOptions: ["PUBLIC_TO_EVERYONE", "SELF_ONLY"],
  commentDisabled: false,
  duetDisabled: true,
  stitchDisabled: false,
  maxVideoPostDurationSec: 600,
};

export const limitsFor = (
  accountId: string,
  platform: Platform,
  overrides: Partial<AccountLimits> = {},
): AccountLimits => ({
  accountId,
  platform,
  audited: null,
  privacyOptions: [],
  fetchedAt: "2026-11-03T08:00:00.000Z",
  ...overrides,
});

export const tiktokLimits = (overrides: Partial<AccountLimits> = {}): AccountLimits =>
  limitsFor(accountIds.tiktok, "tiktok", {
    audited: true,
    privacyOptions: ["PUBLIC_TO_EVERYONE", "SELF_ONLY"],
    creator: tiktokCreator,
    ...overrides,
  });

export const youtubeLimits = (overrides: Partial<AccountLimits> = {}): AccountLimits =>
  limitsFor(accountIds.youtube, "youtube", {
    audited: false,
    privacyOptions: ["private"],
    ...overrides,
  });

export const publicationFor = (
  targets: readonly { id: string; accountId: string; platform: Platform }[],
  overrides: Partial<Publication> = {},
): Publication => ({
  id: PUBLICATION_ID,
  jobId: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8da001",
  status: "draft",
  masterCaption: null,
  scheduledAt: null,
  timezone: "UTC",
  createdAt: "2026-11-03T08:00:00.000Z",
  updatedAt: "2026-11-03T08:00:00.000Z",
  startedAt: null,
  completedAt: null,
  cancelledAt: null,
  summary: {
    total: targets.length,
    pending: targets.length,
    inFlight: 0,
    published: 0,
    failed: 0,
    unknown: 0,
    cancelled: 0,
    creditsReserved: 0,
    creditsCharged: 0,
  },
  targets: targets.map((target) => ({
    id: target.id,
    accountId: target.accountId,
    platform: target.platform,
    aspect: "16:9",
    attempts: 0,
    creditsCharged: 0,
    creditsReserved: 0,
    dependsOn: [],
    disclosure: { required: false, applied: true, locked: false, method: "platform_field" },
    hashtags: [],
    reconcileAttempts: 0,
    settings: {},
    status: "pending",
    warnings: [],
  })),
  ...overrides,
});

export const targetIdFor = (platform: Platform): string =>
  `0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc2${platform === "youtube" ? "01" : platform === "x" ? "02" : platform === "tiktok" ? "03" : "04"}`;

export const validationFor = (
  platforms: readonly Platform[],
  problems: Partial<Record<Platform, { code: string; message: string; field: string }>> = {},
): Validation => {
  const targets = platforms.map((platform) => {
    const problem = problems[platform];
    return {
      targetId: targetIdFor(platform),
      platform,
      valid: problem === undefined,
      issues:
        problem === undefined
          ? []
          : [
              {
                code: problem.code,
                message: problem.message,
                field: problem.field,
                severity: "error" as const,
              },
            ],
    };
  });
  return { valid: targets.every((target) => target.valid), issues: [], targets };
};

export const estimateFor = (
  platforms: readonly Platform[],
  overrides: Partial<Estimate> = {},
): Estimate => ({
  affordable: true,
  availableCredits: 500,
  totalCredits: platforms.length * 12,
  heldCredits: platforms.length * 12,
  targets: platforms.map((platform) => ({
    targetId: targetIdFor(platform),
    platform,
    aspect: "16:9",
    needsRender: false,
    platformCredits: 12,
    renditionCredits: 0,
    totalCredits: 12,
    heldCredits: 12,
  })),
  ...overrides,
});

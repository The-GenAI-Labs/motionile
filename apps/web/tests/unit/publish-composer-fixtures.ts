import type {
  Estimate,
  Publication,
  Validation,
} from "@/features/publish-composer/types/composer.types";
import type { Platform, PublishingAccount } from "@/features/publishing/types/publishing.types";

export const PUBLICATION_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc001";

export const accountIds = {
  youtube: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc101",
  x: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc102",
  tiktok: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc103",
  devto: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc104",
  linkedin: "0197c5a2-1b2c-7d3e-8f40-5a6b7c8dc105",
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
export const linkedinAccount = connected("linkedin", accountIds.linkedin, "Acme Learning", {
  status: "expired",
});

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
  items: everyPlatform.map(([platform, displayName, kind, connection]) => ({
    platform,
    displayName,
    kind,
    connection,
    selectsAccount: false,
    variants: ["default"],
    available: available.includes(platform),
    verifiedOn: "2026-11-02",
    aspects: ["16:9"],
    requiredSettings: [],
  })),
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

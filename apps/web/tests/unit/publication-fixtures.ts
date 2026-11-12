import type {
  MonitoredPublication,
  MonitoredPublicationDetail,
  MonitoredTarget,
  PlatformSpec,
} from "@/features/admin-publishing/types/admin-publishing.types";
import type {
  Publication,
  PublicationItem,
  PublicationSummary,
  PublicationTarget,
} from "@/features/publishing/types/publication.types";

export const PUBLICATION_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9a01";
export const OTHER_PUBLICATION_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9a02";
export const JOB_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9b01";
export const USER_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9c01";
export const YOUTUBE_TARGET_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9d01";
export const DEVTO_TARGET_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9d02";
export const LINKEDIN_TARGET_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9d03";
export const ACCOUNT_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9e01";

export const summary = (overrides: Partial<PublicationSummary> = {}): PublicationSummary => ({
  total: 1,
  published: 0,
  failed: 0,
  unknown: 0,
  cancelled: 0,
  pending: 0,
  inFlight: 0,
  creditsReserved: 0,
  creditsCharged: 0,
  ...overrides,
});

export const target = (overrides: Partial<PublicationTarget> = {}): PublicationTarget => ({
  id: YOUTUBE_TARGET_ID,
  accountId: ACCOUNT_ID,
  platform: "youtube",
  account: {
    id: ACCOUNT_ID,
    handle: "@explainers",
    displayName: "Explainers Channel",
    avatarUrl: null,
    status: "active",
  },
  aspect: "16:9",
  title: "How TCP works",
  caption: "A walk through the handshake.",
  hashtags: [],
  article: null,
  settings: {},
  status: "published",
  stage: "published",
  attempts: 1,
  reconcileAttempts: 0,
  creditsReserved: 0,
  creditsCharged: 12,
  dependsOn: [],
  disclosure: {
    required: false,
    applied: false,
    locked: false,
    method: null,
    field: "status.containsSyntheticMedia",
  },
  warnings: [],
  errorClass: null,
  lastError: null,
  lastErrorCode: null,
  externalPostId: "yt-1",
  externalUrl: "https://www.youtube.com/watch?v=abc123",
  nextAttemptAt: null,
  publishedAt: "2026-11-03T10:05:00.000Z",
  renditionId: null,
  resolution: null,
  unknownSince: null,
  ...overrides,
});

export const publication = (overrides: Partial<Publication> = {}): Publication => ({
  id: PUBLICATION_ID,
  jobId: JOB_ID,
  status: "completed",
  masterCaption: null,
  scheduledAt: null,
  timezone: "UTC",
  createdAt: "2026-11-03T10:00:00.000Z",
  updatedAt: "2026-11-03T10:05:00.000Z",
  startedAt: "2026-11-03T10:01:00.000Z",
  completedAt: "2026-11-03T10:05:00.000Z",
  cancelledAt: null,
  summary: summary({ total: 1, published: 1, creditsCharged: 12 }),
  targets: [target()],
  ...overrides,
});

export const publicationItem = (overrides: Partial<PublicationItem> = {}): PublicationItem => ({
  id: PUBLICATION_ID,
  jobId: JOB_ID,
  status: "completed",
  platforms: ["youtube", "devto"],
  scheduledAt: null,
  timezone: "UTC",
  createdAt: "2026-11-03T10:00:00.000Z",
  completedAt: "2026-11-03T10:05:00.000Z",
  summary: summary({ total: 2, published: 2, creditsCharged: 14 }),
  ...overrides,
});

export const monitored = (overrides: Partial<MonitoredPublication> = {}): MonitoredPublication => ({
  id: PUBLICATION_ID,
  jobId: JOB_ID,
  userId: USER_ID,
  status: "partially_failed",
  platforms: ["youtube", "devto"],
  createdAt: "2026-11-03T10:00:00.000Z",
  startedAt: "2026-11-03T10:01:00.000Z",
  completedAt: "2026-11-03T10:05:00.000Z",
  summary: summary({ total: 2, published: 1, failed: 1, creditsCharged: 12 }),
  ...overrides,
});

export const monitoredTarget = (overrides: Partial<MonitoredTarget> = {}): MonitoredTarget => ({
  id: YOUTUBE_TARGET_ID,
  accountId: ACCOUNT_ID,
  platform: "youtube",
  aspect: "16:9",
  status: "failed",
  stage: "uploading",
  attempts: 3,
  reconcileAttempts: 0,
  creditsReserved: 0,
  creditsCharged: 0,
  dependsOn: [],
  warnings: [],
  errorClass: "rejected",
  lastError: "The video was rejected by the platform.",
  lastErrorCode: "video_rejected",
  externalPostId: null,
  externalUrl: null,
  lastAttemptAt: "2026-11-03T10:04:00.000Z",
  nextAttemptAt: null,
  publishedAt: null,
  resolution: null,
  unknownSince: null,
  ...overrides,
});

export const monitoredDetail = (
  overrides: Partial<MonitoredPublicationDetail> = {},
): MonitoredPublicationDetail => ({
  id: PUBLICATION_ID,
  jobId: JOB_ID,
  userId: USER_ID,
  status: "partially_failed",
  scheduledAt: null,
  timezone: "UTC",
  createdAt: "2026-11-03T10:00:00.000Z",
  startedAt: "2026-11-03T10:01:00.000Z",
  completedAt: "2026-11-03T10:05:00.000Z",
  cancelledAt: null,
  summary: summary({ total: 2, published: 1, failed: 1, creditsCharged: 12 }),
  targets: [monitoredTarget()],
  ...overrides,
});

export const spec = (overrides: Partial<PlatformSpec> = {}): PlatformSpec => ({
  platform: "youtube",
  displayName: "YouTube",
  kind: "oauth",
  contentKind: "video",
  isEnabled: true,
  aspects: ["16:9", "9:16"],
  captionMaxChars: 5000,
  titleMaxChars: 100,
  hashtagMax: 15,
  countingMethod: "utf16",
  minDurationMs: 1000,
  maxDurationMs: 43_200_000,
  maxSizeBytes: 274_877_906_944,
  rateLimitPerHour: 6,
  rateLimitPerDay: 50,
  accountLimitPerDay: null,
  apiVersion: "v3",
  requiredSettings: ["privacy"],
  seedRevision: 1,
  version: 3,
  metadata: {
    sourceUrls: ["https://developers.google.com/youtube/v3/docs/videos/insert"],
    verifiedOn: "2026-11-02",
  },
  createdAt: "2026-11-02T08:00:00.000Z",
  updatedAt: "2026-11-02T08:00:00.000Z",
  ...overrides,
});

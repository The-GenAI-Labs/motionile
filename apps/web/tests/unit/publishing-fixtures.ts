import { platformList } from "@/features/publishing/platforms";
import type {
  Platform,
  PublishingAccount,
  SelectionView,
} from "@/features/publishing/types/publishing.types";

export const YOUTUBE_ACCOUNT_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9e01";
export const DEVTO_ACCOUNT_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9e02";
export const LINKEDIN_ACCOUNT_ID = "0197c5a2-1b2c-7d3e-8f40-5a6b7c8d9e03";
export const SELECTION_ID = "sel_AbCdEf123456_-xyz";

export const account = (overrides: Partial<PublishingAccount> = {}): PublishingAccount => ({
  id: YOUTUBE_ACCOUNT_ID,
  platform: "youtube",
  externalAccountId: "UC123",
  handle: "@explainers",
  displayName: "Explainers Channel",
  avatarUrl: "https://images.example.com/avatar.png",
  accountType: "channel",
  status: "active",
  scopes: [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
  ],
  lastValidatedAt: "2026-11-01T08:30:00.000Z",
  lastError: null,
  tokenExpiresAt: null,
  createdAt: "2026-10-30T08:30:00.000Z",
  updatedAt: "2026-11-01T08:30:00.000Z",
  ...overrides,
});

export const devtoAccount = account({
  id: DEVTO_ACCOUNT_ID,
  platform: "devto",
  externalAccountId: "4242",
  handle: "ada",
  displayName: "Ada Lovelace",
  avatarUrl: null,
  accountType: "member",
  scopes: [],
  lastValidatedAt: null,
});

export const expiredLinkedIn = account({
  id: LINKEDIN_ACCOUNT_ID,
  platform: "linkedin",
  externalAccountId: "org-9",
  handle: null,
  displayName: "Acme Learning",
  avatarUrl: null,
  accountType: "organization",
  status: "expired",
  scopes: ["w_organization_social"],
});

export const selectionView = (overrides: Partial<SelectionView> = {}): SelectionView => ({
  selectionId: SELECTION_ID,
  platform: "facebook",
  candidates: [
    {
      externalAccountId: "page-1",
      displayName: "Acme Learning",
      handle: null,
      avatarUrl: null,
      accountType: "page",
    },
    {
      externalAccountId: "page-2",
      displayName: "Acme Labs",
      handle: "acmelabs",
      avatarUrl: null,
      accountType: "page",
    },
  ],
  ...overrides,
});

export const AVAILABLE_PLATFORMS: readonly Platform[] = [
  "youtube",
  "devto",
  "linkedin",
  "facebook",
  "wordpress",
  "ghost",
  "hashnode",
];

export const platformsView = (available: readonly Platform[] = AVAILABLE_PLATFORMS) => ({
  items: platformList.map((platform) => ({
    platform: platform.id,
    displayName: platform.name,
    kind: platform.kind === "blog" ? "article" : "video",
    connection: platform.method,
    selectsAccount: false,
    variants: platform.variants.map((variant) => variant.id),
    available: available.includes(platform.id),
    verifiedOn: "2026-11-02",
    aspects: ["16:9"],
    requiredSettings: [],
  })),
});

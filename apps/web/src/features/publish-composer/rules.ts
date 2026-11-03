import type { Aspect } from "@/features/library/types/library.types";
import type { ContentKind, CountingMethod } from "@/features/publish-composer/counting";
import type { Platform } from "@/features/publishing/types/publishing.types";

export interface PlatformRules {
  kind: ContentKind;
  aspects: readonly Aspect[];
  captionMax: number;
  titleMax: number | null;
  hashtagMax: number | null;
  counting: CountingMethod;
  captionLabel: string;
  titleLabel: string;
}

const article = (captionMax: number, titleMax: number, hashtagMax: number): PlatformRules => ({
  kind: "article",
  aspects: ["16:9"],
  captionMax,
  titleMax,
  hashtagMax,
  counting: "characters",
  captionLabel: "Summary",
  titleLabel: "Article title",
});

export const platformRules = {
  youtube: {
    kind: "video",
    aspects: ["16:9", "9:16", "1:1"],
    captionMax: 5000,
    titleMax: 100,
    hashtagMax: 60,
    counting: "bytes",
    captionLabel: "Description",
    titleLabel: "Video title",
  },
  tiktok: {
    kind: "video",
    aspects: ["9:16", "1:1", "16:9"],
    captionMax: 2200,
    titleMax: null,
    hashtagMax: null,
    counting: "utf16",
    captionLabel: "Caption",
    titleLabel: "Title",
  },
  instagram: {
    kind: "video",
    aspects: ["9:16"],
    captionMax: 2200,
    titleMax: null,
    hashtagMax: 30,
    counting: "characters",
    captionLabel: "Caption",
    titleLabel: "Title",
  },
  facebook: {
    kind: "video",
    aspects: ["9:16"],
    captionMax: 2200,
    titleMax: null,
    hashtagMax: 30,
    counting: "characters",
    captionLabel: "Post text",
    titleLabel: "Title",
  },
  linkedin: {
    kind: "video",
    aspects: ["16:9", "1:1", "9:16"],
    captionMax: 3000,
    titleMax: 200,
    hashtagMax: null,
    counting: "characters",
    captionLabel: "Post text",
    titleLabel: "Video title",
  },
  threads: {
    kind: "video",
    aspects: ["9:16"],
    captionMax: 500,
    titleMax: null,
    hashtagMax: 1,
    counting: "characters",
    captionLabel: "Post text",
    titleLabel: "Title",
  },
  x: {
    kind: "video",
    aspects: ["16:9", "9:16", "1:1"],
    captionMax: 280,
    titleMax: null,
    hashtagMax: null,
    counting: "x_weighted",
    captionLabel: "Post text",
    titleLabel: "Title",
  },
  blogger: article(500, 300, 20),
  devto: article(150, 120, 4),
  hashnode: article(300, 120, 15),
  wordpress: article(300, 120, 10),
  ghost: article(300, 120, 10),
} as const satisfies Record<Platform, PlatformRules>;

export const rulesFor = (platform: Platform): PlatformRules => platformRules[platform];

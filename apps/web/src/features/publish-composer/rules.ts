import type { Aspect } from "@/features/library/types/library.types";
import type { ContentKind, CountingMethod } from "@/features/publish-composer/counting";
import type { PlatformEntry } from "@/features/publish-composer/types/composer.types";
import type { Platform } from "@/features/publishing/types/publishing.types";

export interface PlatformRules {
  kind: ContentKind;
  aspects: readonly Aspect[];
  captionMax: number;
  titleMax: number | null;
  hashtagMax: number | null;
  counting: CountingMethod;
  minDurationMs: number | null;
  maxDurationMs: number | null;
  maxSizeBytes: number | null;
  requiredSettings: readonly string[];
  captionLabel: string;
  titleLabel: string;
}

export type PlatformRulesMap = Readonly<Partial<Record<Platform, PlatformRules>>>;

interface PlatformLabels {
  captionLabel: string;
  titleLabel: string;
}

const articleLabels: PlatformLabels = { captionLabel: "Summary", titleLabel: "Article title" };
const captionLabels: PlatformLabels = { captionLabel: "Caption", titleLabel: "Title" };
const postLabels: PlatformLabels = { captionLabel: "Post text", titleLabel: "Title" };

const platformLabels = {
  youtube: { captionLabel: "Description", titleLabel: "Video title" },
  tiktok: captionLabels,
  instagram: captionLabels,
  facebook: postLabels,
  linkedin: { captionLabel: "Post text", titleLabel: "Video title" },
  threads: postLabels,
  x: postLabels,
  blogger: articleLabels,
  devto: articleLabels,
  hashnode: articleLabels,
  wordpress: articleLabels,
  ghost: articleLabels,
} as const satisfies Record<Platform, PlatformLabels>;

export const rulesFromEntry = (entry: PlatformEntry): PlatformRules | null => {
  const { captionMaxChars, countingMethod } = entry;
  if (
    captionMaxChars === null ||
    captionMaxChars === undefined ||
    countingMethod === null ||
    countingMethod === undefined ||
    entry.aspects.length === 0
  ) {
    return null;
  }
  return {
    kind: entry.kind,
    aspects: entry.aspects,
    captionMax: captionMaxChars,
    titleMax: entry.titleMaxChars ?? null,
    hashtagMax: entry.hashtagMax ?? null,
    counting: countingMethod,
    minDurationMs: entry.minDurationMs ?? null,
    maxDurationMs: entry.maxDurationMs ?? null,
    maxSizeBytes: entry.maxSizeBytes ?? null,
    requiredSettings: entry.requiredSettings,
    ...platformLabels[entry.platform],
  };
};

export const rulesMapFrom = (entries: readonly PlatformEntry[]): PlatformRulesMap =>
  Object.fromEntries(
    entries.flatMap((entry) => {
      const rules = rulesFromEntry(entry);
      return rules === null ? [] : [[entry.platform, rules] as const];
    }),
  );

export const withUsableLimits = (entries: readonly PlatformEntry[]): PlatformEntry[] =>
  entries.map((entry) =>
    entry.available && rulesFromEntry(entry) === null ? { ...entry, available: false } : entry,
  );

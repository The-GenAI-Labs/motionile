import { z } from "zod";

import type { EmbeddingStatus, SkillLayer } from "@/features/admin-skills/types/admin-skills.types";

export const SKILLS_PAGE_SIZE = 25;

export const skillSlugSchema = z
  .string()
  .max(64)
  .regex(/^[a-z0-9]+(-[a-z0-9]+)*$/);

export const embeddingLabels = {
  ready: "Ready",
  stale: "Stale",
  missing: "Missing",
} as const satisfies Record<EmbeddingStatus, string>;

export const embeddingGuidance = {
  ready: "The description is embedded with the configured model.",
  stale: "The description was embedded with another model. Reseed to embed it again.",
  missing: "The description has no embedding yet. Reseed to create it.",
} as const satisfies Record<EmbeddingStatus, string>;

export const skillLayerLabels = {
  style: "Style",
  visual: "Visual",
  domain: "Domain",
  format: "Format",
} as const satisfies Record<SkillLayer, string>;

export const formatLayerNote =
  "Format skills define a video type. They are chosen from the video type of each job, never by the router.";

export const PUBLIC_SUMMARY_MAX = 3000;

export const publicSummaryFormSchema = z.object({
  summaryMd: z
    .string()
    .trim()
    .min(1, "Write the public summary.")
    .max(PUBLIC_SUMMARY_MAX, `Use at most ${String(PUBLIC_SUMMARY_MAX)} characters.`),
});

export type PublicSummaryFormValues = z.infer<typeof publicSummaryFormSchema>;

export const CHECKSUM_PREFIX_LENGTH = 12;

export const checksumPrefix = (checksum: string): string =>
  checksum.slice(0, CHECKSUM_PREFIX_LENGTH);

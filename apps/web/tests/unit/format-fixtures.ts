import type { FieldsKind, VideoFormat } from "@/features/generation/types/generation.types";

const format = (
  slug: string,
  title: string,
  fieldsKind: FieldsKind,
  durationPresetsS: number[],
  overrides: Partial<VideoFormat> = {},
): VideoFormat => ({
  slug,
  title,
  description: `${title} description.`,
  durationPresetsS,
  defaultAspects: ["16:9"],
  fieldsKind,
  promotional: false,
  hookWindowMs: null,
  singleCta: false,
  numberedSteps: false,
  maxMediaRequests: 4,
  exampleThumbnail: `/images/formats/${slug}.webp`,
  isDefault: false,
  ...overrides,
});

export const formatList = {
  defaultVideoType: "educational-explainer",
  items: [
    format("educational-explainer", "Educational explainer", "none", [10, 30, 60, 90, 120], {
      isDefault: true,
    }),
    format("promo-ad", "Promo ad", "product", [15, 20, 30], {
      promotional: true,
      defaultAspects: ["9:16", "1:1"],
      singleCta: true,
    }),
    format("event-invite", "Event invite", "event", [10, 15, 20, 30], { promotional: true }),
    format("data-story", "Data story", "data_table", [30, 45, 60, 90]),
    format("quote-card", "Quote card", "quotes", [10, 15, 20, 30], { promotional: true }),
  ],
};

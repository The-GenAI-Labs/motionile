import type { AiDisclosure } from "@/features/library/types/library.types";

export const MADE_WITH_AI = "Made with AI";

export const CONTENT_CREDENTIALS_NOTE =
  "The video files carry Content Credentials (C2PA), a signed record that says they were made with AI.";

export const GENERAL_DISCLOSURE =
  "Motionile wrote the script, generated the narration and animated the scenes with AI.";

export const SHARED_DISCLOSURE = `${GENERAL_DISCLOSURE} Scenes may also use images or clips generated with AI and licensed stock media.`;

export const disclosureLabels = {
  ai_assisted: "Made with AI",
  realistic_synthetic: "Contains realistic AI media",
} as const satisfies Record<AiDisclosure, string>;

export const disclosureSummaries = {
  ai_assisted: `${GENERAL_DISCLOSURE} It contains no realistic AI-generated photos, video clips or cloned voices.`,
  realistic_synthetic: `${GENERAL_DISCLOSURE} It also contains realistic AI-generated media, so it is always labelled as made with AI when you publish it.`,
} as const satisfies Record<AiDisclosure, string>;

export const effectiveDisclosure = (value: AiDisclosure | null | undefined): AiDisclosure =>
  value ?? "ai_assisted";

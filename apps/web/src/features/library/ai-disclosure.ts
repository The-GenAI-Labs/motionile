import type { AiDisclosure, ContentCredentials } from "@/features/library/types/library.types";

export const MADE_WITH_AI = "Made with AI";

export const CONTENT_CREDENTIALS_NOTE =
  "The video files carry Content Credentials (C2PA), a signed record that says they were made with AI.";

export const UNTRUSTED_CREDENTIALS_NOTE =
  "The video files carry Content Credentials (C2PA), a signed record that says they were made with AI. Checkers show them as valid, untrusted, because Motionile's signing certificate is not on the C2PA trust list yet.";

export const contentCredentialsNote = (
  credentials: readonly Pick<ContentCredentials, "status" | "trust">[],
): string | null => {
  const verified = credentials.filter((item) => item.status === "verified");
  if (verified.length === 0) {
    return null;
  }
  return verified.some((item) => item.trust !== "trusted")
    ? UNTRUSTED_CREDENTIALS_NOTE
    : CONTENT_CREDENTIALS_NOTE;
};

export const GENERAL_DISCLOSURE =
  "Motionile wrote the script, generated the narration and animated the scenes with AI.";

export const disclosureLabels = {
  ai_assisted: "Made with AI",
  realistic_synthetic: "Contains realistic AI media",
} as const satisfies Record<AiDisclosure, string>;

export const disclosureSummaries = {
  ai_assisted: `${GENERAL_DISCLOSURE} It contains no realistic AI-generated photos, video clips or cloned voices.`,
  realistic_synthetic: `${GENERAL_DISCLOSURE} It also contains realistic AI-generated media, so it is always labelled as made with AI when you publish it.`,
} as const satisfies Record<AiDisclosure, string>;

export const viewerDisclosureSummaries = {
  ai_assisted:
    "This video was made with AI: Motionile wrote the script, generated the narration and animated the scenes. It contains no realistic AI-generated photos, video clips or cloned voices.",
  realistic_synthetic:
    "This video was made with AI: Motionile wrote the script, generated the narration and animated the scenes, and it contains realistic AI-generated media.",
} as const satisfies Record<AiDisclosure, string>;

export const effectiveDisclosure = (value: AiDisclosure | null | undefined): AiDisclosure =>
  value ?? "ai_assisted";

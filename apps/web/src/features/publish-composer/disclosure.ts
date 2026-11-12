import type { AiDisclosure } from "@/features/library/types/library.types";
import type {
  DisclosureMethod,
  TargetDisclosure,
} from "@/features/publish-composer/types/composer.types";
import type { Platform } from "@/features/publishing/types/publishing.types";

export const DISCLOSURE_SETTING = "aiDisclosure";

const ARTICLE_LINE_REQUIRED: ReadonlySet<Platform> = new Set(["devto"]);
const OFF_UNLESS_REALISTIC: ReadonlySet<Platform> = new Set(["youtube", "linkedin"]);

export const disclosureMethodOf = (platform: Platform): DisclosureMethod => {
  switch (platform) {
    case "youtube":
    case "instagram":
    case "facebook":
    case "threads":
    case "tiktok":
    case "x":
      return "platform_field";
    case "linkedin":
      return "caption_line";
    case "devto":
    case "hashnode":
    case "wordpress":
    case "ghost":
    case "blogger":
      return "article_line";
  }
};

export const disclosureLines = {
  caption: {
    ai_assisted: "Made with AI.",
    realistic_synthetic: "Made with AI: this video contains realistic AI-generated media.",
  },
  article: {
    ai_assisted: "This article was created with the help of AI.",
    realistic_synthetic:
      "This article was created with the help of AI, and its video contains realistic AI-generated media.",
  },
} as const satisfies Record<"caption" | "article", Record<AiDisclosure, string>>;

export const REALISTIC_REASON =
  "This video contains realistic AI-generated media, so it must be labelled as made with AI on every platform. The label cannot be turned off.";
export const DEVTO_REASON =
  "DEV requires articles created with AI to say so, so the disclosure line cannot be removed.";
export const PLATFORM_REASON =
  "This platform requires the AI label for this video, so it cannot be turned off.";

export interface DisclosureState {
  method: DisclosureMethod;
  locked: boolean;
  reason: string | null;
  defaultOn: boolean;
}

const lockReason = (platform: Platform, job: AiDisclosure, locked: boolean): string | null => {
  if (!locked) {
    return null;
  }
  if (job === "realistic_synthetic") {
    return REALISTIC_REASON;
  }
  return ARTICLE_LINE_REQUIRED.has(platform) ? DEVTO_REASON : PLATFORM_REASON;
};

export const isDisclosureRequired = (platform: Platform, job: AiDisclosure): boolean =>
  job === "realistic_synthetic" || ARTICLE_LINE_REQUIRED.has(platform);

export const disclosureState = (
  platform: Platform,
  job: AiDisclosure,
  view: TargetDisclosure | undefined,
): DisclosureState => {
  const locked = (view?.locked ?? false) || isDisclosureRequired(platform, job);
  return {
    method: view?.method ?? disclosureMethodOf(platform),
    locked,
    reason: lockReason(platform, job, locked),
    defaultOn: locked || !OFF_UNLESS_REALISTIC.has(platform),
  };
};

export const defaultDisclosure = (platform: Platform, job: AiDisclosure): boolean =>
  disclosureState(platform, job, undefined).defaultOn;

export const disclosureLabel = (method: DisclosureMethod): string => {
  switch (method) {
    case "platform_field":
    case "content_credentials":
    case "creator_in_app":
      return "Label as made with AI";
    case "caption_line":
      return "Add a made with AI line to the post";
    case "article_line":
      return "Add a made with AI line to the article";
  }
};

export const disclosureDescription = (
  platform: Platform,
  platformName: string,
  method: DisclosureMethod,
  job: AiDisclosure,
): string => {
  if (method === "caption_line") {
    return `Adds "${disclosureLines.caption[job]}" to the end of the post. ${platformName} may also show its own label because the video carries Content Credentials.`;
  }
  if (method === "article_line") {
    return `Adds "${disclosureLines.article[job]}" to the article.`;
  }
  if (method === "creator_in_app") {
    return `You turn on ${platformName}'s AI-generated content label when you finish the post in the ${platformName} app.`;
  }
  if (platform === "youtube" && job === "ai_assisted") {
    return "Turns on YouTube's altered or synthetic content label. YouTube asks for it only for realistic content, so it is off by default for this video.";
  }
  return `Turns on ${platformName}'s own AI label for the post.`;
};

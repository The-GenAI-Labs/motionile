import type { JobStatus } from "@motionile/api-contract";
import { z } from "zod";

import type { GuideStage, StageTip } from "@/features/onboarding/types/onboarding.types";

export const LEGACY_ONBOARDING_STORAGE_KEY = "mo-onboarding";

export const legacyOnboardingSchema = z.object({
  state: z.object({
    guideStarted: z.boolean().optional(),
    guideDismissed: z.boolean().optional(),
    welcomeDismissedFor: z.uuid().nullable().optional(),
  }),
});

export const WELCOME_BANNER_DAYS = 30;

export const suggestedTopics = [
  "How does compound interest grow savings over time?",
  "Why do we have seasons on Earth?",
  "How does a computer cache make programs faster?",
] as const;

export const stageTips = {
  create: {
    title: "Step 1 of 4: describe your video",
    body: "Keep the suggested topic or write your own question, pick a length, then check the estimate. Credits are only held when you start, and returned if the video fails.",
  },
  storyboard: {
    title: "Step 2 of 4: review the storyboard",
    body: "Motionile planned your scenes. Read the narration, edit any scene, then approve. Nothing is recorded or animated until you approve.",
  },
  rendering: {
    title: "Step 3 of 4: Motionile is making your video",
    body: "Narration is recorded first, then each scene is animated and the video is rendered. This takes a few minutes; you can leave this page and come back.",
  },
  completed: {
    title: "Step 4 of 4: your video is ready",
    body: "Play it, download it, share a public link or publish it to your connected accounts. It is also saved in your library.",
  },
} as const satisfies Readonly<Record<GuideStage, StageTip>>;

export const guideStageForStatus = (status: JobStatus): GuideStage | null => {
  if (status === "awaiting_approval") {
    return "storyboard";
  }
  if (status === "completed") {
    return "completed";
  }
  if (status === "failed" || status === "cancelled" || status === "held") {
    return null;
  }
  return "rendering";
};

export const isRecentGrant = (createdAt: string, now: number): boolean =>
  now - new Date(createdAt).getTime() <= WELCOME_BANNER_DAYS * 86_400_000;

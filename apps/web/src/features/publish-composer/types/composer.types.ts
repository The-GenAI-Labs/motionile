import type {
  zArticleDraftView,
  zCaptionDraftView,
  zDisclosureMethod,
  zPlatformView,
  zPublicationCreateRequest,
  zPublicationEstimateView,
  zPublicationUpdateRequest,
  zPublicationView,
  zTargetDisclosureView,
  zTargetEstimateView,
  zTargetValidationView,
  zValidationView,
} from "@motionile/api-contract";
import type { z } from "zod";

import type { Aspect } from "@/features/library/types/library.types";
import type { Platform } from "@/features/publishing/types/publishing.types";

export type PlatformEntry = z.output<typeof zPlatformView>;
export type Publication = z.output<typeof zPublicationView>;
export type CaptionDraft = z.output<typeof zCaptionDraftView>;
export type ArticleDraftResult = z.output<typeof zArticleDraftView>;
export type Validation = z.output<typeof zValidationView>;
export type TargetValidation = z.output<typeof zTargetValidationView>;
export type ValidationIssue = Validation["issues"][number];
export type Estimate = z.output<typeof zPublicationEstimateView>;
export type TargetEstimate = z.output<typeof zTargetEstimateView>;
export type CreateRequest = z.input<typeof zPublicationCreateRequest>;
export type UpdateRequest = z.input<typeof zPublicationUpdateRequest>;
export type TargetDisclosure = z.output<typeof zTargetDisclosureView>;
export type DisclosureMethod = z.output<typeof zDisclosureMethod>;

export type SettingValue = string | number | boolean | string[] | null;
export type TargetSettings = Record<string, SettingValue>;

export interface ArticleFormValue {
  title: string;
  summary: string;
  markdown: string;
  html: string;
  renderedMarkdown: string;
}

export interface TargetFormValues {
  accountId: string;
  platform: Platform;
  aspect: Aspect;
  title: string;
  caption: string;
  hashtags: string[];
  settings: TargetSettings;
  article: ArticleFormValue | null;
}

export type ScheduleMode = "now" | "later";

export interface ComposerFormValues {
  masterCaption: string;
  scheduleMode: ScheduleMode;
  scheduledLocal: string;
  targets: TargetFormValues[];
}

export interface ReviewResult {
  publication: Publication;
  validation: Validation;
  estimate: Estimate | null;
  estimateFailed: boolean;
  fingerprint: string;
}

export interface GenerateTextInput {
  jobId: string;
  platform: Platform;
  instructions: string | null;
}

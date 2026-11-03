import type {
  zAspectName,
  zFeedbackRequest,
  zFeedbackTag,
  zFeedbackView,
  zJobDetailView,
  zJobPage,
  zJobStatus,
  zJobView,
  zMotionileModulesGenerationSchemasEstimateView,
  zShareLinkView,
  zStoryboard,
  zStoryboardIssue,
  zStoryboardLimitsView,
  zStoryboardScene,
  zStoryboardView,
  zStyleView,
  zUsedMemoryView,
  zUsedSkillView,
  zUsedSourceView,
  zWebSearchMode,
} from "@motionile/api-contract";
import type { z } from "zod";

export type Aspect = z.output<typeof zAspectName>;
export type Job = z.output<typeof zJobView>;
export type JobDetail = z.output<typeof zJobDetailView>;
export type JobDetailExtras = Omit<JobDetail, keyof Job>;
export type CachedJob = Job & Partial<JobDetailExtras>;
export type JobPage = z.output<typeof zJobPage>;
export type UsedMemory = z.output<typeof zUsedMemoryView>;
export type UsedSource = z.output<typeof zUsedSourceView>;
export type UsedSkill = z.output<typeof zUsedSkillView>;
export type WebSearchMode = z.output<typeof zWebSearchMode>;
export type Feedback = z.output<typeof zFeedbackView>;
export type FeedbackTag = z.output<typeof zFeedbackTag>;
export type FeedbackInput = z.input<typeof zFeedbackRequest>;
export type JobStatus = z.output<typeof zJobStatus>;
export type Estimate = z.output<typeof zMotionileModulesGenerationSchemasEstimateView>;
export type Storyboard = z.output<typeof zStoryboard>;
export type StoryboardScene = z.output<typeof zStoryboardScene>;
export type StoryboardView = z.output<typeof zStoryboardView>;
export type StoryboardIssue = z.output<typeof zStoryboardIssue>;
export type StoryboardLimits = z.output<typeof zStoryboardLimitsView>;
export type StyleOption = z.output<typeof zStyleView>;
export type ShareLink = z.output<typeof zShareLinkView>;

export interface CitedSource {
  title: string;
  uri: string | null;
  sceneIds: string[];
}

export type ConnectionState = "connecting" | "live" | "reconnecting" | "polling";

export interface EstimateInput {
  durationSeconds: number;
  aspects: readonly Aspect[];
  voiceId: string | null;
  webSearch: WebSearchMode | null;
}

export type PinnedSkillLayer = "style" | "visual" | "domain";

export interface PinnedSkill {
  id: string;
  slug: string;
  layer: PinnedSkillLayer;
}

export interface JobFilters {
  status?: JobStatus;
}

export type TimelineStatus = "pending" | "active" | "done" | "skipped" | "failed" | "cancelled";

export interface TimelineRow {
  key: string;
  label: string;
  status: TimelineStatus;
  detail: string | null;
  durationMs: number | null;
}

export interface TimelineModel {
  rows: readonly TimelineRow[];
  renderProgress: number;
  announcement: string;
}

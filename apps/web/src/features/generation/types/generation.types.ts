import type {
  zAspectName,
  zAttributionLinkView,
  zClaim,
  zEstimateView,
  zFeedbackRequest,
  zFeedbackTag,
  zFeedbackView,
  zFieldsKind,
  zFormatFields,
  zFormatListView,
  zFormatSummary,
  zJobDetailView,
  zJobMediaView,
  zJobPage,
  zJobStatus,
  zJobView,
  zMediaOption,
  zMediaRequest,
  zMediaSelection,
  zMediaSelectionKind,
  zSceneMediaView,
  zSceneUploadView,
  zSceneV3,
  zShareLinkView,
  zStockItemView,
  zStockKind,
  zStockOrientationParam,
  zStockProviderName,
  zStockSearchResult,
  zStoryboard,
  zStoryboardIssue,
  zStoryboardLimitsView,
  zStoryboardScene,
  zStoryboardV3,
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
export type Estimate = z.output<typeof zEstimateView>;
export type Storyboard = z.output<typeof zStoryboard>;
export type StoryboardV3 = z.output<typeof zStoryboardV3>;
export type AnyStoryboard = Storyboard | StoryboardV3;
export type StoryboardScene = z.output<typeof zStoryboardScene>;
export type SceneV3 = z.output<typeof zSceneV3>;
export type MediaRequest = z.output<typeof zMediaRequest>;
export type MediaSelection = z.output<typeof zMediaSelection>;
export type MediaSelectionKind = z.output<typeof zMediaSelectionKind>;
export type Claim = z.output<typeof zClaim>;
export type StoryboardView = z.output<typeof zStoryboardView>;
export type StoryboardIssue = z.output<typeof zStoryboardIssue>;
export type StoryboardLimits = z.output<typeof zStoryboardLimitsView>;
export type StyleOption = z.output<typeof zStyleView>;
export type ShareLink = z.output<typeof zShareLinkView>;
export type VideoFormat = z.output<typeof zFormatSummary>;
export type FormatList = z.output<typeof zFormatListView>;
export type FieldsKind = z.output<typeof zFieldsKind>;
export type FormatFieldsValue = z.output<typeof zFormatFields>;
export type MediaOption = z.output<typeof zMediaOption>;
export type JobMedia = z.output<typeof zJobMediaView>;
export type SceneMedia = z.output<typeof zSceneMediaView>;
export type SceneUpload = z.output<typeof zSceneUploadView>;
export type StockItem = z.output<typeof zStockItemView>;
export type StockSearch = z.output<typeof zStockSearchResult>;
export type StockKind = z.output<typeof zStockKind>;
export type StockOrientation = z.output<typeof zStockOrientationParam>;
export type StockProvider = z.output<typeof zStockProviderName>;
export type AttributionLink = z.output<typeof zAttributionLinkView>;

export interface StockQuery {
  q: string;
  kind: StockKind;
  orientation: StockOrientation;
  page: number;
}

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
  videoType?: string | null;
  media?: MediaOption | null;
  brand?: string;
  formatFields?: FormatFieldsValue | null;
}

export type PinnedSkillLayer = "style" | "visual" | "domain" | "format";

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

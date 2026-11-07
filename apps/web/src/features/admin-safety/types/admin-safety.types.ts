import type {
  zCheckType,
  zDecision,
  zFailClosedView,
  zInjectionModelId,
  zMotionileEngineSafetyTypesSubjectType,
  zReviewStatus,
  zSafetyHistoryItem,
  zSafetyReviewDetail,
  zSafetyReviewSummary,
  zSafetySettingsUpdate,
  zSafetySettingsView,
  zSafetyStatistics,
  zSubjectTypeInput,
} from "@motionile/api-contract";
import type { z } from "zod";

export type CheckType = z.output<typeof zCheckType>;
export type Decision = z.output<typeof zDecision>;
export type ReviewStatus = z.output<typeof zReviewStatus>;
export type SubjectType = z.output<typeof zMotionileEngineSafetyTypesSubjectType>;
export type SubjectTypeFilter = z.output<typeof zSubjectTypeInput>;
export type SafetyReviewSummary = z.output<typeof zSafetyReviewSummary>;
export type SafetyReviewDetail = z.output<typeof zSafetyReviewDetail>;
export type SafetyHistoryItem = z.output<typeof zSafetyHistoryItem>;
export type SafetyStatistics = z.output<typeof zSafetyStatistics>;
export type SafetySettings = z.output<typeof zSafetySettingsView>;
export type SafetySettingsUpdate = z.input<typeof zSafetySettingsUpdate>;
export type FailClosed = z.output<typeof zFailClosedView>;
export type InjectionModel = z.output<typeof zInjectionModelId>;

export interface ReviewFilters {
  status?: ReviewStatus;
  check?: CheckType;
  subjectType?: SubjectTypeFilter;
}

export type ReviewOutcome = "approve" | "reject";

export interface ResolveInput {
  reviewId: string;
  outcome: ReviewOutcome;
  notes: string | null;
}

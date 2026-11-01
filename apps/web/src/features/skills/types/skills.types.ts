import type {
  zDraftFile,
  zFileView,
  zFindingView,
  zImportResultView,
  zReasonView,
  zScanStatus,
  zSkillDraft,
  zSkillLayer,
  zSkillListView,
  zSkillTryRequest,
  zSystemSkillView,
  zUserSkillDetailView,
  zUserSkillVersionDetailView,
  zUserSkillVersionView,
  zUserSkillView,
  zValidationReportView,
} from "@motionile/api-contract";
import type { z } from "zod";

export type SkillLayer = z.output<typeof zSkillLayer>;
export type ScanStatus = z.output<typeof zScanStatus>;
export type UserSkill = z.output<typeof zUserSkillView>;
export type UserSkillDetail = z.output<typeof zUserSkillDetailView>;
export type SkillVersion = z.output<typeof zUserSkillVersionView>;
export type SkillVersionDetail = z.output<typeof zUserSkillVersionDetailView>;
export type SystemSkillSummary = z.output<typeof zSystemSkillView>;
export type SkillList = z.output<typeof zSkillListView>;
export type SkillFile = z.output<typeof zFileView>;
export type Finding = z.output<typeof zFindingView>;
export type ScanReason = z.output<typeof zReasonView>;
export type ValidationReport = z.output<typeof zValidationReportView>;
export type ImportResult = z.output<typeof zImportResultView>;
export type SkillDraft = z.input<typeof zSkillDraft>;
export type TryRequest = z.input<typeof zSkillTryRequest>;
export type DraftFile = z.output<typeof zDraftFile>;

export interface SkillFilters {
  layer?: SkillLayer;
}

export interface ImportInput {
  file: File;
  onProgress?: (fraction: number) => void;
  signal?: AbortSignal;
}

export interface ExportedSkill {
  filename: string;
  blob: Blob;
}

export type DiffLineKind = "same" | "added" | "removed";

export interface DiffLine {
  kind: DiffLineKind;
  text: string;
  oldNumber: number | null;
  newNumber: number | null;
}

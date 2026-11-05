import type {
  zAdminReportDetail,
  zAdminReportSummary,
  zReportReasonWritable,
  zReportStatus,
} from "@motionile/api-contract";
import type { z } from "zod";

export type ReportSummary = z.output<typeof zAdminReportSummary>;
export type ReportDetail = z.output<typeof zAdminReportDetail>;
export type ReportStatus = z.output<typeof zReportStatus>;
export type ModerationReason = z.output<typeof zReportReasonWritable>;

export interface ReportFilters {
  status?: ReportStatus;
  reason?: ModerationReason;
}

export type ReportActionKind = "disable-share-link" | "suspend-owner" | "apply-limits" | "dismiss";

export interface ReportActionInput {
  reportId: string;
  action: ReportActionKind;
  resolution: string | null;
  hours: number | null;
}

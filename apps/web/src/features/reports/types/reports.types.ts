import type { zReportCreateRequest, zUserReportReason } from "@motionile/api-contract";
import type { z } from "zod";

export type ReportInput = z.input<typeof zReportCreateRequest>;
export type ReportReason = z.output<typeof zUserReportReason>;

export interface ReportSubmission {
  input: ReportInput;
  turnstileToken: string | null;
  signedIn: boolean;
}

import { zReportStatus } from "@motionile/api-contract";
import { z } from "zod";

import type {
  ModerationReason,
  ReportActionKind,
  ReportFilters,
  ReportStatus,
} from "@/features/admin-moderation/types/admin-moderation.types";
import { reportReasonLabels } from "@/features/reports/schemas/reports.schema";

export const MODERATION_PAGE_SIZE = 25;

export const RESOLUTION_MAX = 2000;

export const LIMIT_HOURS_MAX = 720;

export const DEFAULT_LIMIT_HOURS = 24;

export const REPORT_STATUSES = zReportStatus.options;

export const reportStatusLabels = {
  open: "Open",
  actioned: "Actioned",
  dismissed: "Dismissed",
} as const satisfies Readonly<Record<ReportStatus, string>>;

export const moderationReasonLabels = {
  ...reportReasonLabels,
  job_velocity: "Unusual job activity (automatic)",
} as const satisfies Readonly<Record<ModerationReason, string>>;

export const MODERATION_REASONS = Object.keys(moderationReasonLabels) as ModerationReason[];

export const subjectTypeLabels: Readonly<Record<string, string>> = {
  share_link: "Shared video",
  voice: "Voice",
  account: "Account",
};

export const reportActionLabels: Readonly<Record<string, string>> = {
  share_link_disabled: "Share link disabled",
  owner_suspended: "Owner suspended",
  voice_disabled: "Voice disabled",
  limits_applied: "Limits applied",
};

export const isReportStatus = (value: string): value is ReportStatus =>
  (REPORT_STATUSES as readonly string[]).includes(value);

export const isModerationReason = (value: string): value is ModerationReason =>
  (MODERATION_REASONS as readonly string[]).includes(value);

export const filtersFrom = (status: string, reason: string): ReportFilters => ({
  ...(isReportStatus(status) ? { status } : {}),
  ...(isModerationReason(reason) ? { reason } : {}),
});

const isLimitHours = (value: string): boolean => {
  if (value === "") {
    return true;
  }
  const hours = Number(value);
  return /^\d+$/.test(value) && hours >= 1 && hours <= LIMIT_HOURS_MAX;
};

export const actionFormSchema = z.object({
  resolution: z
    .string()
    .trim()
    .max(RESOLUTION_MAX, `Use at most ${String(RESOLUTION_MAX)} characters.`),
  hours: z
    .string()
    .trim()
    .refine(isLimitHours, {
      message: `Enter a whole number of hours from 1 to ${String(LIMIT_HOURS_MAX)}.`,
    }),
});

export type ActionFormValues = z.infer<typeof actionFormSchema>;

export interface ActionCopy {
  label: string;
  title: string;
  description: string;
  destructive: boolean;
}

export const actionCopy = {
  "disable-share-link": {
    label: "Disable share link",
    title: "Disable the public link of this video?",
    description:
      "The share page stops working at once and the owner cannot share the video again until you unblock it. The owner is told why, with your resolution.",
    destructive: true,
  },
  "suspend-owner": {
    label: "Suspend owner",
    title: "Suspend the owner of this video?",
    description:
      "The owner is signed out everywhere and cannot sign in, and their assistant connections and API keys are revoked. The owner is told why, with your resolution.",
    destructive: true,
  },
  "apply-limits": {
    label: "Apply limits",
    title: "Pause new videos for the owner?",
    description:
      "The owner cannot start new videos for the number of hours you choose. Videos already made stay available.",
    destructive: false,
  },
  dismiss: {
    label: "Dismiss",
    title: "Dismiss this report?",
    description: "Nothing changes for the owner. The report is closed with your resolution.",
    destructive: false,
  },
} as const satisfies Readonly<Record<ReportActionKind, ActionCopy>>;

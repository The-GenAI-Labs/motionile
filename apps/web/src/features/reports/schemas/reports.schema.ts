import { zReportCreateRequest, zUserReportReason } from "@motionile/api-contract";
import { z } from "zod";

import type { ReportInput, ReportReason } from "@/features/reports/types/reports.types";

export const REPORT_DETAILS_MAX = 2000;

export const reportReasonLabels = {
  sexual_content: "Sexual content",
  violence: "Violence or graphic content",
  hate_or_harassment: "Hate or harassment",
  misinformation: "False or misleading information",
  copyright: "Copyright infringement",
  privacy: "Shares someone's private information",
  spam_or_scam: "Spam or a scam",
  voice_misuse: "Uses someone's voice without permission",
  other: "Something else",
} as const satisfies Readonly<Record<ReportReason, string>>;

export const REPORT_REASONS = zUserReportReason.options;

const shareSlugSchema = zReportCreateRequest.shape.shareSlug;

const optionalEmail = z
  .string()
  .trim()
  .refine((value) => value === "" || z.email().safeParse(value).success, {
    message: "Enter a valid email address or leave it empty.",
  });

const details = (required: boolean) =>
  z
    .string()
    .trim()
    .max(REPORT_DETAILS_MAX, `Use at most ${String(REPORT_DETAILS_MAX)} characters.`)
    .refine((value) => !required || value.length > 0, {
      message: "Describe what is wrong so a moderator can review it.",
    });

export const reportFormSchema = z
  .object({
    reason: z.union([zUserReportReason, z.literal("")]),
    details: details(false),
    email: optionalEmail,
  })
  .superRefine((values, context) => {
    if (values.reason === "") {
      context.addIssue({ code: "custom", path: ["reason"], message: "Choose a reason." });
    }
    if (values.reason === "other" && values.details.trim() === "") {
      context.addIssue({
        code: "custom",
        path: ["details"],
        message: "Describe what is wrong so a moderator can review it.",
      });
    }
  });

export type ReportFormValues = z.infer<typeof reportFormSchema>;

export const buildReportInput = (shareSlug: string, values: ReportFormValues): ReportInput => ({
  shareSlug,
  reason: values.reason === "" ? "other" : values.reason,
  ...(values.details.trim() === "" ? {} : { details: values.details.trim() }),
  ...(values.email.trim() === "" ? {} : { email: values.email.trim() }),
});

export const extractShareSlug = (value: string): string | null => {
  const trimmed = value.trim();
  if (shareSlugSchema.safeParse(trimmed).success) {
    return trimmed;
  }
  const candidate = URL.canParse(trimmed)
    ? new URL(trimmed).pathname
    : trimmed.startsWith("/")
      ? trimmed
      : null;
  const match = candidate === null ? null : /^\/v\/([^/]+)\/?$/.exec(candidate);
  const slug = match?.[1];
  return slug !== undefined && shareSlugSchema.safeParse(slug).success ? slug : null;
};

export const voiceMisuseFormSchema = z.object({
  link: z
    .string()
    .trim()
    .refine((value) => extractShareSlug(value) !== null, {
      message:
        "Paste the link of a Motionile video page, such as https://motionile.com/v/abc123defg.",
    }),
  details: details(true),
});

export type VoiceMisuseFormValues = z.infer<typeof voiceMisuseFormSchema>;

export const buildVoiceMisuseInput = (values: VoiceMisuseFormValues): ReportInput => ({
  shareSlug: extractShareSlug(values.link) ?? "",
  reason: "voice_misuse",
  details: values.details.trim(),
});

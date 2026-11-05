import { zContactStatus } from "@motionile/api-contract";
import { z } from "zod";

import type {
  ContactStatus,
  MessageFilters,
  Suppression,
  SuppressionFilters,
  SuppressionInput,
} from "@/features/admin-support/types/admin-support.types";

export const SUPPORT_PAGE_SIZE = 25;

export const SUPPRESSION_NOTE_MAX = 500;

export const CONTACT_STATUSES = zContactStatus.options;

export const contactStatusLabels = {
  new: "New",
  handled: "Handled",
  spam: "Spam",
} as const satisfies Readonly<Record<ContactStatus, string>>;

export const suppressionReasonLabels = {
  bounce: "Hard bounce",
  complaint: "Spam complaint",
  manual: "Added by an admin",
} as const satisfies Readonly<Record<Suppression["reason"], string>>;

const isContactStatus = (value: string): value is ContactStatus =>
  (CONTACT_STATUSES as readonly string[]).includes(value);

export const messageFiltersFrom = (status: string): MessageFilters =>
  isContactStatus(status) ? { status } : {};

export const suppressionFiltersFrom = (search: string): SuppressionFilters => {
  const trimmed = search.trim();
  return trimmed === "" ? {} : { search: trimmed.slice(0, 254) };
};

export const suppressionFormSchema = z.object({
  email: z.string().trim().pipe(z.email("Enter a valid email address.").max(254)),
  note: z
    .string()
    .trim()
    .max(SUPPRESSION_NOTE_MAX, `Use at most ${String(SUPPRESSION_NOTE_MAX)} characters.`),
});

export type SuppressionFormValues = z.infer<typeof suppressionFormSchema>;

export const buildSuppressionInput = (values: SuppressionFormValues): SuppressionInput => ({
  email: values.email.trim(),
  ...(values.note.trim() === "" ? {} : { note: values.note.trim() }),
});

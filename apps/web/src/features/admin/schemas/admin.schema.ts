import { z } from "zod";

export const MFA_RESET_REASON_MAX_LENGTH = 500;

export const resetMfaFormSchema = z.object({
  reason: z
    .string()
    .trim()
    .min(1, "Enter the reason for this reset.")
    .max(
      MFA_RESET_REASON_MAX_LENGTH,
      `Keep the reason within ${String(MFA_RESET_REASON_MAX_LENGTH)} characters.`,
    ),
});

export type ResetMfaFormValues = z.input<typeof resetMfaFormSchema>;

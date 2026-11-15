import { z } from "zod";

import type { MfaMethod } from "@/features/mfa/types/mfa.types";

export const TOTP_CODE_LENGTH = 6;
export const RECOVERY_CODE_LENGTH = 10;

const TOTP_CODE_PATTERN = /^\d{6}$/;
const RECOVERY_CODE_PATTERN = /^[2-9a-hjkmnp-z]{10}$/;
const RECOVERY_CODE_SEPARATORS = /[\s-]/g;

export const TOTP_CODE_MESSAGE = "Enter all six digits of the code.";
export const RECOVERY_CODE_MESSAGE = "Enter a recovery code of ten letters and numbers.";

export const digitsOnly = (value: string): string =>
  value.replace(/\D/g, "").slice(0, TOTP_CODE_LENGTH);

export const normalizeRecoveryCode = (value: string): string =>
  value.replace(RECOVERY_CODE_SEPARATORS, "").toLowerCase();

export const totpCodeFormSchema = z.object({
  code: z.string().trim().regex(TOTP_CODE_PATTERN, TOTP_CODE_MESSAGE),
});

export const recoveryCodeFormSchema = z.object({
  code: z
    .string()
    .transform(normalizeRecoveryCode)
    .pipe(z.string().regex(RECOVERY_CODE_PATTERN, RECOVERY_CODE_MESSAGE)),
});

export type MfaCodeFormValues = z.input<typeof totpCodeFormSchema>;

export const mfaCodeFormSchema = (
  method: MfaMethod,
): z.ZodType<MfaCodeFormValues, MfaCodeFormValues> =>
  method === "recovery" ? recoveryCodeFormSchema : totpCodeFormSchema;

export const recoveryCodesText = (codes: readonly string[]): string =>
  [
    "Motionile recovery codes",
    "Each code works once. Keep them somewhere safe.",
    "",
    ...codes,
    "",
  ].join("\n");

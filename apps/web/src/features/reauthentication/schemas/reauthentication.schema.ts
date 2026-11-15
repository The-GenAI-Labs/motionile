import { z } from "zod";

import { normalizeRecoveryCode, recoveryCodeFormSchema } from "@/features/mfa/schemas/mfa.schema";
import type { ReauthenticationMethod } from "@/features/reauthentication/types/reauthentication.types";

export const METHOD_ORDER: readonly ReauthenticationMethod[] = [
  "password",
  "otp",
  "totp",
  "recovery",
];

export const METHOD_LABELS: Readonly<Record<ReauthenticationMethod, string>> = {
  password: "Password",
  otp: "Code by email or WhatsApp",
  totp: "Authenticator app",
  recovery: "Recovery code",
};

export const passwordProofSchema = z.object({
  secret: z.string().min(1, "Enter your current password.").max(128),
});

export const codeProofSchema = z.object({
  secret: z
    .string()
    .trim()
    .regex(/^\d{6}$/, "Enter all six digits of the code."),
});

export type ProofFormValues = z.input<typeof passwordProofSchema>;

const recoveryProofSchema = z.object({ secret: recoveryCodeFormSchema.shape.code });

export const proofSchema = (
  method: ReauthenticationMethod,
): z.ZodType<ProofFormValues, ProofFormValues> =>
  method === "password"
    ? passwordProofSchema
    : method === "recovery"
      ? recoveryProofSchema
      : codeProofSchema;

export const preferredMethod = (
  available: readonly ReauthenticationMethod[],
): ReauthenticationMethod | null =>
  METHOD_ORDER.find((method) => available.includes(method)) ?? null;

export const proofRequest = (method: ReauthenticationMethod, secret: string) =>
  method === "password"
    ? { method, password: secret }
    : { method, code: method === "recovery" ? normalizeRecoveryCode(secret) : secret.trim() };

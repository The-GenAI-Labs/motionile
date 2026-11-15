import { z } from "zod";

import type { ReauthenticationMethod } from "@/features/reauthentication/types/reauthentication.types";

export const METHOD_ORDER: readonly ReauthenticationMethod[] = ["password", "otp", "totp"];

export const METHOD_LABELS: Readonly<Record<ReauthenticationMethod, string>> = {
  password: "Password",
  otp: "Code by email or WhatsApp",
  totp: "Authenticator app",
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

export const proofSchema = (
  method: ReauthenticationMethod,
): z.ZodType<ProofFormValues, ProofFormValues> =>
  method === "password" ? passwordProofSchema : codeProofSchema;

export const preferredMethod = (
  available: readonly ReauthenticationMethod[],
): ReauthenticationMethod | null =>
  METHOD_ORDER.find((method) => available.includes(method)) ?? null;

export const proofRequest = (method: ReauthenticationMethod, secret: string) =>
  method === "password" ? { method, password: secret } : { method, code: secret.trim() };

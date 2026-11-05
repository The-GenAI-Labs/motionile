import { zLegalVersion } from "@motionile/api-contract";
import { z } from "zod";

import type { LegalVersions } from "@/features/consents/types/consents.types";

export const DEFAULT_LEGAL_VERSION = "2026-11-04";

export const TERMS_VERSION_SETTING = "legal.terms_version";

export const PRIVACY_VERSION_SETTING = "legal.privacy_version";

const versionFrom = (value: unknown): string => {
  const parsed = zLegalVersion.safeParse(value);
  return parsed.success ? parsed.data : DEFAULT_LEGAL_VERSION;
};

export const legalVersionsFromSettings = (
  settings: Readonly<Record<string, unknown>> | undefined,
): LegalVersions => ({
  termsVersion: versionFrom(settings?.[TERMS_VERSION_SETTING]),
  privacyVersion: versionFrom(settings?.[PRIVACY_VERSION_SETTING]),
});

export const consentAcceptanceSchema = z.object({
  accepted: z.boolean().refine((value) => value, "Tick the box to accept the updated documents."),
});

export type ConsentAcceptanceValues = z.infer<typeof consentAcceptanceSchema>;

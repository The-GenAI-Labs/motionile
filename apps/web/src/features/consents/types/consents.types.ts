import type { zConsentAcceptRequest, zConsentStatusResponse } from "@motionile/api-contract";
import type { z } from "zod";

export type ConsentStatus = z.output<typeof zConsentStatusResponse>;
export type ConsentAcceptance = z.input<typeof zConsentAcceptRequest>;

export interface LegalVersions {
  termsVersion: string;
  privacyVersion: string;
}

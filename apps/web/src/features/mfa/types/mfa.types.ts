import type {
  zMfaStatusResponse,
  zMfaVerifyRequest,
  zRecoveryCodesResponse,
  zTotpSetupResponse,
} from "@motionile/api-contract";
import type { z } from "zod";

export type MfaStatus = z.infer<typeof zMfaStatusResponse>;
export type TotpSetup = z.infer<typeof zTotpSetupResponse>;
export type RecoveryCodes = z.infer<typeof zRecoveryCodesResponse>;
export type MfaMethod = z.output<typeof zMfaVerifyRequest>["method"];

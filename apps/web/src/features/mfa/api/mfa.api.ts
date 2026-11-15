import * as contract from "@motionile/api-contract";
import type { z } from "zod";

import { apiClient } from "@/lib/api/client";

export const verifyMfa = async (input: z.input<typeof contract.zAuthVerifyMfaBody>) =>
  contract.zAuthVerifyMfaResponse.parse(
    (await apiClient.post<unknown>("/v1/auth/mfa/verify", contract.zAuthVerifyMfaBody.parse(input)))
      .data,
  );

export const mfaStatus = async () =>
  contract.zAuthMfaStatusResponse.parse(
    (await apiClient.get<unknown>("/v1/auth/mfa", { authenticated: true })).data,
  );

export const setupTotp = async () =>
  contract.zAuthSetupTotpResponse.parse(
    (await apiClient.post<unknown>("/v1/auth/mfa/totp/setup", undefined, { authenticated: true }))
      .data,
  );

export const confirmTotp = async (input: z.input<typeof contract.zAuthConfirmTotpBody>) =>
  contract.zAuthConfirmTotpResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/auth/mfa/totp/confirm",
        contract.zAuthConfirmTotpBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const regenerateRecoveryCodes = async (
  input: z.input<typeof contract.zAuthRegenerateRecoveryCodesBody>,
) =>
  contract.zAuthRegenerateRecoveryCodesResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/auth/mfa/recovery-codes",
        contract.zAuthRegenerateRecoveryCodesBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const disableMfa = async (input: z.input<typeof contract.zAuthDisableMfaBody>) => {
  await apiClient.post("/v1/auth/mfa/disable", contract.zAuthDisableMfaBody.parse(input), {
    authenticated: true,
  });
  contract.zAuthDisableMfaResponse.parse(undefined);
};

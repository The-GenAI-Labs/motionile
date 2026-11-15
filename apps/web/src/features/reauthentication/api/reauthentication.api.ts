import * as contract from "@motionile/api-contract";
import type { z } from "zod";

import { apiClient } from "@/lib/api/client";

export const reauthenticationStatus = async () =>
  contract.zAuthReauthenticationStatusResponse.parse(
    (await apiClient.get<unknown>("/v1/auth/reauthentication", { authenticated: true })).data,
  );

export const requestReauthenticationCode = async () =>
  contract.zAuthRequestReauthenticationCodeResponse.parse(
    (
      await apiClient.post<unknown>("/v1/auth/reauthentication/code", undefined, {
        authenticated: true,
      })
    ).data,
  );

export const reauthenticate = async (input: z.input<typeof contract.zAuthReauthenticateBody>) =>
  contract.zAuthReauthenticateResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/auth/reauthentication",
        contract.zAuthReauthenticateBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

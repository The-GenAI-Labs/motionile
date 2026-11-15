import * as contract from "@motionile/api-contract";
import type { z } from "zod";

import { apiClient } from "@/lib/api/client";

const ONBOARDING_PATH = "/v1/users/me/preferences/onboarding";

export const readOnboarding = async () =>
  contract.zOnboardingResponse.parse(
    (await apiClient.get<unknown>(ONBOARDING_PATH, { authenticated: true })).data,
  );

export const updateOnboarding = async (input: z.input<typeof contract.zOnboardingUpdateRequest>) =>
  contract.zOnboardingResponse.parse(
    (
      await apiClient.patch<unknown>(
        ONBOARDING_PATH,
        contract.zOnboardingUpdateRequest.parse(input),
        { authenticated: true },
      )
    ).data,
  );

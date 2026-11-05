import * as contract from "@motionile/api-contract";

import type { ConsentAcceptance } from "@/features/consents/types/consents.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/users/me/consents";

export const readConsents = async () =>
  contract.zUsersGetConsentsResponse.parse(
    (await apiClient.get<unknown>(BASE, { authenticated: true })).data,
  );

export const acceptConsents = async (acceptance: ConsentAcceptance) =>
  contract.zUsersAcceptConsentsResponse.parse(
    (
      await apiClient.post<unknown>(BASE, contract.zUsersAcceptConsentsBody.parse(acceptance), {
        authenticated: true,
      })
    ).data,
  );

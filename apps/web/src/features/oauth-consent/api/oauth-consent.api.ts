import * as contract from "@motionile/api-contract";

import type { ConsentApproval } from "@/features/oauth-consent/types/oauth-consent.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/oauth/requests";

const requestPath = (requestId: string): string =>
  `${BASE}/${contract.zOauthReadConsentRequestPath.parse({ request_id: requestId }).request_id}`;

export const readConsentRequest = async (requestId: string) =>
  contract.zOauthReadConsentRequestResponse.parse(
    (await apiClient.get<unknown>(requestPath(requestId), { authenticated: true })).data,
  );

export const approveConsentRequest = async (requestId: string, approval: ConsentApproval) =>
  contract.zOauthApproveConsentRequestResponse.parse(
    (
      await apiClient.post<unknown>(
        `${requestPath(requestId)}/approve`,
        contract.zOauthApproveConsentRequestBody.parse(approval),
        { authenticated: true },
      )
    ).data,
  );

export const denyConsentRequest = async (requestId: string) =>
  contract.zOauthDenyConsentRequestResponse.parse(
    (
      await apiClient.post<unknown>(`${requestPath(requestId)}/deny`, undefined, {
        authenticated: true,
      })
    ).data,
  );

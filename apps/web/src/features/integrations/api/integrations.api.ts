import * as contract from "@motionile/api-contract";

import { INTEGRATIONS_PAGE_SIZE } from "@/features/integrations/schemas/integrations.schema";
import type { ApiKeyCreateInput } from "@/features/integrations/types/integrations.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/integrations";

export const listGrants = async (cursor?: string) =>
  contract.zIntegrationsListGrantsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/grants`, {
        authenticated: true,
        params: contract.zIntegrationsListGrantsQuery.parse({
          cursor,
          limit: INTEGRATIONS_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const updateGrantLimit = async (grantId: string, dailyCreditLimit: number) => {
  const path = contract.zIntegrationsUpdateGrantPath.parse({ grant_id: grantId });
  return contract.zIntegrationsUpdateGrantResponse.parse(
    (
      await apiClient.patch<unknown>(
        `${BASE}/grants/${path.grant_id}`,
        contract.zIntegrationsUpdateGrantBody.parse({ dailyCreditLimit }),
        { authenticated: true },
      )
    ).data,
  );
};

export const revokeGrant = async (grantId: string): Promise<void> => {
  const path = contract.zIntegrationsRevokeGrantPath.parse({ grant_id: grantId });
  await apiClient.delete(`${BASE}/grants/${path.grant_id}`, { authenticated: true });
};

export const listApiKeys = async (cursor?: string) =>
  contract.zIntegrationsListApiKeysResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/api-keys`, {
        authenticated: true,
        params: contract.zIntegrationsListApiKeysQuery.parse({
          cursor,
          limit: INTEGRATIONS_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const createApiKey = async (input: ApiKeyCreateInput) =>
  contract.zIntegrationsCreateApiKeyResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/api-keys`,
        contract.zIntegrationsCreateApiKeyBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const revokeApiKey = async (keyId: string): Promise<void> => {
  const path = contract.zIntegrationsRevokeApiKeyPath.parse({ key_id: keyId });
  await apiClient.delete(`${BASE}/api-keys/${path.key_id}`, { authenticated: true });
};

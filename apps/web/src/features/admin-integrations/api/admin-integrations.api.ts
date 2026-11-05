import * as contract from "@motionile/api-contract";

import { CLIENTS_PAGE_SIZE } from "@/features/admin-integrations/schemas/admin-integrations.schema";
import type {
  BlockClientInput,
  ClientCreateInput,
  ClientFilters,
  ClientStateInput,
} from "@/features/admin-integrations/types/admin-integrations.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/admin/integrations/clients";

const clientPath = (clientPk: string): string =>
  `${BASE}/${contract.zAdminIntegrationsBlockClientPath.parse({ client_pk: clientPk }).client_pk}`;

export const listClients = async (filters: ClientFilters, cursor?: string) =>
  contract.zAdminIntegrationsListClientsResponse.parse(
    (
      await apiClient.get<unknown>(BASE, {
        authenticated: true,
        params: contract.zAdminIntegrationsListClientsQuery.parse({
          ...filters,
          cursor,
          limit: CLIENTS_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const createClient = async (input: ClientCreateInput) =>
  contract.zAdminIntegrationsCreateClientResponse.parse(
    (
      await apiClient.post<unknown>(
        BASE,
        contract.zAdminIntegrationsCreateClientBody.parse(input),
        {
          authenticated: true,
        },
      )
    ).data,
  );

export const blockClient = async ({ clientPk, reason }: BlockClientInput) =>
  contract.zAdminIntegrationsBlockClientResponse.parse(
    (
      await apiClient.post<unknown>(
        `${clientPath(clientPk)}/block`,
        contract.zAdminIntegrationsBlockClientBody.parse({ reason }),
        { authenticated: true },
      )
    ).data,
  );

export const changeClientState = async ({ clientPk, action }: ClientStateInput) =>
  contract.zAdminIntegrationsVerifyClientResponse.parse(
    (
      await apiClient.post<unknown>(`${clientPath(clientPk)}/${action}`, undefined, {
        authenticated: true,
      })
    ).data,
  );

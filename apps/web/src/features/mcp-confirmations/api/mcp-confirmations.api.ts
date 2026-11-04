import * as contract from "@motionile/api-contract";

import { confirmationTokenSchema } from "@/features/mcp-confirmations/schemas/mcp-confirmations.schema";
import { apiClient } from "@/lib/api/client";

const tokenPath = (token: string): string =>
  `/v1/mcp-confirmations/${confirmationTokenSchema.parse(token)}`;

export const readConfirmation = async (token: string) =>
  contract.zMcpConfirmationsGetMcpConfirmationResponse.parse(
    (await apiClient.get<unknown>(tokenPath(token), { authenticated: true })).data,
  );

export const confirmAction = async (token: string) =>
  contract.zMcpConfirmationsConfirmMcpActionResponse.parse(
    (await apiClient.post<unknown>(tokenPath(token), undefined, { authenticated: true })).data,
  );

export const declineAction = async (token: string): Promise<void> => {
  await apiClient.post(`${tokenPath(token)}/decline`, undefined, { authenticated: true });
};

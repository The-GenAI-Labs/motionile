import * as contract from "@motionile/api-contract";

import { SUPPORT_PAGE_SIZE } from "@/features/admin-support/schemas/admin-support.schema";
import type {
  MarkMessageInput,
  MessageFilters,
  SuppressionFilters,
  SuppressionInput,
} from "@/features/admin-support/types/admin-support.types";
import { apiClient } from "@/lib/api/client";

const BASE = "/v1/admin/support";

const messagePath = (messageId: string): string =>
  `${BASE}/messages/${contract.zAdminSupportGetContactMessagePath.parse({ message_id: messageId }).message_id}`;

export const listMessages = async (filters: MessageFilters, cursor?: string) =>
  contract.zAdminSupportListContactMessagesResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/messages`, {
        authenticated: true,
        params: contract.zAdminSupportListContactMessagesQuery.parse({
          ...filters,
          cursor,
          limit: SUPPORT_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const getMessage = async (messageId: string) =>
  contract.zAdminSupportGetContactMessageResponse.parse(
    (await apiClient.get<unknown>(messagePath(messageId), { authenticated: true })).data,
  );

export const markMessage = async ({ messageId, status }: MarkMessageInput) =>
  contract.zAdminSupportMarkContactMessageResponse.parse(
    (
      await apiClient.post<unknown>(
        `${messagePath(messageId)}/status`,
        contract.zAdminSupportMarkContactMessageBody.parse({ status }),
        { authenticated: true },
      )
    ).data,
  );

export const listSuppressions = async (filters: SuppressionFilters, cursor?: string) =>
  contract.zAdminSupportListSuppressionsResponse.parse(
    (
      await apiClient.get<unknown>(`${BASE}/suppressions`, {
        authenticated: true,
        params: contract.zAdminSupportListSuppressionsQuery.parse({
          ...filters,
          cursor,
          limit: SUPPORT_PAGE_SIZE,
        }),
      })
    ).data,
  );

export const createSuppression = async (input: SuppressionInput) =>
  contract.zAdminSupportCreateSuppressionResponse.parse(
    (
      await apiClient.post<unknown>(
        `${BASE}/suppressions`,
        contract.zAdminSupportCreateSuppressionBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const deleteSuppression = async (suppressionId: string): Promise<void> => {
  const path = contract.zAdminSupportDeleteSuppressionPath.parse({ suppression_id: suppressionId });
  await apiClient.delete(`${BASE}/suppressions/${path.suppression_id}`, { authenticated: true });
};

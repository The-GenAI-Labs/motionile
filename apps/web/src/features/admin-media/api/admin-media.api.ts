import * as contract from "@motionile/api-contract";

import { apiClient } from "@/lib/api/client";

export const getMediaUsage = async (days: number) =>
  contract.zAdminMediaGetMediaUsageResponse.parse(
    (
      await apiClient.get<unknown>("/v1/admin/media/usage", {
        authenticated: true,
        params: contract.zAdminMediaGetMediaUsageQuery.parse({ days }),
      })
    ).data,
  );

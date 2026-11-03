import * as contract from "@motionile/api-contract";

import { deletionCodeSchema } from "@/features/publishing/schemas/publishing.schema";
import { apiClient } from "@/lib/api/client";

export const listPlatforms = async () =>
  contract.zPublishingListPlatformsResponse.parse(
    (await apiClient.get<unknown>("/v1/publishing/platforms", { authenticated: true })).data,
  );

export const getDeletionStatus = async (code: string) =>
  contract.zCallbacksReadDeletionStatusResponse.parse(
    (
      await apiClient.get<unknown>(
        `/v1/publishing/callbacks/data-deletion/${deletionCodeSchema.parse(code)}`,
      )
    ).data,
  );

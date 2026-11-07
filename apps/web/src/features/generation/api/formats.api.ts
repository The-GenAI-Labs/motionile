import { zFormatsListFormatsResponse } from "@motionile/api-contract";

import { apiClient } from "@/lib/api/client";

export const listFormats = async () =>
  zFormatsListFormatsResponse.parse(
    (await apiClient.get<unknown>("/v1/formats", { authenticated: true })).data,
  );

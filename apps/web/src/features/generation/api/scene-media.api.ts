import * as contract from "@motionile/api-contract";
import { z } from "zod";

import type {
  StockKind,
  StockProvider,
  StockQuery,
} from "@/features/generation/types/generation.types";
import { apiClient } from "@/lib/api/client";

export const SCENE_UPLOAD_TIMEOUT_MS = 120_000;

export const listJobMedia = async (jobId: string) =>
  contract.zMediaListJobMediaResponse.parse(
    (
      await apiClient.get<unknown>(`/v1/jobs/${z.uuid().parse(jobId)}/media`, {
        authenticated: true,
      })
    ).data,
  );

export const searchStock = async (query: StockQuery) =>
  contract.zMediaSearchStockMediaResponse.parse(
    (
      await apiClient.get<unknown>("/v1/media/stock/search", {
        authenticated: true,
        params: contract.zMediaSearchStockMediaQuery.parse(query),
      })
    ).data,
  );

export const resolveStock = async (input: {
  provider: StockProvider;
  stockId: string;
  kind: StockKind;
}) =>
  contract.zMediaResolveStockMediaResponse.parse(
    (
      await apiClient.post<unknown>(
        "/v1/media/stock/resolve",
        contract.zMediaResolveStockMediaBody.parse(input),
        { authenticated: true },
      )
    ).data,
  );

export const uploadSceneImage = async (input: { file: File; rightsAttested: boolean }) => {
  if (!input.rightsAttested) {
    throw new Error("the rights attestation is required");
  }
  const body = new FormData();
  body.set("file", input.file);
  body.set("rightsAttested", "true");
  return contract.zMediaUploadSceneImageResponse.parse(
    (
      await apiClient.put<unknown>("/v1/media/scene-uploads", body, {
        authenticated: true,
        timeout: SCENE_UPLOAD_TIMEOUT_MS,
        headers: { "Content-Type": "multipart/form-data" },
      })
    ).data,
  );
};
